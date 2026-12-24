"""GTK pointer capture and overlays for the preparation viewport."""
from dataclasses import dataclass
from itertools import product
import json
import math
import time

from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk, Pango

AXIS = ("#e35c59", "#52b275", "#639fe9", "#ffffff")
AXIS_NAMES = (("слева", "справа"), ("спереди", "сзади"), ("снизу", "сверху"))
REPAIR_CONTOURS = ("line", "polygon", "lasso")
CONTACT_CONTOURS = ("polygon", "lasso")
POLYGON_CLOSE_RADIUS = 8


def contact_shape(frame):
    if not frame or not frame.get("contactBatch"):
        return ""
    shape = frame.get("contactShape")
    return shape if shape in CONTACT_CONTOURS else "box"


def near_first_vertex(vertices, point):
    return len(vertices) >= 3 and math.dist(vertices[0], point) <= POLYGON_CLOSE_RADIUS


def polygon_preview(vertices, cursor):
    if cursor is None:
        return tuple(vertices)
    return (*vertices, vertices[0] if near_first_vertex(vertices, cursor) else cursor)


def rgba(color, opacity=None):
    result = Gdk.RGBA()
    result.parse(color)
    if opacity is not None:
        result.alpha = opacity
    return result


@dataclass
class Shape:
    outline: Gsk.Path
    stroke: str
    width: float
    fill: str = ""
    opacity: float = 1
    dash: tuple = ()
    hit: str = ""
    hit_width: float = 0
    interior: bool = False
    points: tuple | list = ()
    fill_rule: Gsk.FillRule = Gsk.FillRule.WINDING


class SceneInput(Gtk.Widget):
    def __init__(self, view):
        super().__init__(hexpand=True, vexpand=True, visible=False, focusable=True)
        self.view = view
        self.frame = None
        self.shapes = []
        self.labels = []
        self.dimension_labels = []
        self.dimension_edits = []
        self.dimension_session = 0
        self.dimension_active = None
        self.dimension_click = None
        self.dimension_popover = None
        self.dimension_entry = None
        self.dimension_error = None
        self.dimension_updating = False
        self.hits = []
        self.directions = {}
        self.hover = self.cube_focus = ""
        self.sequence = None
        self.serial = 0
        self.pointer = None
        self.repair_position = None
        self.repair_polygon = []
        self.repair_trace = []
        self.repair_focus = False
        self.contact_position = None
        self.contact_points = []
        self.contact_polygon_start = None
        self.pending_motion = self.motion_tick = None
        self.orbit_idle = None
        self.section = None
        self.set_cursor_from_name("grab")
        self.update_property([Gtk.AccessibleProperty.LABEL], ["Видовой куб"])
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", self.point)
        motion.connect("motion", self.point)
        motion.connect("leave", self.leave)
        self.add_controller(motion)
        self.drag = Gtk.GestureDrag(button=0)
        self.drag.connect("drag-begin", self.begin)
        self.drag.connect("drag-update", self.move)
        self.drag.connect("drag-end", self.end)
        self.drag.connect("cancel", lambda *_: self.cancel())
        self.add_controller(self.drag)
        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect("scroll", self.scroll)
        self.add_controller(scroll)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.key)
        self.add_controller(keys)
        self.connect("notify::has-focus", self.focus_changed)
        self.active_signal = None
        self.connect("map", self.watch_window)
        self.connect("unmap", self.unwatch_window)
        manager = view.get_user_content_manager()
        manager.register_script_message_handler("liquidInput", None)
        manager.connect("script-message-received::liquidInput", self.receive)

    def watch_window(self, *_):
        root = self.get_root()
        if isinstance(root,Gtk.Window):
            self.active_signal = root.connect("notify::is-active", self.window_focus)

    def window_focus(self, window, *_):
        if not window.is_active():
            self.cancel()

    def focus_changed(self, *_):
        if not self.has_focus() and (self.repair_focus or self.contact_selecting()):
            self.repair_focus = False
            if self.repair_polygon or self.contact_selecting() or (self.sequence and self.sequence.get("repair")):
                self.cancel()
        self.queue_draw()

    def unwatch_window(self, *_):
        self.cancel()
        self.close_dimension(send=True)
        if self.active_signal is not None:
            self.get_root().disconnect(self.active_signal)
            self.active_signal = None

    def receive(self, _, value):
        frame = json.loads(value.to_string())
        repair = (frame or {}).get("faceSelection")
        previous_repair = (self.frame or {}).get("faceSelection")
        contour_changed = self.repair_kind() in REPAIR_CONTOURS and (
            repair != previous_repair or not frame or
            any(self.frame[k] != frame[k] for k in ("token", "tool", "rect", "page")))
        if contour_changed and (self.repair_polygon or self.sequence and self.sequence.get("repair")):
            self.cancel()
        previous_contact = contact_shape(self.frame)
        if self.contact_selecting() and (
            contact_shape(frame) != previous_contact or
            any(self.frame.get(key) != (frame or {}).get(key)
                for key in ("token", "tool", "rect", "page")) or
            previous_contact in CONTACT_CONTOURS and self.frame.get("contactEpoch") != (frame or {}).get("contactEpoch")
        ):
            self.cancel()
        if self.sequence and "dimension" not in self.sequence and (
            not frame or any(self.sequence[k] != frame[k] for k in ("token", "tool")) or
            self.sequence.get("repair") and self.sequence["repair"] != repair
        ):
            self.cancel()
        editing_changed = any(bool((self.frame or {}).get(key)) != bool((frame or {}).get(key))
                              for key in ("sketchEditing", "trianglePicking", "contactBatch"))
        if self.dimension_active and (not frame or not frame.get("sketchEditing") or
                                      (self.frame or {}).get("token") != frame.get("token")):
            self.close_dimension(send=True)
        self.frame = frame
        if self.repair_kind() not in REPAIR_CONTOURS:
            self.repair_focus = False
        if (editing_changed or repair != previous_repair) and not self.sequence:
            self.set_cursor_from_name("pointer" if self.hover.startswith(("cube", "face")) else self.idle_cursor())
        self.set_visible(bool(frame))
        if not frame:
            self.section = None
            if self.sequence and "dimension" in self.sequence:
                self.sequence = None
            self.dimension_click = None
            return
        if not any(item["kind"]=="plane" for item in frame["shapes"]):
            self.section = None
        self.shapes.clear()
        self.labels.clear()
        self.dimension_labels.clear()
        self.dimension_edits.clear()
        self.hits.clear()
        for group in frame.get("paths", ()):
            path = Gsk.Path.parse(group["path"])
            color, width = group["color"], group["width"]
            outline = group.get("outline")
            self.shapes.append(Shape(path, outline or color, group.get("outlineWidth", width + 2) if outline else width,
                                     fill=color if group.get("fill") else "", opacity=group.get("fill", 1),
                                     fill_rule=Gsk.FillRule.EVEN_ODD if group.get("fillRule") == "evenodd" else Gsk.FillRule.WINDING))
            if outline:
                self.shapes.append(Shape(path, color, width))
        if frame.get("measure"):
            self.add_measurement(frame["measure"])
        if frame.get("dimensions"):
            self.add_dimensions(frame["dimensions"])
        for item in frame["shapes"]:
            self.add_handle(item)
        for x, y, name in frame.get("plateLabels", ()):
            self.label(x, y, name, self.foreground, 12)
        self.build_cube()
        if frame.get("ruler"):
            self.add_ruler(frame["ruler"])
        if self.pointer and not self.sequence:
            self.set_hover(self.hit_at(*self.local(*self.pointer)))
        self.queue_draw()

    def polygon(self, points, stroke, width, *, closed=False, **style):
        builder = Gsk.PathBuilder.new()
        builder.move_to(*points[0][:2])
        for xy in points[1:]:
            builder.line_to(*xy[:2])
        if closed:
            builder.close()
        self.add_path(builder, stroke, width, points=(*points,points[0]) if closed else points, **style)

    def add_path(self, builder, stroke, width, **style):
        shape = Shape(builder.to_path(), stroke, width, **style)
        self.shapes.append(shape)
        if shape.hit:
            self.hits.append(shape)

    def label(self, x, y, text, color, size=13, align=0, hit=""):
        self.labels.append((x, y, text, color, size, align, hit))

    def add_measurement(self, measure):
        dark, light = "#17344e", "#a5e2ff"
        lines = Gsk.PathBuilder.new()
        for face in measure["faces"]:
            lines.move_to(*face[0])
            for point in face[1:]:
                lines.line_to(*point)
            lines.close()
        points = measure["points"]
        if len(points) == 2:
            lines.move_to(*points[0])
            lines.line_to(*points[1])
        outline = lines.to_path()
        if not outline.is_empty():
            self.shapes.extend((Shape(outline, dark, 5), Shape(outline, light, 2)))
        for x, y in points:
            marker = Gsk.PathBuilder.new()
            marker.add_circle(Graphene.Point().init(x, y), 4)
            self.add_path(marker, dark, 2, fill=light)

    def add_dimensions(self, dimensions):
        for item in dimensions:
            if "lines" in item:
                color = self.foreground
                halo = "#222428" if self.frame["dark"] else "#ffffff"
                lines = Gsk.PathBuilder.new()
                for start, end in item["lines"]:
                    lines.move_to(*start)
                    lines.line_to(*end)
                path = lines.to_path()
                if not path.is_empty():
                    self.shapes.extend((Shape(path, halo, 3), Shape(path, color, 1)))
                for triangle in item.get("arrows", ()):
                    if len(triangle) == 3:
                        self.polygon(triangle, halo, 1.25, closed=True)
                        self.polygon(triangle, color, 0, closed=True, fill=color)
                self.dimension_labels.append((*item["label"], item["text"], item.get("angle", 0), color))
                if item.get("edit") and self.frame.get("sketchEditing"):
                    layout = self.create_pango_layout(item["text"])
                    font = layout.get_context().get_font_description().copy()
                    font.set_absolute_size(12 * Pango.SCALE)
                    layout.set_font_description(font)
                    width, height = layout.get_pixel_size()
                    self.dimension_edits.append((item["label"], item.get("angle", 0), width, height, item["edit"],
                                                 item.get("hitLines", ())))
                continue
            start, end, tick = item["start"], item["end"], item["tick"]
            extensions = Gsk.PathBuilder.new()
            for origin, target in item.get("extensions", ()):
                extensions.move_to(*origin)
                extensions.line_to(*target)
            path = extensions.to_path()
            if not path.is_empty():
                self.shapes.extend((Shape(path, "rgba(23,52,78,0.65)", 3),
                                    Shape(path, "rgba(217,243,255,0.7)", 1)))
            lines = Gsk.PathBuilder.new()
            lines.move_to(*start)
            lines.line_to(*end)
            for x, y in (start, end):
                lines.move_to(x-tick[0], y-tick[1])
                lines.line_to(x+tick[0], y+tick[1])
            path = lines.to_path()
            self.shapes.extend((Shape(path, "#17344e", 5), Shape(path, "#d9f3ff", 2)))
            x, y = item["label"]
            # The normal label renderer outlines text for the active theme.
            self.label(x, y, item["text"], self.foreground, 12)

    def add_ruler(self, ruler):
        # Anchor to the cube's actual bounds, including its narrow-window layout.
        x, y, width, height = self.frame["cube"]
        right = x + width - 6
        left = right - ruler["width"]
        baseline = y + height + 22
        ticks = [(left, baseline-4), (left, baseline), (right, baseline), (right, baseline-4)]
        contrast = "#222428" if self.frame["dark"] else "#ffffff"
        self.polygon(ticks, contrast, 3.5)
        self.polygon(ticks, self.foreground, 1.5)
        self.label((left + right) / 2, baseline - 13, ruler["label"], self.foreground, 12)

    def add_handle(self, item):
        kind = item["kind"]
        if kind == "face":
            self.polygon(item["points"], "#859398", 1, closed=True, fill="#ffffff", opacity=.42,
                         hit=item["hit"], interior=True)
        elif kind == "plane":
            self.add_plane(item)
        elif kind == "arrow":
            x, y = item["origin"]
            dx, dy = item["direction"]
            axis = item["axis"]
            tip = x+50*dx, y+50*dy
            self.polygon([(x,y), tip], AXIS[axis], 4, hit=item["hit"], hit_width=14)
            self.polygon([(x+40*dx-5*dy, y+40*dy+5*dx), tip,
                          (x+40*dx+5*dy, y+40*dy-5*dx)], AXIS[axis], 4, hit=item["hit"])
            self.label(x+61*dx, y+61*dy, "XY"[axis], AXIS[axis])
        elif kind == "grip":
            axis, (x,y), origin = item["axis"], item["end"], item["origin"]
            self.polygon([origin, (x,y)], AXIS[axis], 2)
            corners = ((0,-8),(8,0),(0,8),(-8,0)) if axis == 3 else ((-6,-6),(6,-6),(6,6),(-6,6))
            self.polygon([(x+a,y+b) for a,b in corners], "#343434", 1.5, closed=True,
                         fill=AXIS[axis], hit=item["hit"], interior=True, hit_width=12)
            dx, dy = x-origin[0], y-origin[1]
            align = (1 if dx>0 else -1) if abs(dx)>.45*math.hypot(dx,dy) else 0
            self.label(x+align*10, y+(18 if not align and dy>0 else -14), item["label"],
                       self.foreground, align=align)
        elif kind == "ring":
            x,y = item["origin"]
            axis = item["axis"]
            points = [(x+dx,y+dy,depth) for dx,dy,depth in item["points"]]
            half = (len(points)-1)//2
            self.polygon(points[half:], AXIS[axis], 2, dash=() if item["faceOn"] else (4,5),
                         hit=item["hit"], hit_width=16)
            self.polygon(points[:half+1], AXIS[axis], 4 if item["selected"] else 2.5,
                         hit=item["hit"], hit_width=16)
            a,b = item["label"]
            self.label(x+a,y+b,"XYZ"[axis],AXIS[axis],14,hit=item["hit"])

    def add_plane(self, item):
        a,b,c,d,x,y = item["matrix"]
        project = lambda u,v: (x+a*u+c*v,y+b*u+d*v)
        w,h = item["extent"]
        self.polygon([project(u,v) for u,v in ((-w,-h),(w,-h),(w,h),(-w,h))],
                     "#218db2",2,closed=True,fill="#55c9ec",opacity=.16,dash=(5,3),hit="cutEdge",hit_width=10)
        contour = Gsk.PathBuilder.new()
        if "segments" in item:
            self.section = item["segments"]
        for start,end in self.section or ():
            contour.move_to(*project(*start))
            contour.line_to(*project(*end))
        self.add_path(contour, "#5be9ff", 2)
        for i,pin in enumerate(item["pins"]):
            points = [project(u,v) for u,v in pin["points"]]
            color = "#e74438" if pin["invalid"] else "#ffdf80" if pin["selected"] else "#ffab45"
            self.polygon(points,"#332413",3 if pin["selected"] else 1.5,closed=True,fill=color,
                         hit=f"pin{i}",interior=True,hit_width=5)

    @property
    def foreground(self):
        return "#f4f4f4" if self.frame["dark"] else "#262626"

    def build_cube(self):
        left,top,w,h = self.frame["cube"]
        right,up,eye = self.frame["axes"]
        dot = lambda a,b: sum(x*y for x,y in zip(a,b))
        def project(p):
            return left+w*(.5+27/88*dot(p,right)), top+h*(.5-27/88*dot(p,up))
        self.directions.clear()
        dark = self.frame["dark"]
        front,nearest = -1,""
        for direction in product((-1,0,1), repeat=3):
            fixed = [i for i,v in enumerate(direction) if v]
            if not fixed:
                continue
            facing = dot(direction,eye)/math.sqrt(len(fixed))
            if facing < .015:
                continue
            key = "cube"+str(direction)
            name = "Вид "+", ".join(AXIS_NAMES[i][direction[i]>0] for i in fixed)
            self.directions[key] = (direction,name)
            vertices = []
            for axis in fixed:
                sides = [[v*(1 if i==axis else .68)] if v else [-.68,.68] for i,v in enumerate(direction)]
                vertices.extend(project(p) for p in product(*sides))
            cx,cy = (sum(v[i] for v in vertices)/len(vertices) for i in range(2))
            vertices.sort(key=lambda p: math.atan2(p[1]-cy,p[0]-cx))
            fill = ("#394955" if dark else "#d5e0e5") if len(fixed)==1 else ("#2c3943" if dark else "#b6c5cd")
            if fixed==[2]:
                fill = "#485967" if dark else "#edf2f4"
            self.polygon(vertices,"#81919b",.8,closed=True,fill=fill,hit=key,interior=True)
            if len(fixed)==1 and facing>.24:
                i = fixed[0]
                colors = ("#ffa8a2","#a5e3bd","#aad4ff") if dark else ("#8b3534","#256744","#255c92")
                self.label(*project(direction),("+" if direction[i]>0 else "−")+"XYZ"[i],colors[i],11)
            if facing>front:
                front,nearest = facing,key
        if self.cube_focus not in self.directions or not self.has_focus():
            self.focus_face(nearest)

    def focus_face(self, key):
        if key and self.cube_focus != key:
            self.cube_focus = key
            self.update_property([Gtk.AccessibleProperty.LABEL, Gtk.AccessibleProperty.DESCRIPTION],
                                 ["Видовой куб. "+self.directions[key][1], "Стрелки выбирают ракурс, Enter применяет его."])
            self.queue_draw()

    def local(self, x, y):
        left,top,_,_ = self.frame["rect"]
        w,h = self.frame["page"]
        return x*w/max(1,self.get_width())-left, y*h/max(1,self.get_height())-top

    def do_contains(self, x, y):
        if not self.frame:
            return False
        x,y = self.local(x,y)
        _,_,w,h = self.frame["rect"]
        bx,by,bw,bh = self.frame["through"]
        return 0<=x<w and 0<=y<h and not (bx<=x<bx+bw and by<=y<by+bh)

    def hit_at(self, x, y):
        point = Graphene.Point().init(x,y)
        rings = []
        for shape in reversed(self.hits):
            if shape.interior and shape.outline.in_fill(point,shape.fill_rule):
                return shape.hit
            if not shape.hit_width:
                continue
            radius = shape.hit_width/2
            for start,end in zip(shape.points,shape.points[1:]):
                ax,ay = start[:2]
                dx,dy = end[0]-ax,end[1]-ay
                t = max(0,min(1,((x-ax)*dx+(y-ay)*dy)/(dx*dx+dy*dy or 1)))
                distance = math.hypot(x-ax-t*dx,y-ay-t*dy)
                if distance<=radius:
                    if len(start)==2:
                        return shape.hit
                    rings.append((distance,start[2]+t*(end[2]-start[2]),shape.hit))
        for lx,ly,_,_,_,_,hit in reversed(self.labels):
            if hit and math.hypot(x-lx,y-ly)<=8:
                return hit
        if rings:
            # At a projected crossing pick the forward ring within subpixel tolerance.
            nearest = min(distance for distance,_,_ in rings)
            return max((depth,hit) for distance,depth,hit in rings if distance<=nearest+.6)[1]
        return ""

    def do_snapshot(self, snapshot):
        if not self.frame:
            return
        w,h = self.frame["page"]
        left,top,rw,rh = self.frame["rect"]
        snapshot.save()
        snapshot.scale(self.get_width()/w,self.get_height()/h)
        snapshot.translate(Graphene.Point().init(left,top))
        snapshot.push_clip(Graphene.Rect().init(0,0,rw,rh))
        found,accent = self.get_style_context().lookup_color("accent_color")
        if not found:
            accent = rgba("#e65c1f")
        wash = accent.copy()
        wash.alpha = .4
        if self.frame.get("selection"):
            box = Graphene.Rect().init(*self.frame["selection"])
            fill = accent.copy()
            fill.alpha = .16
            snapshot.append_color(fill, box)
            border = Gsk.PathBuilder.new()
            border.add_rect(box)
            snapshot.append_stroke(border.to_path(), Gsk.Stroke.new(1), accent)
        cube_focused = not self.repair_focus and not self.contact_selecting() and self.has_visible_focus()
        for shape in self.shapes:
            hot = shape.hit and (shape.hit==self.hover or cube_focused and shape.hit==self.cube_focus)
            if shape.fill:
                snapshot.append_fill(shape.outline,shape.fill_rule,rgba(shape.fill,shape.opacity))
                if hot:
                    snapshot.append_fill(shape.outline,shape.fill_rule,wash)
            if not shape.width:
                continue
            stroke = Gsk.Stroke.new(max(2,shape.width+1) if hot else shape.width)
            if shape.dash:
                stroke.set_dash(shape.dash)
            snapshot.append_stroke(shape.outline,stroke,accent if hot else rgba(shape.stroke))
        for x,y,text,color,size,align,hit in self.labels:
            layout = self.create_pango_layout(text)
            font = layout.get_context().get_font_description().copy()
            font.set_absolute_size(size*Pango.SCALE)
            font.set_weight(Pango.Weight.BOLD)
            layout.set_font_description(font)
            lw,lh = layout.get_pixel_size()
            snapshot.save()
            offset = 0 if align>0 else lw if align<0 else lw/2
            snapshot.translate(Graphene.Point().init(x-offset,y-lh/2))
            builder = Gsk.PathBuilder.new()
            builder.add_layout(layout)
            snapshot.append_stroke(builder.to_path(),Gsk.Stroke.new(2),rgba("#222428" if self.frame["dark"] else "#ffffff",.85))
            snapshot.append_layout(layout,rgba(color))
            snapshot.restore()
        for x, y, text, angle, color in self.dimension_labels:
            layout = self.create_pango_layout(text)
            font = layout.get_context().get_font_description().copy()
            font.set_absolute_size(12 * Pango.SCALE)
            layout.set_font_description(font)
            lw, lh = layout.get_pixel_size()
            snapshot.save()
            snapshot.translate(Graphene.Point().init(x, y))
            snapshot.rotate(math.degrees(angle))
            snapshot.translate(Graphene.Point().init(-lw / 2, -lh / 2))
            builder = Gsk.PathBuilder.new()
            builder.add_layout(layout)
            snapshot.append_stroke(builder.to_path(), Gsk.Stroke.new(2),
                                   rgba("#222428" if self.frame["dark"] else "#ffffff", .85))
            snapshot.append_layout(layout, rgba(color))
            snapshot.restore()
        self.draw_repair_outline(snapshot)
        self.draw_contact_outline(snapshot)
        snapshot.pop()
        snapshot.restore()

    def repair_kind(self):
        tool = (self.frame or {}).get("faceSelection")
        return tool[0].partition("-")[0] if tool else ""

    def repair_outline(self):
        tool = (self.frame or {}).get("faceSelection")
        if not tool or (self.sequence and not self.sequence.get("repair")):
            return None
        mode, radius, _ = tool
        dragging = self.sequence and self.repair_position is not None
        kind = self.repair_kind()
        if kind == "polygon":
            if not self.repair_polygon and not dragging:
                return None
            cursor = self.repair_position if dragging else self.contour_cursor()
            return mode, polygon_preview(self.repair_polygon, cursor)
        if kind in ("line", "lasso"):
            if not dragging:
                return None
            if kind == "lasso":
                return mode, tuple(self.repair_trace)
            return mode, ((self.sequence["x"], self.sequence["y"]), self.repair_position)
        if mode.startswith("box-"):
            if not dragging:
                return None
            x, y = self.repair_position
            ax, ay = self.sequence["x"], self.sequence["y"]
            if x == ax or y == ay:
                return None
            return mode, (min(x, ax), min(y, ay), abs(x-ax), abs(y-ay))
        if dragging:
            x, y = self.repair_position
        elif self.pointer and self.do_contains(*self.pointer) and not self.hover:
            x, y = self.local(*self.pointer)
        else:
            return None
        return mode, (x, y, radius)

    def draw_repair_outline(self, snapshot):
        outline = self.repair_outline()
        if not outline:
            return
        mode, points = outline
        color = "#ffbaaa" if mode.endswith("erase") else "#e4caff"
        kind = self.repair_kind()
        if kind in REPAIR_CONTOURS:
            self.draw_contour(snapshot, points, kind, color, "#342043", self.repair_polygon)
            return
        builder = Gsk.PathBuilder.new()
        if mode.startswith("box-"):
            rect = Graphene.Rect().init(*points)
            builder.add_rect(rect)
            snapshot.append_color(rgba("#bd83ff", .15), rect)
        else:
            x, y, radius = points
            builder.add_circle(Graphene.Point().init(x, y), radius)
        path = builder.to_path()
        snapshot.append_stroke(path, Gsk.Stroke.new(3.5), rgba("#342043"))
        snapshot.append_stroke(path, Gsk.Stroke.new(1.5), rgba(color))

    def draw_contour(self, snapshot, points, kind, color, outline, vertices):
        builder = Gsk.PathBuilder.new()
        builder.move_to(*points[0])
        for point in points[1:]:
            builder.line_to(*point)
        path = builder.to_path()
        if kind != "line" and len(points) > 2:
            snapshot.append_fill(path, Gsk.FillRule.EVEN_ODD, rgba(color, .16))
        snapshot.append_stroke(path, Gsk.Stroke.new(4), rgba(outline))
        snapshot.append_stroke(path, Gsk.Stroke.new(2), rgba(color))
        markers = points if kind == "line" else points[:1]
        if kind == "polygon" and vertices:
            markers = vertices
        for index, (x, y) in enumerate(markers):
            marker = Gsk.PathBuilder.new()
            marker.add_circle(Graphene.Point().init(x, y), 5 if kind == "polygon" and index == 0 else 3)
            ring = marker.to_path()
            snapshot.append_fill(ring, Gsk.FillRule.WINDING, rgba(outline))
            snapshot.append_stroke(ring, Gsk.Stroke.new(1.5), rgba(color))

    def contour_cursor(self):
        if self.pointer and self.do_contains(*self.pointer) and not self.hover:
            return self.local(*self.pointer)
        return None

    def contact_selecting(self):
        return self.contact_position is not None or bool(self.contact_points)

    def contact_outline(self):
        if not self.contact_selecting():
            return None
        kind = contact_shape(self.frame)
        if kind == "polygon":
            cursor = self.contact_position if self.sequence else self.contour_cursor()
            return kind, polygon_preview(self.contact_points, cursor)
        if kind == "lasso":
            return kind, tuple(self.contact_points)
        if self.sequence["moved"]:
            ax, ay = self.sequence["x"], self.sequence["y"]
            x, y = self.contact_position
            return kind, (min(x, ax), min(y, ay), abs(x-ax), abs(y-ay))
        return None

    def draw_contact_outline(self, snapshot):
        outline = self.contact_outline()
        if not outline:
            return
        kind, points = outline
        color, border = "#8ce8ff", "#10343d"
        if kind in CONTACT_CONTOURS:
            self.draw_contour(snapshot, points, kind, color, border, self.contact_points)
            return
        box = Graphene.Rect().init(*points)
        snapshot.append_color(rgba(color, .15), box)
        builder = Gsk.PathBuilder.new()
        builder.add_rect(box)
        path = builder.to_path()
        snapshot.append_stroke(path, Gsk.Stroke.new(3.5), rgba(border))
        snapshot.append_stroke(path, Gsk.Stroke.new(1.5), rgba(color))

    def idle_cursor(self):
        picking = self.frame and any(self.frame.get(key) for key in ("sketchEditing", "faceSelection", "trianglePicking", "contactBatch"))
        return "crosshair" if picking else "grab"

    def set_hover(self, hit):
        if self.hover==hit:
            return
        self.hover = hit
        self.set_cursor_from_name("text" if hit == "dimension" else "pointer" if hit.startswith(("cube","face")) else self.idle_cursor())
        self.set_tooltip_text("Дважды щёлкните, чтобы изменить размер" if hit == "dimension" else
                              self.directions[hit][1] if hit in self.directions else None)
        self.queue_draw()

    def point(self, _, x, y):
        self.pointer = (x,y)
        if self.frame and not self.sequence:
            px, py = self.local(x, y)
            hit = "dimension" if self.dimension_hit(px, py) is not None else self.hit_at(px, py)
            self.set_hover(hit)
            if self.frame.get("faceSelection") or self.contact_polygon_start:
                self.queue_draw()
            if self.frame.get("sketchGuide") or self.frame.get("edgePicking"):
                phase = "sketch-hover" if self.frame.get("sketchGuide") else "edge-hover"
                self.pending_motion = dict(phase=phase, x=None if hit else px, y=py, token=self.frame["token"])
                if self.motion_tick is None:
                    self.motion_tick = self.add_tick_callback(self.flush_motion)

    def leave(self, *_):
        self.pointer = None
        self.set_hover("")
        if self.frame and (self.frame.get("faceSelection") or self.contact_polygon_start):
            self.queue_draw()
        if self.frame and (self.frame.get("sketchGuide") or self.frame.get("edgePicking")) and not self.sequence:
            phase = "sketch-hover" if self.frame.get("sketchGuide") else "edge-hover"
            self.drop_motion()
            self.send(dict(phase=phase, x=None, y=None, token=self.frame["token"]))

    def send(self, packet):
        self.view.evaluate_javascript("window.prepareSceneInput?.("+json.dumps(packet)+")",
                                      -1,None,None,None,None,None)

    def dimension_hit(self, x, y):
        frame = self.frame or {}
        if frame.get("sketchAnglePicking") or frame.get("sketchDistancePicking"):
            return None
        for (cx, cy), angle, width, height, target, segments in reversed(self.dimension_edits):
            dx, dy = x - cx, y - cy
            along = dx * math.cos(angle) + dy * math.sin(angle)
            across = -dx * math.sin(angle) + dy * math.cos(angle)
            if abs(along) <= width / 2 + 3 and abs(across) <= height / 2 + 3:
                return target
            for a, b in segments:
                ux, uy = b[0] - a[0], b[1] - a[1]
                length = ux * ux + uy * uy
                t = max(0, min(1, ((x-a[0])*ux + (y-a[1])*uy) / (length or 1)))
                if math.hypot(x-a[0]-t*ux, y-a[1]-t*uy) <= 5:
                    return target
        return None

    def dimension_action(self, action, **data):
        self.view.evaluate_javascript("window.sketchDimensionInteraction?.(" +
                                      json.dumps(dict(action=action, **data), ensure_ascii=False) + ")",
                                      -1, None, None, None, None, None)

    def close_dimension(self, send=False):
        active, self.dimension_active = self.dimension_active, None
        if send and active:
            self.dimension_action("cancel", session=active["session"])
        if self.dimension_popover:
            popover, self.dimension_popover = self.dimension_popover, None
            popover.popdown()
            popover.unparent()
        self.dimension_entry = self.dimension_error = None

    def dimension_field(self, message):
        active = self.dimension_active
        if not active or message.get("session") != active["session"]:
            return
        if message.get("close"):
            self.close_dimension()
            return
        if not self.dimension_popover:
            if "value" not in message:
                if message.get("error"):
                    self.close_dimension()
                return
            popover = Gtk.Popover(autohide=True)
            popover.set_parent(self)
            x, y = active["point"]
            w, h = self.frame["page"]
            left, top, _, _ = self.frame["rect"]
            rect = Gdk.Rectangle()
            rect.x = round((x + left) * self.get_width() / w)
            rect.y = round((y + top) * self.get_height() / h)
            rect.width = rect.height = 1
            popover.set_pointing_to(rect)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            angular = active.get("target", {}).get("kind") == "angle" or message.get("unit") == "°"
            entry = Gtk.Entry(width_chars=10)
            entry.update_property([Gtk.AccessibleProperty.LABEL], ["Угол в градусах" if angular else "Размер в миллиметрах"])
            entry.set_input_purpose(Gtk.InputPurpose.NUMBER)
            row.append(entry)
            row.append(Gtk.Label(label="°" if angular else "мм"))
            box.append(row)
            error = Gtk.Label(xalign=0, wrap=True, visible=False)
            error.add_css_class("error")
            box.append(error)
            popover.set_child(box)
            self.dimension_popover, self.dimension_entry, self.dimension_error = popover, entry, error
            self.dimension_updating = True
            entry.set_text(str(message["value"]).replace(".", ","))
            self.dimension_updating = False
            entry.connect("changed", self.dimension_changed)
            entry.connect("activate", lambda widget: self.dimension_action("accept", text=widget.get_text(), session=active["session"]))
            keys = Gtk.EventControllerKey()
            keys.connect("key-pressed", self.dimension_key)
            entry.add_controller(keys)
            popover.connect("closed", lambda source: self.close_dimension(send=True) if source is self.dimension_popover else None)
            popover.popup()
            entry.grab_focus()
            entry.select_region(0, -1)
        if self.dimension_error:
            error = message.get("error") or ""
            self.dimension_error.set_text(error)
            self.dimension_error.set_visible(bool(error))
            if error:
                self.dimension_entry.add_css_class("error")
            else:
                self.dimension_entry.remove_css_class("error")

    def dimension_changed(self, entry):
        if self.dimension_active and not self.dimension_updating:
            self.dimension_action("input", text=entry.get_text(), session=self.dimension_active["session"])

    def dimension_key(self, _controller, key, _code, _mods):
        if key == Gdk.KEY_Escape:
            self.close_dimension(send=True)
            return True
        return False

    def begin(self, gesture, x, y):
        if not self.frame or self.sequence:
            return
        button = gesture.get_current_button()
        if button not in (1,2,3):
            return
        self.drop_motion()
        x,y = self.local(x,y)
        target = self.dimension_hit(x, y) if button == 1 else None
        if target is not None:
            self.cancel_repair_polygon()
            self.clear_contact_contour()
            self.sequence = dict(dimension=target, x=x, y=y)
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            return
        self.dimension_click = None
        handle = self.hit_at(x,y)
        repair = self.frame.get("faceSelection") if button == 1 and not handle else None
        kind = self.repair_kind() if repair else ""
        if kind != "polygon":
            self.cancel_repair_polygon()
        mods = gesture.get_current_event_state()
        alt = bool(mods & Gdk.ModifierType.ALT_MASK)
        contact = contact_shape(self.frame) if button == 1 and not alt and not handle and not repair else ""
        if contact != "polygon":
            self.clear_contact_contour()
        self.serial += 1
        self.sequence = dict(id=self.serial,moved=False,button=button-1,x=x,y=y,handle=handle,token=self.frame["token"],
                             tool=self.frame["tool"],shift=bool(mods&Gdk.ModifierType.SHIFT_MASK),
                             ctrl=bool(mods&Gdk.ModifierType.CONTROL_MASK),meta=bool(mods&Gdk.ModifierType.META_MASK),
                             alt=alt,contacts=bool(contact))
        if repair:
            self.sequence["repair"] = repair
            self.repair_position = (x, y)
            if kind == "lasso":
                self.repair_trace.append((x, y))
            self.queue_draw()
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self.repair_focus = kind in REPAIR_CONTOURS
        if button==1 and handle in self.directions:
            self.grab_focus()
            self.focus_face(handle)
        else:
            if contact:
                self.contact_position = (x, y)
                if contact in CONTACT_CONTOURS:
                    self.sequence.update(contactShape=contact, contactEpoch=self.frame.get("contactEpoch"))
                    if contact == "lasso":
                        self.contact_points.append(self.contact_position)
                    self.queue_draw()
            if self.repair_focus or contact:
                self.grab_focus()
            else:
                self.view.grab_focus()
            self.set_cursor_from_name("crosshair" if repair or contact else "grabbing")
            if contact not in CONTACT_CONTOURS:
                self.send(dict(self.sequence,phase="down"))

    def position(self, dx, dy):
        seq = self.sequence
        w,h = self.frame["page"]
        dx,dy = dx*w/self.get_width(),dy*h/self.get_height()
        seq["moved"] |= math.hypot(dx,dy)>3
        if seq.get("repair"):
            action = "repair"
        elif seq.get("contacts"):
            action = "contacts"
        elif seq["moved"]:
            action = "pan" if seq["button"]==1 else "orbit"
        else:
            action = "tap" if seq["button"]!=1 else None
        return dict(seq,x=seq["x"]+dx,y=seq["y"]+dy,action=action)

    def on_cube(self):
        return self.sequence["button"]==0 and self.sequence["handle"].startswith("cube")

    def move(self, _, dx, dy):
        if self.sequence and "dimension" not in self.sequence:
            packet = self.position(dx,dy)
            if self.on_cube():
                return
            if packet.get("contacts"):
                self.contact_position = self.contact_point(packet)
                if packet.get("contactShape") == "lasso" and self.contact_position != self.contact_points[-1]:
                    self.contact_points.append(self.contact_position)
                self.queue_draw()
                return
            if packet.get("repair"):
                self.repair_position = (packet["x"], packet["y"])
                if self.repair_trace and self.repair_position != self.repair_trace[-1]:
                    self.repair_trace.append(self.repair_position)
                self.queue_draw()
            self.pending_motion = dict(packet,phase="move")
            if packet["tool"] == "orbit" and packet["action"] in ("orbit", "pan", "repair"):
                # GDK groups pointer motion before returning to the main loop.
                # Dispatch the newest coordinates before the next paint tick.
                if self.motion_tick is not None:
                    self.remove_tick_callback(self.motion_tick)
                    self.motion_tick = None
                if self.orbit_idle is None:
                    self.orbit_idle = GLib.idle_add(self.flush_motion, priority=GLib.PRIORITY_HIGH_IDLE)
                return
            if self.motion_tick is None:
                self.motion_tick = self.add_tick_callback(self.flush_motion)

    def flush_motion(self, *_):
        self.orbit_idle = self.motion_tick = None
        if self.pending_motion:
            self.send(self.pending_motion)
            self.pending_motion = None
        return False

    def drop_motion(self):
        if self.motion_tick is not None:
            self.remove_tick_callback(self.motion_tick)
        if self.orbit_idle is not None:
            GLib.source_remove(self.orbit_idle)
        self.motion_tick = self.pending_motion = self.orbit_idle = None

    def end(self, _, dx, dy):
        if not self.sequence:
            return
        if "dimension" in self.sequence:
            seq, self.sequence = self.sequence, None
            settings = self.get_settings()
            distance = settings.get_property("gtk-double-click-distance")
            if math.hypot(dx, dy) > distance:
                self.dimension_click = None
                return
            now = time.monotonic()
            previous = self.dimension_click
            self.dimension_click = (now, seq["dimension"], seq["x"], seq["y"])
            if (previous and previous[1] == seq["dimension"]
                    and (now - previous[0])*1000 <= settings.get_property("gtk-double-click-time")
                    and math.hypot(seq["x"]-previous[2], seq["y"]-previous[3]) <= distance):
                self.dimension_click = None
                self.close_dimension(send=True)
                self.dimension_session += 1
                self.dimension_active = dict(session=self.dimension_session, point=(seq["x"], seq["y"]), target=seq["dimension"])
                self.dimension_action("begin", target=seq["dimension"], session=self.dimension_session)
            return
        packet = self.position(dx,dy)
        if self.pending_motion:
            self.send(self.pending_motion)
        self.drop_motion()
        if self.on_cube():
            hit = self.hit_at(packet["x"],packet["y"])
            if not packet["moved"] and hit==packet["handle"] and hit in self.directions:
                self.activate_face(hit)
        elif packet.get("contactShape") in CONTACT_CONTOURS:
            self.finish_contact_gesture(packet)
        else:
            if packet.get("repair"):
                self.finish_repair_gesture(packet)
            self.send(dict(packet,phase="up"))
        self.sequence = None
        if self.contact_position is not None:
            self.contact_position = None
            if not self.contact_points:
                self.view.grab_focus()
            self.queue_draw()
        self.repair_trace.clear()
        if self.repair_position is not None:
            self.repair_position = None
            self.queue_draw()
        self.hover = ""
        self.set_cursor_from_name(self.idle_cursor())
        self.set_hover(self.hit_at(packet["x"],packet["y"]))

    def finish_repair_gesture(self, packet):
        kind = self.repair_kind()
        point = (packet["x"], packet["y"])
        if kind == "lasso":
            if point != self.repair_trace[-1]:
                self.repair_trace.append(point)
            packet["points"] = self.repair_trace.copy()
        elif kind == "polygon" and not packet["moved"]:
            if near_first_vertex(self.repair_polygon, point):
                packet.update(finish=True, points=self.repair_polygon.copy())
                self.repair_polygon.clear()
            else:
                if point not in self.repair_polygon:
                    self.repair_polygon.append(point)
                packet["points"] = self.repair_polygon.copy()

    def polygon_packet(self, phase, **extra):
        self.send(dict(phase=phase, token=self.frame["token"], repair=self.frame["faceSelection"], **extra))
        self.repair_polygon.clear()
        self.queue_draw()

    def cancel_repair_polygon(self):
        if self.repair_polygon:
            self.polygon_packet("repair-cancel")

    def contact_point(self, packet):
        _, _, w, h = self.frame["rect"]
        return max(0, min(w, packet["x"])), max(0, min(h, packet["y"]))

    def finish_contact_gesture(self, packet):
        point = self.contact_point(packet)
        if packet["contactShape"] == "lasso":
            if point != self.contact_points[-1]:
                self.contact_points.append(point)
            self.send_contact_contour(packet)
        elif not packet["moved"]:
            if near_first_vertex(self.contact_points, point):
                self.send_contact_contour(self.contact_polygon_start)
            elif point not in self.contact_points:
                self.contact_points.append(point)
                if self.contact_polygon_start is None:
                    self.contact_polygon_start = packet

    def send_contact_contour(self, packet):
        points = self.contact_points
        if len(points) >= 3:
            (x0, y0), (x1, y1) = points[:2]
            if any(abs((x1-x0)*(y-y0) - (y1-y0)*(x-x0)) > 1e-6 for x, y in points[2:]):
                self.send(dict(packet, phase="up", points=points.copy()))
        self.clear_contact_contour()

    def clear_contact_contour(self):
        if self.contact_points:
            self.contact_points.clear()
            self.contact_polygon_start = None
            self.queue_draw()

    def cancel(self):
        self.drop_motion()
        if self.sequence:
            if "dimension" not in self.sequence and not self.sequence.get("contactShape"):
                self.send(dict(self.sequence,phase="cancel"))
            self.sequence = None
            self.set_cursor_from_name(self.idle_cursor())
        if self.contact_position is not None:
            self.contact_position = None
            self.queue_draw()
        self.clear_contact_contour()
        self.cancel_repair_polygon()
        self.repair_trace.clear()
        if self.repair_position is not None:
            self.repair_position = None
            self.queue_draw()

    def activate_face(self, hit):
        self.send(dict(phase="cube",direction=self.directions[hit][0],token=self.frame["token"]))

    def key(self, controller, key, code, mods):
        if self.contact_selecting():
            if key == Gdk.KEY_Escape:
                self.cancel()
                self.view.grab_focus()
                return True
            if key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and contact_shape(self.frame) == "polygon":
                if not self.sequence and len(self.contact_points) >= 3:
                    self.send_contact_contour(self.contact_polygon_start)
                    self.view.grab_focus()
                return True
            return key not in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab) and controller.forward(self.view)
        if key == Gdk.KEY_Escape and (self.frame or {}).get("trianglePicking"):
            self.cancel()
            self.send(dict(phase="triangle-cancel", token=self.frame["token"]))
            return True
        if self.repair_focus:
            if key == Gdk.KEY_Escape and (self.sequence or self.repair_polygon):
                self.cancel()
                return True
            if key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and self.repair_kind() == "polygon":
                if not self.sequence and len(self.repair_polygon) >= 3:
                    self.polygon_packet("repair-finish", points=self.repair_polygon.copy())
                return True
            return key not in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab) and controller.forward(self.view)
        keys = list(self.directions)
        if not keys or self.cube_focus not in keys:
            return False
        if key in (Gdk.KEY_Return,Gdk.KEY_KP_Enter,Gdk.KEY_space):
            self.activate_face(self.cube_focus)
        elif key in (Gdk.KEY_Left,Gdk.KEY_Right,Gdk.KEY_Up,Gdk.KEY_Down):
            step = 1 if key in (Gdk.KEY_Right,Gdk.KEY_Down) else -1
            self.focus_face(keys[(keys.index(self.cube_focus)+step)%len(keys)])
        else:
            return key not in (Gdk.KEY_Tab,Gdk.KEY_ISO_Left_Tab) and controller.forward(self.view)
        return True

    def scroll(self, controller, dx, dy):
        if not self.frame or not self.pointer or self.sequence or not dy:
            return False
        self.cancel_repair_polygon()
        self.clear_contact_contour()
        x,y = self.local(*self.pointer)
        scale = 96 if controller.get_unit()==Gdk.ScrollUnit.WHEEL else self.frame["page"][1]/self.get_height()
        self.send(dict(phase="scroll",x=x,y=y,delta=dy*scale,token=self.frame["token"]))
        return True
