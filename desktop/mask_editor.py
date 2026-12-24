"""Native one-layer grayscale editor. Saving always writes a separate print job."""
from pathlib import Path
import tempfile
import threading

import numpy as np
from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk

import app_dialogs
from app_dialogs import Adw
from mask_edits import MaskEdits, TILE, island_runs
from mask_view import MaskFrame, MaskView, number


def original_frame(preview, index):
    return MaskFrame.decode(preview.command(preview.format + "-layer", str(index)), None)


def original_pixels(frame):
    return np.frombuffer(frame.pixels.get_data(), dtype=np.uint8).reshape(
        (frame.texture.get_height(), frame.stride))[:, :frame.texture.get_width()]


class PaintView(MaskView):
    def __init__(self, editor):
        super().__init__({}, None)
        self.editor = editor
        self.textures = {}
        self.brush_start = self.brush_last = None
        self.set_size_request(400, 280)
        self.update_property([Gtk.AccessibleProperty.LABEL], ["Редактируемая маска слоя"])

    def install(self, frame, edits):
        self.frame, self.edits = frame, edits
        self.refresh()

    def change(self, keys):
        for ty, tx in keys:
            tile = np.ascontiguousarray(self.edits.view(ty, tx))
            h, w = tile.shape
            self.textures[ty, tx] = Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.G8,
                                                        GLib.Bytes.new(tile.tobytes()), w)
        self.refresh()

    def sync_buttons(self):
        if self.frame:
            self.editor.zoom_fit.set_label(number(self.zoom)+"×")
            self.editor.zoom_out.set_sensitive(self.zoom > 1)
            self.editor.zoom_in.set_sensitive(self.zoom < 16)

    def reading(self):
        point = self.point(self.pointer)
        if point:
            x, y = map(int, point)
            return f"X {x} · Y {y} · {self.edits.pixels[y, x]}/255"
        return ""

    def motion(self, _, x, y):
        self.pointer = x, y
        self.refresh()

    def leave(self, *_):
        self.pointer = None
        self.refresh()

    def refresh(self):
        super().refresh()
        self.set_cursor_from_name("crosshair" if self.frame else "default")

    def press(self, gesture, count, x, y):
        self.grab_focus()

    def begin_drag(self, gesture, x, y):
        if not self.frame or self.editor.busy:
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        if gesture.get_current_button() == 2 or gesture.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK:
            super().begin_drag(gesture, x, y)
            return
        if not self.point((x,y)):
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        self.grab_focus()
        self.brush_start = x, y
        self.brush_last = self.point(self.brush_start)
        self.stroke(self.brush_last)

    def stroke(self, point):
        radius = self.editor.size.get_value()/2
        value = 0 if self.editor.eraser.get_active() else 255
        self.change(self.edits.paint(self.brush_last, point, radius, value))
        self.brush_last = point

    def drag(self, gesture, dx, dy):
        if self.brush_start is None:
            super().drag(gesture, dx, dy)
            return
        scale, left, top = self.transform()
        x, y = self.brush_start
        self.stroke(((x+dx-left)/scale, (y+dy-top)/scale))

    def end_drag(self, *_):
        super().end_drag()
        if self.brush_start is not None:
            self.brush_start = self.brush_last = None
            self.edits.finish()
            self.editor.sync()

    def key_pressed(self, _, key, code, modifiers):
        if not self.frame:
            return False
        if key in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_minus):
            self.magnify(-1 if key == Gdk.KEY_minus else 1)
        elif key == Gdk.KEY_0:
            self.action("zoomFit")
        else:
            return False
        return True

    def do_snapshot(self, snapshot):
        super().do_snapshot(snapshot)
        if not self.frame:
            return
        scale, left, top = self.transform()
        for (y,x), tex in self.textures.items():
            tx, ty = left+x*TILE*scale, top+y*TILE*scale
            w,h = tex.get_width()*scale, tex.get_height()*scale
            if tx+w >= 0 and ty+h >= 0 and tx <= self.get_width() and ty <= self.get_height():
                snapshot.append_scaled_texture(tex, Gsk.ScalingFilter.NEAREST, Graphene.Rect().init(tx,ty,w,h))
        if self.point(self.pointer):
            x, y = self.pointer
            path = Gsk.PathBuilder.new()
            path.add_circle(Graphene.Point().init(x,y), max(3,self.editor.size.get_value()*scale/2))
            for color, width in (("#152832",3),("#a5e2ff",1)):
                ink = Gdk.RGBA()
                ink.parse(color)
                snapshot.append_stroke(path.to_path(), Gsk.Stroke.new(width), ink)


class MaskEditor(Adw.Window):
    def __init__(self, parent, preview, index, saved, closed):
        super().__init__(title="Правка маски", transient_for=parent, modal=True, destroy_with_parent=True,
                         default_width=900, default_height=680)
        self.preview, self.index = preview, index
        self.saved, self.closed = saved, closed
        self.dead, self.busy = False, True
        self.canvas = PaintView(self)
        self.connect("close-request", self.close_request)
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title="Правка маски", subtitle=f"{preview.path.name} · Слой {index+1}"))
        self.save = Gtk.Button(label="Сохранить копию…", css_classes=["suggested-action"])
        self.save.connect("clicked", self.choose_file)
        header.pack_end(self.save)
        toolbar.add_top_bar(header)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        controls = Adw.WrapBox(child_spacing=8, line_spacing=5, margin_top=8, margin_start=12, margin_end=12)
        tools = Gtk.Box(css_classes=["linked"])
        self.brush = Gtk.ToggleButton(label="Кисть", active=True)
        self.eraser = Gtk.ToggleButton(label="Ластик", group=self.brush)
        tools.append(self.brush)
        tools.append(self.eraser)
        controls.append(tools)
        size_box = Gtk.Box(spacing=6)
        self.size = Gtk.SpinButton.new_with_range(1, 200, 1)
        self.size.set_value(9)
        self.size.update_property([Gtk.AccessibleProperty.LABEL], ["Диаметр кисти в исходных пикселях"])
        self.size.connect("value-changed", lambda *_: self.canvas.queue_draw())
        size_box.append(Gtk.Label(label="Диаметр, пкс"))
        size_box.append(self.size)
        controls.append(size_box)
        self.islands = Gtk.Button(label="Удалить острова")
        self.islands.set_tooltip_text("Удалить участки без перекрытия с предыдущим слоем")
        self.islands.connect("clicked", self.remove_islands)
        controls.append(self.islands)
        self.undo_button = Gtk.Button(icon_name="edit-undo-symbolic", tooltip_text="Отменить правку")
        self.undo_button.update_property([Gtk.AccessibleProperty.LABEL], ["Отменить правку"])
        self.undo_button.connect("clicked", self.undo)
        controls.append(self.undo_button)
        zoom = Gtk.Box(css_classes=["linked"])
        for label, icon, action, attr in (
            ("Уменьшить", "zoom-out-symbolic", "zoomOut", "zoom_out"),
            ("По размеру окна", None, "zoomFit", "zoom_fit"),
            ("Увеличить", "zoom-in-symbolic", "zoomIn", "zoom_in")):
            button = Gtk.Button(icon_name=icon, tooltip_text=label) if icon else Gtk.Button(label="1×", tooltip_text=label)
            button.update_property([Gtk.AccessibleProperty.LABEL], [label])
            button.connect("clicked", lambda _, action=action: self.canvas.action(action))
            setattr(self, attr, button)
            zoom.append(button)
        controls.append(zoom)
        body.append(controls)
        body.append(self.canvas)
        footer = Gtk.Box(spacing=12, margin_bottom=8, margin_start=12, margin_end=12)
        self.status = Gtk.Label(label="Чтение исходной маски…", xalign=0, wrap=True, hexpand=True,
                                accessible_role=Gtk.AccessibleRole.STATUS)
        self.status.add_css_class("caption")
        footer.append(self.status)
        footer.append(self.canvas.info)
        body.append(footer)
        toolbar.set_content(body)
        self.set_content(toolbar)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.keys)
        self.add_controller(keys)
        self.sync()
        self.run(self.load, self.loaded)

    def run(self, work, finish):
        def done(result, error):
            if not self.dead:
                self.busy = False
                if error:
                    self.status.set_label(error)
                else:
                    finish(result)
                if not self.dead:
                    self.sync()
            return False

        def worker():
            try:
                result = work()
            except (InterruptedError, OSError, ValueError, GLib.Error) as exc:
                GLib.idle_add(done, None, str(exc) or "Операция прервана.")
            else:
                GLib.idle_add(done, result, None)
        self.busy=True
        self.sync()
        threading.Thread(target=worker, daemon=True).start()

    def load(self):
        frame = original_frame(self.preview, self.index)
        return frame, MaskEdits(original_pixels(frame))

    def loaded(self, value):
        self.canvas.install(*value)
        self.status.set_label("Колесо — масштаб · Shift + перетаскивание — сдвиг")

    def sync(self):
        ready = not self.busy and bool(self.canvas.frame)
        for button in (self.brush, self.eraser, self.size):
            button.set_sensitive(ready)
        self.islands.set_sensitive(ready and self.index > 0)
        self.undo_button.set_sensitive(ready and bool(self.canvas.edits.history))
        self.save.set_sensitive(ready and self.canvas.edits.changed)

    def keys(self, _, key, code, modifiers):
        if key in (Gdk.KEY_z, Gdk.KEY_Z) and modifiers & Gdk.ModifierType.CONTROL_MASK:
            self.undo()
            return True
        return False

    def undo(self, *_):
        if self.undo_button.get_sensitive() and self.canvas.brush_start is None:
            self.canvas.change(self.canvas.edits.undo())
            self.status.set_label("Последняя правка отменена.")
            self.sync()

    def remove_islands(self, *_):
        if self.canvas.brush_start is not None:
            return
        self.status.set_label("Поиск островов…")
        def work():
            previous = original_pixels(original_frame(self.preview, self.index-1))
            edits = self.canvas.edits
            if edits.pixels.shape != previous.shape:
                raise ValueError("Размеры масок соседних слоёв различаются.")
            return island_runs(edits.pixels, previous)

        def finish(runs):
            self.canvas.change(self.canvas.edits.erase(runs))
            count = sum(right-left for _,left,right in runs)
            self.status.set_label(f"Удалено пикселей островов: {count}." if count else "Островов без опоры не найдено.")
        self.run(work, finish)

    def copy_suffix(self):
        path = self.preview.path
        return ".gktwo.ctb" if path.name.lower().endswith(".gktwo.ctb") else path.suffix.lower()

    def choose_file(self, *_):
        if self.canvas.brush_start is not None:
            return
        source = self.preview.path
        suffix = self.copy_suffix()
        name = f"{source.name[:-len(suffix)]}-edited-layer-{self.index+1}{suffix}"
        app_dialogs.save_file(self, "Сохранить печатаемую копию", name, self.preview.format, self.save_copy,
                              lambda exc: self.status.set_label(str(exc)))

    def save_copy(self, destination):
        if not destination:
            return
        target = Path(destination)
        suffix = self.copy_suffix()
        if not target.suffix:
            target = target.with_suffix(suffix)
        if not target.name.lower().endswith(suffix) or target.exists() or target.is_symlink():
            self.status.set_label("Укажите новое имя файла с тем же расширением.")
            return
        self.status.set_label("Сохранение печатаемой копии…")

        def work():
            with tempfile.TemporaryDirectory() as directory:
                raw = Path(directory)/"mask.gray"
                self.canvas.edits.pixels.tofile(raw)
                self.preview.command("edit-layer", str(self.index), str(raw), str(target))
            return target

        self.run(work, lambda path: self.saved(path, self.index))

    def dispose_editor(self):
        self.dead = True
        self.destroy()

    def close_request(self, *_):
        if self.busy:
            return True
        if self.canvas.frame and self.canvas.edits.changed:
            dialog = Adw.AlertDialog(heading="Закрыть без сохранения?", body="Правки маски будут потеряны.")
            dialog.add_response("continue", "Продолжить правку")
            dialog.add_response("discard", "Закрыть")
            dialog.set_close_response("continue")
            dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.connect("response", lambda _, response: self.closed() if response == "discard" else None)
            dialog.present(self)
        else:
            self.closed()
        return True
