"""Run the installed GTK editor against its packaged backend with an isolated home.

Usage: <runtime-python> tests/smoke_desktop_runtime.py <installed-editor-directory>
Run with a working native display and OpenGL.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def make_fixtures(folder):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.IGESControl import IGESControl_Writer
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
    import rhino3dm

    shape = BRepPrimAPI_MakeBox(2, 3, 0.25).Shape()
    step, iges, rhino = (folder / f"Модель {suffix}.{suffix}" for suffix in ("step", "iges", "3dm"))
    step_writer = STEPControl_Writer()
    assert step_writer.Transfer(shape, STEPControl_AsIs) == IFSelect_RetDone
    assert step_writer.Write(str(step)) == IFSelect_RetDone
    iges_writer = IGESControl_Writer("MM", 1)
    iges_writer.AddShape(shape)
    assert iges_writer.Write(str(iges))
    document = rhino3dm.File3dm()
    document.Settings.ModelUnitSystem = rhino3dm.UnitSystem.Millimeters
    circle = rhino3dm.Circle(1)
    document.Objects.AddExtrusion(rhino3dm.Extrusion.Create(circle.ToNurbsCurve(), 0.25, True))
    assert document.Write(str(rhino), 8)
    return [step, iges, rhino]


def smoke(install, home):
    import numpy as np
    import liquid_slicer as desktop
    from gi.repository import GdkPixbuf, Gio, GLib
    WebKit = desktop.WebKit

    printer = "voxelab-polaris-5-5"
    if os.name == 'nt':
        cad = Path(sys.executable).parent.parent / 'cad' / 'python.exe'
        subprocess.run([cad, __file__, '--fixtures', home], check=True)
        paths = [home / f"Модель {suffix}.{suffix}" for suffix in ('step', 'iges', '3dm')]
    else:
        paths = make_fixtures(home)
    desktop.resin.OUTPUT.mkdir()
    context = GLib.MainContext.default()
    app = desktop.app_dialogs.Adw.Application(flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.register()
    page = (install / "desktop.html").read_text(encoding="utf-8")

    def open_editor(initial_paths):
        window = desktop.app_dialogs.Adw.ApplicationWindow(application=app)
        window.set_default_size(1100, 800)
        manager = WebKit.UserContentManager()
        view = WebKit.WebView(user_content_manager=manager)
        view.get_settings().set_enable_write_console_messages_to_stdout(True)
        editor = desktop.DesktopEditor(window, view, initial_paths)
        manager.connect("script-message-received::liquid", editor.receive)
        manager.register_script_message_handler("liquid", None)
        window.set_content(editor.workspace())
        window.present()
        view.load_html(page, None)
        return window, view, editor

    window, view, editor = open_editor([])

    def wait(description, predicate):
        limit = time.monotonic() + 30
        while time.monotonic() < limit:
            context.iteration(False)
            if value := predicate():
                return value
            time.sleep(.005)
        raise AssertionError(f"Timed out: {description}")

    def js(script):
        results = []
        view.evaluate_javascript(script, -1, None, None, None,
                                 lambda widget, result: results.append(result))
        return view.evaluate_javascript_finish(wait(script, lambda: results)[0])

    def scene_ready():
        scene = editor.prepare_scene
        assert not scene.failed, "Native OpenGL renderer failed"
        return (not editor.busy and editor.scene and scene.bed_program and scene.gpu_buffers
                and scene.frame and not scene.frame["empty"] and scene.frame["draws"]
                and js("Boolean(viewer.token) && viewer.token").to_string() == editor.scene[0])

    assert editor.chrome.pages.get_n_toggles() == 2
    from build_plate import export_stl, primitive
    stl, ctb = home / "plate.stl", home / "plate.ctb"
    export_stl([primitive("cube", [4, 4, .3])], stl)
    subprocess.run([install / desktop.resin.ENGINE_NAME, "slice", "--printer", "elegoo-mars-2-pro",
                    "--layer", "0.05", stl, ctb], check=True)
    wait("open action", editor.chrome.open_action.get_enabled)
    editor.chrome.open_action.activate(None)
    dialog = wait("file chooser", lambda: next((w for w in desktop.Gtk.Window.get_toplevels()
                                               if isinstance(w, desktop.Gtk.FileChooserDialog)), None))
    dialog.set_file(Gio.File.new_for_path(str(ctb)))
    wait("CTB selectable", lambda: dialog.get_file() and dialog.get_file().get_path() == str(ctb))
    dialog.response(desktop.Gtk.ResponseType.ACCEPT)
    wait("external CTB mask", lambda: editor.external_preview_active and editor.layer_preview.layers
         and js("showingLayers && externalLayers && !layoutPending && nativeMaskFrame > 0").to_boolean())
    assert editor.layer_preview.path == ctb and not editor.parts
    print("Opened CTB via Prepare file chooser and displayed a layer mask")
    window.destroy()
    window, view, editor = open_editor([])
    controls = editor.prepare_sidebar.controls
    wait("printer profile", lambda: controls.get("pickPrinter"))
    js("get('editPrinter').click()")
    fmt = wait("format selector", lambda: controls.get("outputFormat"))[1]
    assert js("desktopJobProfile('printers').outputFormat").to_string() == "goo"
    key = home / "example.key"
    key.write_bytes(os.urandom(32))
    controls["chooseCtbKey"][0].emit("clicked")
    chooser = wait("key chooser", lambda: next((w for w in desktop.Gtk.Window.get_toplevels()
                                               if isinstance(w, desktop.Gtk.FileChooserDialog) and w.get_visible()), None))
    chooser.set_file(Gio.File.new_for_path(str(key)))
    wait("key selected", lambda: chooser.get_file() and chooser.get_file().get_path() == str(key))
    chooser.response(desktop.Gtk.ResponseType.ACCEPT)
    wait("key reference", lambda: controls.get("clearCtbKey"))
    fmt.set_selected(1)
    wait("CTB job", lambda: js("desktopJobProfile('printers').outputFormat === 'ctb'").to_boolean())
    assert str(key) not in js("JSON.stringify(projectSettings())").to_string()
    js("get('savePrinter').click()")
    wait("saved CTB profile", lambda: any(p.get("outputFormat") == "ctb" for p in desktop.resin.read_profiles()["printers"]))
    controls["clearCtbKey"][0].emit("clicked")
    wait("key unlinked", lambda: not controls.get("clearCtbKey"))
    assert key.exists()
    fmt.set_selected(0)
    wait("GOO job", lambda: js("desktopJobProfile('printers').outputFormat === 'goo'").to_boolean())
    js("get('savePrinter').click()")
    wait("saved GOO profile", lambda: any(p.get("outputFormat") == "goo" for p in desktop.resin.read_profiles()["printers"]))
    js("get('closePrinter').click()")
    print("Mars 5 Ultra: GOO default, CTB file picker, format switch and unlink passed")
    wait("primitive menu on an empty plate", lambda: controls.get("primitiveTools"))[1].set_expanded(True)
    selector = wait("primitive selector", lambda: controls.get("primitiveKind"))[1]
    assert [item[0] for item in selector.options] == ["cube", "cylinder", "sphere", "cone"]
    for index, (kind, _) in enumerate(selector.options):
        wait("ready to choose " + kind, lambda: selector.is_sensitive() and js(
            "!layoutPending && !active && !get('primitiveKind').matches(':disabled')").to_boolean())
        selector.set_selected(index)
        wait(kind, lambda: js("get('primitiveKind').value").to_string() == kind
             and controls["addPrimitive"][0].is_sensitive()
             and js("!get('addPrimitive').matches(':disabled') && !active && !layoutPending").to_boolean())
        controls["addPrimitive"][0].emit("clicked")
        try:
            wait("loading " + kind, lambda: len(editor.parts) == index + 1 and editor.scene
                 and js("viewer.token").to_string() == editor.scene[0])
        except AssertionError:
            print([part.name for part in editor.parts], editor.busy,
                  js("JSON.stringify({layoutPending,active,parts:parts.length,token:viewer.token,status:get('status')?.textContent})").to_string())
            raise
        np.testing.assert_allclose(np.ptp(editor.parts[-1].original, axis=0), [20, 20, 20], atol=.01)
    print("Added four separate primitives from the native Prepare sidebar")
    window.destroy()
    window, view, editor = open_editor(paths)
    wait("rendering imported STEP, IGES and 3DM on the native 3D bed", scene_ready)
    assert [part.name for part in editor.parts] == [path.name for path in paths]
    for part in editor.parts[:2]:
        np.testing.assert_allclose(np.ptp(part.original, axis=0), [2, 3, .25], atol=.01)
    np.testing.assert_allclose(np.ptp(editor.parts[2].original, axis=0), [2, 2, .25], atol=.05)
    print("Native GTK OpenGL rendered CAD meshes from STEP, IGES and 3DM")

    js("get('mode').value='none'; get('slice').click()")
    goo, target = wait("slicing on Mars 5 Ultra without a key", lambda: editor.result)
    assert target == 'mars5-ultra' and goo.suffix == '.goo'
    wait("GOO complete", lambda: js("ready && !active").to_boolean())
    print("Saved printer format and sliced GOO on Mars 5 Ultra without a key")
    first = editor.parts[0]
    js(f"get('machine').value = {json.dumps(printer)}; get('machine').onchange()")
    js(f"edit('orient', {{selection:[{json.dumps(first.id)}], angles:[0,0,45], scale:120, xy:[15,5]}})")
    wait("applying rotation, scale and translation", lambda: editor.parts[0].angles == (0, 0, 45)
         and scene_ready())
    transformed = editor.parts[0]
    saved_parts = list(editor.parts)
    assert transformed.xy == (15, 5)
    np.testing.assert_allclose(transformed.scale, [120] * 3)
    assert editor.printer == printer

    project = home / "Проект проверки.liquid"
    save_message = json.loads(js(
        "JSON.stringify({cmd:'save_project_as', settings:projectSettings(), selection:[...selectedParts], "
        "points:viewer.points, drains:viewer.drains, supportLinks:viewer.supportLinks})").to_string())
    editor.project_io(project, save_message)
    wait("saving the Liquid project", lambda: not editor.busy and editor.project_path == project)
    assert project.is_file()

    # Start a new editor instance so reopening cannot reuse current geometry.
    window.destroy()
    window, view, editor = open_editor([project])
    wait("reopening and rendering the Liquid project", lambda: editor.project_path == project and scene_ready())
    assert editor.printer == printer
    assert [part.name for part in editor.parts] == [path.name for path in paths]
    for saved, loaded in zip(saved_parts, editor.parts, strict=True):
        for field in ("original", "xyz", "faces", "angles", "scale", "xy"):
            np.testing.assert_array_equal(getattr(loaded, field), getattr(saved, field))
    print("Reopened the project with the original CAD meshes, printer and edited transform")

    js("get('mode').value = 'none'; get('layer').value = .05; get('slice').click()")
    output, actual_printer = wait("slicing the restored build plate", lambda: editor.result)
    assert actual_printer == printer and output.suffix == ".fdg"
    engine = install / desktop.resin.ENGINE_NAME
    layers = json.loads(subprocess.check_output([engine, "fdg-info", output]))
    assert len(layers) > 1
    preview = subprocess.check_output([engine, "fdg-layer", output, "0"])
    loader = GdkPixbuf.PixbufLoader.new_with_type("png")
    loader.write(preview)
    loader.close()
    pixbuf = loader.get_pixbuf()
    assert (pixbuf.get_width(), pixbuf.get_height()) == (1440, 2560)
    pixels = np.ndarray(
        (pixbuf.get_height(), pixbuf.get_width()), dtype="u1", buffer=pixbuf.get_pixels(),
        strides=(pixbuf.get_rowstride(), pixbuf.get_n_channels()))
    assert pixels.any(), "Sliced mask has no exposed pixels"
    print(f"Sliced with {actual_printer}, verified {len(layers)} FDG layers and nonempty first mask")

    wait("slice result available in the workspace", lambda: js("ready && !active").to_boolean())
    js("get('layersTab').click()")
    wait("showing a saved mask", lambda: js("nativeMaskFrame > 0").to_boolean())
    assert editor.layer_preview.path == output
    js("get('prepareTab').click(); get('layer').value = .2; "
       "get('layer').dispatchEvent(new Event('input',{bubbles:true}))")
    wait("clearing the outdated result and its native mask reader",
         lambda: editor.result is None and editor.layer_preview is None)
    assert output.is_file() and js("!ready && get('upload').disabled").to_boolean()
    js("get('slice').click()")
    wait("slicing at the new layer height", lambda: js("ready && !active").to_boolean())
    updated = editor.result[0]
    assert updated != output
    js("get('layersTab').click()")
    wait("showing a mask from the new result", lambda: js("nativeMaskFrame > 0").to_boolean())
    assert editor.layer_preview.path == updated and len(editor.layer_preview.layers) < len(layers)
    print("A layer-height edit invalidated the old result and reopened masks from the new FDG")
    window.destroy()


if __name__ == "__main__":
    if sys.argv[1] == '--fixtures':
        make_fixtures(Path(sys.argv[2]))
        sys.exit(0)
    install = Path(sys.argv[1]).resolve(strict=True)
    sys.path.insert(0, str(install))
    with tempfile.TemporaryDirectory(prefix="liquid-editor-smoke-") as directory:
        home = Path(directory)
        os.environ["HOME"] = str(home)
        os.environ["LIQUID_SLICER_STATE_DIR"] = str(home / "state")
        os.environ["LIQUID_SLICER_OUTPUT_DIR"] = str(home / "output")
        for key in ("XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
            value = home / key.lower()
            value.mkdir()
            os.environ[key] = str(value)
        smoke(install, home)
