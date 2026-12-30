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

    def test_voice_profile_and_medium_denoise_validation(self):
        from pausio.project_commands import validate_multi_audio, validate_audio_mix, ProjectFormatError, ProjectTape
        legacy = {k: v for k, v in default_multi_audio().items() if k != "voice_profile"}
        self.assertEqual(validate_multi_audio(legacy)["voice_profile"], "off")
        for profile in ("off", "clean", "broadcast"):
            for denoise in ("off", "light", "medium", "noisy_room"):
                cfg = {**legacy, "denoise": denoise, "voice_profile": profile}
                self.assertEqual(validate_multi_audio(cfg)["voice_profile"], profile)
                self.assertEqual(validate_multi_audio(cfg)["denoise"], denoise)
        for bad in ({"voice_profile": "robot"}, {"voice_profile": True}, {"denoise": "heavy"}, {"extra": 1}):
            with self.assertRaises(ProjectFormatError):
                validate_multi_audio({**default_multi_audio(), **bad})
        base_mix = {"voice_gain_db": 0, "voice_muted": False, "fx_gain_db": 0, "fx_muted": False}
        legacy_buses = {b: {"gain_db": 0, "muted": False} for b in ("music", "riser", "sfx")}
        self.assertNotIn("voiceover", validate_audio_mix({**base_mix, "buses": legacy_buses})["buses"])
        vo_buses = {**legacy_buses, "voiceover": {"gain_db": -2, "muted": False}}
        self.assertEqual(validate_audio_mix({**base_mix, "buses": vo_buses})["buses"]["voiceover"]["gain_db"], -2)
        with self.assertRaises(ProjectFormatError):
            validate_audio_mix({**base_mix, "buses": {**legacy_buses, "other": {"gain_db": 0, "muted": False}}})
        # Voiceover clips allow up to 600s; music/sfx remain capped at 180s.
        from pausio.project_commands import MULTI_SOURCE_MEDIA
        source = {"sha256": "a" * 64, "filename": "a.mp4", "duration_ms": 600_000, "has_audio": True}
        tape = ProjectTape(MULTI_SOURCE_MEDIA).append("clip.add", {
            "clip_id": "d" * 32, "source": source, "start_ms": 0, "end_ms": 600_000
        })
        vo_clip = {"id": "b" * 32, "asset_sha256": "c" * 64, "filename": "vo.wav",
                   "start_ms": 0, "duration_ms": 300_000, "gain_db": 0, "bus": "voiceover"}
        self.assertEqual(tape.append("audio.add", {"clip": vo_clip}).view.audio_clips[0]["duration_ms"], 300_000)
        with self.assertRaises(ProjectFormatError):
            tape.append("audio.add", {"clip": {**vo_clip, "bus": "music"}})

    def test_noisy_room_preserves_duration_and_attenuates_quiet_floor(self):
        from pausio.audio_master import clip_chain
        from pausio.project_commands import MULTI_SOURCE_MEDIA, ProjectTape
        source = self.root / "room.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "aevalsrc=0.25*sin(2*PI*440*t)*between(t\\,1\\,2):s=48000:d=3",
                        "-f", "lavfi", "-i", "anoisesrc=amplitude=0.04:sample_rate=48000:duration=3:seed=8",
                        "-filter_complex", "[0:a][1:a]amix=inputs=2:normalize=0[a]",
                        "-map", "[a]", str(source)], check=True, timeout=30)
        floor, tone_levels = [], []
        for mode in ("medium", "noisy_room"):
            out = self.root / (mode + ".wav")
            expr = clip_chain(0, 3, True, denoise=mode).removeprefix("[0:a:0]")
            subprocess.run(["ffmpeg", "-v", "error", "-i", str(source),
                            "-af", expr, str(out)], check=True, timeout=30)
            self.assertEqual(len(subprocess.check_output(
                ["ffmpeg", "-v", "error", "-i", str(out), "-ac", "1", "-f", "s16le", "-"],
                timeout=30)), 3 * 48000 * 2)
            floor.append(rms_db(out, .2))
            tone_levels.append(rms_db(out, 1.2))
        self.assertLess(floor[1], floor[0] - 3)
        self.assertAlmostEqual(*tone_levels, delta=1)
        tape = ProjectTape(MULTI_SOURCE_MEDIA).append("clip.add", {
            "source": {"sha256": "a"*64, "filename": "test.mp4", "duration_ms": 3000, "has_audio": True},
            "clip_id": "b"*32, "start_ms": 0, "end_ms": 3000})
        edited = tape.append("audio.master.configure", {**self.settings, "denoise": "noisy_room"})
        self.assertEqual(ProjectTape.from_dict(edited.as_dict()).undo().redo().view, edited.view)

    def test_voice_polish_profiles_and_medium_denoise_render(self):
        source = self.root / "voice.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=160x240:r=30:d=3",
                        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3",
                        "-f", "lavfi", "-i", "anoisesrc=amplitude=0.01:color=white:sample_rate=48000:duration=3:seed=7",
                        "-filter_complex", "[1:a][2:a]amix=inputs=2:normalize=0[a]", "-map", "0:v", "-map", "[a]",
                        "-c:v", "libx264", "-threads", "1", "-c:a", "aac", "-shortest", str(source)],
                       check=True, timeout=30)
        for profile in ("clean", "broadcast"):
            out, report = self.render(f"polish-{profile}.mp4", [(source, True)], [Interval(0, 2500)],
                                      {**self.settings, "denoise": "medium", "voice_profile": profile})
            self.assertEqual(report["settings"]["voice_profile"], profile)
            self.assertEqual(report["settings"]["denoise"], "medium")
            self.assertEqual(report["method"], "two-pass-loudnorm")
            self.assertEqual(report["target_status"], "met")
            self.assertAlmostEqual(probe(out).duration_ms, 2500, delta=80)

    def test_voiceover_independent_of_fx_mute_and_works_on_silent_video(self):
        from pausio.audio_master import mix_chains
        from pausio.composition_assets import ingest
        from pausio.media_library import MediaLibrary
        cam = self.root / "cam.mp4"
        tone(cam, 0.5, frequency=220, duration=3)
        silent = self.root / "silent_cam.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=160x240:r=30:d=3",
                        "-c:v", "libx264", "-threads", "1", str(silent)], check=True, timeout=30)
        vo = self.root / "vo.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:duration=2",
                        str(vo)], check=True, timeout=30)
        with MediaLibrary(self.root / "lib") as lib:
            lib.create_session("s1", "VO test")
            with vo.open("rb") as f:
                row = ingest(lib, "s1", "vo.wav", f, vo.stat().st_size, "voiceover")
            self.assertEqual(row["role"], "voiceover")
        clip = {"id": "b" * 32, "asset_sha256": row["sha256"], "filename": "vo.wav",
                "start_ms": 200, "duration_ms": 1800, "gain_db": 0, "bus": "voiceover", "muted": False}
        mix = {"voice_gain_db": 0, "voice_muted": True, "fx_gain_db": -24, "fx_muted": True,
               "buses": {b: {"gain_db": 0, "muted": False} for b in ("music", "riser", "sfx", "voiceover")}}
        # Pure graph check: voiceover chain applies polish and ignores fx_muted / fx_gain_db.
        chains = mix_chains([(vo, clip)], mix, 2500, 1, denoise="medium", voice_profile="clean")
        vo_chain = chains[1]
        self.assertIn("highpass=f=80", vo_chain)
        self.assertIn("afftdn=nr=12", vo_chain)
        self.assertIn("volume=0dB", vo_chain)
        # Real render with camera muted AND fx muted: voiceover must still be audible.
        out = self.root / "vo-cam-muted.mp4"
        report = {}
        render(cam, out, (Interval(0, 2500),), has_audio=True, size=(540, 960),
               clip_sources=((cam, True),), multi_audio={**self.settings, "voice_profile": "clean"},
               clip_gains=(0,), audio_fx=((vo, clip),), audio_mix=mix, audio_report=report)
        self.assertGreater(rms_db(out, 0.5, 0.8), -30)
        self.assertEqual(report["target_status"], "met")
        # Real render on a silent video (no camera audio track) produces audible output.
        out_silent = self.root / "vo-silent.mp4"
        report_silent = {}
        render(silent, out_silent, (Interval(0, 2500),), has_audio=True, size=(540, 960),
               clip_sources=((silent, False),), multi_audio={**self.settings, "voice_profile": "broadcast"},
               clip_gains=(0,), audio_fx=((vo, clip),), audio_mix=mix, audio_report=report_silent)
        self.assertTrue(probe(out_silent).has_audio)
        self.assertGreater(rms_db(out_silent, 0.5, 0.8), -30)

    def test_clip_speed_atempo_and_mute_render(self):
        from pausio.audio_master import _atempo_chain
        from pausio.project_commands import MULTI_SOURCE_MEDIA, ProjectFormatError, ProjectTape, multi_output_clips
        self.assertEqual(_atempo_chain(100), "")
        self.assertEqual(_atempo_chain(300), "atempo=2.000,atempo=1.5000")
        self.assertEqual(_atempo_chain(50), "atempo=0.5000")
        src = {"sha256": "a" * 64, "filename": "a.mp4", "duration_ms": 10_000, "has_audio": True}
        tape = ProjectTape(MULTI_SOURCE_MEDIA).append("clip.add", {
            "clip_id": "d" * 32, "source": src, "start_ms": 0, "end_ms": 4000
        })
        fast = tape.append("clip.speed.set", {"clip_id": "d" * 32, "speed_pct": 200})
        self.assertEqual(multi_output_clips(fast)[0]["output_end_ms"], 2000)
        reset = fast.append("clip.speed.set", {"clip_id": "d" * 32, "speed_pct": 100})
        self.assertNotIn("speed_pct", reset.view.clips[0])
        with self.assertRaises(ProjectFormatError):
            tape.append("clip.speed.set", {"clip_id": "d" * 32, "speed_pct": 450})

        clip_file = self.root / "speed.mp4"
        tone(clip_file, 1.0, frequency=440, duration=4)
        out = self.root / "speed-2x.mp4"
        render(clip_file, out, (Interval(0, 4000),), has_audio=True, size=(540, 960),
               clip_sources=((clip_file, True),), multi_audio=default_multi_audio(),
               clip_gains=(0,), clip_speeds=(200,), clip_mutes=(False,))
        self.assertAlmostEqual(probe(out).duration_ms, 2000, delta=120)
        self.assertGreater(rms_db(out, 0.3, 0.6), -30)
        out_muted = self.root / "speed-muted.mp4"
        render(clip_file, out_muted, (Interval(0, 4000),), has_audio=True, size=(540, 960),
               clip_sources=((clip_file, True),), multi_audio=default_multi_audio(),
               clip_gains=(0,), clip_speeds=(200,), clip_mutes=(True,))
        self.assertAlmostEqual(probe(out_muted).duration_ms, 2000, delta=120)
        self.assertLess(rms_db(out_muted, 0.3, 0.6), -70)
