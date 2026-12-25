"""Local adaptations of official HyperFrames registry components (Apache-2.0).

Upstream: heygen-com/hyperframes at 7c09b18988346d5a7d28bf47c5b6b4b5bfd6149a.
Original editable HTML and license: third_party/hyperframes/.
Changes: Pausio geometry/typography, bounded input, local GSAP, semantic beats,
no sounds, network, standalone demo content or independently running timelines.
"""
from __future__ import annotations

import html
import re

REVISION = "7c09b18988346d5a7d28bf47c5b6b4b5bfd6149a"
COMPONENTS = {
    "editorial-hook": ("titlecard-calm",),
    "worked-example": ("text-stagger", "beat-timeline"),
    "evidence-metric": ("number-pop-in",),
    "comparison": ("beat-timeline",),
    "process-flow": ("beat-timeline",),
    "key-takeaway": ("titlecard-lockup",),
}

# Adapted registry fragments: source component selectors retained for inspection.
CSS = """
.hf-transition-text-stagger,.hf-transition-number-pop-in{display:inline-flex;white-space:pre;gap:0}
.hf-transition-text-stagger span,.hf-transition-number-pop-in span{display:inline-block;white-space:pre;will-change:transform,opacity}
.hf-transition-number-pop-in span{transform:translateY(var(--hf-number-y,0px)) scale(var(--hf-number-scale,1));filter:blur(var(--hf-number-blur,0px))}
.tc-kicker,.tl-label{letter-spacing:-.015em}
.tc-headline,.tl-wordmark{letter-spacing:-.035em}
"""


def part(template, node):
    """Select an official component fragment from trusted compiler atoms."""
    atom = node["atom"]
    if template == "editorial-hook":
        return "titlecard-calm", {"surface": "", "heading": "tc-kicker",
                                  "emphasis": "tc-headline"}[atom]
    if template == "key-takeaway":
        return "titlecard-lockup", {"surface": "", "heading": "tl-label",
                                    "rule": "tl-rule", "emphasis": "tl-wordmark"}[atom]
    if template == "evidence-metric" and atom == "number":
        return "number-pop-in", "hf-transition-number-pop-in"
    if template == "worked-example" and atom == "body":
        return "text-stagger", "hf-transition-text-stagger"
    if template in ("worked-example", "comparison", "process-flow"):
        names = {"surface": "bt-stack", "label": "bt-index", "heading": "bt-title",
                 "body": "bt-subtitle", "emphasis": "bt-title", "tag": "bt-title"}
        if atom in names:
            return "beat-timeline", names[atom]
    return None, ""


def fragment(template, node):
    """Return only escaped, inert HTML and fixed class names."""
    component, cls = part(template, node)
    attrs = f' class="{cls}" data-registry-component="{component}"' if cls else ""
    if node["kind"] == "shape":
        return attrs, ""
    value = node["value"]
    # text-stagger.html splits words; preserve the supplied whitespace.
    # number-pop-in.html splits characters; use contiguous digits, no invented units.
    if component == "text-stagger":
        units = re.findall(r"\S+\s*|\s+", value)
    elif component == "number-pop-in":
        units = list(value)
    else:
        return attrs, html.escape(value, quote=True)
    return attrs, "".join(f"<span>{html.escape(unit, quote=True)}</span>" for unit in units)


def lockup(template, fragments):
    """Retain the upstream titlecard lockup structure around its typography."""
    wrappers = {"editorial-hook": "tc-lockup", "key-takeaway": "tl-lockup"}
    if template in wrappers:
        component = COMPONENTS[template][0]
        return (f'<div class="{wrappers[template]}" data-registry-component="{component}" '
                f'style="position:absolute;inset:0">{fragments}</div>')
    return fragments


def timeline(template, nodes):
    """Adapt registry motion to one paused, seekable composition timeline."""
    lines, beats = [], {}
    for i, node in enumerate(nodes):
        if not node.get("enter"):
            continue
        component, _ = part(template, node)
        at = node["enter"] / 1000
        if component == "text-stagger":
            # Official per-word fromTo; restrained displacement and less blur.
            count = len(re.findall(r"\S+\s*|\s+", node["value"]))
            stagger = min(.055, .20 / max(1, count - 1))
            lines.append(f'tl.fromTo("#a{i} span",{{opacity:0,y:18,filter:"blur(4px)"}},'
                         f'{{opacity:1,y:0,filter:"blur(0px)",duration:0.32,stagger:{stagger:.4f},ease:"power3.out"}},{at:.3f});')
        elif component == "number-pop-in":
            # Official per-character custom-property animation, without bounce.
            lines.append(f'tl.fromTo("#a{i} span",{{opacity:0,"--hf-number-y":"14px",'
                         f'"--hf-number-scale":0.95,"--hf-number-blur":"3px"}},'
                         f'{{opacity:1,"--hf-number-y":"0px","--hf-number-scale":1,'
                         f'"--hf-number-blur":"0px",duration:0.28,stagger:0.035,ease:"power2.out"}},{at:.3f});')
        else:
            beats.setdefault(node["enter"], []).append(f"#a{i}")
    # beat-timeline.html: reveal semantic rows together at named cue times.
    for i, (at, selectors) in enumerate(sorted(beats.items())):
        targets = '["' + '","'.join(selectors) + '"]'
        lines.append(f'gsap.set({targets},{{opacity:0,y:18,scale:0.99}});'
                     f'tl.addLabel("beat{i+1}",{at/1000:.3f});'
                     f'tl.to({targets},{{opacity:1,y:0,scale:1,duration:0.28,ease:"power2.out"}},"beat{i+1}");')
    if lines:
        lines.append("tl.seek(0);")
    return "\n".join(lines)
