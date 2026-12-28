"""Private, content-pinned vertical end cards. No user-supplied paths."""
from hashlib import sha256
from pathlib import Path

MUSIC = {
    "15f7c36196eaca95009e221d5b8ced5170c3f692d9e8de3bc8aa8eab423b5e5d": (25326, -1),  # Forward Thinking
    "25e201d7a41b6cf3435e532c8854554e39e06d6255a0430c9042ce40bed9963a": (24790, 1),  # Human Intelligence
    "f5a112fe0670b3cb091839e6c0993cd977ebdcfd3968e1a2d21d60b89cc60dad": (25351, -2),  # Strategic Vision
}

CARDS = {
    "A": (4600, "6978baed4c68c77ba7d1e258426161b07f2875056721afd1f5f7acfb743f58a2"),
    "B": (2900, "07c2180be810a3435988cd02b3734292837fc0392a60d1211f31782a90c79f31"),
}


def validate(value):
    if not isinstance(value, dict) or not set(value) <= {"template", "text", "topic"} or value.get("template") not in ("A", "B", "off"):
        raise ValueError("Outro: scegli A, B oppure off.")
    key = value["template"]
    if ("topic" in value and "text" not in value) or (key == "off" and len(value) != 1):
        raise ValueError("Configurazione outro non valida.")
    for field, limit in (("text", 96 if key == "A" else 48), ("topic", 28)):
        if field in value:
            s = value[field]
            if (not isinstance(s, str) or not 1 <= len(s) <= limit or not s.strip()
                    or not s.isprintable() or any(c in s for c in "{}\\")
                    or any(len(word) > 22 for word in s.split())):
                raise ValueError(f"Outro {key}: {field} richiede da 1 a {limit} caratteri stampabili.")
    return dict(value)


def asset(key):
    duration, digest = CARDS[key]
    path = Path.home() / ".pausio" / "outros" / (digest + ".mp4")
    if (path.is_symlink() or not path.is_file() or path.stat().st_size > 524288
            or sha256(path.read_bytes()).hexdigest() != digest):
        raise ValueError(f"Installa il pacchetto brand locale. Outro {key} assente o modificata.")
    return path, duration


def append_card(args, filters, config, size, body_ms, video, audio, directory=None, *, effects=(), mix=None):
    key = validate(config)["template"]
    if key == "off":
        return video, audio
    path, duration = asset(key)
    idx = args.count("-i")
    args.extend(["-protocol_whitelist", "file", "-f", "mov", "-i", str(path)])
    from .signature_motion import layer
    motion = layer(config, directory) if "text" in config else ""
    w, h = size
    fmt = "fps=30,setsar=1,format=yuv420p,setpts=PTS-STARTPTS"
    afmt = "aresample=48000,aformat=channel_layouts=stereo,apad,atrim=end_sample="
    source = audio or "anullsrc=r=48000:cl=stereo,"
    card_audio = f"[{idx}:a:0]"
    for music_path, clip in effects:
        if key != "A" or not clip.get("outro_music"):
            continue
        bus = (mix or {}).get("buses", {}).get("music", {})
        if clip.get("muted") or (mix or {}).get("fx_muted") or bus.get("muted"):
            card_audio = "anullsrc=r=48000:cl=stereo,"
            break
        offset, gain = MUSIC[clip["asset_sha256"]]
        index = args.count("-i")
        args.extend(["-protocol_whitelist", "file", "-f", "mp3", "-i", str(music_path)])
        card_audio = (f"[{index}:a:0]aresample=48000,atrim=start_sample={offset*48}:"
                      f"end_sample={(offset+duration)*48},asetpts=PTS-STARTPTS,"
                      f"volume={gain}dB,afade=t=in:d=0.07,afade=t=out:st=4.14:d=0.46,")
        break
    filters.extend([
        f"{video}{fmt}[bodyv]",
        f"[{idx}:v:0]{motion}scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,{fmt}[cardv]",
        f"{source}{afmt}{body_ms*48},asetpts=PTS-STARTPTS[bodya]",
        f"{card_audio}{afmt}{duration*48},asetpts=PTS-STARTPTS[carda]",
        "[bodyv][bodya][cardv][carda]concat=n=2:v=1:a=1[finalv][finala]",
    ])
    return "[finalv]", "[finala]"


def tail_ms(tape):
    profile = tape.view.style_profile or {}
    return CARDS.get(profile.get("outro", {}).get("template"), (0, None))[0]
