"""Private, content-pinned vertical end cards. No user-supplied paths."""
from hashlib import sha256
from pathlib import Path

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


def append_card(args, filters, config, size, body_ms, video, audio, directory=None):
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
    filters.extend([
        f"{video}{fmt}[bodyv]",
        f"[{idx}:v:0]{motion}scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,{fmt}[cardv]",
        f"{source}{afmt}{body_ms*48},asetpts=PTS-STARTPTS[bodya]",
        f"[{idx}:a:0]{afmt}{duration*48},asetpts=PTS-STARTPTS[carda]",
        "[bodyv][bodya][cardv][carda]concat=n=2:v=1:a=1[finalv][finala]",
    ])
    return "[finalv]", "[finala]"


def tail_ms(tape):
    profile = tape.view.style_profile or {}
    return CARDS.get(profile.get("outro", {}).get("template"), (0, None))[0]
