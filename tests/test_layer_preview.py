"""Synthetic codec results; no GTK, printer, or production slice required."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'desktop'))
from layer_preview import LayerPreview


class InlineThread:
    def __init__(self, target, **kwargs):
        self.target = target

    def start(self):
        self.target()


class LayerPreviewTests(unittest.TestCase):
    def setUp(self):
        self.messages = []
        self.preview = LayerPreview(Path('codec'), Path('slice.ctb'), 'token', self.messages.append)
        self.preview.layers = [[.05, 2], [.1, 2]]
        self.png = b'\x89PNG\r\n\x1a\nsynthetic-codec-output'

    def packet(self, display=b''):
        return json.dumps(dict(originalBytes=len(self.png), width=3, height=1,
                               histogram=[1, 0, 2] + [0] * 253, bounds=[1, 0, 3, 1])).encode() + b'\n' + self.png + display

    def test_difference_dispatch_and_original_statistics(self):
        display = self.png + b'comparison'
        with patch.object(self.preview, 'command', return_value=self.packet(display)) as codec, patch('layer_preview.threading.Thread', InlineThread):
            self.preview.show(0, True)
        codec.assert_called_once_with('layer-preview', '0', '--difference')
        self.assertEqual(self.messages[-1]['layerOriginal'], self.png)
        self.assertEqual(self.messages[-1]['layerImage'], display)
        self.assertIs(self.messages[-1]['difference'], True)
        self.assertEqual(self.messages[-1]['layerBounds'], [1, 0, 3, 1])
        self.assertEqual(sum(self.messages[-1]['layerHistogram']), 3)

    def test_normal_preview_decodes_only_selected_layer(self):
        with patch.object(self.preview, 'command', return_value=self.packet()) as codec, patch('layer_preview.threading.Thread', InlineThread):
            self.preview.show(1)
        codec.assert_called_once_with('layer-preview', '1')
        self.assertIsNone(self.messages[-1]['layerOriginal'])
        self.assertEqual(self.messages[-1]['layerImage'], self.png)

    def test_binary_threshold_dispatch_keeps_original(self):
        with patch.object(self.preview, 'command', return_value=self.packet(self.png)) as codec, patch('layer_preview.threading.Thread', InlineThread):
            self.preview.show(1, threshold=0)
        codec.assert_called_once_with('layer-preview', '1', '--threshold', '0')
        self.assertEqual(self.messages[-1]['threshold'], 0)
        self.assertEqual(self.messages[-1]['layerOriginal'], self.png)
        for invalid in (-1, 256, True, 1.5, '128'):
            with self.assertRaises(ValueError):
                self.preview.show(1, threshold=invalid)

    def test_external_file_uses_only_file_geometry_and_codec_layers(self):
        self.preview.external = True
        with patch.object(self.preview, 'command', side_effect=[b'[[0.125, 7.5]]', b'{"width":3,"height":2,"pixel_x_mm":0.1,"pixel_y_mm":0.2}']):
            self.preview.load()
        self.assertEqual(self.preview.layers, [[.125, 7.5]])
        self.assertTrue(self.messages[-1]['externalLayers'])
        self.assertEqual(self.messages[-1]['fileGeometry']['pixels'], [3,2])
        with patch.object(self.preview, 'command', side_effect=[b'[[0.125,7.5]]', ValueError('unknown pitch')]):
            self.preview.load()
        self.assertIsNone(self.messages[-1]['fileGeometry'])
        for payload in (b'[]', b'corrupt'):
            with patch.object(self.preview, 'command', return_value=payload):
                self.preview.load()
            self.assertIn('layerError', self.messages[-1])

    def test_original_export_and_atomic_failure(self):
        with tempfile.TemporaryDirectory() as directory, patch('layer_preview.threading.Thread', InlineThread):
            target = Path(directory) / 'mask.png'
            target.write_bytes(b'old')
            with patch.object(self.preview, 'command', return_value=self.png) as codec:
                self.preview.export_png(1, target)
            codec.assert_called_once_with('ctb-layer', '1')
            self.assertEqual(target.read_bytes(), self.png)
            self.assertEqual(self.messages[-1]['layerExport'], 'saved')
            with patch.object(self.preview, 'command', return_value=b'invalid'):
                self.preview.export_png(1, target)
            self.assertEqual(target.read_bytes(), self.png)
            self.assertEqual(self.messages[-1]['layerExport'], 'error')
            self.assertEqual(list(Path(directory).iterdir()), [target])

    def test_cup_scan_is_token_bound_and_errors_do_not_replace_mask(self):
        report = {"count": 1, "cups": [{"first_sealed_layer": 2}]}
        with patch('layer_preview.threading.Thread', InlineThread):
            with patch.object(self.preview, 'command', return_value=json.dumps(report).encode()) as codec:
                self.preview.scan_cups()
            codec.assert_called_once_with('layer-cups', cancel=self.preview.cup_cancelled)
            self.assertEqual(self.messages[0]['cupAnalysis'], 'running')
            self.assertEqual(self.messages[-1]['layerCups'], report)
            self.assertEqual(self.messages[-1]['layerToken'], 'token')
            with patch.object(self.preview, 'command', side_effect=ValueError('corrupt file')):
                self.preview.scan_cups()
            self.assertEqual(self.messages[-1]['cupAnalysis'], 'error')
            self.assertEqual(self.messages[-1]['text'], 'corrupt file')
            self.assertNotIn('layerError', self.messages[-1])
            self.assertFalse(self.preview.cup_lock.locked())

    def test_cup_scan_cancellation_and_closed_preview_suppress_results(self):
        with patch('layer_preview.threading.Thread', InlineThread):
            def finish_after_cancel(*args, **kwargs):
                self.preview.cancel_cups()
                return b'{"count":0,"cups":[]}'
            with patch.object(self.preview, 'command', side_effect=finish_after_cancel):
                self.preview.scan_cups()
            self.assertEqual(self.messages[-1]['cupAnalysis'], 'cancelled')
            self.assertNotIn('layerCups', self.messages[-1])
            def finish_after_close(*args, **kwargs):
                self.preview.close()
                raise InterruptedError()
            self.messages.clear()
            with patch.object(self.preview, 'command', side_effect=finish_after_close):
                self.preview.scan_cups()
            self.assertEqual([m['cupAnalysis'] for m in self.messages], ['running'])
            self.assertFalse(self.preview.cup_lock.locked())

    def test_cup_scan_runs_in_worker_and_coalesces_duplicate_requests(self):
        workers = []
        class PendingThread:
            def __init__(self, target, **kwargs):
                workers.append(target)
            def start(self):
                pass
        with patch('layer_preview.threading.Thread', PendingThread), patch.object(self.preview, 'command', return_value=b'{"count":0,"cups":[]}') as codec:
            self.preview.scan_cups()
            self.preview.scan_cups()
            codec.assert_not_called()
            self.assertEqual(len(workers), 1)
            workers[0]()
        self.assertEqual(self.messages[-1]['cupAnalysis'], 'complete')

    def test_close_during_decode_does_not_replace(self):
        def decode(*args):
            self.preview.close()
            return self.png
        with tempfile.TemporaryDirectory() as directory, patch('layer_preview.threading.Thread', InlineThread), patch.object(self.preview, 'command', side_effect=decode):
            target = Path(directory) / 'mask.png'
            target.write_bytes(b'old')
            self.preview.export_png(0, target)
            self.assertEqual(target.read_bytes(), b'old')
            self.assertEqual(list(Path(directory).iterdir()), [target])
            self.assertEqual(self.messages, [])

    def test_export_cannot_overwrite_current_slice(self):
        with self.assertRaises(ValueError):
            self.preview.export_png(0, self.preview.path)

    def test_invalid_indices(self):
        for index in (-1, 2, True, 0.5, '0', None):
            with self.assertRaises(ValueError):
                self.preview.export_png(index, 'unused.png')

    def test_stack_range_validation_and_one_process(self):
        for start, end, mode in [(0, 1, 'zip'), (2, 1, 'zip'), (1, 3, 'zip'), (True, 2, 'zip'), (1, 2, 'other')]:
            with self.assertRaises(ValueError):
                self.preview.export_stack(start, end, mode, 'unused')
        with tempfile.TemporaryDirectory() as directory, patch('layer_preview.threading.Thread', InlineThread):
            target = Path(directory) / 'layers.zip'
            def write(*args, **kwargs):
                self.assertEqual(args[:4], ('layer-stack', '1', '2', 'zip'))
                self.assertEqual(args[5], '--staging')
                Path(args[4]).write_bytes(b'zip-data')
            with patch.object(self.preview, 'command', side_effect=write) as codec:
                self.preview.export_stack(1, 2, 'zip', target)
            codec.assert_called_once()
            self.assertEqual(target.read_bytes(), b'zip-data')
            self.assertEqual(self.messages[-1]['stackExport'], 'saved')
            self.assertEqual(list(Path(directory).iterdir()), [target])

    def test_stack_failure_and_close_preserve_existing_target(self):
        for cancel in (False, True):
            with tempfile.TemporaryDirectory() as directory, patch('layer_preview.threading.Thread', InlineThread):
                preview = LayerPreview(Path('codec'), Path('slice.goo'), 'token', self.messages.append)
                preview.layers = self.preview.layers
                target = Path(directory) / 'map.png'
                target.write_bytes(b'old')
                def fail(*args, **kwargs):
                    Path(args[4]).write_bytes(b'partial')
                    if cancel:
                        preview.close()
                    else:
                        raise ValueError('corrupt layer')
                with patch.object(preview, 'command', side_effect=fail):
                    preview.export_stack(1, 2, 'heatmap', target)
                self.assertEqual(target.read_bytes(), b'old')
                self.assertEqual(list(Path(directory).iterdir()), [target])
                self.assertFalse(preview.export_lock.locked())

    def test_cancel_export_before_publish_preserves_target(self):
        with tempfile.TemporaryDirectory() as directory, patch('layer_preview.threading.Thread', InlineThread):
            target = Path(directory) / 'range.zip'
            target.write_bytes(b'old')
            def stage(*args, **kwargs):
                Path(args[4]).write_bytes(b'partial')
                self.preview.cancel_export()
            with patch.object(self.preview, 'command', side_effect=stage):
                self.preview.export_stack(1, 2, 'zip', target)
            self.assertEqual(target.read_bytes(), b'old')
            self.assertEqual(list(Path(directory).iterdir()), [target])
            self.assertEqual(self.messages[-1]['stackExport'], 'cancelled')
            self.assertFalse(self.preview.export_lock.locked())

    def test_stack_options_require_bounded_integers(self):
        for options in ([], {'max_size': True}, {'max_size': 15}, {'max_size': 4097},
                        {'delay_ms': 9}, {'threshold': 256}, {'threshold': 1.5}, {'xy_step': 0}):
            with self.assertRaises(ValueError):
                self.preview.validate_stack_options(options)



if __name__ == '__main__':
    unittest.main()
