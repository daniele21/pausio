"""Pure v11 replay tests and the library service behind Studio v3 (real HTTP/FFmpeg)."""
from __future__ import annotations
import hashlib
import http.client
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import quote

from pausio.media_library import MediaLibrary, LibraryError
from pausio.project_commands import (ProjectTape, ProjectFormatError, MULTI_SOURCE_MEDIA, default_multi_audio,
                                     multi_output_clips)
from pausio.studio import StudioWorkspace, create_server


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
class LibraryServiceHTTP(unittest.TestCase):
    """Library upload, batch preparation and the project grant behind Studio v3.

    The `/library` workbench HTTP surface (variants, commands, jobs, media
    reads) was removed at the switch to v3; these tests keep the library
    service it shared with v3 (`prepare_takes`, uploads, proxies) covered.
    """
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name);self.lib=self.root/'library'
        self.a,self.b=fixtures(self.root);self.workspace=StudioWorkspace();self.server=create_server(port=0,workspace=self.workspace,library_directory=self.lib)
        self.service=self.server.library_studio
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.host=f'127.0.0.1:{self.server.server_port}'
        self.origin={'Origin':'http://'+self.host}
    def tearDown(self):
        if self.service.worker:self.service.worker.join(timeout=30)
        self.server.shutdown();self.server.server_close();self.thread.join(timeout=2);self.workspace.close();self.temp.cleanup()
    def req(self, method, path, body=None, headers=None):
        conn=http.client.HTTPConnection(self.host,timeout=20)
        headers={'X-Pausio-Client':'studio',**(headers or {})}
        if isinstance(body,dict):body=json.dumps(body).encode();headers['Content-Type']='application/json'
        try:
            conn.request(method,path,body=body,headers=headers);response=conn.getresponse();raw=response.read()
            return response.status,raw,dict(response.getheaders())
        finally:conn.close()
    def post(self, action, body, expected=200, origin=True):
        status,raw,_=self.req('POST','/api/library/'+action,body,self.origin if origin else None)
        self.assertEqual(status,expected,raw.decode(errors='replace'));return json.loads(raw)
    def create(self, session, title):
        self.service.mutate('create',{'session':session,'title':title})
    def upload(self,path,session='shoot'):
        status,raw,_=self.req('POST','/api/library/upload',path.read_bytes(),{'Content-Type':'application/octet-stream','X-Pausio-Session':session,'X-Filename':quote(path.name)});self.assertEqual(status,200,raw);return json.loads(raw)['asset_id']
    def wait_job(self):
        deadline=time.monotonic()+45
        while time.monotonic()<deadline:
            job=self.service.state('shoot')['job']
            if job['status']!='running':self.assertEqual(job['status'],'done',job);return job
            time.sleep(.15)
        self.fail('job did not finish')

    def test_project_grant_preparation_samples_and_revocation(self):
        from pausio.local_mcp import StudioClient, MCPToolError, call_tool
        from pausio.service_discovery import publish
        # Same dynamic bridge used by real chat clients (private service discovery).
        publish(self.root, self.server.server_port)
        client = StudioClient(None, data_dir=self.root)

        def call(name, **args):
            return call_tool("pausio_"+name, args, client)

        self.create("shoot","Shoot");self.create("other","Private")
        a, b = self.upload(self.a), self.upload(self.b)
        self.assertEqual(call("list_sessions"), {"sessions":[]})
        grant = dict(session="shoot", assets=[a, b], text=True, prepare=True, director="full", project=True)
        path = "/api/library/grant-session"
        self.assertNotEqual(self.req("POST", path, grant)[0], 200)          # no Origin: not a Studio action
        self.assertNotEqual(self.req("POST", path, dict(grant, assets=[a]), self.origin)[0], 200)   # every take or nothing
        self.assertNotEqual(self.req("POST", path, dict(grant, session="other"), self.origin)[0], 200)
        for legacy in (dict(session="shoot", assets=[a], text=False, prepare=True),
                       dict(session="shoot", assets=[a, b], text=True, prepare=True, variant="v", edit=True)):
            self.assertNotEqual(self.req("POST", path, legacy, self.origin)[0], 200)
        self.assertEqual(self.req("POST", path, grant, self.origin)[0], 200)
        old = call("list_sessions")["sessions"][0]["scope"]
        self.assertEqual(self.req("POST", path, grant, self.origin)[0], 200)
        session = call("list_sessions")["sessions"][0]
        scope = session["scope"]
        self.assertTrue(session["project"])
        with self.assertRaises(MCPToolError):
            call("list_takes", scope=old)                               # a replaced grant is dead
        self.assertEqual(sorted(t["asset_id"] for t in call("list_takes",scope=scope)["takes"]), sorted([a, b]))
        with self.assertRaises(MCPToolError):
            call("get_take_evidence", scope=scope, asset_id="c"*64, include_transcript=False)
        for kind in ("proxy","audio-qc"):
            call("prepare_takes", scope=scope, assets=[a], kind=kind)
            self.wait_job()
            self.assertEqual(call("list_takes", scope=scope)["job"]["status"], "done")
        take = call("get_take_evidence", scope=scope, asset_id=a, include_transcript=False)
        self.assertTrue(take["audio_qc"])
        self.assertNotIn("label", take)
        windows = [dict(asset_id=a,start_ms=0,end_ms=600)]
        with self.assertRaises(MCPToolError):
            call("prepare_samples", scope=scope, windows=[dict(windows[0],asset_id="c"*64)], frames=True, audio=True)
        call("prepare_samples", scope=scope, windows=windows, frames=True, audio=True)
        self.wait_job()
        listed = call("list_shared_samples", scope=scope)
        self.assertTrue(listed["samples"], listed)
        with self.assertRaises(MCPToolError):
            call("list_shared_samples")                                 # no scope: no studio-consent branch any more
        self.assertEqual(self.req("POST","/api/library/revoke-session",{},self.origin)[0],200)
        with self.assertRaises(MCPToolError):
            call("list_takes", scope=scope)
        self.assertEqual(self.req("POST", path, grant, self.origin)[0], 200)
        self.service.access.until = 0
        self.assertEqual(call("list_sessions"), {"sessions":[]})

    def test_batch_lease_cancel_restart_and_cache(self):
        from pausio.studio_library import SessionStudio
        from pausio import library_jobs
        self.create("shoot","Shoot")
        body={"session":"shoot","kind":"proxy","profile":"360p","assets":[self.upload(self.a),self.upload(self.b)]}
        entered,release=threading.Event(),threading.Event()
        real=MediaLibrary.prepare_proxy
        def held(lib,*args):
            entered.set()
            if not release.wait(10):raise RuntimeError()
            return real(lib,*args)
        other=SessionStudio(self.lib)
        with patch.object(MediaLibrary,"prepare_proxy",held):
            job=self.service.start_job(body)
            try:
                self.assertTrue(entered.wait(4))
                ref={"session":"shoot","id":job["id"]}
                with self.assertRaises(LibraryError):other.start_job(body)       # another Studio holds the lease
                self.assertEqual(other.state("shoot")["batch"]["status"],"running")
                with self.assertRaises(LibraryError):self.service.batch_action("cancel-batch",{**ref,"session":"other"})
                self.service.batch_action("cancel-batch",ref)
            finally:release.set()
            self.service.worker.join(25)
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
        b=self.service.state("shoot")["batch"]
        self.assertEqual((b["done"],b["reused"],b["status"]),(2,1,"done"))
        with self.assertRaises(LibraryError):self.service.batch_action("resume-batch",ref)
        self.service.batch_action("discard-batch",{"session":"shoot","id":b["id"]})
        self.assertIsNone(self.service.state("shoot")["batch"])
        self.assertTrue(all(t["derived"] for t in self.service.state("shoot")["takes"]))
        other.close()

    def test_upload_security_dedupe_and_clear_proxies(self):
        self.create("shoot","Shoot");a=self.upload(self.a);b=self.upload(self.b)
        self.assertEqual(self.upload(self.a),a)
        self.assertEqual(hashlib.sha256(self.a.read_bytes()).hexdigest(),a)
        bad={'Content-Type':'application/octet-stream','X-Pausio-Session':'shoot'}
        self.assertEqual(self.req('POST','/api/library/upload',b'no',{**bad,'X-Filename':'..%2Fbad.mp4'})[0],400)
        self.assertEqual(self.req('POST','/api/library/upload',b'no',{**bad,'X-Filename':'ok.mp4','Origin':'https://evil.test'})[0],400)
        self.assertEqual(self.req('POST','/api/library/upload',b'no',{**bad,'X-Filename':'ok.mp4','Host':'evil.test'})[0],403)
        self.assertEqual(self.req('POST','/api/library/upload',self.a.read_bytes(),{**bad,'X-Pausio-Session':'nope','X-Filename':'x.mp4'})[0],400)
        # Composition assets need the exact Studio Origin (human file picker only).
        self.assertEqual(self.req('POST','/api/library/composition-upload',b'png',{**bad,'X-Filename':'a.png','X-Pausio-Role':'image'})[0],400)
        self.service.start_job({'kind':'proxy','session':'shoot','assets':[a,b],'profile':'360p'})
        self.wait_job()
        self.assertTrue(all(t['derived'] for t in self.service.state('shoot')['takes']))
        with MediaLibrary(self.lib) as lib:
            self.assertEqual(len(lib.list_media('shoot')),2)
            with self.assertRaises(LibraryError):lib.import_stream('shoot','partial.mp4',io.BytesIO(b'123'),100)
            self.assertFalse(list(lib.originals.glob('.stage-*')))
            self.assertTrue(lib.original('shoot',a).is_file())
        self.post('clear-proxies',{'confirm':True},origin=False)
        self.assertTrue(all(not t['derived'] for t in self.service.state('shoot')['takes']))
        with MediaLibrary(self.lib) as lib:
            self.assertTrue(lib.original('shoot',a).is_file())     # originals are never cleared

    def test_v1_registry_migration(self):
        with MediaLibrary(self.lib) as lib:
            lib.create_session('shoot');lib.import_video('shoot',self.a)
            lib.db.execute('DROP TABLE assemblies');lib.db.execute('DROP TABLE composition_assets');lib.db.execute('PRAGMA user_version=1')
        with MediaLibrary(self.lib) as lib:
            self.assertEqual(lib.db.execute('PRAGMA user_version').fetchone()[0],3)
            self.assertEqual(len(lib.list_media('shoot')),1)


if __name__ == "__main__":
    unittest.main()
