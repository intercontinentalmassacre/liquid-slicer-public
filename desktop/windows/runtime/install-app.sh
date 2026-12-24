#!/usr/bin/env bash
# Runs inside the staged Ubuntu image using the standard GTK desktop installer.
set -euo pipefail

export HOME=/tmp/liquid-install-home
export XDG_DATA_HOME=/usr/local/share
export LIQUID_SLICER_APP_DIR=/opt/liquid-slicer
export LIQUID_SLICER_ENGINE=/tmp/liquid-runtime/engine
export PIP_CONFIG_FILE=/dev/null
export PIP_INDEX_URL=https://pypi.org/simple
export PIP_CONSTRAINT=/tmp/liquid-runtime/constraints.txt
export PIP_NO_CACHE_DIR=1
cd /tmp/liquid-runtime/source
./desktop/install.sh
install -Dm755 desktop/windows/runtime/liquid-slicer /usr/local/bin/liquid-slicer
install -d /usr/local/share/applications
sed 's@^Exec=.*@Exec=/usr/local/bin/liquid-slicer %F@' \
    "$HOME/.local/share/applications/liquid-slicer.desktop" \
    > /usr/local/share/applications/liquid-slicer.desktop
rm -rf "$HOME"

"$LIQUID_SLICER_APP_DIR/liquid-slicer-engine" --version
"$LIQUID_SLICER_APP_DIR/host-venv/bin/python" - <<'PY'
import sys
import cairo, gi, cascadio, manifold3d, numpy, OCP, OpenGL, rhino3dm, trimesh, websockets

gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk, WebKit
assert hasattr(Adw, "ToggleGroup")
print("Python", sys.version.split()[0], "GTK", Gtk.get_major_version(), Gtk.get_minor_version(),
      "libadwaita", Adw.get_major_version(), Adw.get_minor_version(),
      "WebKitGTK", WebKit.get_major_version(), WebKit.get_minor_version())
PY
/usr/local/bin/liquid-slicer --help
