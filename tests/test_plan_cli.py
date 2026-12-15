"""Offline integration tests for plan drafting, replay and the standard run handoff."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from aha3d import cli, plan


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'configs/plan.example.json'


class PlanCliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.out = self.folder / 'preview'
        self.photo = self.folder / 'floor plan.jpg'
        self.photo.touch()
        self.source = json.loads(EXAMPLE.read_text())

    def invoke(self, *args, status=0):
        stdout, stderr = StringIO(), StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            result = cli.main([str(a) for a in args])
        self.assertEqual(result, status, stderr.getvalue())
        return stderr.getvalue() if status else json.loads(stdout.getvalue())

    def test_offline_replay_and_distinct_destination(self):
        with patch('aha3d.plan.subprocess.run', side_effect=AssertionError('unexpected process')):
            result = self.invoke('plan', '--plan', EXAMPLE, '--out', self.out)
            self.assertEqual(result['geometry']['rooms'], 2)
            self.assertFalse(result['geometry']['calibrated'])
            self.assertEqual(Path(result['geometry']['scene']).read_bytes()[:4], b'glTF')
            self.assertEqual(json.loads(Path(result['plan']).read_text()), self.source)
            err = self.invoke('plan', '--plan', EXAMPLE, '--out', self.out, status=1)
            self.assertIn('new output directory', err)

    def test_dry_run_spends_nothing(self):
        with patch('aha3d.plan.subprocess.run', side_effect=AssertionError('unexpected process')):
            r = self.invoke('plan', '--image', self.photo, '--video', self.photo, '--dry-run', '--out', self.out)
            self.assertTrue(r['sample_video'])
            self.assertFalse(self.out.exists())
            self.invoke('plan', '--plan', EXAMPLE, '--image', self.photo, '--out', self.out, status=1)
            self.invoke('plan', '--out', self.out, status=1)

    def test_model_handoff_and_offline_replay_match(self):
        def fake_codex(cmd, **kwargs):
            self.assertEqual(cmd[:2], ['codex', 'exec'])
            self.assertEqual(cmd[cmd.index('--sandbox') + 1], 'read-only')
            self.assertEqual(cmd[cmd.index('--image') + 1], str(self.photo.resolve()))
            self.assertEqual(cmd[cmd.index('--model') + 1], 'test-model')
            self.assertEqual(json.loads(Path(cmd[cmd.index('--output-schema')+1]).read_text()), plan.PLAN_SCHEMA)
            Path(cmd[cmd.index('--output-last-message')+1]).write_text(json.dumps(self.source))
        with patch('aha3d.plan.subprocess.run', side_effect=fake_codex) as run:
            live = self.invoke('plan', '--image', self.photo, '--model', 'test-model', '--out', self.out)
            replay = self.invoke('plan', '--plan', live['plan'], '--out', self.folder / 'replay')
            run.assert_called_once()
        self.assertEqual(Path(live['geometry']['scene']).read_bytes(), Path(replay['geometry']['scene']).read_bytes())

    def test_invalid_ai_geometry_retained_for_repair(self):
        self.source['walls'][0]['openings'][0]['offset'] = 12
        with patch('aha3d.plan._extract', return_value=self.source):
            err = self.invoke('plan', '--image', self.photo, '--out', self.out, status=1)
        self.assertIn('walls[0]', err)
        self.assertTrue((self.out / 'plan.json').is_file())
        self.assertFalse((self.out / 'geometry').exists())

    def test_reject_unknown_keys_and_bad_values_before_writing(self):
        path = self.folder / 'bad.json'
        for values in [dict(height=True), dict(units='cm'), dict(command='ignored'), dict(walls=[]),
                       dict(height=float('nan')), dict(rooms=[{}]), dict(height=-1)]:
            with self.subTest(values=values):
                path.write_text(json.dumps(dict(self.source, **values)))
                self.invoke('plan', '--plan', path, '--out', self.out, status=1)
                self.assertFalse(self.out.exists())

    def test_run_preserves_existing_settings_and_drops_free_text(self):
        runtime = self.folder / 'machine.json'
        runtime.write_text(json.dumps(dict(schema_version=1, python=sys.executable, blender='blender')))
        base = json.loads((ROOT / 'configs/run.example.json').read_text())
        base['geometry']['task_instructions'] = 'Keep the sofa'
        config = self.folder / 'run.json'
        config.write_text(json.dumps(base))
        cmd = ['run', '--config', config, '--runtime', runtime, '--dry-run', '--gpus', 'cpu']
        plain = self.invoke(*cmd)
        enhanced = self.invoke(*cmd, '--floor-plan', EXAMPLE)
        geometry = enhanced['pipeline_config']['geometry']
        self.assertEqual(geometry['task_instructions'], 'Keep the sofa')
        reference = geometry.pop('floor_plan_reference')
        self.assertIn('"offset":0.8', reference)
        self.assertNotIn('Living room', reference)
        self.assertEqual(plain, enhanced)
        # The binding must be identical for a later appearance-only resume.
        resumed = self.invoke(*cmd, '--floor-plan', EXAMPLE, '--stage', 'appearance')
        self.assertEqual(resumed['pipeline_config']['geometry']['floor_plan_reference'], reference)
        base['geometry']['shell_stage'] = None
        config.write_text(json.dumps(base))
        direct = self.invoke(*cmd, '--floor-plan', EXAMPLE)['pipeline_config']['geometry']
        self.assertEqual(direct['task_instructions'], 'Keep the sofa\n\n' + reference)

    def test_video_sampling_with_ffmpeg(self):
        import shutil
        import subprocess

        if not (shutil.which('ffmpeg') and shutil.which('ffprobe')):
            self.skipTest('Video input requires FFmpeg and ffprobe')
        video = self.folder / 'room.mp4'
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                        'testsrc2=size=320x240:duration=3:rate=8', '-c:v', 'mpeg4', str(video)], check=True)

        def inspect_images(images, model):
            self.assertEqual(images[0], self.photo.resolve())
            self.assertEqual(len({path.read_bytes() for path in images[1:]}), 4)
            return self.source

        with patch('aha3d.plan._extract', side_effect=inspect_images) as extract:
            self.invoke('plan', '--image', self.photo, '--video', video, '--out', self.out)
            extract.assert_called_once()

    def test_shell_prompt_gets_reference_before_validation(self):
        from importlib.util import find_spec
        from types import SimpleNamespace

        if not (find_spec('numpy') and find_spec('PIL')):
            self.skipTest('Upstream shell fitting uses NumPy and Pillow')
        from aha3d.video_input import geometry_review_pages, shell_fit, shell_overview

        cfg = dict(shell_stage={'enabled': True}, runtime={'python': sys.executable})
        plan.attach_reference(cfg, EXAMPLE)
        stage = SimpleNamespace(out=self.folder, ask=None, config=cfg, data=SimpleNamespace(binding={}, frames=[]))

        # Intercept the upstream model boundary. Keep the actual shell prompt construction.
        with (patch.object(shell_fit, 'draft_layout', return_value=dict(walls=[], levels=[], corner_candidates=[])),
              patch.object(shell_fit.review_context, 'source_summary', return_value={}),
              patch.object(shell_overview, 'render', return_value='overview.png'),
              patch.object(geometry_review_pages, 'with_view_requests', side_effect=StopIteration) as ask):
            with self.assertRaises(StopIteration):
                shell_fit.prepare(stage, {'selected': []}, {}, {}, {})
        self.assertIn(cfg['floor_plan_reference'], ask.call_args.args[2])
