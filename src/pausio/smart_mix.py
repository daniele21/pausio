"""Versioned FFmpeg mix policy shared by v11 replay, Director and MCP."""

from __future__ import annotations

# default, minimum, maximum. Depth is the maximum reduction, not a gain boost.
FIELDS = {
    "music_duck_db": (9, 0, 24),
    "effect_duck_db": (3, 0, 18),
    "accent_duck_db": (4, 0, 12),
    "threshold_db": (-34, -55, -12),
    "attack_ms": (15, 1, 200),
    "release_ms": (350, 50, 2000),
    "level_match_db": (4, 0, 8),
    "ceiling_db": (-2, -9, -1),
}
MODES = ("inherit", "on", "off")
DEFAULT = {k: v[0] for k, v in FIELDS.items()}


def schema(profile=False):
    props = {
        k: {"type": "integer", "minimum": lo, "maximum": hi} for k, (_, lo, hi) in FIELDS.items()
    }
    for key, prop in props.items():
        if key.endswith("_ms"):
            prop.update({"x-unit": "ms", "x-clock": "none"})
        else:
            prop["x-unit"] = "dB"
    if profile:
        props["mode"] = {"type": "string", "enum": list(MODES)}
    return {
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


def validate(config, profile=False):
    if not isinstance(config, dict) or set(config) != set(schema(profile)["required"]):
        raise ValueError("Configurazione mix incompleta.")
    if profile and config["mode"] not in MODES:
        raise ValueError("Modalità mix non valida.")
    for key, (_, low, high) in FIELDS.items():
        if type(config[key]) is not int or not low <= config[key] <= high:
            raise ValueError(f"Valore mix non valido per {key}.")


def resolve(mix, settings):
    result = dict(mix)
    config = dict(settings.get("smart_mix", {}))
    mode = config.pop("mode", "inherit")
    if mode == "on":
        result["smart_mix"] = config
    elif mode == "off":
        result.pop("smart_mix", None)
    return result


def correction(clip, config):
    """Match only known Brand Kit effects by their pinned digest, never speech."""
    if not config or clip.get("bus") not in ("sfx", "riser"):
        return 0
    from .sound_library import CATALOG

    item = next((x for x in CATALOG.values() if x["sha256"] == clip["asset_sha256"]), None)
    if not item or item["role"] == "music":
        return 0
    bound = config["level_match_db"]
    return max(-bound, min(bound, round(-20 - item["max_momentary_lufs"])))


def _duck(cfg, depth):
    # Parallel dry fraction provides a hard floor even on loud dialogue.
    threshold = 10 ** (cfg["threshold_db"] / 20)
    wet = 1 - 10 ** (-depth / 20)
    return (
        f"sidechaincompress=threshold={threshold:.8f}:ratio=8:attack={cfg['attack_ms']}"
        f":release={cfg['release_ms']}:mix={wet:.8f}:detection=rms:link=maximum"
    )


def combine(chains, effects, cfg, remaining_samples):
    """Route post-fader narration + VO as key. Keep the body clock as first input."""
    groups = {"speech": ["[voice]"], "bed": [], "accent": []}
    for i, (_, clip) in enumerate(effects):
        bus = clip.get("bus")
        group = {"voiceover": "speech", "music": "bed"}.get(bus, "accent")
        groups[group].append(f"[fx{i}]")

    def mix(labels, out, first=False):
        filt = (
            "anull"
            if len(labels) == 1
            else (
                f"amix=inputs={len(labels)}:duration={'first' if first else 'longest'}:dropout_transition=0:normalize=0"
            )
        )
        chains.append("".join(labels) + filt + out)

    for name, labels in groups.items():
        if labels:
            mix(labels, f"[{name}]", name == "speech")
    layers = {k: f"[{k}]" for k, v in groups.items() if v}

    def duck(key, target, depth):
        if not depth or key not in layers or target not in layers:
            return
        tag = key + target
        chains.append(f"{layers[key]}asplit=2[{tag}dry][{tag}key]")
        layers[key] = f"[{tag}dry]"
        # Pad short accent keys so they cannot truncate the music.
        chains.append(
            f"[{tag}key]apad=whole_len={remaining_samples},asetnsamples=n=480:p=1[{tag}pad]"
        )
        chains.append(
            f"{layers[target]}asetnsamples=n=480:p=0[{tag}target];[{tag}target][{tag}pad]"
            + _duck(cfg, depth)
            + f"[{tag}out]"
        )
        layers[target] = f"[{tag}out]"

    duck("accent", "bed", cfg["accent_duck_db"])
    duck("speech", "bed", cfg["music_duck_db"])
    duck("speech", "accent", cfg["effect_duck_db"])
    mix(list(layers.values()), "[mixeda]", True)


def limiter(cfg):
    limit = 10 ** (cfg["ceiling_db"] / 20)
    return f"alimiter=limit={limit:.8f}:attack=5:release=80:level=0:latency=1"
