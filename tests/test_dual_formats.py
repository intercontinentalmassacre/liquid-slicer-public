import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'desktop'))
import resin_editor as resin
from build_plate import primitive, export_stl
from layer_preview import LayerPreview
from solid_engine import engine_path


class PrinterFormats(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.enterContext(patch.object(resin, 'STATE', self.folder))
        self.enterContext(patch.dict(os.environ))
        os.environ.pop(resin.CTB_KEY_ENV, None)

    def test_keys_are_local_to_the_model(self):
        path = self.folder / 'test.key'
        path.write_bytes(os.urandom(32))
        for model, machine in resin.MACHINES.items():
            encrypted = machine.get('dual_format') or (machine.get('format', 'ctb') == 'ctb' and not machine.get('ctb_version'))
            with self.subTest(model=model):
                if not encrypted:
                    with self.assertRaises(ValueError):
                        resin.set_ctb_key(model, path)
                    continue
                resin.set_ctb_key(model, path)
                self.assertTrue(resin.ctb_key_status(model)['available'])
                self.assertEqual(resin.engine_env(model)[resin.CTB_KEY_ENV], str(path))
                self.assertNotIn(resin.CTB_KEY_ENV, os.environ)
                self.assertNotIn(str(path), json.dumps(resin.read_profiles()))
                resin.set_ctb_key(model, None)
                self.assertFalse(resin.ctb_key_status(model)['available'])
        path.write_bytes(b'short')
        with self.assertRaises(ValueError):
            resin.set_ctb_key('mars5-ultra', path)
        with self.assertRaises(ValueError):
            resin.output_format('elegoo-mars-5', 'ctb')

    def test_dual_format_round_trip(self):
        models = {model for model, spec in resin.MACHINES.items() if spec.get('dual_format')}
        self.assertEqual(models, {'mars5-ultra', 'saturn4-ultra12k', 'saturn4-ultra16k',
                                  'elegoo-saturn-3', 'elegoo-saturn-3-ultra', 'elegoo-mars-4-ultra'})
        engine = engine_path()
        self.enterContext(patch.object(resin, 'APP', engine.parent))
        source = self.folder / 'sample.stl'
        export_stl([primitive('cube', [3, 3, .1])], source)
        for model in sorted(models):
            self.assertEqual(resin.output_format(model), 'goo')
            for fmt in ('goo', 'ctb'):
                with self.subTest(model=model, fmt=fmt):
                    if fmt == 'ctb':
                        key = self.folder / (model + '.key')
                        key.write_bytes(os.urandom(32))
                        resin.set_ctb_key(model, key)
                    output = self.folder / (model + '.' + fmt)
                    resin.run_job(['slice', source, output, '--printer', model, '--layer', '.05'], lambda _: None)
                    resin.run_job(['verify-print', output, '--printer', model], lambda _: None)
                    preview = LayerPreview(engine, output, 'check', lambda _: None, model=model)
                    self.assertEqual(len(json.loads(preview.command(fmt + '-info'))), 2)
                    geometry = json.loads(preview.command('layer-geometry'))
                    self.assertEqual([geometry['width'], geometry['height']], resin.MACHINES[model]['pixels'])
                    self.assertTrue(preview.command(fmt + '-layer', '0').startswith(b'\x89PNG'))
