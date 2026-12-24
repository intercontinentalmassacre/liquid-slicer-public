"""Run with the bundled Windows Python to verify GTK and OpenGL."""

import os
from pathlib import Path
import sys

runtime = Path(sys.executable).parent.parent
os.environ["GI_TYPELIB_PATH"] = str(runtime / "lib" / "girepository-1.0")
os.environ["GSETTINGS_SCHEMA_DIR"] = str(runtime / "share" / "glib-2.0" / "schemas")
os.environ["PATH"] = str(runtime / "bin") + os.pathsep + os.environ["PATH"]
import cairo
import gi
import manifold3d
import numpy
import trimesh
from OpenGL import GL
from websockets.sync.client import connect

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Adw, GdkPixbuf, Gio, GLib, Gtk

assert hasattr(Adw, "ToggleGroup")
assert numpy.array([1, 2, 3]) @ numpy.array([1, 2, 3]) == 14
assert manifold3d.Manifold.cube().volume() == 1
svg = GdkPixbuf.PixbufLoader.new_with_type("svg")
svg.write(b'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12"><circle cx="6" cy="6" r="6"/></svg>')
svg.close()
assert svg.get_pixbuf().get_width() == 12
print("RUNTIME", ascii(sys.prefix), Gtk.get_minor_version(), Adw.get_minor_version(), numpy.__version__, flush=True)
app = Adw.Application(flags=Gio.ApplicationFlags.NON_UNIQUE)
result = 1

def activate(app):
    global window
    window = Adw.ApplicationWindow(application=app)
    area = Gtk.GLArea()
    area.set_size_request(250, 150)
    area.set_required_version(3, 0)
    def render(area, context):
        global result
        print("GL", GL.glGetString(GL.GL_VERSION), GL.glGetString(GL.GL_RENDERER), flush=True)
        assert GL.glGetString(GL.GL_VERSION)
        GL.glClearColor(0.1, 0.2, 0.3, 1.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        assert GL.glGetError() == GL.GL_NO_ERROR
        result = 0
        GLib.idle_add(app.quit)
        return True
    area.connect("render", render)
    window.set_content(area)
    window.present()
    GLib.timeout_add_seconds(8, app.quit)

app.connect("activate", activate)
app.run([])
raise SystemExit(result)
