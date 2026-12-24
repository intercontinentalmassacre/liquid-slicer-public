#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
app="${LIQUID_SLICER_APP_DIR:-$HOME/.local/opt/liquid-slicer}"
state="$HOME/.local/share/liquid-slicer"
bin="$HOME/.local/bin"
applications="$HOME/.local/share/applications"
if [[ -z "${LIQUID_SLICER_ENGINE:-}" ]]; then cargo build --locked --release; fi
mkdir -p "$app" "$state" "$bin" "$applications"
/usr/bin/python3 -m venv --without-pip --system-site-packages "$app/host-venv"
python="$app/host-venv/bin/python"
if ! "$python" -c 'import cairo, gi; gi.require_version("Gtk", "4.0"); gi.require_version("WebKit", "6.0"); gi.require_version("Adw", "1"); from gi.repository import Gtk, WebKit, Adw; assert hasattr(Adw, "ToggleGroup")'; then
    echo "Установите Pycairo, GTK 4, libadwaita 1.7 или новее и WebKitGTK 6 (python3-cairo, gir1.2-gtk-4.0, gir1.2-adw-1 и gir1.2-webkit-6.0)." >&2
    exit 1
fi
if ! "$python" -m pip --version >/dev/null 2>&1; then
    if ! "$python" -m ensurepip --default-pip >/dev/null 2>&1; then
        installer=$(mktemp)
        trap 'rm -f -- "$installer"' EXIT
        curl --fail --silent --show-error --location https://bootstrap.pypa.io/pip/pip.pyz --output "$installer"
        "$python" "$installer" install --ignore-installed pip
    fi
fi
"$python" -m pip install --disable-pip-version-check --only-binary=:all: "websockets>=15,<17" "PyOpenGL>=3.1.7,<4" "numpy>=1.26,<3" "trimesh>=4,<5" "cascadio>=0.1.1,<0.2" "cadquery-ocp-novtk>=8.0.1,<8.1" "rhino3dm>=8.32,<9" "manifold3d>=3.5,<4"
install -m755 "${LIQUID_SLICER_ENGINE:-target/release/liquid-slicer-engine}" "$app/liquid-slicer-engine"
if [[ -f "$app/liquid-orca" ]]; then ln -sfn liquid-slicer-engine "$app/liquid-orca"; fi
install -m644 LICENSE THIRD_PARTY.md "$app/"
mkdir -p "$app/docs/examples"
install -m644 docs/liquidmodel.md docs/liquidmodel.schema.json "$app/docs/"
install -m644 docs/examples/two-hole-plate.liquidmodel docs/examples/hole-row.liquidmodel docs/examples/bolt-circle.liquidmodel "$app/docs/examples/"
tar --exclude='__pycache__' -czf "$app/source.tar.gz.tmp" Cargo.toml Cargo.lock LICENSE THIRD_PARTY.md README.md src desktop tests docs install.sh
mv -f "$app/source.tar.gz.tmp" "$app/source.tar.gz"
# Remove only the links created by previous desktop installers.
for legacy in "$app/engine/prusa-slicer" "$app/UVtoolsCmd"; do
    if [[ -L "$legacy" ]]; then rm -- "$legacy"; fi
done
install -m644 desktop/platform_files.py desktop/calibration_plate.py desktop/app_dialogs.py desktop/print_transfer.py desktop/fleet_queue.py desktop/fleet_dialog.py desktop/project_file.py desktop/model_file.py desktop/project_recovery.py desktop/silhouette_layout.py desktop/support_file.py desktop/virtual_plates.py desktop/plate_bar.py desktop/plate_editor.py desktop/surface_transfer.py desktop/support_links.py desktop/liquid_slicer.py desktop/mesh_repair.py desktop/repair_triangle.py desktop/geometry_diagnostics.py desktop/auto_orientation.py desktop/batch_prepare.py desktop/surface_bake.py desktop/surface_texture.py desktop/cavity_bake.py desktop/mesh_boolean.py desktop/cad_features.py desktop/cad_preview.py desktop/cad_aux_preview.py desktop/feature_editor.py desktop/edge_finish.py desktop/edge_reference.py desktop/hole_edges.py desktop/solid_engine.py desktop/surface_text.py desktop/plane_cut.py desktop/cad_import.py desktop/model_3mf.py desktop/model_export.py desktop/build_plate.py desktop/sla_profiles.py desktop/window_chrome.py desktop/printer_picker.py desktop/resin_picker.py desktop/profile_picker.py desktop/layer_preview.py desktop/layer_navigation.py desktop/mask_view.py desktop/mask_edits.py desktop/island_cleanup.py desktop/mask_editor.py desktop/ctb_parameters.py desktop/layer_controls.py desktop/layer_statistics.py desktop/prepare_sidebar.py desktop/prepare_scene.py desktop/scene_input.py desktop/scene_toolbar.py desktop/stack_dialog.py desktop/resin_editor.py desktop/printers.json desktop/resins.json "$app/"
/usr/bin/python3 desktop/build_assets.py "$app/desktop.html"
previous="$HOME/.var/app/com.orcaslicer.OrcaSlicer/config/OrcaSlicer/orca_plugins/liquid_orca/storage"
if [[ -f "$previous/profiles.json" && ! -e "$state/profiles.json" ]]; then
    cp -- "$previous/profiles.json" "$state/profiles.json"
fi
install -m755 desktop/liquid-slicer "$bin/liquid-slicer"
icons="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor"
/usr/bin/python3 - "$icons" <<'PY'
from pathlib import Path
import sys
import gi
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf

theme = Path(sys.argv[1])
for size in (16, 24, 32, 48, 64, 96, 128, 256, 512):
    apps = theme / f"{size}x{size}" / "apps"
    apps.mkdir(parents=True, exist_ok=True)
    icon = GdkPixbuf.Pixbuf.new_from_file_at_scale("desktop/liquid-slicer-yaru.png", size, size, True)
    icon.savev(str(apps / "liquid-slicer.png"), "png", [], [])
PY
# Earlier versions installed a scalable icon that can override the PNGs.
rm -f -- "$HOME/.local/share/icons/hicolor/scalable/apps/liquid-slicer.svg"
touch "$icons"
if command -v gtk-update-icon-cache >/dev/null; then gtk-update-icon-cache -qtf "$icons"; fi
cat > "$applications/liquid-slicer.desktop" <<ENTRY
[Desktop Entry]
Type=Application
Name=Liquid Slicer
Comment=Подготовка моделей для фотополимерной печати
Exec="$bin/liquid-slicer" %F
Icon=liquid-slicer
StartupWMClass=liquid-slicer
Terminal=false
Categories=Graphics;3DGraphics;
MimeType=application/x-liquid-slicer-project;application/x-liquid-slicer-model;model/stl;model/obj;model/step;model/iges;model/vnd.3dm;model/3mf;
ENTRY
mime_root="${XDG_DATA_HOME:-$HOME/.local/share}/mime"
install -Dm644 desktop/liquid-step.xml "$mime_root/packages/liquid-step.xml"
if command -v update-mime-database >/dev/null; then update-mime-database "$mime_root"; fi
if command -v update-desktop-database >/dev/null; then update-desktop-database "$applications"; fi
echo "Установлено: Liquid Slicer."
