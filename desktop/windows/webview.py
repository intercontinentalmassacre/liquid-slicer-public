"""GTK compositing adapter for the trusted, bundled Liquid Slicer workspace."""
import base64
from enum import Enum
import json
import logging
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import threading
import time
from urllib.request import ProxyHandler, build_opener

from gi.repository import Gdk, GLib, GObject, Graphene, Gtk
from websockets.sync.client import connect


class LoadEvent(Enum):
    STARTED = "started"
    FINISHED = "finished"


class ScriptValue:
    def __init__(self, value=None, error=None):
        self.value, self.error = value, error

    def to_string(self):
        if isinstance(self.value, str):
            return self.value
        return json.dumps(self.value, ensure_ascii=False)

    def to_boolean(self):
        return bool(self.value)

    def to_double(self):
        return float(self.value)

    def to_int32(self):
        return int(self.value)

    def to_json(self, indent=0):
        return json.dumps(self.value, indent=indent or None, ensure_ascii=False)


class UserContentManager:
    def __init__(self):
        self.channels = set()
        self.handlers = {}

    def register_script_message_handler(self, name, _world):
        self.channels.add(name)
        return True

    def connect(self, signal, callback):
        name = signal.removeprefix("script-message-received::")
        self.handlers.setdefault(name, []).append(callback)

    def receive(self, name, value):
        for callback in self.handlers.get(name, ()):
            callback(self, ScriptValue(value))


DEBUG_PORT = re.compile(rb"DevTools listening on ws://127\.0\.0\.1:(\d+)/")
CSP = """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline' blob:; style-src 'unsafe-inline'; img-src data: blob:; worker-src blob:; font-src data:">"""


def chromium_executable():
    configured = os.environ.get("LIQUID_CHROMIUM")
    if configured:
        return configured
    file = "chrome-headless-shell.exe" if os.name == "nt" else "chrome-headless-shell"
    app = Path(__file__).resolve().parents[1]
    bundled = app / "chrome-headless-shell-win64" / file
    if bundled.is_file():
        return str(bundled)
    for name in (file, "chromium", "chrome"):
        binary = shutil.which(name)
        if binary:
            return binary
    raise FileNotFoundError("Не найден Chromium рабочего стола Liquid Slicer.")


def open_debugger(browser, log_path):
    deadline = time.monotonic() + 15
    with log_path.open("rb") as log:
        output = b""
        while time.monotonic() < deadline and browser.poll() is None:
            output += log.read()
            if match := DEBUG_PORT.search(output):
                port = int(match[1])
                opener = build_opener(ProxyHandler({}))
                with opener.open(f"http://127.0.0.1:{port}/json/list", timeout=5) as response:
                    targets = json.load(response)
                for target in targets:
                    if target["type"] == "page":
                        return target["webSocketDebuggerUrl"]
                raise RuntimeError("Chromium не открыл страницу редактора.")
            output = output[-8192:]
            time.sleep(.025)
    raise RuntimeError("Chromium не запустился. " + output.decode(errors="replace").strip())


BOOTSTRAP = """(() => {
    const names = CHANNELS;
    const send = (name, value) => liquidGtkBridge(JSON.stringify([name, value]));
    addEventListener("load", () => send("ready", null), {once: true});
    window.webkit = {messageHandlers: Object.fromEntries(names.map(name => [
        name, {postMessage(value) { send(name, value); }}
    ]))};
    addEventListener('contextmenu', event => event.preventDefault());
    // Headless Chromium draws the control but its system menu lives outside the DOM.
    let activeSelect;
    function showSelect(event) {
        const field = event.target.closest('select');
        if (!field || field.disabled || field.multiple || field.size > 1) return;
        event.preventDefault();
        activeSelect = field;
        field.focus();
        const {x, y, width, height} = field.getBoundingClientRect();
        send('select', {
            rect: [x, y, width, height], selected: field.selectedIndex,
            options: Array.from(field.options, item => [
                item.index, item.label, item.disabled || item.parentElement.matches('optgroup:disabled')
            ]).filter(([index]) => !field.options[index].hidden)
        });
    }
    addEventListener('mousedown', event => { if (!event.button) showSelect(event); }, true);
    addEventListener('keydown', event => {
        if (event.key === ' ' || event.key === 'Enter' || (event.altKey && event.key === 'ArrowDown'))
            showSelect(event);
    }, true);
    window.liquidGtkChoose = index => {
        const field = activeSelect;
        activeSelect = null;
        if (!field?.isConnected || !field.options[index] || field.selectedIndex === index) return;
        field.selectedIndex = index;
        field.dispatchEvent(new Event('input', {bubbles: true}));
        field.dispatchEvent(new Event('change', {bubbles: true}));
    };
})();"""


class Browser:
    def __init__(self, workspace, channels, on_event):
        bootstrap = BOOTSTRAP.replace("CHANNELS", json.dumps(channels))
        self.workspace = workspace.replace("<head>", "<head>" + CSP + "<script>" + bootstrap + "</script>", 1)
        self.channels, self.on_event = channels, on_event
        self.commands = SimpleQueue()
        self.stop = threading.Event()
        self.sequence = 0
        self.callbacks = {}
        self.thread = threading.Thread(target=self.run, name="liquid-chromium", daemon=True)
        self.thread.start()

    def queue(self, method, params, callback=None):
        self.commands.put((method, params, callback))

    def send(self, method, params, callback=None):
        self.sequence += 1
        self.socket.send(json.dumps(dict(id=self.sequence, method=method, params=params)))
        if callback:
            self.callbacks[self.sequence] = callback

    def message(self, event):
        if "id" in event:
            callback = self.callbacks.pop(event["id"], None)
            if callback:
                callback(event)
            elif "error" in event:
                self.on_event("log", event["error"]["message"])
            return
        method = event["method"]
        args = event.get("params", {})
        if method == "Runtime.bindingCalled" and args["name"] == "liquidGtkBridge":
            channel, message = json.loads(args["payload"])
            if channel in self.channels:
                self.on_event("message", (channel, message))
            elif channel == "ready" and not self.loaded:
                self.loaded = True
                self.on_event("loaded", None)
            elif channel == "select":
                self.on_event("select", message)
        elif method == "Page.screencastFrame":
            self.send("Page.screencastFrameAck", {"sessionId": args["sessionId"]})
            self.on_event("frame", base64.b64decode(args["data"]))
        elif method == "Runtime.exceptionThrown":
            details = args["exceptionDetails"]
            self.on_event("log", details.get("exception", {}).get("description", details["text"]))
        elif method == "Page.javascriptDialogOpening":
            self.on_event("dialog", args)
        elif method == "Inspector.targetCrashed":
            raise RuntimeError("Процесс Chromium завершил работу.")

    def serve(self, uri, page):
        self.loaded = False
        with connect(uri, proxy=None, max_size=None, compression=None, open_timeout=10,
                     close_timeout=.5) as socket:
            self.socket = socket
            try:
                self.send("Runtime.enable", {})
                self.send("Page.enable", {})
                self.send("Inspector.enable", {})
                self.send("Emulation.setDefaultBackgroundColorOverride", {"color": dict(r=0, g=0, b=0, a=0)})
                self.send("Page.startScreencast", {"format": "png", "everyNthFrame": 1})
                def binding_registered(response):
                    if "error" in response:
                        raise RuntimeError(response["error"]["message"])
                    self.send("Page.navigate", {"url": page.as_uri()})
                self.send("Runtime.addBinding", {"name": "liquidGtkBridge"}, binding_registered)
                deadline = time.monotonic() + 20
                while not self.stop.is_set():
                    if not self.loaded and time.monotonic() > deadline:
                        raise RuntimeError("Страница редактора не ответила.")
                    if self.loaded:
                        for _ in range(64):
                            try:
                                command = self.commands.get_nowait()
                            except Empty:
                                break
                            self.send(*command)
                    try:
                        packet = socket.recv(timeout=.01)
                    except TimeoutError:
                        continue
                    self.message(json.loads(packet))
            finally:
                try:
                    self.send("Browser.close", {})
                except OSError:
                    pass

    def run(self):
        try:
            with TemporaryDirectory(prefix="liquid-workspace-", ignore_cleanup_errors=True) as folder:
                root = Path(folder)
                page = root / "workspace.html"
                page.write_text(self.workspace, encoding="utf-8")
                log = root / "chromium.log"
                flags = [chromium_executable(), "--headless", "--no-first-run",
                         "--no-default-browser-check", "--disable-background-networking",
                         "--disable-component-update", "--disable-sync",
                         "--remote-debugging-address=127.0.0.1", "--remote-debugging-port=0",
                         "--user-data-dir=" + str(root / "profile"), "about:blank"]
                with log.open("wb") as stream:
                    browser = subprocess.Popen(flags, stdin=subprocess.DEVNULL,
                                               stdout=stream, stderr=subprocess.STDOUT,
                                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                try:
                    if not self.stop.is_set():
                        self.serve(open_debugger(browser, log), page)
                finally:
                    try:
                        browser.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        browser.terminate()
                        try:
                            browser.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            browser.kill()
                            browser.wait()
        except Exception as error:
            if not self.stop.is_set():
                self.on_event("failure", str(error))


def key_modifiers(state):
    flags = Gdk.ModifierType
    return (bool(state & flags.ALT_MASK) | bool(state & flags.CONTROL_MASK) << 1
            | bool(state & (flags.META_MASK | flags.SUPER_MASK)) << 2
            | bool(state & flags.SHIFT_MASK) << 3)


KEYS = {
    "BackSpace": ("Backspace", 8), "Tab": ("Tab", 9), "ISO_Left_Tab": ("Tab", 9),
    "Return": ("Enter", 13), "KP_Enter": ("Enter", 13),
    "Escape": ("Escape", 27), "space": (" ", 32),
    "Page_Up": ("PageUp", 33), "Page_Down": ("PageDown", 34),
    "End": ("End", 35), "Home": ("Home", 36),
    "Left": ("ArrowLeft", 37), "Up": ("ArrowUp", 38),
    "Right": ("ArrowRight", 39), "Down": ("ArrowDown", 40),
    "Insert": ("Insert", 45), "Delete": ("Delete", 46),
    "Shift_L": ("Shift", 16), "Shift_R": ("Shift", 16),
    "Control_L": ("Control", 17), "Control_R": ("Control", 17),
    "Alt_L": ("Alt", 18), "Alt_R": ("Alt", 18),
}


class WebView(Gtk.Widget):
    __gsignals__ = {"load-changed": (GObject.SignalFlags.RUN_LAST, None, (str,))}

    def __init__(self, user_content_manager):
        super().__init__(hexpand=True, vexpand=True, focusable=True)
        self.manager = user_content_manager
        self.browser = self.texture = None
        self.viewport = None
        self.buttons = 0
        self.pointer = (0, 0)
        self.events = SimpleQueue()
        self.event_lock = threading.Lock()
        self.event_source = False
        self.latest_frame = None
        self.select_menu = None
        self.connect("unrealize", self.dispose_browser)
        self.connect("notify::scale-factor", lambda *_: self.set_viewport())
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", self.move)
        motion.connect("motion", self.move)
        motion.connect("leave", self.leave)
        self.add_controller(motion)
        click = Gtk.GestureClick(button=0)
        click.connect("pressed", self.click, True)
        click.connect("released", self.click, False)
        click.connect("unpaired-release", self.unpaired_release)
        self.add_controller(click)
        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        scroll.connect("scroll", self.scroll)
        self.add_controller(scroll)
        key = Gtk.EventControllerKey()
        key.connect("key-pressed", self.key_pressed)
        key.connect("key-released", self.key_released)
        self.add_controller(key)

    def get_user_content_manager(self):
        return self.manager

    def set_background_color(self, _color):
        # The Chromium surface is painted over Gtk.GLArea with an alpha channel.
        pass

    def load_html(self, html, _base_uri):
        self.emit("load-changed", LoadEvent.STARTED.value)
        self.browser = Browser(html, sorted(self.manager.channels), self.queue_event)
        self.set_viewport()

    def dispose_browser(self, *_):
        if self.select_menu:
            self.select_menu.popdown()
        if self.browser:
            self.browser.stop.set()
            self.browser.thread.join(timeout=3)
            self.browser = None

    def send(self, method, params, callback=None):
        if self.browser:
            self.browser.queue(method, params, callback)

    def evaluate_javascript(self, script, _length, _world, _uri, _cancellable, callback, *user_data):
        def completed(response):
            result = response.get("result", {})
            error = response.get("error")
            if not error and "exceptionDetails" in result:
                detail = result["exceptionDetails"]
                error = {"message": detail.get("exception", {}).get("description", detail["text"])}
            value = ScriptValue(result.get("result", {}).get("value"),
                                error["message"] if error else None)
            self.queue_event("callback", (callback, value, user_data))

        self.send("Runtime.evaluate", {"expression": script, "returnByValue": callback is not None},
                  completed if callback else None)

    def evaluate_javascript_finish(self, result):
        if result.error:
            raise RuntimeError(result.error)
        return result

    def queue_event(self, kind, value):
        with self.event_lock:
            if kind == "frame":
                self.latest_frame = value
            else:
                self.events.put((kind, value))
            if not self.event_source:
                self.event_source = True
                GLib.idle_add(self.flush_events)

    def flush_events(self):
        for _ in range(128):
            try:
                kind, value = self.events.get_nowait()
            except Empty:
                break
            if kind == "message" and self.browser:
                self.manager.receive(*value)
            elif kind == "loaded" and self.browser:
                self.emit("load-changed", LoadEvent.FINISHED.value)
            elif kind == "callback":
                callback, result, arguments = value
                callback(self, result, *arguments)
            elif kind == "failure":
                dialog = Gtk.AlertDialog(message="Не удалось открыть рабочий стол", detail=value)
                dialog.show(self.get_root())
            elif kind == "dialog":
                self.show_dialog(value)
            elif kind == "select" and self.browser:
                self.show_select(value)
            elif kind == "log":
                logging.warning("Chromium workspace: %s", value)
        with self.event_lock:
            frame, self.latest_frame = self.latest_frame, None
            self.event_source = not self.events.empty()
        if frame and self.browser:
            self.texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(frame))
            self.queue_draw()
        return GLib.SOURCE_CONTINUE if self.event_source else GLib.SOURCE_REMOVE

    def show_dialog(self, details):
        kind = details["type"]
        dialog = Gtk.AlertDialog(message=details["message"] or "Liquid Slicer")
        if kind != "alert":
            dialog.set_buttons(["Отмена", "Продолжить"])
            dialog.set_cancel_button(0)
            dialog.set_default_button(1)

        def finish(widget, result):
            try:
                accept = widget.choose_finish(result) != 0 or kind == "alert"
            except GLib.Error:
                accept = False
            self.send("Page.handleJavaScriptDialog", {"accept": accept})

        dialog.choose(self.get_root(), None, finish)

    def show_select(self, details):
        if self.select_menu:
            self.select_menu.popdown()
        if not details["options"]:
            return
        menu = Gtk.Popover(has_arrow=False)
        self.select_menu = menu
        menu.set_parent(self)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = (round(value) for value in details["rect"])
        menu.set_pointing_to(rect)
        choices = Gtk.ListBox()
        scroll = Gtk.ScrolledWindow(child=choices, propagate_natural_height=True,
                                    propagate_natural_width=True, max_content_height=300,
                                    max_content_width=max(rect.width, 360))
        menu.set_child(scroll)
        for index, name, disabled in details["options"]:
            row = Gtk.ListBoxRow(sensitive=not disabled)
            row.index = index
            row.set_child(Gtk.Label(label=name, xalign=0, margin_start=10, margin_end=10,
                                    margin_top=5, margin_bottom=5))
            choices.append(row)
            if index == details["selected"]:
                choices.select_row(row)

        def choose(_, row):
            self.send("Runtime.evaluate", {"expression": f"window.liquidGtkChoose({row.index})"})
            menu.popdown()

        def close(widget):
            self.select_menu = None
            widget.unparent()

        choices.connect("row-activated", choose)
        menu.connect("closed", close)
        menu.popup()
        row = choices.get_selected_row()
        if row:
            row.grab_focus()

    def do_size_allocate(self, width, height, baseline):
        self.set_viewport()

    def set_viewport(self):
        viewport = self.get_width(), self.get_height(), self.get_scale_factor()
        if not self.browser or min(viewport) < 1 or viewport == self.viewport:
            return
        self.viewport = viewport
        width, height, scale = viewport
        self.send("Emulation.setDeviceMetricsOverride",
                  {"width": width, "height": height, "deviceScaleFactor": scale, "mobile": False})

    def do_snapshot(self, snapshot):
        if self.texture:
            bounds = Graphene.Rect().init(0, 0, self.get_width(), self.get_height())
            snapshot.append_texture(self.texture, bounds)

    def mouse(self, controller, kind, x, y, **details):
        self.send("Input.dispatchMouseEvent", dict(type=kind, x=x, y=y, buttons=self.buttons,
                  modifiers=key_modifiers(controller.get_current_event_state()), **details))

    def move(self, controller, x, y):
        self.pointer = (x, y)
        self.mouse(controller, "mouseMoved", x, y)

    def leave(self, controller):
        if not self.buttons:
            self.mouse(controller, "mouseMoved", -1, -1)

    def click(self, controller, count, x, y, pressed):
        button = controller.get_current_button()
        self.send_click(controller, count, x, y, button, pressed)

    def unpaired_release(self, controller, x, y, button, _sequence):
        self.send_click(controller, 1, x, y, button, False)

    def send_click(self, controller, count, x, y, button, pressed):
        mapping = {1: ("left", 1), 2: ("middle", 4), 3: ("right", 2),
                   8: ("back", 8), 9: ("forward", 16)}
        if button not in mapping:
            return
        name, mask = mapping[button]
        self.pointer = (x, y)
        if pressed:
            self.grab_focus()
            self.buttons |= mask
        else:
            self.buttons &= ~mask
        self.mouse(controller, "mousePressed" if pressed else "mouseReleased", x, y,
                   button=name, clickCount=count)

    def scroll(self, controller, dx, dy):
        factor = 41 if controller.get_unit() == Gdk.ScrollUnit.WHEEL else 1
        self.mouse(controller, "mouseWheel", *self.pointer, deltaX=dx * factor, deltaY=dy * factor)
        return True

    def keyboard(self, keyval, state, pressed):
        original = Gdk.keyval_name(keyval) or ""
        codepoint = Gdk.keyval_to_unicode(keyval)
        character = chr(codepoint) if codepoint else ""
        key, code = KEYS.get(original, (character or original, ord(character.upper()[0]) if character else 0))
        modifiers = key_modifiers(state)
        text = character if character and character.isprintable() and not (modifiers & 7) else ""
        params = dict(type="keyDown" if pressed and text else "rawKeyDown" if pressed else "keyUp",
                      key=key, windowsVirtualKeyCode=code, modifiers=modifiers)
        if pressed and text:
            params.update(text=text, unmodifiedText=text)
        self.send("Input.dispatchKeyEvent", params)

    def key_pressed(self, _controller, keyval, _keycode, state):
        self.keyboard(keyval, state, True)
        return True

    def key_released(self, _controller, keyval, _keycode, state):
        self.keyboard(keyval, state, False)
