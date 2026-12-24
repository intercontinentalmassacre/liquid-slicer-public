"""Native printer mask, in the codec's top-left-origin pixel coordinates."""
from dataclasses import dataclass
from math import hypot

from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk


def number(value):
    return f"{value:.3f}".rstrip("0").rstrip(".").replace(".", ",")


@dataclass
class MaskFrame:
    texture: Gdk.Texture
    pixels: GLib.Bytes
    stride: int

    @classmethod
    def decode(cls, image, original):
        def texture(png):
            return Gdk.Texture.new_from_bytes(GLib.Bytes.new(png))
        display = texture(image)
        source = texture(original) if original else display
        if (source.get_width(), source.get_height()) != (display.get_width(), display.get_height()):
            raise ValueError("Размеры изображения и исходной маски различаются.")
        reader = Gdk.TextureDownloader.new(source)
        reader.set_format(Gdk.MemoryFormat.G8)
        pixels, stride = reader.download_bytes()
        return cls(display, pixels, stride)

    def pixel(self, x, y):
        return GLib.Bytes.new_from_bytes(self.pixels, y * self.stride + x, 1).get_data()[0]


class MaskView(Gtk.Widget):
    actions = {"zoomFit", "fitSection", "zoomOut", "zoomIn", "measureMask", "pickMaskPixel", "clearMaskMeasure"}

    def __init__(self, buttons, navigation):
        super().__init__(focusable=True, hexpand=True, vexpand=True, overflow=Gtk.Overflow.HIDDEN)
        self.update_property([Gtk.AccessibleProperty.LABEL], ["Маска засветки выбранного слоя"])
        self.buttons, self.navigation = buttons, navigation
        self.info = Gtk.Label(wrap=True, selectable=True, css_classes=["caption"], visible=False)
        self.legend = Gtk.Label(wrap=True, css_classes=["caption"], visible=False)
        self.frame = self.key = self.bounds = self.pitch = None
        self.zoom = 1.
        self.offset = (0., 0.)
        self.section = False
        self.mode = None
        self.start = self.end = self.pointer = None
        self.regions = []
        self.edges = 0
        self.drag_start = None
        self.space_down = False
        self.resize_idle = None
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self.motion)
        motion.connect("leave", self.leave)
        self.add_controller(motion)
        click = Gtk.GestureClick(button=1)
        click.connect("pressed", self.press)
        self.add_controller(click)
        for button in (1, 2):
            drag = Gtk.GestureDrag(button=button)
            drag.connect("drag-begin", self.begin_drag)
            drag.connect("drag-update", self.drag)
            drag.connect("drag-end", self.end_drag)
            self.add_controller(drag)
        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL | Gtk.EventControllerScrollFlags.DISCRETE)
        scroll.connect("scroll", self.scroll)
        self.add_controller(scroll)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.key_pressed)
        keys.connect("key-released", self.key_released)
        self.add_controller(keys)
        self.connect("notify::has-focus", lambda *_: self.release_space())

    def release_space(self):
        self.space_down = False

    def key_released(self, _, key, code, modifiers):
        if key == Gdk.KEY_space:
            self.release_space()

    def do_size_allocate(self, width, height, baseline):
        if self.frame and self.resize_idle is None:
            self.resize_idle = GLib.idle_add(self.resized)

    def resized(self):
        self.resize_idle = None
        self.refresh()
        return False

    def clear(self):
        self.key = self.frame = self.bounds = self.pitch = None
        self.start = self.end = self.mode = self.pointer = None
        self.regions = []
        self.edges = 0
        self.reset()
        self.legend.set_visible(False)
        self.refresh()

    def matches(self, token, serial):
        return self.key is not None and self.key[0] == token and self.key[2] == serial

    def present_frame(self, key, frame, bounds, pitch, difference):
        if not self.key or self.key[0] != key[0]:
            self.clear()
        elif self.key[1] != key[1]:
            self.start = self.end = None
        self.key, self.frame, self.bounds, self.pitch = key, frame, bounds, pitch
        self.regions, self.edges = [], 0
        if self.section and not bounds:
            self.reset()
        self.legend.set_visible(difference)
        if difference:
            n = key[1] + 1
            label = "Пустая маска → 1" if n == 1 else f"Слои {n - 1} → {n}"
            self.legend.set_markup(label + '   <span foreground="#34d399">■</span> Добавилось'
                                   '   <span foreground="#f87171">■</span> Исчезло'
                                   '   <span foreground="#94a3b8">■</span> Совпадает')
        self.refresh()

    def reset(self):
        self.section = False
        self.zoom = 1.
        self.offset = (0., 0.)

    def transform(self):
        w, h = self.get_width(), self.get_height()
        tw, th = self.frame.texture.get_width(), self.frame.texture.get_height()
        fit = min(max(1, w-32)/tw, max(1, h-32)/th)
        if self.section and self.bounds:
            x0, y0, x1, y1 = self.bounds
            scale = min(max(1, w-48)/(x1-x0), max(1, h-48)/(y1-y0))
            self.zoom = scale/fit
            self.offset = ((tw-x0-x1)/2, (th-y0-y1)/2)
        scale = self.zoom*fit
        dx, dy = self.offset
        return scale, (w-tw*scale)/2+dx*scale, (h-th*scale)/2+dy*scale

    def point(self, pos):
        if pos is None or not self.frame:
            return None
        scale, left, top = self.transform()
        x, y = (pos[0]-left)/scale, (pos[1]-top)/scale
        if 0 <= x < self.frame.texture.get_width() and 0 <= y < self.frame.texture.get_height():
            return x, y
        return None

    def magnify(self, step, anchor=None):
        scale, _, _ = self.transform()
        self.section = False
        old = self.zoom
        self.zoom = max(1., min(max(old, 16.), old*2**step))
        x, y = anchor or (self.get_width()/2, self.get_height()/2)
        shift = (old/self.zoom-1)/scale
        dx, dy = self.offset
        self.set_pan(dx+(x-self.get_width()/2)*shift, dy+(y-self.get_height()/2)*shift,
                     scale*self.zoom/old)
        if self.zoom == 1:
            self.reset()
        self.refresh()

    def frame_region(self, region):
        x, y, w, h = region
        self.reset()
        fit = self.transform()[0]
        limit = min(self.get_width()*.65/max(1,w), self.get_height()*.65/max(1,h))/fit
        self.zoom = max(n for n in (1,2,4,8,16) if n <= max(1,limit))
        self.offset = ((self.frame.texture.get_width()-w)/2-x, (self.frame.texture.get_height()-h)/2-y)
        self.refresh()

    def action(self, name):
        if not self.frame:
            return
        if name in ("zoomIn", "zoomOut"):
            self.magnify(1 if name == "zoomIn" else -1)
            return
        if name == "zoomFit":
            self.reset()
        elif name == "fitSection":
            self.section = bool(self.bounds)
        elif name in ("measureMask", "pickMaskPixel"):
            self.mode = None if self.mode == name else name
            self.start = self.end = None
            self.grab_focus()
        elif name == "clearMaskMeasure":
            self.start = self.end = None
            self.grab_focus()
        self.refresh()

    def sync_buttons(self):
        if not self.frame:
            return
        if self.section:
            self.transform()
        self.buttons["zoomFit"].set_label(number(self.zoom)+"×")
        self.buttons["zoomIn"].set_sensitive(self.zoom < 16)
        self.buttons["zoomOut"].set_sensitive(self.zoom > 1 or self.section)
        for name in ("measureMask", "pickMaskPixel"):
            self.buttons[name].set_active(self.mode == name)
        self.buttons["clearMaskMeasure"].set_visible(bool(self.start))

    def reading(self):
        point = self.point(self.pointer)
        if self.mode == "pickMaskPixel":
            if point:
                x, y = map(int, point)
                value = self.frame.pixel(x, y)
                return f"X {x} · Y {y} · {value}/255 ({number(100*value/255)} %)"
            return "Наведите на исходный пиксель · X/Y от 0"
        if self.mode == "measureMask":
            end = self.end or point
            if not self.start:
                return "Укажите две точки · Shift + перетаскивание для сдвига"
            if not end:
                return "Укажите вторую точку"
            dx, dy = end[0]-self.start[0], end[1]-self.start[1]
            length = number(hypot(dx*self.pitch[0], dy*self.pitch[1]))+" мм" if self.pitch else "Размер в мм недоступен"
            return length+" · "+number(hypot(dx,dy))+" пкс"
        return "Исходный слой пуст" if self.frame and not self.bounds else ""

    def refresh(self):
        self.sync_buttons()
        self.update_reading()
        self.set_cursor_from_name("crosshair" if self.mode else "grab" if self.zoom > 1 else "default")
        self.queue_draw()

    def update_reading(self):
        text = self.reading()
        if self.info.get_label() != text:
            self.info.set_label(text)
        self.info.set_visible(bool(text))

    def motion(self, _, x, y):
        self.pointer = (x, y)
        if self.mode:
            self.update_reading()
            if self.mode == "measureMask" and self.start and not self.end:
                self.queue_draw()

    def leave(self, *_):
        self.pointer = None
        if self.mode:
            self.update_reading()
            self.queue_draw()

    def press(self, gesture, count, x, y):
        self.grab_focus()
        self.pointer = (x,y)
        point = self.point(self.pointer)
        if point and self.mode == "measureMask" and not gesture.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK:
            if self.start and not self.end:
                self.end = point
            else:
                self.start, self.end = point, None
        self.refresh()

    def begin_drag(self, gesture, x, y):
        self.drag_start = None
        if not self.frame or (self.mode and gesture.get_current_button() == 1 and
                              not gesture.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK):
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        self.transform()
        self.drag_start = self.offset
        self.grab_focus()

    def set_pan(self, dx, dy, scale):
        # Keep the mask centred on axes that fit entirely in the viewport.
        limit_x = max(0., (self.frame.texture.get_width() - self.get_width()/scale)/2)
        limit_y = max(0., (self.frame.texture.get_height() - self.get_height()/scale)/2)
        self.offset = (max(-limit_x, min(limit_x, dx)), max(-limit_y, min(limit_y, dy)))

    def pan(self, start, dx, dy):
        scale = self.transform()[0]
        self.section = False
        self.set_pan(start[0]+dx/scale, start[1]+dy/scale, scale)
        self.refresh()

    def drag(self, _, dx, dy):
        if self.drag_start is not None:
            self.pan(self.drag_start, dx, dy)

    def end_drag(self, *_):
        self.drag_start = None

    def scroll(self, _, dx, dy):
        if self.frame and dy:
            self.magnify(1 if dy < 0 else -1, self.pointer)
        return True

    def key_pressed(self, _, key, code, modifiers):
        if not self.frame or modifiers & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
            return False
        nav = self.navigation
        adj = nav.adjustment
        levels = {Gdk.KEY_Home:1, Gdk.KEY_End:adj.get_upper(), Gdk.KEY_Page_Up:adj.get_value()-1,
                  Gdk.KEY_Page_Down:adj.get_value()+1}
        moves = {Gdk.KEY_Left:(48,0), Gdk.KEY_Right:(-48,0), Gdk.KEY_Up:(0,48), Gdk.KEY_Down:(0,-48)}
        if key in levels:
            adj.set_value(levels[key])
        elif key in moves:
            self.pan(self.offset, *moves[key])
        elif key == Gdk.KEY_space:
            if not self.space_down:
                self.space_down = True
                nav.navigate("play")
        elif key == Gdk.KEY_Escape:
            nav.navigate("stop")
            self.mode = self.start = self.end = None
            self.refresh()
        elif key in (Gdk.KEY_Delete, Gdk.KEY_BackSpace) and self.mode == "measureMask":
            self.action("clearMaskMeasure")
        elif key in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_minus):
            self.magnify(-1 if key == Gdk.KEY_minus else 1)
        elif key == Gdk.KEY_0:
            self.action("zoomFit")
        else:
            return False
        return True

    def do_snapshot(self, snapshot):
        if not self.frame:
            return
        s, left, top = self.transform()
        tex = self.frame.texture
        width, height = tex.get_width()*s, tex.get_height()*s
        snapshot.append_scaled_texture(tex, Gsk.ScalingFilter.NEAREST, Graphene.Rect().init(left,top,width,height))
        def stroke(path, color, dash=False):
            ink = Gdk.RGBA()
            ink.parse(color)
            pen = Gsk.Stroke.new(2)
            if dash:
                pen.set_dash([5., 3.])
            snapshot.append_stroke(path.to_path(), pen, ink)
        for x,y,w,h,kind,selected in self.regions:
            path = Gsk.PathBuilder.new()
            path.add_rect(Graphene.Rect().init(left+x*s,top+y*s,w*s,h*s))
            stroke(path, "#5ddfff" if selected else "#e899ef" if kind == "cup" else "#ff9e49", kind == "cup")
        if self.edges:
            path = Gsk.PathBuilder.new()
            for bit,(x,y,x2,y2) in enumerate(((0,0,0,height),(width,0,width,height),(0,0,width,0),(0,height,width,height))):
                if self.edges & (1 << bit):
                    path.move_to(left+x, top+y)
                    path.line_to(left+x2, top+y2)
            stroke(path, "#ffb454")
        end = self.end or self.point(self.pointer)
        if self.start and end:
            path = Gsk.PathBuilder.new()
            x,y = left+self.start[0]*s, top+self.start[1]*s
            ex,ey = left+end[0]*s, top+end[1]*s
            path.move_to(x,y)
            path.line_to(ex,ey)
            for px,py in ((x,y),(ex,ey)):
                path.add_circle(Graphene.Point().init(px,py), 4.)
            stroke(path, "#ffc857")
        if self.has_visible_focus():
            snapshot.render_focus(self.get_style_context(), 0, 0, self.get_width(), self.get_height())
