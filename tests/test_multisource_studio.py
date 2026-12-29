"""Pure v11 replay and real HTTP/FFmpeg session-workbench tests."""
from __future__ import annotations
import copy
import hashlib
import http.client
import io
import json
from pathlib import Path
import shutil
import sqlite3
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode, quote

from pausio.media_library import MediaLibrary, LibraryError
from pausio.project_commands import (ProjectTape, ProjectFormatError, MULTI_SOURCE_MEDIA, default_multi_audio,
                                     multi_output_clips)
from pausio.studio import StudioWorkspace, create_server
from pausio.media import probe


def clip(source, ident, start=0, end=500):
    return {"clip_id": ident*32, "source": source, "start_ms": start, "end_ms": end}


class MultiSourceCommands(unittest.TestCase):
    def test_roundtrip_reorder_repeat_and_history(self):
        a={"sha256":"a"*64,"filename":"a.mp4","duration_ms":2000,"has_audio":True}
        b={"sha256":"b"*64,"filename":"b.mp4","duration_ms":2000,"has_audio":False}
        p=ProjectTape(MULTI_SOURCE_MEDIA).append("clip.add",clip(a,"1",1000,1500)).append("clip.add",clip(b,"2")).append("clip.add",clip(a,"3"))
        p=p.append("clip.move",{"clip_id":"3"*32,"index":0}).append("timeline.approve",{})
        self.assertTrue(p.view.approved)
        self.assertEqual([x["source"]["sha256"] for x in multi_output_clips(p)], [a["sha256"],a["sha256"],b["sha256"]])
        self.assertEqual([x["output_start_ms"] for x in multi_output_clips(p)],[0,500,1000])
        restored=ProjectTape.from_dict(p.as_dict());self.assertEqual(restored.as_dict(),p.as_dict())
        q=p.undo();self.assertFalse(q.view.approved);self.assertEqual(q.redo().view,p.view)
        branch=q.append("clip.trim",{"clip_id":"3"*32,"start_ms":100,"end_ms":400});self.assertFalse(branch.can_redo)
        self.assertFalse(branch.view.approved); self.assertGreater(branch.revision,p.revision)
        with self.assertRaises(ProjectFormatError):p.append("clip.trim",{"clip_id":"3"*32,"start_ms":False,"end_ms":900})
        with self.assertRaises(ProjectFormatError):p.append("segment.remove",{"segment_id":"3"*32})
        with self.assertRaises(ProjectFormatError):p.edit_plan('x')
        bad=q.as_dict();bad['commands'][-1]['type']='unknown'
        with self.assertRaises(ProjectFormatError):ProjectTape.from_dict(bad)
        bad=p.as_dict();bad['schema_version']=10
        with self.assertRaises(ProjectFormatError):ProjectTape.from_dict(bad)
        with self.assertRaises(ProjectFormatError):ProjectTape(a).append('clip.add',clip(a,'1'))

    def test_replace_replay_and_inactive_history_validation(self):
        a={"sha256":"a"*64,"filename":"a.mp4","duration_ms":2000,"has_audio":True}
        b={"sha256":"b"*64,"filename":"b.mp4","duration_ms":2000,"has_audio":True}
        p=ProjectTape(MULTI_SOURCE_MEDIA).append("clip.add",clip(a,"1")).append("timeline.approve",{})
        q=p.append("clip.replace",{"clips":[clip(b,"2"),clip(a,"3",600,900)]})
        self.assertFalse(q.view.approved)
        self.assertEqual(q.undo().view,p.view)
        self.assertEqual(ProjectTape.from_dict(q.undo().as_dict()).redo().view,q.view)
        with self.assertRaises(ProjectFormatError):
            p.append("clip.replace",{"clips":[clip(b,"1")]})
        with self.assertRaises(ProjectFormatError):
            p.append("clip.replace",{"clips":[clip(b,"2",0,2500)]})
        bad=q.undo().as_dict()
        bad["commands"][-1]["payload"]["clips"][1]["source"]["duration_ms"]=999
        with self.assertRaises(ProjectFormatError):
            ProjectTape.from_dict(bad)

    def test_pause_split_and_source_captions_follow_clip_order(self):
        from pausio.project_commands import multi_output_captions
        a={"sha256":"a"*64,"filename":"a.mp4","duration_ms":5000,"has_audio":True}
        b={**a,"sha256":"b"*64,"filename":"b.mp4"}
        p=ProjectTape(MULTI_SOURCE_MEDIA).append("clip.add",clip(a,"1",0,5000)).append("clip.add",clip(b,"2",100,900))
        p=p.append("clip.audio.gain",{"clip_id":"1"*32,"gain_db":-4})
        p=p.append("caption.sources.set",{"style":"social","sources":[{"sha256":a["sha256"],"cues":[
            {"id":"a"*32,"start_ms":300,"end_ms":800,"text":"Prima"},
            {"id":"b"*32,"start_ms":3200,"end_ms":3800,"text":"Dopo"}]}]})
        p=p.append("timeline.approve",{})
        parts=[{"clip_id":"3"*32,"start_ms":0,"end_ms":1200},{"clip_id":"4"*32,"start_ms":2800,"end_ms":5000}]
        q=p.append("clip.split",{"clip_id":"1"*32,"parts":parts})
        self.assertFalse(q.view.approved)
        self.assertEqual([c.get("gain_db") for c in q.view.clips[:2]],[-4,-4])
        self.assertEqual([(c["start_ms"],c["text"]) for c in multi_output_captions(q)],[(300,"Prima"),(1600,"Dopo")])
        r=q.append("clip.move",{"clip_id":"4"*32,"index":0})
        self.assertEqual([(c["start_ms"],c["text"]) for c in multi_output_captions(r)],[(400,"Dopo"),(2500,"Prima")])
        self.assertEqual(q.undo().view,p.view)
        self.assertEqual(ProjectTape.from_dict(q.as_dict()).view,q.view)
        repeat=r.append("clip.add",clip(a,"5",300,800))
        self.assertEqual([x["text"] for x in multi_output_captions(repeat)],["Dopo","Prima","Prima"])
        corrected=repeat.append("caption.correct",{"caption_id":"a"*32,"text":"Corretto"})
        self.assertEqual([x["text"] for x in multi_output_captions(corrected)],["Dopo","Corretto","Corretto"])
        self.assertEqual(corrected.undo().view,repeat.view)
        for invalid in [[],[{**parts[0],"end_ms":6000}],[parts[0],{**parts[1],"start_ms":1000}],[{**parts[0],"clip_id":"1"*32}]]:
            with self.assertRaises(ProjectFormatError):
                p.append("clip.split",{"clip_id":"1"*32,"parts":invalid})
        with self.assertRaises(ProjectFormatError):
            p.append("caption.retime",{"caption_id":"a"*32,"start_ms":300,"end_ms":3500})

    def test_visual_fx_suggestions_multi_source_deterministic(self):
        from pausio.visual_fx_auto import propose_montage_visual_fx
        a={"sha256":"a"*64,"filename":"a.mp4","duration_ms":10000,"has_audio":True}
        b={**a,"sha256":"b"*64}
        p=ProjectTape(MULTI_SOURCE_MEDIA)
        for source,i,start,end in [(a,"1",4000,9000),(b,"2",0,5000),(a,"3",0,4000)]:
            p=p.append("clip.add",{"clip_id":i*32,"source":source,"start_ms":start,"end_ms":end})
        result=propose_montage_visual_fx(p,"dinamico")
        self.assertEqual(result,propose_montage_visual_fx(p,"dinamico"))
        self.assertEqual(result["base_revision"],p.revision)
        self.assertFalse(p.view.video_fx)
        self.assertTrue(result["candidates"])
        q=p
        for c in result["candidates"]:
            fx=c["command"]["payload"]["effect"]
            target=next(c for c in p.view.clips if c["clip_id"]==fx["segment_id"])
            self.assertLessEqual(target["start_ms"],fx["start_ms"])
            self.assertLessEqual(fx["end_ms"],target["end_ms"])
            q=q.append(c["command"]["type"],c["command"]["payload"])
        self.assertEqual(len(q.view.video_fx),len(result["candidates"]))
        self.assertFalse(propose_montage_visual_fx(q,"dinamico")["candidates"])

    def test_audio_events_and_history(self):
        a={"sha256":"a"*64,"filename":"a.mp4","duration_ms":2000,"has_audio":True}
        silent={**a,"sha256":"b"*64,"has_audio":False}
        p=ProjectTape(MULTI_SOURCE_MEDIA).append("clip.add",clip(a,"1")).append("timeline.approve",{})
        self.assertEqual(p.view.multi_audio,default_multi_audio())
        cfg={**default_multi_audio(),"enabled":True,"denoise":"light"}
        q=p.append("audio.master.configure",cfg)
        self.assertFalse(q.view.approved)
        self.assertEqual(q.undo().view,p.view)
        g=q.append("clip.audio.gain",{"clip_id":"1"*32,"gain_db":-3})
        self.assertEqual(g.view.clips[0]["gain_db"],-3)
        self.assertEqual(ProjectTape.from_dict(g.as_dict()).view,g.view)
        self.assertEqual(g.undo().redo().view,g.view)
        self.assertEqual(g.append("clip.trim",{"clip_id":"1"*32,"start_ms":10,"end_ms":600}).view.clips[0]["gain_db"],-3)
        self.assertNotIn("gain_db",g.append("clip.replace",{"clips":[clip(a,"2")]}).view.clips[0])
        for bad in [{"target_lufs":-4},{"enabled":1},{"denoise":"custom"},{"true_peak_tenths":-1},{"x":True}]:
            with self.assertRaises(ProjectFormatError):
                q.append("audio.master.configure",{**cfg,**bad})
        for bad in [True,12.5,13,-19]:
            with self.assertRaises(ProjectFormatError):
                q.append("clip.audio.gain",{"clip_id":"1"*32,"gain_db":bad})
        with self.assertRaises(ProjectFormatError):
            q.append("clip.add",clip(silent,"2")).append("clip.audio.gain",{"clip_id":"2"*32,"gain_db":2})
        bad=g.undo().as_dict();bad["commands"][-1]["payload"]["gain_db"]=100
        with self.assertRaises(ProjectFormatError):
            ProjectTape.from_dict(bad)


def fixtures(folder):
    a=folder/'first.mp4';b=folder/'second.mp4'
    subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=red:s=240x320:r=30:d=2,drawbox=x=0:y=0:w=iw:h=ih:color=yellow:t=fill:enable=gte(t\\,1)',
                    '-f','lavfi','-i','sine=frequency=440:sample_rate=44100:duration=2','-c:v','libx264','-threads','1','-pix_fmt','yuv420p','-c:a','aac','-shortest',str(a)],check=True,timeout=30)
    subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=blue:s=320x240:r=24:d=2','-c:v','libx264','-threads','1','-pix_fmt','yuv420p',str(b)],check=True,timeout=30)
    return a,b


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg required')
class MultiSourceHTTP(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name);self.lib=self.root/'library'
        self.a,self.b=fixtures(self.root);self.workspace=StudioWorkspace();self.server=create_server(port=0,workspace=self.workspace,library_directory=self.lib)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.host=f'127.0.0.1:{self.server.server_port}'
    def tearDown(self):
        if self.server.library_studio.worker:self.server.library_studio.worker.join(timeout=30)
        self.server.shutdown();self.server.server_close();self.thread.join(timeout=2);self.workspace.close();self.temp.cleanup()
    def req(self, method, path, body=None, headers=None):
        conn=http.client.HTTPConnection(self.host,timeout=20)
        headers={'X-Pausio-Client':'studio',**(headers or {})}
        if isinstance(body,dict):body=json.dumps(body).encode();headers['Content-Type']='application/json'
        try:
            conn.request(method,path,body=body,headers=headers);response=conn.getresponse();raw=response.read()
            return response.status,raw,dict(response.getheaders())
        finally:conn.close()
    def post(self, action, body, expected=200):
        status,raw,_=self.req('POST','/api/library/'+action,body);self.assertEqual(status,expected,raw.decode(errors='replace'));return json.loads(raw)
    def state(self,variant='angle-a'):
        q=urlencode({'session':'shoot','variant':variant});status,raw,_=self.req('GET','/api/library/state?'+q);self.assertEqual(status,200,raw);return json.loads(raw)
    def upload(self,path):
        status,raw,_=self.req('POST','/api/library/upload',path.read_bytes(),{'Content-Type':'application/octet-stream','X-Pausio-Session':'shoot','X-Filename':quote(path.name)});self.assertEqual(status,200,raw);return json.loads(raw)['asset_id']
    def command(self,p,kind,payload,expected=200):
        return self.post('command',{'session':'shoot','variant':'angle-a','revision':p['revision'],'type':kind,'payload':payload},expected)
    def wait_job(self):
        deadline=time.monotonic()+45
        while time.monotonic()<deadline:
            state=self.state();job=state['job']
            if job['status']!='running':self.assertEqual(job['status'],'done',job);return state
            time.sleep(.15)
        self.fail('job did not finish')
    def test_word_alignment_ui_mcp_parity_and_text_consent(self):
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool
        from pausio.domain import Interval
        self.post("create",{"session":"shoot","title":"Shoot"})
        self.post("variant",{"session":"shoot","variant":"angle-a"})
        asset=self.upload(self.a)
        duration=self.state()["takes"][0]["metadata"]["duration_ms"]
        words=[{"start_ms":100,"end_ms":350,"text":"Prima"},
               {"start_ms":1500,"end_ms":1800,"text":"Dopo."}]
        transcript={"schema_version":1,"source_duration_ms":duration,"provider":"pausio-local",
                    "backend":"mlx-whisper","model":"mlx-community/whisper-large-v3-turbo",
                    "language":"it","text":"Prima Dopo.",
                    "segments":[{"start_ms":100,"end_ms":1800,"text":"Prima Dopo.","words":words}],
                    "word_timestamps_available":True,"warnings":[]}
        with (patch("pausio.media_library._check_local_runtime"),
              patch("pausio.media_library._local_model_directory",return_value=self.root/"snapshot"),
              patch("pausio.media_library.transcribe_video_local",return_value=transcript)):
            with MediaLibrary(self.lib) as lib:
                record=lib.prepare_transcript("shoot",asset)
        project=self.command(self.state()["project"],"clip.add",
                             {"asset_id":asset,"start_ms":0,"end_ms":duration})["project"]
        clip_id=project["clips"][0]["clip_id"]
        args=dict(variant="angle-a",revision=project["revision"],clip_id=clip_id,preset="compare")
        client=StudioClient(self.server.server_port)
        def grant(text):
            body=dict(session="shoot",assets=[asset],text=text,prepare=True,variant="angle-a",edit=True)
            self.assertEqual(self.req("POST","/api/library/grant-session",body,
                                      {"Origin":"http://"+self.host})[0],200)
            return call_tool("pausio_list_sessions",{},client)["sessions"][0]["scope"]
        scope=grant(False)
        evidence=dict(scope=scope,asset_id=asset,include_transcript=True)
        with self.assertRaises(MCPToolError):
            call_tool("pausio_get_take_evidence",evidence,client)
        self.assertIsNone(call_tool("pausio_get_take_evidence",{**evidence,"include_transcript":False},client)["transcript"])
        # The protection runs locally even without permission to observe text.
        with patch("pausio.speech_trials.voice_gaps",return_value=[Interval(250,1650)]):
            self.post("job",dict(session="shoot",kind="pause-analysis",**args),202)
            ui=self.wait_job()["job"]["pause_proposal"]
            call_tool("pausio_analyze_montage_pauses",dict(scope=scope,**args),client)
            self.wait_job()
            remote=call_tool("pausio_get_montage_job",dict(scope=scope,variant="angle-a"),client)["job"]["pause_proposal"]
        self.assertEqual(remote["alignment"],ui["alignment"])
        self.assertEqual(remote["alignment"]["asr_words"],2)
        self.assertNotIn("Prima",json.dumps(remote))
        self.assertEqual(remote["trials"][2]["removed_ms"],ui["trials"][2]["removed_ms"])
        self.assertGreater(remote["trials"][2]["removed_ms"],0)
        self.assertEqual([(x["start_ms"],x["end_ms"]) for x in remote["trials"][2]["parts"]],
                         [(x["start_ms"],x["end_ms"]) for x in ui["trials"][2]["parts"]])
        self.assertEqual(self.state()["project"]["revision"],project["revision"])
        scope=grant(True)
        remote=call_tool("pausio_get_take_evidence",dict(scope=scope,asset_id=asset,include_transcript=True),client)
        self.assertEqual(remote["transcript"]["data"]["segments"][0]["words"],words)
        self.assertEqual(remote["transcript"]["data"]["alignment"]["mode"],"word")
        obs=self.req("GET","/api/library/observation?"+urlencode({"session":"shoot","asset":asset,
                            "kind":"transcript","cache_key":record["cache_key"]}))
        self.assertEqual(obs[0],200)
        self.assertEqual(json.loads(obs[1])["segments"],remote["transcript"]["data"]["segments"])

    def test_silero_disagreement_evidence_is_identical_in_ui_mcp(self):
        from pausio.local_mcp import StudioClient, call_tool
        self.post("create",{"session":"shoot","title":"Shoot"})
        self.post("variant",{"session":"shoot","variant":"angle-a"})
        asset=self.upload(self.a)
        duration=self.state()["takes"][0]["metadata"]["duration_ms"]
        words=[dict(start_ms=100,end_ms=1000,text="Prima"),
               dict(start_ms=1000,end_ms=1900,text="Dopo.")]
        transcript=dict(schema_version=1,source_duration_ms=duration,provider="pausio-local",
                        backend="mlx-whisper",model="mlx-community/whisper-large-v3-turbo",
                        language="it",text="Prima Dopo.",
                        segments=[dict(start_ms=100,end_ms=1900,text="Prima Dopo.",words=words)],
                        word_timestamps_available=True,warnings=[])
        with (patch("pausio.media_library._check_local_runtime"),
              patch("pausio.media_library._local_model_directory",return_value=self.root/"snapshot"),
              patch("pausio.media_library.transcribe_video_local",return_value=transcript)):
            with MediaLibrary(self.lib) as lib:
                lib.prepare_transcript("shoot",asset)
        project=self.command(self.state()["project"],"clip.add",
                             {"asset_id":asset,"start_ms":0,"end_ms":duration})["project"]
        client=StudioClient(self.server.server_port)
        body=dict(session="shoot",assets=[asset],text=False,prepare=True,variant="angle-a",edit=True)
        self.assertEqual(self.req("POST","/api/library/grant-session",body,
                                  {"Origin":"http://"+self.host})[0],200)
        scope=call_tool("pausio_list_sessions",{},client)["sessions"][0]["scope"]
        args=dict(variant="angle-a",revision=project["revision"],clip_id=project["clips"][0]["clip_id"],
                  preset="compare",engine="silero",level=50)
        scores=[0.1 if 20<=i<43 else 0.9 for i in range(duration//32)]
        with patch("pausio.speech_trials.silero_scores",return_value=scores):
            self.post("job",dict(session="shoot",kind="pause-analysis",**args),202)
            ui=self.wait_job()["job"]["pause_proposal"]
            call_tool("pausio_analyze_montage_pauses",dict(scope=scope,**args),client)
            self.wait_job()
            remote=call_tool("pausio_get_montage_job",dict(scope=scope,variant="angle-a"),client)["job"]["pause_proposal"]
            self.assertEqual(remote["reconciliation"],ui["reconciliation"])
            self.assertEqual(remote["reconciliation"]["review_count"],1)
            self.assertEqual(remote["reconciliation"]["review_ms"],320)
            self.assertTrue(all(x["removed_ms"]==0 for x in remote["trials"]))
            self.assertNotIn("Prima",json.dumps(remote))
            self.assertEqual(self.state()["project"]["revision"],project["revision"])
            call_tool("pausio_analyze_montage_pauses",dict(scope=scope,variant="angle-a",
                      revision=project["revision"],assets=[asset]),client)
            self.wait_job()
            take_report=call_tool("pausio_get_montage_job",dict(scope=scope,variant="angle-a"),client)["job"]["benchmark"]["takes"][0]
            rows=take_report["results"]
            self.assertEqual(len(rows),7)
            self.assertEqual(rows[5]["reconciliation"],remote["reconciliation"])
            ev=take_report["evidence"]
            self.assertTrue(ev["review_only"])
            self.assertIn("dynamic_range_db",ev["energy"])
            self.assertIn("anomalies",ev)
            self.assertIn("candidates",ev)

    def test_native_pause_review_and_caption_render(self):
        from pausio.media import ffmpeg_has_filter
        self.post("create",{"session":"shoot","title":"Shoot"})
        self.post("variant",{"session":"shoot","variant":"angle-a"})
        source=self.root/"silence.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=black:s=240x320:r=30:d=5",
            "-f","lavfi","-i","aevalsrc=if(between(t\\,1.5\\,3.3)\\,0\\,0.2*sin(2*PI*440*t)):s=48000:d=5",
            "-c:v","libx264","-threads","1","-c:a","aac","-shortest",str(source)],check=True,timeout=30)
        a=self.upload(source)
        duration=next(t["metadata"]["duration_ms"] for t in self.state()["takes"] if t["asset_id"]==a)
        p=self.command(self.state()["project"],"clip.add",{"asset_id":a,"start_ms":0,"end_ms":duration})["project"]
        p=self.command(p,"clip.audio.gain",{"clip_id":p["clips"][0]["clip_id"],"gain_db":-3})["project"]
        request={"kind":"pause-analysis","session":"shoot","variant":"angle-a","revision":p["revision"],"clip_id":p["clips"][0]["clip_id"]}
        self.post("job",{**request,"revision":0},409)
        self.post("job",{**request,"preset":"bad"},400)
        for preset in ("balanced","dynamic"):
            self.post("job",{**request,"preset":preset},202)
            trial=self.wait_job()["job"]["pause_proposal"]
            self.assertEqual(trial["preset"],preset)
            self.assertFalse(trial["blocked"])
            self.assertGreater(trial["removed_ms"],1200)
        self.post("job",request,202)
        state=self.wait_job()
        proposal=state["job"]["pause_proposal"]
        self.assertEqual(state["project"]["revision"],p["revision"])
        self.assertGreater(proposal["removed_ms"],1000)
        self.assertEqual(len(proposal["parts"]),2)
        p=self.command(p,"clip.split",{"clip_id":proposal["clip_id"],"parts":proposal["parts"]})["project"]
        self.assertEqual([c.get("gain_db") for c in p["clips"]],[-3,-3])
        self.assertEqual(p["duration_ms"],duration-proposal["removed_ms"])
        self.command({"revision":request["revision"]},"clip.split",{"clip_id":proposal["clip_id"],"parts":proposal["parts"]},409)
        transcript={"schema_version":1,"source_duration_ms":duration,"provider":"pausio-local",
            "backend":"mlx-whisper","model":"/private/snapshot","language":"it","text":"Prima Dopo",
            "segments":[{"start_ms":100,"end_ms":800,"text":"Prima"},{"start_ms":3200,"end_ms":4200,"text":"Dopo"}],
            "word_timestamps_available":False,"warnings":[],"source":"/private/take.mp4"}
        with (patch("pausio.media_library._check_local_runtime"),
              patch("pausio.media_library._local_model_directory",return_value=self.root/"snapshot"),
              patch("pausio.media_library.transcribe_video_local",return_value=transcript)):
            with MediaLibrary(self.lib) as lib:
                record=lib.prepare_transcript("shoot",a,language="it")
        self.command(p,"caption.sources.generate",{"style":"social","transcripts":{}},400)
        p=self.command(p,"caption.sources.generate",{"transcripts":{a:record["cache_key"]}})["project"]
        self.assertEqual(p["caption_style"], "compact_vivo")
        self.assertEqual(p["caption_count"],2)
        self.assertNotIn("/private/",json.dumps(p))
        ident=p["source_captions"][0]["cues"][0]["id"]
        p=self.command(p,"caption.correct",{"caption_id":ident,"text":"Test caption"})["project"]
        if not ffmpeg_has_filter("ass"):
            self.skipTest("libass unavailable")
        self.post("job",{"kind":"preview","session":"shoot","variant":"angle-a","revision":p["revision"]},202)
        state=self.wait_job();self.assertTrue(state["project"]["preview_ready"])
        query=urlencode({"session":"shoot","variant":"angle-a","revision":p["revision"],"kind":"preview"})
        status,raw,_=self.req("GET","/api/library/media?"+query)
        self.assertEqual(status,200)
        rendered=self.root/"captions.mp4";rendered.write_bytes(raw)
        frame=subprocess.check_output(["ffmpeg","-v","error","-ss","0.4","-i",str(rendered),"-frames:v","1","-vf","format=gray","-f","rawvideo","-"],timeout=20)
        self.assertGreater(sum(x>180 for x in frame),50,"white subtitles must be visible on a black source")
        self.assertFalse(state["project"]["approved"])
        # Motion on the first clip and a boundary dip use the same compiler,
        # including the lightweight review profile.
        before=p["clips"][0]; after=p["clips"][1]
        effect={"id":"f"*32,"segment_id":before["clip_id"],"kind":"punch",
                "start_ms":before["start_ms"],"end_ms":before["end_ms"],
                "start_scale_pct":115,"end_scale_pct":115,"anchor_x_pct":50,"anchor_y_pct":50}
        p=self.command(p,"video.transform.add",{"effect":effect})["project"]
        self.assertEqual(p["video_fx"],[effect])
        self.assertFalse(p["preview_ready"])
        self.command(p,"clip.remove",{"clip_id":before["clip_id"]},400)
        transition={"id":"d"*32,"left_segment_id":before["clip_id"],"right_segment_id":after["clip_id"],
                    "kind":"dip_black","duration_ms":300}
        # Natural pause policy protects at least 1.2 seconds in this fixture.
        p=self.command(p,"video.transition.add",{"transition":transition})["project"]
        self.assertEqual(p["video_transitions"],[transition])
        for kind in ("preview","review"):
            self.post("job",{"kind":kind,"session":"shoot","variant":"angle-a","revision":p["revision"]},202)
            state=self.wait_job();self.assertTrue(state["project"][kind+"_ready"])
        p=self.command(p,"timeline.approve",{})["project"]
        self.post("job",{"kind":"export","session":"shoot","variant":"angle-a","revision":p["revision"]},202)
        self.assertTrue(self.wait_job()["project"]["export_ready"])

    def test_montage_scene_renderer_and_history(self):
        from pausio.media import ffmpeg_has_filter
        from pausio.scene_templates import catalog
        if not ffmpeg_has_filter("ass"): self.skipTest("libass unavailable")
        self.post("create",{"session":"shoot","title":"Shoot"})
        self.post("variant",{"session":"shoot","variant":"angle-a"})
        a,b=self.upload(self.a),self.upload(self.b)
        p=self.state()["project"]
        for asset in (a,b):
            p=self.command(p,"clip.add",{"asset_id":asset,"start_ms":0,"end_ms":1000})["project"]
        fmt=next(t for t in catalog() if t["id"]=="floating_insight")
        scene={"id":"c"*32,"template":fmt["id"],"start_ms":500,"duration_ms":1000,"accent":"mint",
               "content":{f["key"]:f["default"] for f in fmt["fields"]}}
        p=self.command(p,"scene.template.add",{"scene":scene})["project"]
        self.assertEqual(p["scene_templates"],[scene])
        self.command(p,"scene.template.add",{"scene":{**scene,"id":"b"*32}},400)
        self.command(p,"clip.remove",{"clip_id":p["clips"][1]["clip_id"]},400)
        p=self.command(p,"history.undo",{})["project"];self.assertFalse(p["scene_templates"])
        p=self.command(p,"history.redo",{})["project"];self.assertEqual(p["scene_templates"],[scene])
        self.post("job",{"kind":"review","session":"shoot","variant":"angle-a","revision":p["revision"]},202)
        state=self.wait_job();self.assertTrue(state["project"]["review_ready"])
        service=self.server.library_studio
        with MediaLibrary(self.lib) as lib:
            tape=service._tape(lib,"shoot","angle-a")
            self.assertEqual(ProjectTape.from_dict(tape.as_dict()).view,tape.view)
            path=service._artifact(lib,"shoot","angle-a",tape,"review")
        # At time 0.8 the real ASS composition should differ from the original red frame.
        def frame(at):
            return subprocess.check_output(["ffmpeg","-v","error","-ss",str(at),"-i",str(path),"-frames:v","1","-pix_fmt","rgb24","-f","rawvideo","-"],timeout=20)
        before,during=frame(.2),frame(.8)
        self.assertEqual(len(before),360*640*3)
        self.assertGreater(sum(x!=y for x,y in zip(before,during)),3000)

    def test_hyperframes_ui_mcp_generation_and_scope(self):
        from contextlib import contextmanager
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool
        from pausio import hyperframes_templates as templates
        self.post("create",{"session":"shoot","title":"Shoot"})
        self.post("variant",{"session":"shoot","variant":"angle-a"})
        asset=self.upload(self.a)
        p=self.command(self.state()["project"],"clip.add",{"asset_id":asset,"start_ms":0,"end_ms":1800})["project"]
        p=self.command(p,"clip.add",{"asset_id":asset,"start_ms":0,"end_ms":1800})["project"]
        path=self.root/"graphic.png"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=blue:s=604x184","-frames:v","1","-threads","1",str(path)],check=True)
        recipe={"recipe_version":1,"template":"editorial-hook","theme":"dark",
                "duration_ms":2500,"values":{"line1":"Una idea","line2":"Da provare."}}
        @contextmanager
        def fake(r,*,cancelled):
            scene=templates.compile_scene(r)
            yield path,{"renderer":"hyperframes","renderer_version":"0.0.0",
                        "role":"image","template":scene["template"],"duration_ms":scene["duration_ms"],
                        "recipe_sha256":scene["recipe_sha256"],"placement":scene["placement"],
                        "profile":scene["profile"],"registry_revision":scene["registry_revision"],
                        "registry_components":scene["registry_components"]}
        client=StudioClient(self.server.server_port)
        def grant(upload):
            status=self.req("POST","/api/library/grant-session",{"session":"shoot","variant":"angle-a",
                "assets":[asset],"edit":True,"text":True,"prepare":True,"composition":True,"asset_upload":upload},
                {"Origin":"http://"+self.host})[0]
            self.assertEqual(status,200)
            return call_tool("pausio_list_sessions",{},client)["sessions"][0]["scope"]
        args={"variant":"angle-a","revision":p["revision"],"start_ms":100,"recipe":recipe}
        with patch("pausio.hyperframes_render.availability",return_value={"available":True,"version":"0.0.0"}), patch("pausio.hyperframes_render.render_asset",side_effect=fake):
            scope=grant(False)
            with self.assertRaises(MCPToolError):
                call_tool("pausio_generate_hyperframes_asset",{"scope":scope,**args},client)
            self.post("job",{"kind":"hyperframes","session":"shoot",**args,"revision":p["revision"]+1},409)
            self.post("job",{"kind":"hyperframes","session":"shoot",**args},202)
            ui=self.wait_job()["job"]["hyperframes"]
            scope=grant(True)
            projection=call_tool("pausio_get_montage",{"scope":scope,"variant":"angle-a"},client)
            self.assertEqual(projection["hyperframes"],self.state()["project"]["hyperframes"])
            call_tool("pausio_generate_hyperframes_asset",{"scope":scope,**args},client)
            self.wait_job()
            remote=call_tool("pausio_get_montage_job",{"scope":scope,"variant":"angle-a"},client)["job"]["hyperframes"]
            self.assertEqual(remote["asset"],ui["asset"])
            self.assertEqual(remote["recipe_sha256"],ui["recipe_sha256"])
            self.assertEqual(projection["hyperframes"]["registry_revision"],templates.registry.REVISION)
            for field in ("profile","registry_revision","registry_components"):
                self.assertEqual(remote[field],ui[field])
            self.assertEqual(remote["registry_components"],["titlecard-calm"])
            self.assertFalse(remote["placed"])
            self.assertEqual(self.state()["project"]["revision"],p["revision"])
            self.assertEqual(self.state()["project"]["image_overlays"],[])
            result=call_tool("pausio_validate_montage_edits",{"scope":scope,"variant":"angle-a","revision":p["revision"],"commands":[remote["command"]]},client)
            self.assertTrue(result["ok"],result)
            # A render completed after revocation must not publish a new asset,
            # even if the native adapter returns a successfully rendered file.
            started=threading.Event(); release=threading.Event()
            path2=self.root/"revoked.png"
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=red:s=604x184","-frames:v","1","-threads","1",str(path2)],check=True)
            @contextmanager
            def delayed(r,*,cancelled):
                started.set()
                if not release.wait(5): raise RuntimeError("test timed out")
                scene=templates.compile_scene(r)
                yield path2,{"renderer":"hyperframes","renderer_version":"0.0.0","role":"image",
                    "template":scene["template"],"duration_ms":scene["duration_ms"],
                    "recipe_sha256":scene["recipe_sha256"],"placement":scene["placement"]}
            with patch("pausio.hyperframes_render.render_asset",side_effect=delayed):
                call_tool("pausio_generate_hyperframes_asset",{"scope":scope,**args},client)
                try:
                    self.assertTrue(started.wait(5))
                    self.assertEqual(self.req("POST","/api/library/revoke-session",{},{"Origin":"http://"+self.host})[0],200)
                finally: release.set()
                self.server.library_studio.worker.join(timeout=10)
                state=self.state()
                self.assertEqual(state["job"]["status"],"error")
                self.assertEqual(len(state["composition_assets"]),1)
                self.assertEqual(state["project"]["revision"],p["revision"])

    def test_composition_mcp_asset_scope_render_and_roundtrip(self):
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool
        from pausio.media import select_ffmpeg_for_filter
        self.post("create", {"session":"shoot","title":"Shoot"})
        self.post("create", {"session":"other","title":"Other"})
        self.post("variant", {"session":"shoot","variant":"angle-a"})
        a,b=self.upload(self.a),self.upload(self.b)
        p=self.state()["project"]
        for asset in (a,b):
            p=self.command(p,"clip.add",{"asset_id":asset,"start_ms":0,"end_ms":1200})["project"]
        wav=self.root/"music.wav"; png=self.root/"picture.png"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=880:duration=2","-c:a","pcm_s16le",str(wav)],check=True)
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=lime:s=96x96","-frames:v","1","-threads","1",str(png)],check=True)
        origin={"Origin":"http://"+self.host}
        def upload(path,role,session="shoot",authorized=True):
            headers={"Content-Type":"application/octet-stream","X-Pausio-Session":session,"X-Filename":path.name,"X-Pausio-Role":role}
            status,raw,_=self.req("POST","/api/library/composition-upload",path.read_bytes(),{**headers,**(origin if authorized else {})})
            self.assertEqual(status,200 if authorized else 400,raw)
            return json.loads(raw)
        upload(wav,"music",authorized=False)
        ingest=upload(wav,"music"); picture=upload(png,"image")
        self.assertEqual(len(self.state()["composition_assets"]),2)
        audio={"id":"a"*32,"asset_sha256":ingest["sha256"],"filename":ingest["filename"],"start_ms":300,"duration_ms":1000,"gain_db":-10,"muted":False}
        image={"id":"b"*32,"asset_sha256":picture["sha256"],"filename":picture["filename"],"start_ms":1300,"duration_ms":500,"x_pct":50,"y_pct":50,"width_pct":50}
        graph={"id":"c"*32,"segment_id":p["clips"][1]["clip_id"],"start_ms":100,"end_ms":900,"text":"Test","kind":"stat","animation":"fade","x_pct":50,"y_pct":20,"font_size":64,"color":"#FFFFFF"}
        client=StudioClient(self.server.server_port)
        def grant(composition):
            body={"session":"shoot","variant":"angle-a","assets":[a,b],"edit":True,"text":True,"prepare":True,"composition":composition}
            self.assertEqual(self.req("POST","/api/library/grant-session",body,origin)[0],200)
            return {"scope":call_tool("pausio_list_sessions",{},client)["sessions"][0]["scope"],"variant":"angle-a"}
        commands=[{"type":"audio.add","payload":{"clip":audio}},{"type":"image.overlay.add","payload":{"image":image}},{"type":"graphic.overlay.add","payload":{"graphic":graph}}]
        scope=grant(False)
        with self.assertRaises(MCPToolError):
            call_tool("pausio_stage_montage_edits",{**scope,"revision":p["revision"],"commands":commands},client)
        self.assertEqual(call_tool("pausio_get_montage",scope,client)["composition_assets"],[])
        scope=grant(True)
        projection=call_tool("pausio_get_montage",scope,client)
        self.assertEqual(len(projection["composition_assets"]),2)
        self.assertNotIn("label", projection["composition_assets"][0])
        pending=call_tool("pausio_stage_montage_edits",{**scope,"revision":p["revision"],"commands":commands},client)
        self.assertFalse(self.state()["project"]["audio_clips"])
        self.assertEqual(self.req("POST","/api/library/apply-agent-proposal",{"session":"shoot","variant":"angle-a","proposal_id":pending["proposal_id"]},origin)[0],200)
        p=self.state()["project"]
        self.assertEqual(p["audio_clips"],[audio])
        self.assertEqual(p["image_overlays"],[image])
        self.assertEqual(p["graphic_overlays"],[graph])
        self.command(p,"audio.update",{"clip_id":audio["id"],"start_ms":0,"duration_ms":2100,"gain_db":0},400)
        p=self.command(p,"audio.mixer.configure",{"voice_gain_db":-6,"voice_muted":False,"fx_gain_db":-4,"fx_muted":False})["project"]
        p=self.command(p,"audio.master.configure",{**default_multi_audio(),"enabled":True})["project"]
        tape=self.server.library_studio.project("shoot","angle-a")
        self.assertEqual(ProjectTape.from_dict(tape).view.audio_clips,tuple(p["audio_clips"]))
        if select_ffmpeg_for_filter("ass"):
            self.post("job",{"kind":"preview","session":"shoot","variant":"angle-a","revision":p["revision"]},202)
            p=self.wait_job()["project"]
            self.assertTrue(p["preview_ready"])
            self.assertIsNotNone(p["preview_audio"]["output"]["integrated_lufs"])
            self.assertIsNotNone(p["preview_audio"]["pre_master"])
            output=next((self.lib/"assemblies"/"shoot"/"angle-a").glob("preview-*.mp4"))
            pix=subprocess.check_output(["ffmpeg","-v","error","-ss","1.5","-i",str(output),"-vf","crop=2:2:268:478,scale=1:1,format=rgb24","-frames:v","1","-f","rawvideo","-"])
            self.assertGreater(pix[1],pix[0]+50)
            self.assertGreater(pix[1],pix[2]+50)
        p=self.command(p,"image.overlay.remove",{"image_id":image["id"]})["project"]
        p=self.command(p,"history.undo",{})["project"]
        self.assertEqual(p["image_overlays"],[image])
        # An asset hash from another session is not an allowed reference.
        with MediaLibrary(self.lib) as lib:
            from pausio import composition_assets
            with self.assertRaises(LibraryError):composition_assets.get(lib,"other",ingest["sha256"])

    def test_v11_agent_import_broll_audio_and_face_parity(self):
        import base64
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool
        self.post("create", {"session":"shoot","title":"Shoot"})
        self.post("variant", {"session":"shoot","variant":"angle-a"})
        a,b=self.upload(self.a),self.upload(self.b)
        p=self.state()["project"]
        for asset in (a,b):
            p=self.command(p,"clip.add",{"asset_id":asset,"start_ms":0,"end_ms":1200})["project"]
        origin={"Origin":"http://"+self.host}
        client=StudioClient(self.server.server_port)
        def grant(upload=False):
            body={"session":"shoot","variant":"angle-a","assets":[a,b],"edit":True,"text":True,"prepare":True,"composition":True,"asset_upload":upload}
            self.assertEqual(self.req("POST","/api/library/grant-session",body,origin)[0],200)
            return {"scope":call_tool("pausio_list_sessions",{},client)["sessions"][0]["scope"],"variant":"angle-a"}
        video=self.root/"broll.mp4"; wav=self.root/"fx.wav"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=blue:s=96x96:d=1:r=30,drawbox=x=0:y=0:w=iw:h=ih:color=lime:t=fill:enable=gte(t\\,0.15)","-c:v","libx264","-pix_fmt","yuv420p",str(video)],check=True)
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=880:duration=2","-c:a","pcm_s16le",str(wav)],check=True)
        scope=grant()
        def imp(file,role,**kw):
            return call_tool("pausio_import_montage_asset",{**scope,"revision":p["revision"],"filename":file.name,"origin":"created_for_user","role":role,"data_base64":base64.b64encode(file.read_bytes()).decode(),**kw},client)
        with self.assertRaises(MCPToolError):imp(video,"video")
        scope=grant(True)
        with self.assertRaises(MCPToolError):imp(video,"video",filename="../broll.mp4")
        with self.assertRaises(MCPToolError):imp(video,"video",revision=p["revision"]-1)
        v=imp(video,"video")["asset"]; au=imp(wav,"music")["asset"]
        self.assertNotIn("label",v); self.assertEqual(v["provenance"],"created_for_user")
        self.assertEqual(self.state()["project"]["revision"],p["revision"])
        self.assertEqual(len(call_tool("pausio_get_montage",scope,client)["composition_assets"]),2)
        broll={"id":"a"*32,"asset_sha256":v["sha256"],"filename":v["filename"],"start_ms":500,"duration_ms":600,"source_start_ms":200,"full_frame":True,"x_pct":50,"y_pct":50,"width_pct":50}
        audio={"id":"b"*32,"asset_sha256":au["sha256"],"filename":au["filename"],"start_ms":500,"duration_ms":1000,"source_start_ms":700,"fade_in_ms":250,"fade_out_ms":250,"bus":"music","gain_db":-6,"muted":False}
        mix={"voice_gain_db":0,"voice_muted":True,"fx_gain_db":0,"fx_muted":False,"buses":{k:{"gain_db":0,"muted":k!="music"} for k in ("music","riser","sfx")}}
        commands=[{"type":"video.overlay.add","payload":{"video":broll}},{"type":"audio.add","payload":{"clip":audio}},{"type":"audio.mixer.configure","payload":mix}]
        def stage(commands):
            return call_tool("pausio_stage_montage_edits",{**scope,"revision":p["revision"],"commands":commands},client)
        with self.assertRaises(MCPToolError):stage([{"type":"video.overlay.add","payload":{"video":{**broll,"source_start_ms":800}}}])
        with self.assertRaises(MCPToolError):stage([{"type":"audio.add","payload":{"clip":{**audio,"fade_in_ms":900}}}])
        pending=stage(commands)
        self.assertFalse(self.state()["project"]["video_overlays"])
        self.assertEqual(self.req("POST","/api/library/apply-agent-proposal",{"session":"shoot","variant":"angle-a","proposal_id":pending["proposal_id"]},origin)[0],200)
        p=self.state()["project"]
        self.assertEqual(p["video_overlays"],[broll]);self.assertEqual(p["audio_clips"],[audio])
        self.assertEqual(ProjectTape.from_dict(self.server.library_studio.project("shoot","angle-a")).view.video_overlays,(broll,))
        self.post("job",{"kind":"preview","session":"shoot","variant":"angle-a","revision":p["revision"]},202)
        p=self.wait_job()["project"]
        self.assertTrue(p["preview_ready"])
        output=next((self.lib/"assemblies"/"shoot"/"angle-a").glob("preview-*.mp4"))
        def pixel(at):
            return subprocess.check_output(["ffmpeg","-v","error","-ss",str(at),"-i",str(output),"-vf","crop=2:2:268:478,scale=1:1,format=rgb24","-frames:v","1","-f","rawvideo","-"])
        self.assertGreater(pixel(.57)[1],pixel(.57)[2]+80)  # .2s source offset skips blue opening
        self.assertGreater(pixel(.8)[1],pixel(.8)[0]+80)
        self.assertGreater(pixel(.2)[0],pixel(.2)[1]+80)
        self.assertGreater(pixel(1.15)[0],150)
        # Compare actual decoded audio energy inside the fade and steady mix.
        from array import array
        def energy(at):
            raw=subprocess.check_output(["ffmpeg","-v","error","-ss",str(at),"-i",str(output),"-t","0.06","-vn","-ac","1","-ar","16000","-f","s16le","-"])
            samples=array("h",raw);return sum(x*x for x in samples)/max(1,len(samples))
        self.assertGreater(energy(.95),energy(.53)*4)
        self.assertGreater(energy(.95),energy(1.43)*4)
        # Face calculation is optional; the job path is shared and the candidate stays unapplied.
        with patch("pausio.face_reframe.propose_face_anchor",return_value={"status":"ready","anchor_x_pct":70,"anchor_y_pct":50}):
            call_tool("pausio_analyze_montage_face",{**scope,"revision":p["revision"],"clip_id":p["clips"][0]["clip_id"],"start_ms":0,"end_ms":1000,"zoom_pct":115},client)
            self.wait_job()
        proposal=call_tool("pausio_get_montage_job",scope,client)["job"]["face_proposal"]
        self.assertEqual(proposal["command"]["payload"]["effect"]["anchor_x_pct"],70)
        self.assertFalse(self.state()["project"]["video_fx"])
        # Edit the same asset via UI, then inspect the MCP projection and undo.
        pip={**broll,"full_frame":False,"width_pct":30}
        p=self.command(p,"video.overlay.update",{"video":pip})["project"]
        self.assertEqual(call_tool("pausio_get_montage",scope,client)["video_overlays"],[pip])
        p=self.command(p,"video.overlay.remove",{"video_id":broll["id"]})["project"]
        self.assertEqual(self.command(p,"history.undo",{})["project"]["video_overlays"],[pip])

    def test_scoped_montage_proposal_atomic_parity(self):
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool
        from pausio.montage_access import MONTAGE_EDIT_TYPES
        from pausio.project_commands import MULTI_TYPES
        self.assertEqual(MONTAGE_EDIT_TYPES, (MULTI_TYPES - {"timeline.approve"}) |
                         {"history.undo", "history.redo", "caption.sources.generate"})
        self.post("create", {"session":"shoot","title":"Shoot"})
        self.post("variant", {"session":"shoot","variant":"angle-a"})
        self.post("variant", {"session":"shoot","variant":"angle-b"})
        a,b=self.upload(self.a),self.upload(self.b)
        client=StudioClient(self.server.server_port)
        origin={"Origin":"http://"+self.host}
        def grant(**kw):
            body=dict(session="shoot", assets=[a], text=False, prepare=True, variant="angle-a",edit=True)
            self.assertEqual(self.req("POST","/api/library/grant-session",{**body,**kw},origin)[0],200)
            return call_tool("pausio_list_sessions",{},client)["sessions"][0]["scope"]
        scope=grant()
        def call(name, **args):
            return call_tool("pausio_"+name,dict(scope=scope,variant="angle-a",**args),client)
        p=call("get_montage")
        self.assertEqual(p["revision"],0)
        with self.assertRaises(MCPToolError):
            call_tool("pausio_get_montage",{"scope":scope,"variant":"angle-b"},client)
        def stage(commands,revision=0):
            return call("stage_montage_edits",revision=revision,commands=commands)
        add={"type":"clip.add","payload":{"asset_id":a,"clip_id":"1"*32,"start_ms":0,"end_ms":1000}}
        gain={"type":"clip.audio.gain","payload":{"clip_id":"1"*32,"gain_db":-3}}
        for commands in [[{**add,"payload":{**add["payload"],"asset_id":b}}],
                         [add,{"type":"timeline.approve","payload":{}}],
                         [add,{**gain,"payload":{"clip_id":"1"*32,"gain_db":900}}],
                         [add,{"type":"caption.clear","payload":{}}]]:
            with self.assertRaises(MCPToolError): stage(commands)
            self.assertEqual(self.state()["project"]["revision"],0)
            self.assertIsNone(self.state()["agent_proposal"])
        pending=stage([add,gain])
        self.assertFalse(pending["applied"])
        self.assertEqual(self.state()["project"]["clips"],[])
        self.assertEqual(len(self.state()["agent_proposal"]["commands"]),2)
        with self.assertRaises(MCPToolError): stage([add])
        review=dict(session="shoot",variant="angle-a",proposal_id=pending["proposal_id"])
        self.assertNotEqual(self.req("POST","/api/library/apply-agent-proposal",review)[0],200)
        self.assertEqual(self.req("POST","/api/library/apply-agent-proposal",review,origin)[0],200)
        p=call("get_montage")
        self.assertEqual(p["revision"],2)
        self.assertEqual(p["clips"][0]["gain_db"],-3)
        self.assertNotIn("filename",p["clips"][0]["source"])
        self.assertFalse(p["approved"])
        self.assertNotEqual(self.req("POST","/api/library/apply-agent-proposal",review,origin)[0],200)
        with self.assertRaises(MCPToolError): stage([gain],0)
        # Compare actual UI state and MCP read; draft is not final approval.
        p_ui=self.state()["project"]
        self.assertEqual(p["clips"][0]["clip_id"],p_ui["clips"][0]["clip_id"])
        with self.assertRaises(MCPToolError):
            call("prepare_montage_preview",revision=p["revision"],kind="export")
        call("prepare_montage_preview",revision=p["revision"],kind="review")
        self.assertTrue(self.wait_job()["project"]["review_ready"])
        self.assertEqual(call("get_montage_job")["job"]["status"],"done")
        # Exact edited preview, separate frame/audio consent and actual MCP content.
        params={"scope":scope,"variant":"angle-a","revision":p["revision"]}
        call("prepare_montage_preview",revision=p["revision"],kind="preview")
        self.assertTrue(self.wait_job()["project"]["preview_ready"])
        with self.assertRaises(MCPToolError):call("get_montage_frame",revision=p["revision"],at_ms=100)
        share={"session":"shoot","variant":"angle-a","revision":p["revision"],"frames":True,"audio":False}
        self.assertNotEqual(self.req("POST","/api/library/share-montage-preview",share)[0],200)
        self.assertEqual(self.req("POST","/api/library/share-montage-preview",share,origin)[0],200)
        from pausio.local_mcp import response_for
        frame=response_for({"id":1,"method":"tools/call","params":{"name":"pausio_get_montage_frame","arguments":{**params,"at_ms":100}}},client)["result"]
        self.assertFalse(frame["isError"])
        self.assertEqual(frame["content"][-1]["type"],"image")
        self.assertNotIn("frames",frame["structuredContent"])
        with self.assertRaises(MCPToolError):call("get_montage_audio",revision=p["revision"],start_ms=0,duration_ms=500)
        self.assertEqual(self.req("POST","/api/library/share-montage-preview",{**share,"audio":True},origin)[0],200)
        audio=response_for({"id":2,"method":"tools/call","params":{"name":"pausio_get_montage_audio","arguments":{**params,"start_ms":0,"duration_ms":500}}},client)["result"]
        self.assertFalse(audio["isError"])
        self.assertEqual(audio["content"][-1]["type"],"audio")
        self.assertNotIn("data_base64",audio["structuredContent"])
        self.assertEqual(call("suggest_montage_visual_fx",revision=p["revision"],preset="naturale"),
                         self.post("suggest-visual-fx",{"session":"shoot","variant":"angle-a","revision":p["revision"],"preset":"naturale"}))
        pending=stage([gain],p["revision"])
        # Another UI edit invalidates proposal instead of overwriting.
        self.command(p_ui,"clip.audio.gain",{"clip_id":"1"*32,"gain_db":-2})
        self.assertNotEqual(self.req("POST","/api/library/apply-agent-proposal",
            {**review,"proposal_id":pending["proposal_id"]},origin)[0],200)
        self.assertEqual(self.state()["project"]["clips"][0]["gain_db"],-2)
        with self.assertRaises(MCPToolError):
            call("get_montage_frame",revision=self.state()["project"]["revision"],at_ms=100)
        pending=stage([gain],self.state()["project"]["revision"])
        self.assertEqual(self.req("POST","/api/library/revoke-session",{},origin)[0],200)
        self.assertIsNone(self.state()["agent_proposal"])
        with self.assertRaises(MCPToolError): call("get_montage")

    def test_validate_montage_edits_is_a_side_effect_free_dry_run(self):
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool
        self.post("create", {"session":"shoot","title":"Shoot"})
        self.post("variant", {"session":"shoot","variant":"angle-a"})
        a,b=self.upload(self.a),self.upload(self.b)
        client=StudioClient(self.server.server_port)
        origin={"Origin":"http://"+self.host}
        body=dict(session="shoot",assets=[a],text=False,prepare=True,variant="angle-a",edit=True)
        def grant(**kw):
            self.assertEqual(self.req("POST","/api/library/grant-session",{**body,**kw},origin)[0],200)
            return call_tool("pausio_list_sessions",{},client)["sessions"][0]["scope"]
        scope=grant()
        def call(name, **kw): return call_tool("pausio_"+name,dict(scope=scope,variant="angle-a",**kw),client)
        def validate(commands, revision=0): return call("validate_montage_edits",revision=revision,commands=commands)
        def snapshot():
            s=self.state(); return json.dumps([s["project"],s["agent_proposal"]],sort_keys=True)
        add={"type":"clip.add","payload":{"asset_id":a,"clip_id":"1"*32,"start_ms":0,"end_ms":1500}}
        gain={"type":"clip.audio.gain","payload":{"clip_id":"1"*32,"gain_db":-3}}
        before=snapshot()
        ok=validate([add,gain])
        self.assertTrue(ok["ok"]); self.assertEqual(ok["errors"],[]); self.assertFalse(ok["persisted"])
        self.assertEqual((ok["revision"],ok["before_duration_ms"],ok["projected_duration_ms"]),(0,0,1500))
        self.assertEqual(ok["changed_ranges"]["timeline"],{"before":{"start_ms":0,"end_ms":0},"after":{"start_ms":0,"end_ms":1500}})
        self.assertEqual(ok["word_intersections"],{"status":"unknown","reason":"text_consent_required"})
        self.assertEqual((ok["speech_integrity"]["status"],ok["speech_integrity"]["reason"]),("unknown","text_consent_required"))
        self.assertEqual([(e["edge"],e["status"],e["new"]) for e in ok["speech_integrity"]["edges"]],[("end","unknown",True)])
        self.assertEqual(ok["missing_assets"]["assets"],[])
        self.assertEqual(ok["caption_collisions"]["cue_overlaps"],[])
        self.assertEqual(snapshot(),before)
        # Failures are indexed, nothing changes and the batch-level guards still reject.
        bad=validate([add,{**gain,"payload":{"clip_id":"1"*32,"gain_db":900}}])
        self.assertFalse(bad["ok"]); self.assertEqual(bad["error_collection"],"stopped_at_first_failing_index")
        self.assertEqual([(e["index"],e["code"],e["type"]) for e in bad["errors"]],[(1,"invalid_payload","clip.audio.gain")])
        self.assertIsNone(bad["projected_duration_ms"])
        denied=validate([{"type":"timeline.approve","payload":{}},{"type":"caption.clear","payload":{}},add,
                         {**add,"payload":{**add["payload"],"asset_id":b}}])
        self.assertEqual([(e["index"],e["code"]) for e in denied["errors"]],
                         [(0,"command_not_allowed"),(1,"text_consent_required"),(3,"asset_not_authorized")])
        self.assertEqual(denied["error_collection"],"all_state_independent_checks")
        for commands,revision in [([add],5),([],0),([add]*25,0)]:
            with self.assertRaises(MCPToolError): validate(commands,revision)
        with self.assertRaises(MCPToolError):
            call_tool("pausio_validate_montage_edits",dict(scope=scope,variant="angle-b",revision=0,commands=[add]),client)
        self.assertEqual(snapshot(),before)
        # A pending proposal survives validation unchanged and Studio shows the same report.
        staged=call("stage_montage_edits",revision=0,commands=[add,gain])
        pending=self.state()["agent_proposal"]
        self.assertEqual(pending["validation"]["projected_duration_ms"],ok["projected_duration_ms"])
        self.assertEqual(pending["validation"]["changed_ranges"],ok["changed_ranges"])
        again=validate([add])
        self.assertIn("pending_proposal",again["write_blockers"])
        self.assertFalse(validate([add,gain,gain,{"type":"clip.remove","payload":{"clip_id":"2"*32}}])["ok"])
        self.assertEqual(self.state()["agent_proposal"],pending)
        self.assertEqual(self.state()["project"]["revision"],0)
        self.assertEqual(self.req("POST","/api/library/discard-agent-proposal",
                                  dict(session="shoot",variant="angle-a",proposal_id=staged["proposal_id"]),origin)[0],200)
        # Director: no budget, undo history or revision consumed; projection equals apply.
        scope=grant(text=True,director={"frames":False,"audio":False})
        access=self.server.library_studio.access
        dry=validate([add,gain])
        self.assertEqual((access.director_batches,self.state()["project"]["revision"]),(0,0))
        self.assertFalse(self.state()["project"]["can_undo"])
        applied=call("apply_montage_edits",revision=0,commands=[add,gain])
        self.assertEqual(applied["duration_ms"],dry["projected_duration_ms"])
        self.assertEqual(call("get_montage")["duration_ms"],dry["projected_duration_ms"])
        words=[{"text":"Prima","start_ms":100,"end_ms":400},{"text":"Dopo","start_ms":500,"end_ms":900}]
        captions={"type":"caption.sources.set","payload":{"style":"social","sources":[{"sha256":a,"cues":[
            {"id":"c"*32,"start_ms":100,"end_ms":900,"text":"Prima Dopo","words":words}]}]}}
        rev=call("apply_montage_edits",revision=2,commands=[captions])["revision"]
        self.assertEqual(access.director_batches,2)
        trim=lambda end:{"type":"clip.trim","payload":{"clip_id":"1"*32,"start_ms":0,"end_ms":end}}
        cut=validate([trim(700)],rev)
        self.assertTrue(cut["ok"])
        self.assertEqual([(h["word"],h["source_ms"],h["edge"]) for h in cut["word_intersections"]["intersections"]],[("Dopo",700,"end")])
        self.assertEqual(cut["changed_ranges"]["timeline"],{"before":{"start_ms":0,"end_ms":1500},"after":{"start_ms":0,"end_ms":700}})
        speech=next(e for e in cut["speech_integrity"]["edges"] if e["edge"]=="end")
        self.assertEqual((speech["status"],speech["evidence"],speech["source_ms"],speech["new"],speech["nearest_word_boundary_ms"]),
                         ("clipped","caption_word_timing",700,True,200))
        self.assertNotIn("Dopo",json.dumps(cut["speech_integrity"]))
        tight=validate([trim(450)],rev)
        self.assertEqual(tight["word_intersections"]["intersections"],[])
        self.assertEqual([(e["status"],e["nearest_word_boundary_ms"]) for e in tight["speech_integrity"]["edges"]],[("tight",50)])
        self.assertEqual(access.director_batches,2)
        self.assertEqual(call("apply_montage_edits",revision=rev,commands=[trim(700)])["duration_ms"],cut["projected_duration_ms"])
        # Own bounded limiter, independent from stage/apply attempts.
        self.server.library_studio.access.montage.validations.extend([time.monotonic()]*20)
        with self.assertRaises(MCPToolError): validate([gain],rev+1)

    def test_ai_director_single_grant_iterative_edit_and_observe(self):
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool, response_for
        self.post("create", {"session":"shoot","title":"Shoot"})
        self.post("variant", {"session":"shoot","variant":"angle-a"})
        self.post("variant", {"session":"shoot","variant":"angle-b"})
        a,b=self.upload(self.a),self.upload(self.b)
        client=StudioClient(self.server.server_port)
        origin={"Origin":"http://"+self.host}
        body=dict(session="shoot",assets=[a],text=True,prepare=True,variant="angle-a",edit=True)
        def grant(**kw):
            self.assertEqual(self.req("POST","/api/library/grant-session",{**body,**kw},origin)[0],200)
            return call_tool("pausio_list_sessions",{},client)["sessions"][0]
        self.assertEqual(self.state()["director_ui_version"],3)
        g=grant(); args=dict(scope=g["scope"],variant="angle-a")
        def call(name, **kw): return call_tool("pausio_"+name,{**args,**kw},client)
        def edit(revision, commands): return call("apply_montage_edits",revision=revision,commands=commands)
        add={"type":"clip.add","payload":{"asset_id":a,"clip_id":"1"*32,"start_ms":0,"end_ms":1500}}
        gain={"type":"clip.audio.gain","payload":{"clip_id":"1"*32,"gain_db":-3}}
        with self.assertRaises(MCPToolError): edit(0,[add])
        with self.assertRaises(MCPToolError): call("get_take_frame",revision=0,asset_id=a,at_ms=100)
        self.assertNotEqual(self.req("POST","/api/library/grant-session",{**body,"director":{"frames":True,"audio":True}})[0],200)
        for bad in [None,True,{"frames":True},{"frames":1,"audio":True}]:
            self.assertNotEqual(self.req("POST","/api/library/grant-session",{**body,"director":bad},origin)[0],200)
        g=grant(director={"frames":True,"audio":False}); args["scope"]=g["scope"]
        self.assertGreater(g["seconds"],3500)
        self.assertFalse(g["until_revoked"])
        with self.assertRaises(MCPToolError): call("get_take_audio",revision=0,asset_id=a,start_ms=0,duration_ms=500)
        with self.assertRaises(MCPToolError): call("get_take_frame",revision=0,asset_id=b,at_ms=100)
        with self.assertRaises(MCPToolError): call("get_take_frame",revision=0,asset_id=a,at_ms=100,variant="angle-b")
        self.assertNotEqual(self.req("POST","/api/library/share-montage-preview",dict(session="shoot",variant="angle-a",revision=0,frames=True,audio=True),origin)[0],200)
        # One initial grant for both independent modalities. Sample actual source
        # before any clip exists, and both actual rendered revisions without regrant.
        g=grant(director={"frames":True,"audio":True},director_until_revoked=True); args["scope"]=g["scope"]
        self.assertTrue(g["until_revoked"]); self.assertIsNone(g["seconds"])
        # Simulate the passage of more than an hour without changing the consent.
        with patch("pausio.session_access.time.monotonic", return_value=time.monotonic()+7200):
            self.assertEqual(call_tool("pausio_list_sessions",{},client)["sessions"][0]["scope"],g["scope"])
            self.assertEqual(call("get_montage")["revision"],0)
        self.server.library_studio.access.reads.clear()  # clear simulated future timestamps
        def sample(name, revision, kind, **kw):
            result=response_for({"id":1,"method":"tools/call","params":{"name":"pausio_"+name,"arguments":{**args,"revision":revision,**kw}}},client)["result"]
            self.assertFalse(result["isError"],result.get("content",[])[:1]);self.assertEqual(result["content"][-1]["type"],kind)
            self.assertNotIn("data_base64",result["structuredContent"]);self.assertNotIn("frames",result["structuredContent"])
            return result["structuredContent"]
        self.assertEqual(sample("get_take_frame",0,"image",asset_id=a,at_ms=100)["timebase"],"source")
        self.assertEqual(sample("get_take_audio",0,"audio",asset_id=a,start_ms=0,duration_ms=500)["timebase"],"source")
        for invalid in [[add,{"type":"timeline.approve","payload":{}}],[add,{**gain,"payload":{"clip_id":"1"*32,"gain_db":900}}], [{**add,"payload":{**add["payload"],"asset_id":b}}]]:
            with self.assertRaises(MCPToolError): edit(0,invalid)
            self.assertEqual(call("get_montage")["revision"],0)
            self.assertIsNone(self.state()["agent_proposal"])
        self.assertEqual(edit(0,[add,gain])["revision"],2)
        import importlib.util
        with self.assertRaises(MCPToolError):
            call("analyze_montage_pauses",revision=2,assets=[b])
        with self.assertRaises(MCPToolError):
            call("analyze_montage_pauses",revision=2,clip_id="1"*32,preset="compare",engine="silero",level=True)
        if importlib.util.find_spec("silero_vad_lite"):
            call("analyze_montage_pauses",revision=2,assets=[a])
            self.wait_job()
            report=call("get_montage_job")["job"]["benchmark"]
            self.assertEqual(len(report["takes"][0]["results"]),7)
        call("analyze_montage_pauses",revision=2,clip_id="1"*32,preset="compare")
        self.wait_job()
        trial=call("get_montage_job")["job"]["pause_proposal"]
        self.assertEqual([x["preset"] for x in trial["trials"]],["natural","balanced","dynamic"])
        self.assertEqual(call("get_montage")["revision"],2)
        self.assertEqual(self.state()["project"]["clips"][0]["gain_db"],-3)
        self.assertFalse(call("get_montage")["approved"])
        with self.assertRaises(MCPToolError): edit(0,[gain])
        with self.assertRaises(MCPToolError): call("prepare_montage_preview",revision=2,kind="export")
        for rev in (2,3):
            call("prepare_montage_preview",revision=rev,kind="preview")
            self.assertTrue(self.wait_job()["project"]["preview_ready"])
            self.assertEqual(sample("get_montage_frame",rev,"image",at_ms=100)["timebase"],"edited_output")
            self.assertEqual(sample("get_montage_audio",rev,"audio",start_ms=0,duration_ms=500)["timebase"],"edited_output")
            self.assertTrue(call("get_montage")["preview_audio"])
            if rev==2:
                self.assertEqual(edit(2,[{"type":"history.undo","payload":{}}])["revision"],3)
                self.assertFalse(call("get_montage")["preview_ready"])
                with self.assertRaises(MCPToolError): call("get_montage_frame",revision=2,at_ms=100)
                with self.assertRaises(MCPToolError): call("get_montage_frame",revision=3,at_ms=100)
        self.assertEqual(call_tool("pausio_list_sessions",{},client)["sessions"][0]["scope"],g["scope"])
        self.assertEqual(self.state()["project"]["sharing"],{"frames":True,"audio":True})
        # Finite budget, expiry, explicit revocation and human-only final approval.
        access=self.server.library_studio.access
        access.director_reads["frames"]=120
        with self.assertRaises(MCPToolError): call("get_take_frame",revision=3,asset_id=a,at_ms=100)
        access.director_batches=60
        with self.assertRaises(MCPToolError): edit(3,[gain])
        self.command(self.state()["project"],"timeline.approve",{})
        self.assertEqual(call_tool("pausio_list_sessions",{},client)["sessions"],[])
        with self.assertRaises(MCPToolError): edit(4,[gain])
        self.assertNotEqual(self.req("POST","/api/library/grant-session",{**body,"director":{"frames":True,"audio":True}},origin)[0],200)
        self.command(self.state()["project"],"history.undo",{})
        g=grant(director={"frames":False,"audio":False});args["scope"]=g["scope"]
        with self.assertRaises(MCPToolError): call("get_take_frame",revision=5,asset_id=a,at_ms=100)
        access.until=time.monotonic()-1
        with self.assertRaises(MCPToolError): call("get_montage")
        g=grant(director={"frames":False,"audio":False},director_until_revoked=True);args["scope"]=g["scope"]
        self.assertEqual(self.req("POST","/api/library/revoke-session",{},origin)[0],200)
        with self.assertRaises(MCPToolError): call("get_montage")

    def test_director_lifetime_requires_explicit_local_consent(self):
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool
        from pausio.studio_library import SessionStudio
        self.post("create", {"session":"shoot","title":"Shoot"})
        self.post("variant", {"session":"shoot","variant":"angle-a"})
        a=self.upload(self.a)
        origin={"Origin":"http://"+self.host}
        path="/api/library/grant-session"
        base=dict(session="shoot",assets=[a],text=True,prepare=True,variant="angle-a",edit=True)
        director={**base,"director":{"frames":False,"audio":False}}
        for invalid in [{**base,"director_until_revoked":True},
                        {**director,"director_until_revoked":"true"},
                        {**director,"director_until_revoked":1},
                        {**director,"director_until_revoked":None}]:
            self.assertNotEqual(self.req("POST",path,invalid,origin)[0],200)
        extended={**director,"director_until_revoked":True}
        self.assertNotEqual(self.req("POST",path,extended)[0],200)
        self.assertEqual(self.req("POST",path,extended,origin)[0],200)
        studio=self.server.library_studio
        client=StudioClient(self.server.server_port)
        g=call_tool("pausio_list_sessions",{},client)["sessions"][0]
        self.assertEqual((g["until_revoked"],g["seconds"]),(True,None))
        self.assertEqual(g["director"],{"frames":False,"audio":False})
        with self.assertRaises(MCPToolError):
            call_tool("pausio_list_sessions",{"director_until_revoked":True},client)
        self.assertTrue(studio.access.summary()["until_revoked"])
        # Replacing a long grant with a standard proposal invalidates the old scope.
        self.assertEqual(self.req("POST",path,base,origin)[0],200)
        timed=call_tool("pausio_list_sessions",{},client)["sessions"][0]
        self.assertGreater(timed["seconds"],850)
        with self.assertRaises(MCPToolError):
            call_tool("pausio_get_montage",{"scope":g["scope"],"variant":"angle-a"},client)
        self.assertEqual(self.req("POST",path,extended,origin)[0],200)
        studio.close()
        self.assertFalse(studio.access.summary()["active"])
        self.assertFalse(SessionStudio(self.root).access.summary()["active"])

    def test_editorial_renders(self):
        from unittest.mock import patch
        from pausio.local_mcp import StudioClient, call_tool
        from pausio.editorial_trials import split
        self.post("create", {"session":"shoot","title":"Shoot"})
        key=dict(session="shoot",variant="angle-a")
        self.post("variant",key)
        a=self.upload(self.a)
        grant=dict(**key,assets=[a],text=True,prepare=True,edit=True,director="full")
        self.assertEqual(self.req("POST","/api/library/grant-session",grant,{"Origin":"http://"+self.host})[0],200)
        client=StudioClient(self.server.server_port)
        auth=dict(scope=call_tool("pausio_list_sessions",{},client)["sessions"][0]["scope"],variant="angle-a")
        rows=[dict(asset_id=a,start_ms=0,end_ms=1900,reason="Opening")]
        self.post("editorial-step",dict(**key,step="paper",clips=rows,revision=0,version=0,note="A"))
        words=[dict(start_ms=100,end_ms=400,text="Hi"),dict(start_ms=1400,end_ms=1700,text="there")]
        ev={a:dict(quiet=[(410,1390)],transcript=dict(segments=[
            dict(start_ms=100,end_ms=1700,text="Hi there",words=words)]))}
        with patch("pausio.speech_integrity.load_evidence",return_value=ev):
            call_tool("pausio_generate_editorial_trials",dict(**auth,revision=0,version=1),client)
            self.wait_job()
        plan=call_tool("pausio_get_editorial_plan",auth,client)
        self.assertEqual((plan["version"],plan["revision"]),(4,0))
        trials=plan["trials"]
        self.assertGreater(trials["natural"]["duration_ms"],trials["balanced"]["duration_ms"])
        self.assertGreater(trials["balanced"]["duration_ms"],trials["tight"]["duration_ms"])
        url="/api/library/media?"+urlencode(dict(**key,revision=0,kind="tight",token=trials["tight"]["sha256"]))
        self.assertEqual(self.req("GET",url)[0],200)
        self.assertEqual(call_tool("pausio_get_montage_frame",dict(**auth,revision=0,render="tight",at_ms=150),client)["render"],"tight")
        ev[a]["quiet"]=[]
        self.assertEqual(split(rows,ev,140),rows)
        self.post("editorial-step",dict(**key,step="brief",clips=[],revision=0,version=4,note="Updated"))
        self.assertNotEqual(self.req("GET",url)[0],200)
    def test_semantic_editorial_trials_preserve_selections(self):
        from unittest.mock import patch
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool
        from pausio.domain import Interval
        self.post("create", {"session":"shoot","title":"Shoot"})
        key=dict(session="shoot",variant="angle-a")
        self.post("variant",key)
        a,b=self.upload(self.a),self.upload(self.b)
        grant=dict(**key,assets=[a,b],text=True,prepare=True,edit=True,director="full")
        self.assertEqual(self.req("POST","/api/library/grant-session",grant,{"Origin":"http://"+self.host})[0],200)
        client=StudioClient(self.server.server_port)
        auth=dict(scope=call_tool("pausio_list_sessions",{},client)["sessions"][0]["scope"],variant="angle-a")
        selections={
            "natural":[dict(asset_id=a,start_ms=0,end_ms=1900,reason="Full")],
            "balanced":[dict(asset_id=a,start_ms=0,end_ms=1500,reason="Shorter")],
            "tight":[dict(asset_id=b,start_ms=0,end_ms=800,reason="Different take")],
        }
        def save(version,step,rows):
            return call_tool("pausio_save_editorial_step",dict(**auth,revision=0,version=version,
                             step=step,note=step,clips=rows),client)
        save(0,"paper",selections["natural"])
        save(1,"natural",selections["natural"])
        with self.assertRaises(MCPToolError):
            call_tool("pausio_generate_editorial_trials",dict(**auth,revision=0,version=2),client)
        save(2,"balanced",selections["balanced"])
        save(3,"tight",selections["tight"])
        with patch("pausio.speech_trials.voice_gaps",return_value=[Interval(350,950)]) as vad:
            # Unknown timing: gap alone cannot justify a cut.
            call_tool("pausio_generate_editorial_trials",dict(**auth,revision=0,version=4,vad="silero"),client)
            self.wait_job()
            self.assertTrue(vad.called)
        plan=call_tool("pausio_get_editorial_plan",auth,client)
        self.assertEqual(plan["revision"],0)
        self.assertEqual(len({t["sha256"] for t in plan["trials"].values()}),3)
        for name,rows in selections.items():
            item=plan["latest"][name]
            self.assertEqual(item["note"],name)
            self.assertEqual(item["clips"],rows)
            self.assertEqual(item["selection_clips"],rows)
            self.assertEqual(item["trial"]["pause_removed_ms"],0)
            self.assertEqual(item["trial"]["mode"],"semantic")
        with self.assertRaises(MCPToolError):
            call_tool("pausio_generate_editorial_trials",dict(**auth,revision=0,version=7,mode="rhythm"),client)
        # UI uses the identical persisted selections, including on repeat.
        self.post("job",dict(**key,kind="editorial-trials",revision=0,version=7,mode="semantic",vad="none"),expected=202)
        self.wait_job()
        plan=call_tool("pausio_get_editorial_plan",auth,client)
        self.assertEqual(plan["latest"]["tight"]["clips"],selections["tight"])
        self.assertEqual(len({t["sha256"] for t in plan["trials"].values()}),3)
        self.assertEqual(plan["revision"],0)
        self.assertEqual(len(self.state()["project"]["clips"]),0)

    def test_editorial_resume_and_scope(self):
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool
        self.post("create", {"session":"shoot","title":"Shoot"})
        key=dict(session="shoot",variant="angle-a")
        self.post("variant",key)
        a,b=self.upload(self.a),self.upload(self.b)
        client=StudioClient(self.server.server_port)
        def grant(assets):
            body=dict(**key,assets=assets,text=True,prepare=True,edit=True,director="full")
            self.assertEqual(self.req("POST","/api/library/grant-session",body,{"Origin":"http://"+self.host})[0],200)
            return dict(scope=call_tool("pausio_list_sessions",{},client)["sessions"][0]["scope"],variant="angle-a")
        args=dict(version=0,revision=0,step="brief",note="One idea",clips=[])
        self.post("editorial-step",{**key,**args})
        with self.assertRaises(MCPToolError):
            call_tool("pausio_get_editorial_plan",grant([a]),client)
        auth=grant([a,b])
        self.assertEqual(call_tool("pausio_get_editorial_plan",auth,client)["latest"]["brief"]["note"],"One idea")
        with self.assertRaises(MCPToolError):
            call_tool("pausio_save_editorial_step",{**auth,**args},client)
        row=dict(asset_id=a,start_ms=0,end_ms=500,reason="Clear voice")
        args.update(version=1,step="balanced",clips=[row])
        with self.assertRaises(MCPToolError):
            call_tool("pausio_save_editorial_step",{**auth,**args,"clips":[dict(row,end_ms=999999)]},client)
        call_tool("pausio_save_editorial_step",{**auth,**args},client)
        result=self.post("editorial-plan",key)
        self.assertEqual(result["latest"]["balanced"]["clips"],[row])
        self.assertEqual(result["revision"],0)
        self.command(self.state()["project"],"clip.add",dict(asset_id=a,start_ms=0,end_ms=500))
        self.assertTrue(self.post("editorial-plan",key)["latest"]["balanced"]["stale"])

    def test_full_director_scope_and_rolling_limits(self):
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool
        self.post("create", {"session":"shoot","title":"Shoot"})
        self.post("variant", {"session":"shoot","variant":"angle-a"})
        self.post("variant", {"session":"shoot","variant":"angle-b"})
        a, b = self.upload(self.a), self.upload(self.b)
        origin = {"Origin":"http://"+self.host}
        path = "/api/library/grant-session"
        body = dict(session="shoot", assets=[a], text=True, prepare=True,
                    variant="angle-a", edit=True, director="full")
        self.assertNotEqual(self.req("POST", path, body)[0], 200)
        for field, value in (("asset_upload", False), ("composition", True),
                             ("director_until_revoked", False), ("text", False)):
            self.assertNotEqual(self.req("POST", path, {**body, field:value}, origin)[0], 200)
        self.assertEqual(self.req("POST", path, body, origin)[0], 200)
        client = StudioClient(self.server.server_port)
        g = call_tool("pausio_list_sessions", {}, client)["sessions"][0]
        self.assertTrue(g["full_director"])
        self.assertEqual((g["asset_upload"], g["until_revoked"], g["seconds"]), (True, True, None))
        self.assertEqual(g["director"], {"frames":True, "audio":True})
        args = dict(scope=g["scope"], variant="angle-a", revision=0)
        with self.assertRaises(MCPToolError):
            call_tool("pausio_get_take_frame", {**args, "asset_id":b, "at_ms":100}, client)
        # Full AI Director covers all drafts in the granted project, but never an ungranted take or non-existent draft.
        self.assertEqual(
            call_tool("pausio_get_take_frame", {**args, "variant":"angle-b", "asset_id":a, "at_ms":100}, client)["variant"],
            "angle-b",
        )
        with self.assertRaises(MCPToolError):
            call_tool("pausio_get_take_frame", {**args, "variant":"missing-draft", "asset_id":a, "at_ms":100}, client)
        access = self.server.library_studio.access
        for kind, limit in access.DIRECTOR_LIMITS.items():
            access.director_record(kind, limit)
            self.assertFalse(access.director_capacity(kind))
        with self.assertRaises(MCPToolError):
            call_tool("pausio_get_take_frame", {**args, "asset_id":a, "at_ms":100}, client)
        with patch("pausio.session_access.time.monotonic", return_value=time.monotonic()+3601):
            for kind in access.DIRECTOR_LIMITS:
                self.assertTrue(access.director_capacity(kind))
            self.assertEqual(call_tool("pausio_list_sessions", {}, client)["sessions"][0]["scope"], g["scope"])
        self.assertEqual(self.req("POST", "/api/library/revoke-session", {}, origin)[0], 200)
        self.assertEqual(call_tool("pausio_list_sessions", {}, client)["sessions"], [])
        with self.assertRaises(MCPToolError):
            call_tool("pausio_get_take_frame", {**args, "asset_id":a, "at_ms":100}, client)

    def test_scoped_session_preparation(self):
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool
        from pausio.service_discovery import publish
        # Same dynamic bridge used by TunnelPulse, including scoped library tools.
        publish(self.root, self.server.server_port)
        client = StudioClient(None, data_dir=self.root)

        def call(name, **args):
            return call_tool("pausio_"+name, args, client)

        self.post("create", {"session":"shoot","title":"Shoot"})
        self.post("create", {"session":"other","title":"Private"})
        self.post("variant", {"session":"shoot","variant":"angle-a"})
        a, b = self.upload(self.a), self.upload(self.b)
        self.assertEqual(call("list_sessions"), {"sessions":[]})
        grant = dict(session="shoot", assets=[a], text=False, prepare=False)
        origin = {"Origin":"http://"+self.host}
        path = "/api/library/grant-session"
        self.assertNotEqual(self.req("POST", path, grant)[0], 200)
        self.assertNotEqual(self.req("POST", path, dict(grant, session="other"), origin)[0], 200)
        self.assertEqual(self.req("POST", path, grant, origin)[0], 200)
        old = call("list_sessions")["sessions"][0]["scope"]
        with self.assertRaises(MCPToolError):
            call("prepare_takes", scope=old, assets=[a], kind="proxy")
        self.assertEqual(self.req("POST", path, dict(grant, prepare=True), origin)[0], 200)
        scope = call("list_sessions")["sessions"][0]["scope"]
        with self.assertRaises(MCPToolError):
            call("list_takes", scope=old)
        self.assertEqual([t["asset_id"] for t in call("list_takes",scope=scope)["takes"]], [a])
        for asset, text in [(a,True),(b,False),(a,0)]:
            with self.assertRaises(MCPToolError):
                call("get_take_evidence", scope=scope, asset_id=asset, include_transcript=text)
        with self.assertRaises(MCPToolError):
            call("prepare_takes", scope=scope, assets=[a,b], kind="proxy")
        for kind in ("proxy","audio-qc"):
            call("prepare_takes", scope=scope, assets=[a], kind=kind)
            self.wait_job()
            self.assertEqual(call("list_takes", scope=scope)["job"]["status"], "done")
        take = call("get_take_evidence", scope=scope, asset_id=a, include_transcript=False)
        self.assertTrue(take["audio_qc"])
        self.assertNotIn("label", take)
        windows = [dict(asset_id=a,start_ms=0,end_ms=600)]
        with self.assertRaises(MCPToolError):
            call("prepare_samples", scope=scope, windows=[dict(windows[0],asset_id=b)], frames=True, audio=True)
        call("prepare_samples", scope=scope, windows=windows, frames=True, audio=True)
        state = self.wait_job()
        self.assertFalse(state["project"]["clips"])
        self.assertTrue(state["evidence_pack"])
        with self.assertRaises(MCPToolError):
            call("list_shared_samples")
        with self.assertRaises(MCPToolError):
            call("prepare_samples", scope=scope, windows=windows, frames=True, audio=True)
        self.assertEqual(self.req("POST","/api/library/revoke-session",{},origin)[0],200)
        with self.assertRaises(MCPToolError):
            call("list_takes", scope=scope)
        self.assertEqual(self.req("POST", path, grant, origin)[0], 200)
        self.server.library_studio.access.until = 0
        self.assertEqual(call("list_sessions"), {"sessions":[]})

    def test_batch_lease_cancel_restart_and_cache(self):
        from pausio.studio_library import SessionStudio
        from pausio.local_mcp import StudioClient, call_tool
        from pausio import library_jobs
        self.post("create",{"session":"shoot","title":"Shoot"})
        self.post("variant",{"session":"shoot","variant":"angle-a"})
        body={"session":"shoot","kind":"proxy","profile":"360p","assets":[self.upload(self.a),self.upload(self.b)]}
        entered,release=threading.Event(),threading.Event()
        real=MediaLibrary.prepare_proxy
        def held(lib,*args):
            entered.set()
            if not release.wait(10):raise RuntimeError()
            return real(lib,*args)
        other=SessionStudio(self.lib)
        with patch.object(MediaLibrary,"prepare_proxy",held):
            job=self.post("job",body,202)
            try:
                self.assertTrue(entered.wait(4))
                ref={"session":"shoot","id":job["id"]}
                with self.assertRaises(LibraryError):other.start_job(body)
                self.assertEqual(other.state("shoot")["batch"]["status"],"running")
                self.post("cancel-batch",{**ref,"session":"other"},400)
                current=call_tool("pausio_get_batch_status",{},StudioClient(self.server.server_port))
                self.assertEqual(current,{"kind":"proxy","status":"running","total":2,"done":0,"failed":0,"reused":0})
                self.post("cancel-batch",ref)
            finally:release.set()
            self.server.library_studio.worker.join(25)
        b=other.state("shoot")["batch"]
        self.assertEqual((b["done"],b["status"]),(1,"cancelled"))
        # Simulate the last checkpoint after an unclean exit, without a live lease.
        with MediaLibrary(self.lib) as lib:
            record=library_jobs.read(lib,"shoot")
            record["status"]="running"
            library_jobs.save(lib,record)
        self.assertEqual(other.state("shoot")["batch"]["status"],"interrupted")
        with self.assertRaises(LibraryError):other.start_job(body)
        other.batch_action("resume-batch",ref)
        other.worker.join(30)
        b=self.state()["batch"]
        self.assertEqual((b["done"],b["reused"],b["status"]),(2,1,"done"))
        self.post("resume-batch",ref,409)
        self.post("discard-batch",{"session":"shoot","id":b["id"]})
        self.assertIsNone(self.state()["batch"])
        self.assertTrue(all(t["derived"] for t in self.state()["takes"]))
        other.close()

    def test_end_to_end_and_security(self):
        self.post('create',{'session':'shoot','title':'Shoot'});a=self.upload(self.a);b=self.upload(self.b)
        self.assertEqual(self.upload(self.a),a)
        p=self.post('variant',{'session':'shoot','variant':'angle-a'})['project'];self.post('variant',{'session':'shoot','variant':'angle-b'})
        self.post('job',{'kind':'proxy','session':'shoot','assets':[a,b],'profile':'360p'},202)
        state=self.wait_job();proxy=state['takes'][0]['derived'][0]['cache_key']
        url='/api/library/media?'+urlencode({'session':'shoot','asset':a,'proxy':proxy})
        status,body,h=self.req('GET',url,headers={'Range':'bytes=0-63'});self.assertEqual(status,206);self.assertEqual(len(body),64);self.assertIn('Content-Range',h)
        self.assertEqual(self.req('HEAD',url)[0],200)
        self.assertEqual(self.req('GET',url,headers={'Sec-Fetch-Site':'cross-site'})[0],403)
        self.assertEqual(self.req('GET',url,headers={'Host':'evil.test'})[0],403)
        self.assertEqual(self.req('POST','/api/library/create',{'session':'evil','title':'evil'},headers={'Origin':'https://evil.test'})[0],400)
        self.assertEqual(self.req('POST','/api/library/upload',b'no',{'Content-Type':'application/octet-stream','X-Pausio-Session':'shoot','X-Filename':'..%2Fbad.mp4'})[0],400)
        self.post('create',{'session':'other','title':'Other'})
        self.assertEqual(self.req('GET','/api/library/media?'+urlencode({'session':'other','asset':a}))[0],400)
        for asset,start,end in [(a,1100,1600),(b,200,700),(a,0,500)]:
            p=self.command(p,'clip.add',{'asset_id':asset,'start_ms':start,'end_ms':end})['project']
        self.assertEqual(p['duration_ms'],1500);self.assertEqual(self.state('angle-b')['project']['clips'],[])
        self.command({'revision':0},'timeline.approve',{},409)
        self.post('job',{'kind':'export','session':'shoot','variant':'angle-a','revision':p['revision']},400)
        self.post("job",{"kind":"review","session":"shoot","variant":"angle-a","revision":p["revision"]},202)
        self.assertTrue(self.wait_job()["project"]["review_ready"])
        link="/api/library/media?"+urlencode({"session":"shoot","variant":"angle-a","kind":"review","revision":p["revision"]})
        code,raw,_=self.req("GET",link)
        self.assertEqual(code,200)
        review=self.root/"review.mp4";review.write_bytes(raw)
        info=probe(review)
        self.assertEqual((info.width,info.height,info.has_audio),(360,640,True))
        self.assertLess(abs(info.duration_ms-1500),150)
        self.assertFalse(self.state()["project"]["approved"])
        self.post('job',{'kind':'preview','session':'shoot','variant':'angle-a','revision':p['revision']},202);self.assertTrue(self.wait_job()['project']['preview_ready'])
        p=self.command(p,'timeline.approve',{})['project'];self.post('job',{'kind':'export','session':'shoot','variant':'angle-a','revision':p['revision']},202)
        self.assertTrue(self.wait_job()['project']['export_ready'])
        final_url='/api/library/media?'+urlencode({'session':'shoot','variant':'angle-a','kind':'export','revision':p['revision']})
        status,raw,headers=self.req('GET',final_url);self.assertEqual(status,200);self.assertIn('attachment',headers['Content-Disposition'])
        target=self.root/'result.mp4';target.write_bytes(raw);info=probe(target)
        self.assertEqual((info.width,info.height,info.has_audio),(1080,1920,True));self.assertLess(abs(info.duration_ms-1500),150)
        # Inspect actual pixels and audio samples at the three selected output regions.
        rgbs=[];rms=[]
        for t in (0.25,0.75,1.25):
            pixel=subprocess.check_output(['ffmpeg','-v','error','-ss',str(t),'-i',str(target),'-frames:v','1','-vf','crop=2:2,scale=1:1','-f','rawvideo','-pix_fmt','rgb24','-'],timeout=20)
            rgbs.append(tuple(pixel[:3]))
            pcm=subprocess.check_output(['ffmpeg','-v','error','-ss',str(t),'-i',str(target),'-t','0.08','-vn','-ac','1','-ar','8000','-f','s16le','-'],timeout=20)
            samples=struct.unpack('<'+'h'*(len(pcm)//2),pcm);rms.append((sum(x*x for x in samples)/len(samples))**.5)
        self.assertGreater(rgbs[0][0],160);self.assertGreater(rgbs[0][1],160);self.assertGreater(rgbs[1][2],160);self.assertGreater(rgbs[2][0],160);self.assertLess(rgbs[2][1],80)
        self.assertGreater(rms[0],500);self.assertLess(rms[1],50);self.assertGreater(rms[2],500)
        self.assertEqual(hashlib.sha256(self.a.read_bytes()).hexdigest(),a)
        # Source hash mismatch and stale output must fail closed.
        status,raw,_=self.req('GET','/api/library/project?session=shoot&variant=angle-a');self.assertEqual(status,200);doc=json.loads(raw)
        bad=copy.deepcopy(doc);bad['commands'][0]['payload']['source']['sha256']='f'*64
        self.post('import-project',{'session':'shoot','variant':'angle-b','revision':0,'document':bad},400)
        imported=self.post('import-project',{'session':'shoot','variant':'angle-b','revision':0,'document':doc})['project'];self.assertEqual(imported['clips'],p['clips'])
        p=self.command(p,'clip.move',{'clip_id':p['clips'][2]['clip_id'],'index':0})['project'];self.assertFalse(p['approved']);self.assertFalse(p['export_ready']);self.assertEqual(self.req('GET',final_url)[0],400)
        self.command(p,'history.undo',{});self.assertTrue(self.state()['project']['can_redo'])
        with MediaLibrary(self.lib) as lib:
            self.assertEqual(len(lib.list_media('shoot')),2)
            with self.assertRaises(LibraryError):lib.import_stream('shoot','partial.mp4',io.BytesIO(b'123'),100)
            self.assertFalse(list(lib.originals.glob('.stage-*')))
            self.assertTrue(lib.original('shoot',a).is_file())
        self.post('clear-proxies',{'confirm':True});self.assertTrue(all(not t['derived'] for t in self.state()['takes']))

    def test_multimodal_pack_consent_samples_and_discard(self):
        import wave
        import zipfile
        self.post("create",{"session":"shoot","title":"Shoot"})
        self.post("create",{"session":"other","title":"Other"})
        a,b=self.upload(self.a),self.upload(self.b)
        self.post("variant",{"session":"shoot","variant":"angle-a"})
        p=self.state()["project"]
        body={"kind":"evidence-pack","session":"shoot",
              "windows":[{"asset_id":a,"start_ms":0,"end_ms":1800},
                         {"asset_id":b,"start_ms":200,"end_ms":1200}],
              "modalities":{"frames":True,"audio":True,"motion":True},"include_transcripts":False}
        for bad in [{**body,"modalities":{"frames":False,"audio":False,"motion":False}},
                    {**body,"modalities":{"frames":1,"audio":True,"motion":False}},
                    {**body,"include_transcripts":"true"},{**body,"session":"other"},
                    {**body,"windows":[body["windows"][0]]*7},
                    {**body,"windows":[body["windows"][0]]*2},
                    {**body,"windows":[{"asset_id":a,"start_ms":False,"end_ms":800}]},
                    {**body,"windows":[{"asset_id":a,"start_ms":0,"end_ms":999999}]},
                    {**body,"windows":[{"asset_id":a,"start_ms":0,"end_ms":200}]},
                    {**body,"file":"/etc/passwd"}]:
            self.post("job",bad,400)
        self.assertIsNone(self.state()["evidence_pack"])
        self.assertEqual(self.req("POST","/api/library/job",body,{"Origin":"https://evil.test"})[0],400)
        from pausio.evidence_pack import build_pack
        ready,release=threading.Event(),threading.Event()
        def paused(*args,**kwargs):
            ready.set()
            if not release.wait(10):raise RuntimeError("test release timeout")
            return build_pack(*args,**kwargs)
        with patch("pausio.studio_library.build_pack",side_effect=paused):
            self.post("job",body,202)
            try:
                self.assertTrue(ready.wait(5))
                self.post("job",body,409)
                self.assertIsNone(self.state()["evidence_pack"])
            finally:release.set()
            state=self.wait_job()
        self.assertEqual(state["job"]["failed"],1)
        self.assertEqual(state["project"],p)
        pack=state["evidence_pack"];self.assertIsNotNone(pack)
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool, response_for
        client=StudioClient(self.server.server_port)
        def shared():
            return call_tool("pausio_list_shared_samples",{},client)
        with self.assertRaises(MCPToolError):shared()
        grant={"session":"shoot","token":pack["token"],"frames":True,"audio":False}
        self.post("share-pack",grant,400)
        def authorize(**changes):
            code,_,_=self.req("POST","/api/library/share-pack",{**grant,**changes},{"Origin":"http://"+self.host})
            self.assertEqual(code,200)
        authorize()
        index=shared()
        self.assertNotIn(pack["token"],json.dumps(index))
        self.assertNotIn("first.mp4",json.dumps(index))
        args={"scope":index["scope"],"sample_id":"s01","kind":"frames"}
        def sample(arg):
            return response_for({"jsonrpc":"2.0","id":4,"method":"tools/call",
                "params":{"name":"pausio_read_shared_sample","arguments":arg}},client)["result"]
        self.assertTrue(sample({**args,"kind":"audio"})["isError"])
        self.assertTrue(sample({**args,"file":"../x"})["isError"])
        for _ in range(4):
            answer=sample(args)
            self.assertEqual(sum(f["type"]=="image" for f in answer["content"]),3)
            self.assertNotIn("data_base64",str(answer["structuredContent"]))
        self.assertTrue(sample(args)["isError"])
        authorize(audio=True,frames=False)
        self.assertTrue(sample(args)["isError"])
        args.update(scope=shared()["scope"],kind="audio")
        self.assertEqual(sample(args)["content"][1]["type"],"audio")
        authorize(frames=False)
        self.assertTrue(sample(args)["isError"])
        query={"session":"shoot","token":pack["token"],"file":"pausio-evidence.zip"}
        url="/api/library/evidence-pack?"+urlencode(query)
        self.assertEqual(self.req("GET",url,headers={"X-Pausio-Client":""})[0],403)
        self.assertEqual(self.req("GET",url,headers={"Sec-Fetch-Site":"cross-site"})[0],403)
        self.assertEqual(self.req("GET",url,headers={"Host":"evil.test"})[0],403)
        for override in [{"session":"other"},{"token":"0"*32},{"file":"../pausio-evidence.json"}]:
            self.assertEqual(self.req("GET","/api/library/evidence-pack?"+urlencode({**query,**override}))[0],400)
        status,raw,headers=self.req("GET",url)
        self.assertEqual(status,200);self.assertEqual(len(raw),pack["bytes"])
        self.assertLess(len(raw),12*1024**2);self.assertIn("attachment",headers["Content-Disposition"])
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            doc=json.loads(z.read("pausio-evidence.json"))
            self.assertEqual(doc["format"],"pausio.multimodal-evidence")
            self.assertEqual(doc["timebase"],"original-source-ms")
            self.assertFalse(doc["transcripts_included"])
            self.assertEqual(doc["variants"],[{"variant":"angle-a","expected_revision":p["revision"]}])
            self.assertEqual(len(doc["samples"]),2)
            self.assertEqual(set(z.namelist()),{"pausio-evidence.json"}|{f["file"] for s in doc["samples"] for f in s["files"]})
            self.assertEqual(doc["samples"][1]["unavailable"],[{"kind":"audio","reason":"no-audio-track"}])
            self.assertFalse(doc["samples"][0]["unavailable"])
            for sample in doc["samples"]:
                for f in sample["files"]:
                    content=z.read(f["file"])
                    self.assertEqual(hashlib.sha256(content).hexdigest(),f["sha256"])
                    self.assertEqual(len(content),f["bytes"])
                    status,member,h=self.req("GET","/api/library/evidence-pack?"+urlencode({**query,"file":f["file"]}))
                    self.assertEqual((status,member,h["Content-Type"]),(200,content,f["mime"]))
                    if f["kind"]=="audio":
                        with wave.open(io.BytesIO(content),"rb") as wav:
                            self.assertEqual((wav.getframerate(),wav.getnchannels()),(16000,1))
                            self.assertLess(abs(wav.getnframes()/16-1800),50)
                    elif f["kind"]=="motion":
                        target=self.root/f["file"];target.write_bytes(content)
                        info=probe(target)
                        self.assertFalse(info.has_audio);self.assertLessEqual(info.width,360);self.assertLessEqual(info.height,640)
                        self.assertGreater(f["decoded_frames"],0);self.assertFalse(f["audio"])
                        self.assertLess(abs(info.duration_ms-(sample["end_ms"]-sample["start_ms"])),150)
            # Actual first/last visual sample crosses the known red/yellow transition.
            a_frames=[f for f in doc["samples"][0]["files"] if f["kind"]=="frame"]
            rgbs=[]
            for f in (a_frames[0],a_frames[-1]):
                pixel=subprocess.check_output(["ffmpeg","-v","error","-f","image2pipe","-i","pipe:0","-frames:v","1","-vf","scale=1:1","-f","rawvideo","-pix_fmt","rgb24","pipe:1"],input=z.read(f["file"]),timeout=20)
                rgbs.append(tuple(pixel[:3]))
            self.assertGreater(rgbs[0][0],160);self.assertLess(rgbs[0][1],80);self.assertGreater(rgbs[1][1],160)
            self.assertNotIn(str(self.root),json.dumps(doc))
        self.assertEqual(hashlib.sha256(self.a.read_bytes()).hexdigest(),a)
        self.assertEqual(hashlib.sha256(self.b.read_bytes()).hexdigest(),b)
        self.post("discard-evidence-pack",{"session":"other","token":pack["token"]},400)
        self.post("discard-evidence-pack",{"session":"shoot","token":pack["token"]})
        self.assertIsNone(self.state()["evidence_pack"]);self.assertEqual(self.req("GET",url)[0],400)
        # Consent isolation: frames only must never return audio or moving pixels.
        self.post("job",{**body,"windows":[body["windows"][0]],"modalities":{"frames":True,"audio":False,"motion":False}},202)
        second=self.wait_job()["evidence_pack"];self.assertNotEqual(second["token"],pack["token"])
        status,raw,_=self.req("GET","/api/library/evidence-pack?"+urlencode({**query,"token":second["token"]}))
        self.assertEqual(status,200)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertTrue(all(n.endswith((".jpg",".json")) for n in z.namelist()))
        from dataclasses import replace
        service=self.server.library_studio
        with service.lock:service.pack=replace(service.pack,expires_at=time.monotonic()-1)
        self.assertIsNone(self.state()["evidence_pack"])
        # Tampered original cannot be turned into a package (even if same length).
        with MediaLibrary(self.lib) as lib:
            source=lib.original("shoot",a);content=source.read_bytes()
            source.write_bytes(bytes([content[0]^1])+content[1:])
        self.post("job",{**body,"windows":[body["windows"][0]]},202)
        service.worker.join(timeout=20)
        state=self.state();self.assertEqual(state["job"]["status"],"error")
        self.assertIsNone(state["evidence_pack"]);self.assertEqual(state["project"],p)

    def test_observations_and_atomic_proposal(self):
        self.post("create",{"session":"shoot","title":"Shoot"})
        a,b=self.upload(self.a),self.upload(self.b)
        self.post("variant",{"session":"shoot","variant":"angle-a"})
        self.post("variant",{"session":"shoot","variant":"angle-b"})
        self.post("job",{"kind":"audio-qc","session":"shoot","assets":[b,a]},202)
        state=self.wait_job()
        self.assertEqual(state["job"]["failed"],1)
        self.assertEqual(state["job"]["done"],2)
        qc=next(r for r in state["takes"][0]["derived"] if r["kind"]=="audio-qc")
        path="/api/library/observation?"+urlencode({"session":"shoot","asset":a,"kind":"audio-qc","cache_key":qc["cache_key"]})
        self.assertEqual(self.req("GET",path,headers={"X-Pausio-Client":""})[0],403)
        self.assertEqual(self.req("GET",path,headers={"Sec-Fetch-Site":"cross-site"})[0],403)
        self.assertEqual(self.req("GET",path)[0],200)
        self.post("create",{"session":"other","title":"Other"})
        self.assertEqual(self.req("GET",path.replace("shoot","other"))[0],400)
        duration=state["takes"][0]["metadata"]["duration_ms"]
        transcript={"schema_version":1,"source_duration_ms":duration,"provider":"pausio-local",
                    "backend":"mlx-whisper","model":"/private/snapshot","language":"it","text":"Una frase.",
                    "segments":[{"start_ms":100,"end_ms":600,"text":"Una frase."}],
                    "word_timestamps_available":False,"warnings":[],"source":"/private/take.mp4"}
        with (patch("pausio.media_library._check_local_runtime"),
              patch("pausio.media_library._local_model_directory",return_value=self.root/"snapshot"),
              patch("pausio.media_library.transcribe_video_local",return_value=transcript)):
            self.post("job",{"kind":"transcript","session":"shoot","assets":[a],
                             "model":"mlx-community/whisper-large-v3-turbo","language":"it"},202)
            state=self.wait_job()
        self.assertEqual(state["job"]["failed"],0)
        record=next(r for r in state["takes"][0]["derived"] if r["kind"]=="transcript")
        status,raw,_=self.req("GET",path.replace("audio-qc","transcript").replace(qc["cache_key"],record["cache_key"]))
        self.assertEqual(status,200);self.assertEqual(json.loads(raw)["segments"][0]["text"],"Una frase.")
        body={"session":"shoot","assets":[a,b],"include_transcripts":False}
        evidence=self.post("evidence",body);self.assertIsNone(evidence["takes"][0]["transcript"])
        evidence=self.post("evidence",{**body,"include_transcripts":True})
        self.assertEqual(evidence["takes"][0]["transcript"]["data"]["segments"][0]["text"],"Una frase.")
        self.assertNotIn("/private/",json.dumps(evidence))
        self.post("evidence",{**body,"session":"other"},400)
        self.post("evidence",{**body,"include_transcripts":"yes"},400)
        self.post("job",{"kind":"evidence-pack","session":"shoot",
                         "windows":[{"asset_id":a,"start_ms":0,"end_ms":600}],
                         "modalities":{"frames":True,"audio":False,"motion":False},"include_transcripts":True},202)
        pack=self.wait_job()["evidence_pack"]
        status,raw,_=self.req("GET","/api/library/evidence-pack?"+urlencode({"session":"shoot","token":pack["token"],"file":"pausio-evidence.json"}))
        self.assertEqual(status,200)
        doc=json.loads(raw);self.assertEqual(doc["takes"][0]["transcript"]["data"]["segments"][0]["text"],"Una frase.")
        self.assertNotIn("/private/",json.dumps(doc))
        self.post("discard-evidence-pack",{"session":"shoot","token":pack["token"]})
        original=self.command(self.state()["project"],"clip.add",{"asset_id":a,"start_ms":0,"end_ms":300})["project"]
        proposal={"format":"pausio.montage-proposal","schema_version":1,"session":"shoot","variant":"angle-a",
                  "expected_revision":original["revision"],"clips":[{"asset_id":b,"start_ms":100,"end_ms":600},
                  {"asset_id":a,"start_ms":100,"end_ms":600}]}
        result=self.post("proposal-validate",proposal)
        self.assertFalse(result["applied"]);self.assertEqual(self.state()["project"],original)
        self.post("proposal-apply",{**proposal,"clips":[{"asset_id":"f"*64,"start_ms":0,"end_ms":500}]},400)
        self.post("proposal-apply",{**proposal,"clips":[{"asset_id":a,"start_ms":0,"end_ms":999999}]},400)
        self.post("proposal-apply",proposal)
        project=self.state()["project"]
        self.assertEqual(project["revision"],original["revision"]+1)
        self.assertFalse(project["approved"])
        self.assertEqual([c["source"]["sha256"] for c in project["clips"]],[b,a])
        self.assertEqual(self.state("angle-b")["project"]["clips"],[])
        self.post("proposal-apply",proposal,409)
        self.command(project,"history.undo",{})
        self.assertEqual(self.state()["project"]["clips"],original["clips"])
        self.command(self.state()["project"],"history.redo",{})
        self.assertEqual(self.state()["project"]["clips"],project["clips"])

    def test_mastering_report_and_revision_binding(self):
        self.post("create",{"session":"shoot","title":"Shoot"})
        a,b=self.upload(self.a),self.upload(self.b)
        p=self.post("variant",{"session":"shoot","variant":"angle-a"})["project"]
        self.post("variant",{"session":"shoot","variant":"angle-b"})
        for asset,start,end in [(a,0,1800),(b,0,500)]:
            p=self.command(p,"clip.add",{"asset_id":asset,"start_ms":start,"end_ms":end})["project"]
        cfg={**default_multi_audio(),"enabled":True}
        p=self.command(p,"audio.master.configure",cfg)["project"]
        self.assertEqual(p["audio_master"],cfg)
        self.assertEqual(self.state("angle-b")["project"]["audio_master"],default_multi_audio())
        self.command({"revision":p["revision"]-1},"audio.master.configure",cfg,409)
        self.command(p,"clip.audio.gain",{"clip_id":p["clips"][1]["clip_id"],"gain_db":2},400)
        p=self.command(p,"clip.audio.gain",{"clip_id":p["clips"][0]["clip_id"],"gain_db":-2})["project"]
        self.assertIsNone(p["preview_audio"])
        self.post("job",{"kind":"preview","session":"shoot","variant":"angle-a","revision":p["revision"]},202)
        p=self.wait_job()["project"];r=p["preview_audio"]
        self.assertTrue(p["preview_ready"]);self.assertEqual(r["settings"],cfg)
        self.assertEqual(r["clips"][0]["manual_gain_db"],-2)
        self.assertEqual(r["clips"][1]["status"],"no-audio")
        self.assertIsNotNone(r["output"]["integrated_lufs"])
        # Sidecar comes from exact concrete AAC. Corrupt/missing report is not reused.
        preview_dir=self.lib/"assemblies"/"shoot"/"angle-a"
        sidecar=next(preview_dir.glob("preview-*-audio-*.json"))
        saved=sidecar.read_bytes();sidecar.write_text("{}")
        self.assertIsNone(self.state()["project"]["preview_audio"])
        self.assertFalse(self.state()["project"]["preview_ready"])
        sidecar.write_bytes(saved)
        self.assertTrue(self.state()["project"]["preview_ready"])
        # Restart application service: project + measured report are persisted.
        from pausio.studio_library import SessionStudio
        reopened=SessionStudio(self.lib).state("shoot","angle-a")["project"]
        self.assertEqual(reopened["preview_audio"],r)
        self.post("job",{"kind":"export","session":"shoot","variant":"angle-a","revision":p["revision"]},400)
        p=self.command(p,"timeline.approve",{})["project"]
        self.post("job",{"kind":"export","session":"shoot","variant":"angle-a","revision":p["revision"]},202)
        p=self.wait_job()["project"];self.assertTrue(p["export_ready"]);self.assertIsNotNone(p["export_audio"])
        p=self.command(p,"audio.master.configure",{**cfg,"enabled":False})["project"]
        self.assertFalse(p["approved"]);self.assertFalse(p["export_ready"]);self.assertIsNone(p["export_audio"])
        p=self.command(p,"history.undo",{})["project"]
        self.assertTrue(p["approved"]);self.assertEqual(p["audio_master"],cfg)
        self.assertFalse(p["export_ready"])  # new revision; no stale export access

    def test_v1_registry_migration(self):
        with MediaLibrary(self.lib) as lib:
            lib.create_session('shoot');lib.import_video('shoot',self.a)
            lib.db.execute('DROP TABLE assemblies');lib.db.execute('DROP TABLE composition_assets');lib.db.execute('PRAGMA user_version=1')
        with MediaLibrary(self.lib) as lib:
            self.assertEqual(lib.db.execute('PRAGMA user_version').fetchone()[0],3)
            self.assertEqual(len(lib.list_media('shoot')),1)
        self.post('variant',{'session':'shoot','variant':'angle-a'})

