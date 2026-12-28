"""One-click take preparation for the v3 tree (``prepare_takes``).

Runs the missing preparations of a project's takes **one kind after the
other** (proxy → transcript → audio-qc) by reusing the library batch machinery
(``SessionStudio.start_job`` kinds ``proxy``/``transcript``/``audio-qc``): no
second importer, no second worker. The first batch starts inside the request,
so a busy single job slot answers ``busy`` at once; a daemon thread then waits
for each batch to finish and starts the next kind, waiting (bounded) for the
slot when another job took it in between.

State lives in memory on the Studio object (``studio._v3_preparation``) and is
reported by ``production_tree_ops`` through ``TreeProjection.takes[]``
(``preparing``/``error``) and ``TreeProjection.preparation``. ASR always uses
the default offline cached model and language: never a download.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

from . import library_jobs
from .local_asr import DEFAULT_ASR_MODEL
from .media_library import LibraryError
from .production_contract import PREPARE_KINDS, ProductionError

# Contract kind -> library job kind.
JOB_KIND = {"proxy": "proxy", "transcript": "transcript", "audio_qc": "audio-qc"}
CONTRACT_KIND = {v: k for k, v in JOB_KIND.items()}
PROXY_PROFILE = "720p"
ASR_LANGUAGE = "it"
SLOT_WAIT_S = 600.0
POLL_S = 0.2
KIND_LABEL = {"proxy": "Copia leggera", "transcript": "Trascrizione", "audio_qc": "Controllo audio"}
MAX_ERROR_CHARS = 240


@dataclass
class Chain:
    """Sequential preparation of one project (one per session at a time)."""

    session: str
    steps: list[tuple[str, list[str]]]
    index: int = 0
    status: str = "running"           # running | done | cancelled | failed
    error: str | None = None
    batch_id: str | None = None
    errors: dict[tuple[str, str], str] = field(default_factory=dict)
    thread: threading.Thread | None = None

    def pending(self) -> set[str]:
        """Takes waiting for a later step (the current batch reports its own)."""
        if self.status != "running":
            return set()
        return {asset for _, assets in self.steps[self.index + 1:] for asset in assets}

    def next_kinds(self) -> list[str]:
        return [kind for kind, _ in self.steps[self.index + 1:]] if self.status == "running" else []


def chains(studio: Any) -> dict[str, Chain]:
    with studio.lock:
        table = getattr(studio, "_v3_preparation", None)
        if table is None:
            table = {}
            studio._v3_preparation = table
        return table


def chain_for(studio: Any, session: str) -> Chain | None:
    return chains(studio).get(session)


def needed(take: dict, kind: str) -> bool:
    """True when ``take`` still needs ``kind`` and can get it (audio kinds need audio)."""
    if not take.get("present"):
        return False
    if kind != "proxy" and not take["metadata"].get("has_audio", False):
        return False
    job_kind = JOB_KIND[kind]
    return not any(r["kind"] == job_kind and r["present"] for r in take.get("derived", []))


def plan(takes: list[dict], asset_ids: list[str], kinds: list[str]) -> list[tuple[str, list[str]]]:
    """Missing preparations as ordered ``(kind, [asset_id])`` steps (empty kinds dropped)."""
    by_id = {t["asset_id"]: t for t in takes}
    steps = []
    for kind in PREPARE_KINDS:
        if kind not in kinds:
            continue
        assets = [a for a in asset_ids if a in by_id and needed(by_id[a], kind)]
        if assets:
            steps.append((kind, assets))
    return steps


def _body(session: str, kind: str, assets: list[str]) -> dict:
    body: dict[str, Any] = {"kind": JOB_KIND[kind], "session": session, "assets": list(assets)}
    if kind == "proxy":
        body["profile"] = PROXY_PROFILE
    elif kind == "transcript":
        body.update(model=DEFAULT_ASR_MODEL, language=ASR_LANGUAGE)
    return body


def _clear_interrupted(studio: Any, session: str) -> None:
    """Drop a batch record left by a stopped Studio (no lease held) so a new
    batch can start; done work stays cached and is reused. A batch running in
    another Studio process keeps its lease and answers ``busy``."""
    with studio.library() as lib:
        summary = library_jobs.summary(lib, session)
        if summary is None or summary["status"] != "interrupted":
            return
        with library_jobs.lease(lib, session), lib._write():
            lib.db.execute("DELETE FROM take_batches WHERE session_id=?", (session,))


def _start(studio: Any, session: str, kind: str, assets: list[str]) -> str:
    """Start one library batch; returns its id. Caller holds ``studio.lock``."""
    _clear_interrupted(studio, session)
    job = studio.start_job(_body(session, kind, assets))
    batch_id = job.get("id") if isinstance(job, dict) else None
    if not isinstance(batch_id, str):
        raise LibraryError("Preparazione non avviata.")
    return batch_id


def start(studio: Any, session: str, steps: list[tuple[str, list[str]]]) -> Chain:
    """Start the first batch now (``busy`` when the slot is taken) and chain the rest."""
    table = chains(studio)
    with studio.lock:
        if getattr(studio, "closed", False):
            raise ProductionError("busy", "Studio si sta chiudendo.")
        current = table.get(session)
        if current is not None and current.status == "running":
            raise ProductionError("busy", "Preparazione già in corso: aspetta che finisca.")
        chain = Chain(session=session, steps=[(k, list(a)) for k, a in steps])
        if current is not None:
            # Keep errors of kinds this run does not retry.
            retried = {(a, k) for k, assets in steps for a in assets}
            chain.errors = {key: msg for key, msg in current.errors.items() if key not in retried}
        try:
            chain.batch_id = _start(studio, session, *chain.steps[0])
        except LibraryError as exc:
            code = "busy" if _slot_busy(exc) else "validation"
            raise ProductionError(code, _busy_message(exc)) from exc
        table[session] = chain
        chain.thread = threading.Thread(target=_run, args=(studio, chain), name=f"v3-prepare-{session}",
                                        daemon=True)
        chain.thread.start()
    return chain


def _slot_busy(exc: Exception) -> bool:
    """The single job slot (or another Studio's batch lease) is taken."""
    text = str(exc)
    return "in corso" in text or "altro Studio" in text or "Studio chiuso" in text


def _busy_message(exc: Exception) -> str:
    if _slot_busy(exc):
        return "Un'altra elaborazione è in corso: riprova quando finisce."
    return str(exc)[:MAX_ERROR_CHARS] or "Preparazione non avviata."


def _wait_batch(studio: Any, chain: Chain) -> tuple[str, list[dict]]:
    """Wait until the chain's batch stops; returns (status, per-take results)."""
    while True:
        with studio.lock:
            job = dict(studio.job)
            closed = getattr(studio, "closed", False)
        if job.get("id") != chain.batch_id:
            # Another job replaced the record: read the batch outcome from disk.
            try:
                with studio.library() as lib:
                    record = library_jobs.read(lib, chain.session)
            except LibraryError:
                record = None
            status = record["status"] if record and record["id"] == chain.batch_id else "interrupted"
            return ("done" if status in ("done", "partial") else status), []
        if job.get("status") != "running":
            return str(job.get("status")), list(job.get("results") or [])
        if closed:
            return "cancelled", []
        time.sleep(POLL_S)


def _run(studio: Any, chain: Chain) -> None:
    try:
        while True:
            kind, _assets = chain.steps[chain.index]
            status, results = _wait_batch(studio, chain)
            with studio.lock:
                for item in results:
                    if isinstance(item, dict) and item.get("status") == "error":
                        message = f"{KIND_LABEL[kind]} non riuscita: {item.get('error') or 'errore sconosciuto'}"
                        chain.errors[(str(item.get("asset_id")), kind)] = message[:MAX_ERROR_CHARS]
                if status != "done":
                    chain.status = "cancelled" if status in ("cancelled", "interrupted") else "failed"
                    if chain.status == "failed":
                        chain.error = f"{KIND_LABEL[kind]}: preparazione interrotta per un errore."
                    return
                if chain.index + 1 >= len(chain.steps):
                    chain.status = "done"
                    return
                chain.index += 1
            if not _start_next(studio, chain):
                return
    except Exception:  # noqa: BLE001 - a background chain never crashes Studio
        with studio.lock:
            chain.status = "failed"
            chain.error = "Preparazione interrotta per un errore interno."


def _start_next(studio: Any, chain: Chain) -> bool:
    """Start the current step, waiting (bounded) for the single job slot."""
    deadline = time.monotonic() + SLOT_WAIT_S
    while True:
        with studio.lock:
            if getattr(studio, "closed", False):
                chain.status = "cancelled"
                return False
            try:
                chain.batch_id = _start(studio, chain.session, *chain.steps[chain.index])
                return True
            except LibraryError as exc:
                if not _slot_busy(exc) or time.monotonic() >= deadline:
                    chain.status = "failed"
                    chain.error = (f"{KIND_LABEL[chain.steps[chain.index][0]]} non avviata: "
                                   f"{_busy_message(exc)}")[:MAX_ERROR_CHARS]
                    return False
        time.sleep(POLL_S * 5)


# -------------------------------------------------------------- projection

def take_state(studio: Any, session: str) -> tuple[set[str], dict[tuple[str, str], str]]:
    """(takes waiting for a later chained step, per (asset, kind) errors)."""
    chain = chain_for(studio, session)
    if chain is None:
        return set(), {}
    with studio.lock:
        return chain.pending(), dict(chain.errors)


def summary(studio: Any, lib: Any, session: str) -> dict:
    """``TreeProjection.preparation``: the take batch running for this project
    (this Studio or another one holding the batch lease) plus the kinds the
    chain will run next."""
    with studio.lock:
        job = dict(getattr(studio, "job", {}) or {})
        chain = chain_for(studio, session)
        chain_running = chain is not None and chain.status == "running"
        next_kinds = chain.next_kinds() if chain is not None else []
        error = chain.error if chain is not None else None
    out = {"running": False, "kind": None, "done": 0, "total": 0, "next": next_kinds, "error": error}
    if job.get("session") == session and job.get("status") == "running" and job.get("kind") in CONTRACT_KIND:
        out.update(running=True, kind=CONTRACT_KIND[job["kind"]], done=int(job.get("done") or 0),
                   total=int(job.get("total") or 0))
        return out
    try:
        record = library_jobs.summary(lib, session)
    except LibraryError:
        record = None
    if record is not None and record["status"] == "running" and record["kind"] in CONTRACT_KIND:
        out.update(running=True, kind=CONTRACT_KIND[record["kind"]], done=int(record["done"]),
                   total=int(record["total"]))
    elif chain_running:
        # Between two steps (waiting for the slot): still preparing.
        out.update(running=True, kind=chain.steps[chain.index][0], done=0, total=len(chain.steps[chain.index][1]))
    return out
