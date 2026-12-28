import tempfile
import subprocess
import unittest
from pathlib import Path
from pausio.studio_library import SessionStudio
from pausio.sound_monitor import monitor
from pausio.media import probe
from pausio.media_library import LibraryError

class MonitorTest(unittest.TestCase):
    def test_scoped_dry_video_and_placed_audio(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        studio = SessionStudio(root / 'lib')
        self.addCleanup(studio.close)
        scope = dict(session='shoot', variant='demo')
        studio.mutate('create', dict(session='shoot', title='Demo'))
        studio.mutate('variant', scope)
        def upload(name, source, role=None):
            path = root / name
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i',source,str(path)],check=True,timeout=20)
            with path.open('rb') as stream:
                return studio.import_stream('shoot', name, stream, path.stat().st_size, role=role)
        asset = upload('take.mp4','color=s=240x320:d=3')['asset_id']
        studio.mutate('command', dict(scope, type='clip.add', revision=0,
                                      payload=dict(asset_id=asset,start_ms=0,end_ms=3000)))
        sound = upload('effect.wav','sine=frequency=880:duration=1','sfx')
        clip = dict(id='b'*32, asset_sha256=sound['sha256'], filename=sound['filename'],
                    start_ms=500, duration_ms=700, gain_db=-6, bus='sfx')
        studio.mutate('command', dict(scope, type='audio.add', revision=1, payload=dict(clip=clip)))
        before = studio.project(**scope)
        req = dict(scope, revision=2)
        for args in [dict(req,revision=1),dict(req,clip_id='a'*32),dict(req,path='take.mp4')]:
            with self.assertRaises(LibraryError):
                monitor(studio,args)
        data, mime = monitor(studio,req)
        self.assertEqual(mime,'video/mp4')
        video = root / 'monitor.mp4'
        video.write_bytes(data)
        self.assertFalse(probe(video).has_audio)
        data, mime = monitor(studio,dict(req,clip_id=clip['id']))
        self.assertEqual(mime,'audio/wav')
        self.assertTrue(data.startswith(b'RIFF'))
        self.assertEqual(studio.project(**scope),before)
        key = studio.state(**scope)["project"]["monitor_key"]
        studio.mutate("command", dict(scope, type="audio.clip.mix", revision=2,
                                      payload=dict(clip_id=clip["id"], gain_db=-12, muted=True)))
        self.assertEqual(studio.state(**scope)["project"]["monitor_key"], key)
        with self.assertRaises(LibraryError):
            monitor(studio, req)
        studio.mutate("command", dict(scope, type="clip.speed.set", revision=3,
                                      payload=dict(clip_id=studio.state(**scope)["project"]["clips"][0]["clip_id"],
                                                   speed_pct=125)))
        self.assertNotEqual(studio.state(**scope)["project"]["monitor_key"], key)
