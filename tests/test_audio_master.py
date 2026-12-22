"""Actual FFmpeg mastering acceptance tests, with generated local media only."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from pausio.domain import Interval
from pausio.media import MediaError, probe, render
from pausio.project_commands import default_multi_audio


def tone(path, volume, frequency=440, duration=3):
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",f"color=black:s=160x240:r=30:d={duration}",
                    "-f","lavfi","-i",f"sine=frequency={frequency}:sample_rate=48000:duration={duration}",
                    "-af",f"volume={volume}","-c:v","libx264","-threads","1","-c:a","aac","-shortest",str(path)],
                   check=True,timeout=30)


def rms_db(path, start, duration=0.6, filter_=None):
    args=["ffmpeg","-v","error","-ss",str(start),"-i",str(path),"-t",str(duration),"-vn"]
    if filter_:
        args += ["-af",filter_]
    pcm=subprocess.check_output(args+["-ac","1","-ar","48000","-f","f32le","-"],timeout=30)
    samples=struct.unpack("<"+"f"*(len(pcm)//4),pcm)
    return 20*math.log10(max(1e-10,(sum(x*x for x in samples)/len(samples))**.5))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class AudioMaster(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.settings={**default_multi_audio(),"enabled":True}

    def tearDown(self):
        self.temp.cleanup()

    def render(self, name, inputs, segments, config=None, gains=None, size=(540,960)):
        out=self.root/name
        report={}
        render(inputs[0][0],out,tuple(segments),has_audio=any(a for _,a in inputs),
               size=size,clip_sources=tuple(inputs),multi_audio=config or self.settings,
               clip_gains=tuple(gains or [0]*len(inputs)),audio_report=report)
        return out,report

    def test_dry_run_never_executes_master_measurement(self):
        a=self.root/"dummy.mp4";a.write_bytes(b"not decoded")
        for cfg,gain in ((self.settings,0),(default_multi_audio(),-2)):
            with self.assertRaisesRegex(MediaError,"dry run"):
                render(a,self.root/"unused.mp4",(Interval(0,1000),),has_audio=True,
                       clip_sources=((a,True),),multi_audio=cfg,clip_gains=(gain,),dry_run=True)
        self.assertFalse((self.root/"unused.mp4").exists())

    def test_equalizes_trimmed_clips_and_measures_actual_aac(self):
        a,b=self.root/"quiet.mp4",self.root/"loud.mp4"
        tone(a,0.65);tone(b,4,880)
        original_hashes=[hashlib.sha256(p.read_bytes()).hexdigest() for p in (a,b)]
        inputs=[(a,True),(b,True)]
        segments=[Interval(350,2350),Interval(250,2250)]
        raw,_=self.render("raw.mp4",inputs,segments,default_multi_audio())
        preview,report=self.render("master.mp4",inputs,segments)
        final,final_report=self.render("final.mp4",inputs,segments,size=(1080,1920))
        self.assertGreater(abs(rms_db(raw,.5)-rms_db(raw,2.5)),12)
        self.assertLess(abs(rms_db(preview,.5)-rms_db(preview,2.5)),1.8)
        self.assertGreater(report["clips"][0]["auto_gain_db"],0)
        self.assertLess(report["clips"][1]["auto_gain_db"],0)
        self.assertEqual(report["method"],"two-pass-loudnorm")
        self.assertIsNotNone(report["baseline"]["integrated_lufs"])
        self.assertEqual(report["target_status"],"met")
        self.assertEqual(final_report["target_status"],"met")
        for path,r in [(preview,report),(final,final_report)]:
            self.assertAlmostEqual(r["output"]["integrated_lufs"],-16,delta=1)
            self.assertLessEqual(r["output"]["true_peak_dbtp"],-1.5)
            self.assertAlmostEqual(probe(path).duration_ms,4000,delta=80)
        self.assertAlmostEqual(report["output"]["integrated_lufs"],final_report["output"]["integrated_lufs"],delta=.3)
        self.assertEqual(original_hashes,[hashlib.sha256(p.read_bytes()).hexdigest() for p in (a,b)])
        # Relative manual offset survives global normalization.
        manual,m=self.render("manual.mp4",inputs,segments,gains=[-4,0])
        self.assertEqual(m["clips"][0]["manual_gain_db"],-4)
        self.assertAlmostEqual(rms_db(manual,2.5)-rms_db(manual,.5),4,delta=1.8)

    def test_silence_no_audio_short_and_low_signal(self):
        silent=self.root/"silent.mp4"
        tone(silent,0)
        out,r=self.render("silent-result.mp4",[(silent,True)],[Interval(0,2000)])
        self.assertEqual(r["method"],"low-signal-limiter")
        self.assertEqual(r["clips"][0]["auto_gain_db"],0)
        self.assertEqual(r["target_status"],"unmeasurable")
        self.assertLess(rms_db(out,.3),-75)
        video=self.root/"video.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=blue:s=160x240:d=2",
                        "-c:v","libx264","-threads","1",str(video)],check=True,timeout=30)
        out,r=self.render("noaudio.mp4",[(video,False)],[Interval(0,1000)])
        self.assertFalse(probe(out).has_audio);self.assertEqual(r["target_status"],"no-audio")
        self.assertIsNone(r["output"])
        a=self.root/"tone.mp4";tone(a,2)
        out,r=self.render("mixed.mp4",[(a,True),(video,False),(silent,True)],
                          [Interval(0,1000),Interval(0,1000),Interval(0,1000)])
        self.assertTrue(probe(out).has_audio)
        self.assertGreater(rms_db(out,.2,.4),-30)
        self.assertLess(rms_db(out,1.3,.4),-65)
        self.assertLess(rms_db(out,2.3,.4),-65)
        out,r=self.render("short.mp4",[(a,True)],[Interval(0,200)])
        self.assertEqual(r["clips"][0]["status"],"too-short")
        self.assertEqual(r["clips"][0]["auto_gain_db"],0)
        self.assertAlmostEqual(probe(out).duration_ms,200,delta=70)

    def test_light_denoise_reduces_stationary_noise_relative_to_tone(self):
        source=self.root/"noise.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=black:s=160x240:r=30:d=3",
                        "-f","lavfi","-i","sine=frequency=440:sample_rate=48000:duration=3",
                        "-f","lavfi","-i","anoisesrc=amplitude=0.006:color=white:sample_rate=48000:duration=3:seed=42",
                        "-filter_complex","[1:a][2:a]amix=inputs=2:normalize=0[a]","-map","0:v","-map","[a]",
                        "-c:v","libx264","-threads","1","-c:a","aac","-shortest",str(source)],check=True,timeout=30)
        args=[(source,True)],[Interval(0,2900)]
        raw,_=self.render("noise-off.mp4",*args)
        clean,r=self.render("noise-on.mp4",*args,{**self.settings,"denoise":"light"})
        def relative(p):
            return rms_db(p,1,1,"highpass=f=3000")-rms_db(p,1,1,"lowpass=f=1000")
        self.assertLess(relative(clean),relative(raw)-1)
        self.assertAlmostEqual(rms_db(clean,1,1,"lowpass=f=1000"),rms_db(raw,1,1,"lowpass=f=1000"),delta=1.8)
        self.assertAlmostEqual(probe(clean).duration_ms,2900,delta=80)
        self.assertEqual(r["settings"]["denoise"],"light")

    def test_denoise_preserves_onset_and_tail_clock(self):
        source=self.root/"onset.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=blue:s=160x240:r=30:d=3",
                        "-f","lavfi","-i","sine=frequency=440:sample_rate=48000:duration=1",
                        "-af","adelay=500:all=1,apad=whole_dur=3","-c:v","libx264","-threads","1",
                        "-c:a","aac","-t","3",str(source)],check=True,timeout=30)
        args=[(source,True)],[Interval(0,2500)]
        a,_=self.render("sync-off.mp4",*args)
        b,_=self.render("sync-on.mp4",*args,{**self.settings,"denoise":"light"})
        def boundaries(path):
            raw=subprocess.check_output(["ffmpeg","-v","error","-i",str(path),"-vn","-ac","1","-ar","48000","-f","f32le","-"],timeout=30)
            pcm=struct.unpack("<"+"f"*(len(raw)//4),raw)
            active=[i//48 for i in range(0,len(pcm)-480,480) if (sum(x*x for x in pcm[i:i+480])/480)**.5 > .015]
            return active[0],active[-1]
        a_start,a_end=boundaries(a);b_start,b_end=boundaries(b)
        self.assertAlmostEqual(a_start,500,delta=20)
        self.assertAlmostEqual(b_start,a_start,delta=10)
        self.assertAlmostEqual(b_end,a_end,delta=10)

    def test_manual_gain_without_master_retains_bounded_limiter(self):
        a=self.root/"hot.mp4";tone(a,6.5)
        out,r=self.render("manual-hot.mp4",[(a,True)],[Interval(0,2500)],default_multi_audio(),[12])
        self.assertEqual(r["method"],"manual-gain-limiter")
        self.assertLess(r["output"]["true_peak_dbtp"],0)
        self.assertEqual(r["target_status"],"not-requested")
