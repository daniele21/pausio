"""Pure deterministic output-time ripple remapper for cuts and speed changes.

Maps half-open integer millisecond intervals ``[start_ms, end_ms)`` from an old
clip list's output clock onto a new clip list's output clock without any
FFmpeg, SQLite, filesystem, or UI dependencies.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
from typing import Any

from . import scene_templates


def clip_output_duration_ms(clip: dict[str, Any]) -> int:
    """Return the exact output duration of a single clip in integer ms."""
    speed = clip.get("speed_pct", 100)
    return round((int(clip["end_ms"]) - int(clip["start_ms"])) * 100 / speed)


def total_output_ms(clips: list[dict[str, Any]]) -> int:
    """Return the total output duration of a clip sequence in integer ms."""
    return sum(clip_output_duration_ms(c) for c in clips)


@dataclass(frozen=True)
class _ClipSpan:
    asset_id: str
    src_start: int
    src_end: int
    out_start: int
    out_end: int


@dataclass(frozen=True)
class _Piece:
    old_start: int
    old_end: int
    new_start: int
    new_end: int


def _build_spans(clips: list[dict[str, Any]]) -> list[_ClipSpan]:
    spans: list[_ClipSpan] = []
    cursor = 0
    for clip in clips:
        dur = clip_output_duration_ms(clip)
        if dur <= 0:
            continue
        spans.append(
            _ClipSpan(
                asset_id=clip["asset_id"],
                src_start=int(clip["start_ms"]),
                src_end=int(clip["end_ms"]),
                out_start=cursor,
                out_end=cursor + dur,
            )
        )
        cursor += dur
    return spans


def _linear_map(t: int, src_a: int, src_b: int, dst_a: int, dst_b: int) -> int:
    src_len = src_b - src_a
    if src_len <= 0:
        return dst_a
    return dst_a + round((t - src_a) * (dst_b - dst_a) / src_len)


class OutputTimeMapper:
    """Maps output-time instants and intervals across cuts and speed changes."""

    def __init__(self, pieces: list[_Piece], new_total_ms: int) -> None:
        self.pieces: tuple[_Piece, ...] = tuple(pieces)
        self.new_total_ms = max(0, int(new_total_ms))

    def map_instant(self, t: int) -> int | None:
        """Map an old output timestamp onto the new output clock, or ``None`` if cut."""
        if not self.pieces or t < 0:
            return None
        for piece in self.pieces:
            if piece.old_start <= t < piece.old_end:
                return max(
                    0,
                    min(
                        self.new_total_ms,
                        _linear_map(t, piece.old_start, piece.old_end, piece.new_start, piece.new_end),
                    ),
                )
        last = self.pieces[-1]
        if t == last.old_end:
            return max(0, min(self.new_total_ms, last.new_end))
        return None

    def map_slices(
        self,
        start_ms: int,
        duration_ms: int,
        *,
        min_duration_ms: int = 1,
    ) -> list[tuple[int, int, int, int]]:
        """Map ``[start_ms, start_ms + duration_ms)`` into per-piece synced slices.

        Returns ``[(old_lo, old_hi, new_start_ms, new_duration_ms), ...]`` for
        every intersecting piece, preserving source continuity around cuts.
        """
        if self.new_total_ms <= 0 or duration_ms <= 0:
            return []
        end_ms = start_ms + duration_ms
        slices: list[tuple[int, int, int, int]] = []
        for piece in self.pieces:
            lo = max(start_ms, piece.old_start)
            hi = min(end_ms, piece.old_end)
            if lo >= hi:
                continue
            n_lo = max(
                0,
                min(
                    self.new_total_ms,
                    _linear_map(lo, piece.old_start, piece.old_end, piece.new_start, piece.new_end),
                ),
            )
            n_hi = max(
                n_lo,
                min(
                    self.new_total_ms,
                    _linear_map(hi, piece.old_start, piece.old_end, piece.new_start, piece.new_end),
                ),
            )
            new_dur = n_hi - n_lo
            if n_lo >= self.new_total_ms or new_dur < min_duration_ms:
                continue
            if n_lo + new_dur > self.new_total_ms:
                new_dur = self.new_total_ms - n_lo
                if new_dur < min_duration_ms:
                    continue
            slices.append((lo, hi, n_lo, new_dur))
        return slices

    def map_interval(
        self,
        start_ms: int,
        duration_ms: int,
        *,
        min_duration_ms: int = 1,
        max_duration_ms: int | None = None,
    ) -> tuple[int, int] | None:
        """Map ``[start_ms, start_ms + duration_ms)`` onto the new output clock.

        Returns ``(new_start_ms, new_duration_ms)`` or ``None`` if the interval
        was completely removed or collapsed below ``min_duration_ms``.
        """
        if self.new_total_ms <= 0 or duration_ms <= 0:
            return None
        end_ms = start_ms + duration_ms
        mapped_start: int | None = None
        mapped_end: int | None = None
        for piece in self.pieces:
            lo = max(start_ms, piece.old_start)
            hi = min(end_ms, piece.old_end)
            if lo >= hi:
                continue
            n_lo = _linear_map(lo, piece.old_start, piece.old_end, piece.new_start, piece.new_end)
            n_hi = _linear_map(hi, piece.old_start, piece.old_end, piece.new_start, piece.new_end)
            if mapped_start is None or n_lo < mapped_start:
                mapped_start = n_lo
            if mapped_end is None or n_hi > mapped_end:
                mapped_end = n_hi
        if mapped_start is None or mapped_end is None:
            return None
        new_start = max(0, min(mapped_start, self.new_total_ms))
        new_end = max(new_start, min(mapped_end, self.new_total_ms))
        new_dur = new_end - new_start
        if max_duration_ms is not None and new_dur > max_duration_ms:
            new_dur = max_duration_ms
        if new_start >= self.new_total_ms or new_dur < min_duration_ms:
            return None
        if new_start + new_dur > self.new_total_ms:
            new_dur = self.new_total_ms - new_start
            if new_dur < min_duration_ms:
                return None
        return new_start, new_dur


def build_clip_mapper(
    old_clips: list[dict[str, Any]],
    new_clips: list[dict[str, Any]],
) -> OutputTimeMapper:
    """Align ``old_clips`` and ``new_clips`` by matching ``asset_id`` and source overlap."""
    old_spans = _build_spans(old_clips)
    new_spans = _build_spans(new_clips)
    new_total = total_output_ms(new_clips)
    pieces: list[_Piece] = []

    i = 0
    j = 0
    while i < len(old_spans) and j < len(new_spans):
        osp = old_spans[i]
        nsp = new_spans[j]
        if osp.asset_id != nsp.asset_id:
            old_next = next((k for k in range(i + 1, len(old_spans)) if old_spans[k].asset_id == nsp.asset_id), None)
            new_next = next((k for k in range(j + 1, len(new_spans)) if new_spans[k].asset_id == osp.asset_id), None)
            if old_next is None and new_next is not None:
                j += 1
            elif new_next is None and old_next is not None:
                i += 1
            elif old_next is not None and new_next is not None:
                if (old_next - i) <= (new_next - j):
                    i += 1
                else:
                    j += 1
            else:
                i += 1
            continue

        lo = max(osp.src_start, nsp.src_start)
        hi = min(osp.src_end, nsp.src_end)
        if lo < hi:
            o_a = max(osp.out_start, min(osp.out_end, _linear_map(lo, osp.src_start, osp.src_end, osp.out_start, osp.out_end)))
            o_b = max(o_a, min(osp.out_end, _linear_map(hi, osp.src_start, osp.src_end, osp.out_start, osp.out_end)))
            n_a = max(nsp.out_start, min(nsp.out_end, _linear_map(lo, nsp.src_start, nsp.src_end, nsp.out_start, nsp.out_end)))
            n_b = max(n_a, min(nsp.out_end, _linear_map(hi, nsp.src_start, nsp.src_end, nsp.out_start, nsp.out_end)))
            if o_b > o_a and n_b > n_a:
                pieces.append(_Piece(o_a, o_b, n_a, n_b))
            if osp.src_end <= nsp.src_end:
                i += 1
            if nsp.src_end <= osp.src_end:
                j += 1
        elif osp.src_end <= nsp.src_start:
            i += 1
        else:
            j += 1

    coalesced: list[_Piece] = []
    for piece in pieces:
        if coalesced:
            prev = coalesced[-1]
            same_rate = (
                (prev.new_end - prev.new_start) * (piece.old_end - piece.old_start)
                == (piece.new_end - piece.new_start) * (prev.old_end - prev.old_start)
            )
            if prev.old_end == piece.old_start and prev.new_end == piece.new_start and same_rate:
                coalesced[-1] = _Piece(prev.old_start, piece.old_end, prev.new_start, piece.new_end)
                continue
        coalesced.append(piece)

    return OutputTimeMapper(coalesced, new_total)


def _clamp_fades(row: dict[str, Any], new_dur: int) -> None:
    has_in = "fade_in_ms" in row
    has_out = "fade_out_ms" in row
    if not (has_in or has_out):
        return
    fade_in = int(row.get("fade_in_ms", 0) or 0)
    fade_out = int(row.get("fade_out_ms", 0) or 0)
    if fade_in + fade_out > new_dur:
        new_out = min(fade_out, new_dur)
        new_in = max(0, min(fade_in, new_dur - new_out))
        if has_out:
            row["fade_out_ms"] = new_out
        if has_in:
            row["fade_in_ms"] = new_in


def remap_commands(
    commands: list[dict[str, Any]],
    mapper: OutputTimeMapper,
) -> list[dict[str, Any]]:
    """Return a deep-copied list of commands rippled through ``mapper``.

    Remaps output-timed placement commands (``audio.add``, ``image.overlay.add``,
    ``video.overlay.add``, ``scene.template.add``). Drops placements removed or
    collapsed below their schema minimum duration. Leaves source-timed and
    global commands unchanged.
    """
    specs = {
        "audio.add": "clip",
        "image.overlay.add": "image",
        "video.overlay.add": "video",
        "scene.template.add": "scene",
    }
    remapped: list[dict[str, Any]] = []
    for cmd in commands:
        if not isinstance(cmd, dict):
            remapped.append(deepcopy(cmd))
            continue
        cmd_type = cmd.get("type")
        field = specs.get(cmd_type) if isinstance(cmd_type, str) else None
        if field is None:
            remapped.append(deepcopy(cmd))
            continue
        payload = cmd.get("payload")
        if not isinstance(payload, dict) or not isinstance(payload.get(field), dict):
            remapped.append(deepcopy(cmd))
            continue
        row = deepcopy(payload[field])
        start = row.get("start_ms")
        dur = row.get("duration_ms")
        if type(start) is not int or type(dur) is not int:
            remapped.append(deepcopy(cmd))
            continue

        if cmd_type == "audio.add":
            bus = row.get("bus", "fx")
            if bus == "music":
                mapped = mapper.map_interval(start, dur, min_duration_ms=1, max_duration_ms=dur)
                if mapped is None:
                    continue
                new_start, new_dur = mapped
                row["start_ms"] = new_start
                row["duration_ms"] = new_dur
                _clamp_fades(row, new_dur)
                new_payload = deepcopy(payload)
                new_payload[field] = row
                remapped.append({"type": cmd_type, "payload": new_payload})
                continue

            slices = mapper.map_slices(start, dur, min_duration_ms=1)
            if not slices:
                continue
            src0 = int(row.get("source_start_ms", 0) or 0)
            orig_id = row["id"]
            for idx, (old_lo, old_hi, new_start, new_dur) in enumerate(slices):
                new_src_start = src0 + (old_lo - start)
                # Never expand past source audio length on slow-down.
                capped_dur = min(new_dur, old_hi - old_lo)
                if capped_dur < 1:
                    continue
                piece_row = deepcopy(row)
                if idx > 0:
                    piece_row["id"] = hashlib.sha256(
                        f"{orig_id}:{idx}:{new_start}:{new_src_start}".encode("utf-8")
                    ).hexdigest()[:32]
                piece_row["start_ms"] = new_start
                piece_row["duration_ms"] = capped_dur
                if new_src_start > 0 or "source_start_ms" in piece_row:
                    piece_row["source_start_ms"] = new_src_start
                if len(slices) > 1:
                    if idx > 0:
                        piece_row["fade_in_ms"] = min(6, capped_dur) if capped_dur >= 12 else 0
                    if idx < len(slices) - 1:
                        piece_row["fade_out_ms"] = min(6, capped_dur) if capped_dur >= 12 else 0
                _clamp_fades(piece_row, capped_dur)
                new_payload = deepcopy(payload)
                new_payload[field] = piece_row
                remapped.append({"type": cmd_type, "payload": new_payload})
            continue

        if cmd_type == "scene.template.add":
            tpl = scene_templates.TEMPLATES.get(row.get("template"), {})
            min_dur = int(tpl.get("min_duration_ms", 2500))
            max_dur = int(tpl.get("max_duration_ms", 12000))
        else:
            min_dur = 400
            max_dur = min(12000, dur)

        mapped = mapper.map_interval(start, dur, min_duration_ms=min_dur, max_duration_ms=max_dur)
        if mapped is None:
            continue
        new_start, new_dur = mapped
        if cmd_type == "video.overlay.add":
            v_slices = mapper.map_slices(start, dur, min_duration_ms=1)
            if v_slices and v_slices[0][0] > start:
                row["source_start_ms"] = int(row.get("source_start_ms", 0) or 0) + (v_slices[0][0] - start)
        row["start_ms"] = new_start
        row["duration_ms"] = new_dur
        new_payload = deepcopy(payload)
        new_payload[field] = row
        remapped.append({"type": cmd_type, "payload": new_payload})
    return remapped


def remap_visual_beats(
    beats: list[dict[str, Any]],
    mapper: OutputTimeMapper,
) -> list[dict[str, Any]]:
    """Return a deep-copied list of visual beats rippled through ``mapper``."""
    remapped: list[dict[str, Any]] = []
    for beat in beats:
        if not isinstance(beat, dict):
            continue
        start = beat.get("output_start_ms")
        dur = beat.get("duration_ms")
        if type(start) is not int or type(dur) is not int:
            remapped.append(deepcopy(beat))
            continue
        mapped = mapper.map_interval(start, dur, min_duration_ms=100, max_duration_ms=dur)
        if mapped is None:
            continue
        new_start, new_dur = mapped
        new_beat = deepcopy(beat)
        new_beat["output_start_ms"] = new_start
        new_beat["duration_ms"] = new_dur
        remapped.append(new_beat)
    return remapped
