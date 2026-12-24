"""Generate the desktop HTML and GTK scene icons for both platforms."""
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
root = Path(__file__).resolve().parent
scripts = ["bridge", "surface-normals", "support-regions", "plate-shadow", "view-cube", "gtk-scene", "plate-world", "sketch-curves", "sketch-constraints", "sketch-grid", "viewer", "scene", "place-face", "scale-grips", "rotation-rings",
           "group-transform", "cut-tool", "transform", "workspace", "print-stats", "islands", "layer-rules", "motion-settings", "settings", "batch-prepare", "virtual-plates", "prepare-sidebar", "sketch-profile", "modeling-objects", "cad-preview", "modeling-features", "sketch-dimension-input", "modeling-history-tip", "modeling-size", "hole-edge-refs", "modeling-hole", "modeling-edge", "modeling-panes", "scene-toolbar", "layer-controls", "support-region-tools", "support-connection-tools", "solid-tools", "geometry-diagnostics"]
script = "\n".join((root / f"{name}.js").read_text(encoding="utf-8") for name in scripts)
layout = (root / "layout.html").read_text(encoding="utf-8")
# Package the same symbolic artwork for GTK and the scene.
sprite = layout[layout.index('<svg class="symbols"'):layout.index('</defs></svg>')+len('</defs></svg>')]
namespace = "http://www.w3.org/2000/svg"
ET.register_namespace("", namespace)
import gi
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf
icons = Path(sys.argv[1]).parent / "scene-icons" / "hicolor"
for symbol in ET.fromstring(sprite).iter(f"{{{namespace}}}symbol"):
    icon = ET.Element(f"{{{namespace}}}svg", {"viewBox":symbol.attrib["viewBox"], "width":"16", "height":"16",
                      "fill":"none", "stroke":"#2e3436", "stroke-width":"1.8",
                      "stroke-linecap":"round", "stroke-linejoin":"round"})
    icon.set("stroke", "#000")
    icon.extend(symbol)
    name = symbol.attrib["id"].removesuffix("Icon").lower()
    # GTK recolors a symbolic bitmap from its alpha mask. Rasterize the actual SVG strokes at each scale.
    for size in (16, 24, 32, 48, 64, 96):
        folder = icons / f"{size}x{size}" / "actions"
        folder.mkdir(parents=True, exist_ok=True)
        loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
        loader.set_size(size, size)
        loader.write(ET.tostring(icon))
        loader.close()
        loader.get_pixbuf().savev(str(folder / f"liquid-{name}-symbolic.symbolic.png"), "png", [], [])
page = layout.replace("/* DESKTOP_STYLE */", (root / "style.css").read_text(encoding="utf-8"))
page = page.replace("/* SURFACE_CAVITY_SCRIPT */", (root / "surface-cavity.js").read_text(encoding="utf-8"))
page = page.replace("/* DESKTOP_SCRIPT */", script)
Path(sys.argv[1]).write_text(page, encoding="utf-8")
