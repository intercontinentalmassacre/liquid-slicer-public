"""Real CAD tessellation plus import routing; never create a native window.

Fixtures were generated with OpenCASCADE 8.0: fuse a radius-10, height-20
cylinder and a radius-10 sphere centred at (0, 0, 20). STEPControl_Writer
exports the same analytic solid with write.step.unit MM and INCH respectively.
OCP was used only to create fixtures and is not a runtime/test dependency.
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'desktop'))
from build_plate import STEP_DETAILS, read_model
try:
    import cascadio
except ImportError:
    cascadio = None
try:
    import liquid_slicer as desktop
except (ImportError, ValueError):
    desktop = None

FIXTURES = Path(__file__).parent / 'fixtures'


class StepImport(unittest.TestCase):
    @unittest.skipIf(cascadio is None, 'Cascadio unavailable')
    def test_analytic_curves_respond_to_presets_and_preserve_mm_and_inch_dimensions(self):
        counts = []
        for filename in ['curved_cap.step', 'curved_cap_inch.stp']:
            current = {}
            for detail in STEP_DETAILS:
                v, f = read_model(FIXTURES/filename, step_detail=detail)
                current[detail] = len(f)
                self.assertTrue(np.isfinite(v).all())
                # Faceted circular bounds may undershoot between sampled extrema.
                np.testing.assert_allclose(np.ptp(v, axis=0), [20, 20, 30], atol=.02)
            self.assertLess(current['draft'], current['default'])
            self.assertLess(current['default'], current['fine'])
            self.assertLess(current['fine'], current['ultra'])
            counts.append(current)
        # STEP source units are normalised before absolute deflection is applied.
        self.assertEqual(counts[0], counts[1])

    def test_default_exactly_preserves_old_loader_options_and_other_formats_ignore_presets(self):
        scene = trimesh.Scene(trimesh.creation.box(extents=[.02, .02, .03]))
        for detail in STEP_DETAILS:
            with patch('build_plate.trimesh.load_scene', return_value=scene.copy()) as load:
                read_model(FIXTURES/'curved_cap.step', step_detail=detail)
                kwargs = load.call_args.kwargs
                self.assertEqual(kwargs, dict(file_type='step', process=False, **STEP_DETAILS[detail][1]))
        with self.assertRaisesRegex(ValueError, 'детализацию'):
            read_model(FIXTURES/'curved_cap.step', step_detail='bad')
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            for suffix in ['stl', 'obj']:
                path = Path(folder)/('neutral.'+suffix)
                trimesh.creation.box(extents=[2, 3, 4]).export(path)
                v, f = read_model(path, step_detail='not-used-for-mesh')
                np.testing.assert_allclose(np.ptp(v, axis=0), [2, 3, 4])
                self.assertEqual(len(f), 12)


@unittest.skipIf(desktop is None, 'GTK/WebKit desktop bindings unavailable')
class StepImportFlow(unittest.TestCase):
    def test_argument_opening_supports_default_and_explicit_presets(self):
        default = desktop.parse_import_arguments(['a.step', 'b.STP'])
        self.assertEqual(default.step_detail, 'default')
        self.assertEqual(default.paths, [Path('a.step'), Path('b.STP')])
        custom = desktop.parse_import_arguments(['--step-detail=fine', 'a.STEP', 'b.stl'])
        self.assertEqual(custom.step_detail, 'fine')
        self.assertEqual(custom.paths, [Path('a.STEP'), Path('b.stl')])
        with patch('sys.stderr'), self.assertRaises(SystemExit):
            desktop.parse_import_arguments(['--step-detail=invalid', 'a.step'])

    def test_chooser_applies_detail_only_to_selections_containing_step(self):
        for names in [[], ['a.stl'], ['a.obj', 'b.3mf'], ['a.STEP'], ['a.stl', 'b.StP']]:
            with self.subTest(names=names):
                editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
                editor.window, editor.step_detail = None, 'fine'
                editor.open_files, editor.post_message = MagicMock(), MagicMock()
                dialog = MagicMock()
                dialog.get_files.return_value = [desktop.Gio.File.new_for_path(name) for name in names]
                dialog.get_choice.return_value = 'ultra'
                with patch.object(desktop.Gtk, 'FileChooserDialog', return_value=dialog):
                    editor.choose_file({'cmd': 'open'})
                    dialog.connect.call_args.args[1](dialog, desktop.Gtk.ResponseType.ACCEPT)
                has_step = any(Path(name).suffix.lower() in ('.step', '.stp') for name in names)
                self.assertEqual(editor.step_detail, 'ultra' if has_step else 'fine')
                dialog.set_choice.assert_called_once_with('detail', 'fine')
                if names:
                    editor.open_files.assert_called_once_with([Path(name).absolute() for name in names], {'cmd':'open'})
                else:
                    editor.open_files.assert_not_called()
                    editor.post_message.assert_called_once_with({'dialogClosed': True})
                dialog.destroy.assert_called_once()

    def test_import_onto_empty_plate_or_existing_plate_uses_snapshot_of_setting(self):
        from build_plate import primitive
        class InlineThread:
            def __init__(self, target, **kwargs):
                self.target = target
            def start(self):
                self.target()
        for existing in [[], [primitive('cube', [2, 2, 2])]]:
            editor = desktop.DesktopEditor.__new__(desktop.DesktopEditor)
            editor.parts, editor.result, editor.printer = existing, None, 'mars5-ultra'
            editor.step_detail = 'fine'
            editor.update_plate, editor.post_message = MagicMock(), MagicMock()
            with patch.object(desktop.threading, 'Thread', InlineThread), patch.object(desktop.GLib, 'idle_add', side_effect=lambda fn,*args: fn(*args)), patch.object(desktop, 'read_model', wraps=read_model) as read:
                editor.open_files([FIXTURES/'curved_cap.step'], {'cmd':'open'})
            read.assert_called_once_with(FIXTURES/'curved_cap.step', step_detail='fine')
            added = editor.update_plate.call_args.args[0]
            self.assertEqual(len(added), len(existing)+1)
            self.assertEqual(len(added[-1].faces), 10539)
            self.assertFalse(editor.busy)
