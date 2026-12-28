"""Pure domain rules of the v3 proposal tree (no I/O, no SQLite, no FFmpeg).

Stage chain checks, staleness, the ``NodeLight`` projection of stored rows,
``next_actions`` (who must act on each open path), the ready-to-paste Italian
chat message of author requests and undo planning. Inputs are plain dicts as
returned by ``production_tree_store``; see docs/PRODUCTION_TREE_API.md.
"""
from __future__ import annotations

import uuid
from typing import Any, Iterable

from .production_contract import CHILD_STAGE, LIMITS, PARENT_STAGE, ProductionError, STAGES

ID_PREFIX = {"story": "st", "cut": "cu", "look": "lk", "sound": "so"}
STAGE_NOUN = {"story": "le storie", "cut": "i tagli", "look": "la grafica", "sound": "il suono"}
MAX_NEXT_ACTIONS = 64
MAX_LABEL_CHARS = 48
MAX_PATH_LABEL_CHARS = 200
_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
# Event kinds that an author (actor "studio") can undo, newest batch first.
UNDOABLE_KINDS = ("status", "derive", "propose")
# Event kinds ``plan_undo`` needs (undoable batches plus what they touched).
UNDO_EVENT_KINDS = UNDOABLE_KINDS + ("undo", "request", "request_answer")
MAX_UNDO_LABEL_CHARS = 240


def new_node_id(stage: str) -> str:
    return f"{ID_PREFIX[stage]}-{uuid.uuid4().hex[:20]}"


def new_request_id() -> str:
    return f"rq-{uuid.uuid4().hex[:20]}"


# ------------------------------------------------------------- stage chain

def check_parent(stage: str, parent: dict | None, parent_id: Any) -> None:
    """Invariant 3: a child needs an existing ``kept`` parent of the previous stage."""
    expected = PARENT_STAGE[stage]
    if expected is None:
        if parent_id is not None:
            raise ProductionError("stage_order", "Le storie non hanno una proposta di partenza: parent_id deve essere null.")
        return
    if parent_id is None:
        raise ProductionError("stage_order", f"Serve la proposta di partenza ({_stage_it(expected)}).")
    if parent is None:
        raise ProductionError("stage_order", "Proposta di partenza non trovata.")
    if parent["stage"] != expected:
        raise ProductionError("stage_order",
                              f"La proposta di partenza deve essere {_stage_it(expected)}, non {_stage_it(parent['stage'])}.")
    if parent["status"] != "kept":
        raise ProductionError("stage_order", "Porta avanti prima la proposta di partenza.")


def _stage_it(stage: str) -> str:
    return {"story": "una storia", "cut": "un taglio", "look": "una grafica", "sound": "un suono"}[stage]


def ancestry_kept(node: dict, nodes_by_id: dict[str, dict]) -> bool:
    """True when every ancestor of ``node`` exists and is ``kept`` (the node is on an open path)."""
    current = node.get("parent_id")
    hops = 0
    while current is not None:
        parent = nodes_by_id.get(current)
        if parent is None or parent["status"] != "kept" or hops > len(STAGES):
            return False
        current = parent.get("parent_id")
        hops += 1
    return True


# --------------------------------------------------------------- staleness

def stale_flags(node: dict, *, brief_fp: str | None, takes_fp: str | None) -> dict:
    """Invariant 5. ``takes_fp`` is the current fingerprint of the node's takes
    (``None`` when one of them is gone)."""
    return {
        "brief": node["stage"] == "story" and node.get("brief_fp") != brief_fp,
        "takes": takes_fp is None or takes_fp != node.get("takes_fp"),
    }


# ------------------------------------------------------------- projections

def node_light(node: dict, *, stale: dict, preview: dict | None) -> dict:
    """Exact ``NodeLight`` shape (API §3) from a stored node."""
    warnings = [dict(w) for w in (node.get("warnings") or [])][:8]
    return {
        "node_id": node["node_id"], "stage": node["stage"], "parent_id": node["parent_id"],
        "derived_from": node["derived_from"], "origin": node["origin"], "actor": node["actor"],
        "title": node["title"], "summary": node["summary"], "rank": node["rank"],
        "recommended": bool(node["recommended"]), "status": node["status"],
        "status_version": node["status_version"], "created_at": node["created_at"],
        "metrics": dict(node["metrics"]), "warnings": warnings,
        "stale": {"brief": bool(stale["brief"]), "takes": bool(stale["takes"])},
        "preview": _preview(preview), "answers_request_id": node.get("answers_request_id"),
    }


def _preview(state: Any) -> dict:
    if not isinstance(state, dict) or state.get("status") is None:
        return {"status": "none"}
    return {k: state[k] for k in ("status", "kind", "url", "digest") if k in state}


def story_letters(nodes: Iterable[dict]) -> dict[str, str]:
    """Stable short labels for stories in creation order: A, B, … Z, 27, 28, …"""
    letters: dict[str, str] = {}
    for node in nodes:
        if node["stage"] == "story":
            index = len(letters)
            letters[node["node_id"]] = _LETTERS[index] if index < len(_LETTERS) else str(index + 1)
    return letters


def _short(text: str, limit: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def node_label(node: dict, letters: dict[str, str]) -> str:
    if node["stage"] == "story":
        return f"Storia {letters.get(node['node_id'], '?')}"
    return _short(node["title"], MAX_LABEL_CHARS)


def path_label(node_id: str | None, nodes_by_id: dict[str, dict], letters: dict[str, str]) -> str:
    """«Storia A › Naturale › Minimale» for ``node_id`` (empty for ``None``)."""
    labels: list[str] = []
    current = node_id
    while current is not None and len(labels) <= len(STAGES):
        node = nodes_by_id.get(current)
        if node is None:
            labels.append("proposta non trovata")
            break
        labels.append(node_label(node, letters))
        current = node.get("parent_id")
    return _short(" › ".join(reversed(labels)), MAX_PATH_LABEL_CHARS)


# ----------------------------------------------------------------- requests

def chat_message(*, project_title: str, stage: str, kind: str, target_label: str | None,
                 note: str, request_id: str) -> str:
    """Ready-to-paste Italian text for the Director chat (author request).

    The note is the author's own free text; it is quoted, never interpreted."""
    title = _short(project_title, 120)
    if kind == "variant":
        action = f"proponi una nuova versione di «{target_label}»"
    elif stage == "story":
        action = "proponi nuove storie" if target_label is None else f"proponi nuove storie a partire da «{target_label}»"
    elif target_label is None:
        action = f"proponi {STAGE_NOUN[stage]} per i percorsi portati avanti"
    else:
        action = f"proponi {STAGE_NOUN[stage]} per «{target_label}»"
    parts = [f"Pausio · progetto «{title}»: {action}."]
    note = " ".join(note.split())
    if note:
        parts.append(f"Indicazioni dell'autore: «{note}».")
    parts.append(f"Leggi le richieste aperte con pausio_get_overview e rispondi con pausio_propose "
                 f"(answers_request_id «{request_id}»).")
    return " ".join(parts)[:4000]


def request_view(request: dict, *, project_title: str, nodes_by_id: dict[str, dict],
                 letters: dict[str, str]) -> dict:
    """Exact ``DirectorRequest`` shape with its chat message."""
    target = request["target_node_id"]
    label = path_label(target, nodes_by_id, letters) if target is not None else None
    return {
        "request_id": request["request_id"], "stage": request["stage"], "target_node_id": target,
        "kind": request["kind"], "note": request["note"], "status": request["status"],
        "answered_by": list(request["answered_by"]), "created_at": request["created_at"],
        "updated_at": request["updated_at"],
        "chat_message": chat_message(project_title=project_title, stage=request["stage"],
                                     kind=request["kind"], target_label=label,
                                     note=request["note"], request_id=request["request_id"]),
    }


def check_request_target(stage: str, kind: str, target: dict | None, target_id: Any) -> None:
    """Rules for ``create_request``: proposals target the kept parent (or the whole
    stage when null); a variant targets the proposal of the same stage to vary."""
    if kind == "variant":
        if target_id is None:
            raise ProductionError("validation", "Indica la proposta di cui chiedere una variante.")
        if target is None:
            raise ProductionError("not_found", "Proposta non trovata.")
        if target["stage"] != stage:
            raise ProductionError("validation", "La variante deve riguardare una proposta dello stesso step.")
        return
    if target_id is None:
        return
    if target is None:
        raise ProductionError("not_found", "Proposta non trovata.")
    expected = PARENT_STAGE[stage]
    if expected is None:
        raise ProductionError("validation", "Le nuove storie non hanno una proposta di partenza.")
    if target["stage"] != expected:
        raise ProductionError("stage_order", f"Per {STAGE_NOUN[stage]} indica {_stage_it(expected)}.")
    if target["status"] != "kept":
        raise ProductionError("stage_order", "Porta avanti prima la proposta su cui chiedi nuove proposte.")


def answer_matches(request: dict, *, stage: str, parent_id: str | None,
                   target: dict | None) -> str | None:
    """Return an Italian error when ``propose(stage, parent_id)`` cannot answer ``request``."""
    if request["status"] == "cancelled":
        return "La richiesta è stata annullata dall'autore."
    if request["stage"] != stage:
        return "La richiesta riguarda un altro step."
    if request["kind"] == "variant":
        if target is None or target["parent_id"] != parent_id:
            return "La variante deve avere la stessa proposta di partenza della proposta da variare."
        return None
    if request["target_node_id"] is not None and request["target_node_id"] != parent_id:
        return "La richiesta riguarda un'altra proposta di partenza."
    return None


def needs_auto_request(node: dict, nodes_by_id: dict[str, dict], *, has_children: bool,
                       open_request: bool) -> bool:
    """Auto-request rule: when the author keeps a node on an open path whose
    child stage has no proposals yet and no open request for it, Pausio records
    an open ``proposals`` request for the Director (never a proposal)."""
    return (CHILD_STAGE[node["stage"]] is not None and not has_children and not open_request
            and ancestry_kept(node, nodes_by_id))


# ------------------------------------------------------------- next actions

def next_actions(*, takes: list[dict], brief: dict | None, nodes: list[dict],
                 requests: list[dict], finals: list[dict], letters: dict[str, str]) -> list[dict]:
    """Who must act on each open path: ``author`` (choose, prepare, confirm) or
    ``director`` (propose). Bounded and deterministic."""
    actions: list[dict] = []

    def add(actor: str, step: str, parent_id: str | None, message: str) -> None:
        if len(actions) < MAX_NEXT_ACTIONS:
            actions.append({"actor": actor, "step": step, "parent_id": parent_id,
                            "message": _short(message, 240)})

    nodes_by_id = {n["node_id"]: n for n in nodes}
    open_requests = {(r["stage"], r["target_node_id"]) for r in requests
                     if r["status"] == "open" and r["kind"] == "proposals"}
    if not takes:
        add("author", "takes", None, "Aggiungi i video girati per iniziare.")
    else:
        missing = [t for t in takes if t["has_audio"] and not t["prepared"]["transcript"]]
        if missing and not any(t["preparing"] for t in takes):
            add("author", "takes", None, f"Prepara i video: {len(missing)} senza trascrizione.")
    if brief is None:
        add("author", "takes", None, "Scrivi il brief: a chi parli e cosa deve capire chi guarda.")
    stories = [n for n in nodes if n["stage"] == "story" and n["status"] != "discarded"]
    if not stories:
        if takes:
            suffix = " (richiesta dell'autore aperta)" if ("story", None) in open_requests else ""
            add("director", "story", None, f"Proponi le storie del progetto{suffix}.")
    elif not any(n["status"] == "kept" for n in stories):
        add("author", "story", None, f"Scegli le storie da portare avanti ({len(stories)} da valutare).")
    children: dict[str, list[dict]] = {}
    for node in nodes:
        if node["parent_id"] is not None and node["status"] != "discarded":
            children.setdefault(node["parent_id"], []).append(node)
    finals_by_leaf = {f["leaf_node_id"]: f for f in finals}
    for node in nodes:
        if node["status"] != "kept" or not ancestry_kept(node, nodes_by_id):
            continue
        label = path_label(node["node_id"], nodes_by_id, letters)
        child_stage = CHILD_STAGE[node["stage"]]
        if child_stage is None:
            final = finals_by_leaf.get(node["node_id"])
            approved = bool(final and final.get("approved_digest") and
                            final.get("approved_digest") == final.get("composed_digest"))
            if not approved:
                add("author", "export", None, f"Conferma «{label}» per esportarlo.")
            elif final["export"]["status"] in ("none", "failed", "cancelled"):
                add("author", "export", None, f"Esporta «{label}»: è già confermato.")
            continue
        kids = children.get(node["node_id"], [])
        if not kids:
            suffix = " (richiesta dell'autore aperta)" if (child_stage, node["node_id"]) in open_requests else ""
            add("director", child_stage, node["node_id"], f"Proponi {STAGE_NOUN[child_stage]} per «{label}»{suffix}.")
        elif not any(k["status"] == "kept" for k in kids):
            noun = "proposta" if len(kids) == 1 else "proposte"
            add("author", child_stage, node["node_id"], f"Valuta {len(kids)} {noun} per «{label}».")
    return actions


# --------------------------------------------------------------------- undo

def plan_undo(events: list[dict]) -> dict | None:
    """Pick the author's newest undoable batch that was not already undone.

    ``events`` are ``proposal_events_v3`` rows (any order, at least the kinds
    of ``UNDO_EVENT_KINDS``). Returns ``{"seq", "kind", "revert": [{node_id,
    before, after}], "discard": [node_id], "cancel_requests": [request_id],
    "reopen_requests": [{request_id, nodes}]}`` or ``None``. ``kind`` is
    ``status``, ``derive`` or ``propose`` (an author proposal from Studio, such
    as «Esporta senza suoni aggiunti»). Derived or proposed nodes are
    discarded (nodes are never deleted); a request the author's proposal
    answered is reopened."""
    undone = {e["data"].get("undoes") for e in events if e["kind"] == "undo"}
    batches: dict[int, list[dict]] = {}
    for event in events:
        if event["actor"] == "studio" and event["kind"] in UNDOABLE_KINDS and event["seq"] not in undone:
            batches.setdefault(event["seq"], []).append(event)
    if not batches:
        return None
    seq = max(batches)
    batch = batches[seq]
    kinds = {e["kind"] for e in batch}
    kind = "derive" if "derive" in kinds else "propose" if "propose" in kinds else "status"
    plan: dict[str, Any] = {"seq": seq, "kind": kind, "revert": [], "discard": [], "cancel_requests": [],
                            "reopen_requests": []}
    for event in sorted(batch, key=lambda e: e["event_id"]):
        if event["kind"] == "status":
            plan["revert"].append({"node_id": event["node_id"], "before": event["data"]["before"],
                                   "after": event["data"]["after"]})
        elif event["kind"] in ("derive", "propose"):
            plan["discard"].append(event["node_id"])
    plan["cancel_requests"] = [e["request_id"] for e in events
                               if e["seq"] == seq and e["kind"] == "request" and e["data"].get("auto")]
    if kind == "propose":
        plan["reopen_requests"] = [{"request_id": e["request_id"], "nodes": list(e["data"].get("nodes") or [])}
                                   for e in events if e["seq"] == seq and e["kind"] == "request_answer"
                                   and e["actor"] == "studio" and e["request_id"]]
    return plan


def _status_verb(before: str, after: str) -> str:
    if after == "kept":
        return "Porta avanti"
    if after == "discarded":
        return "Scarta"
    return "Non portare avanti" if before == "kept" else "Ripristina"


def undo_label(plan: dict, nodes_by_id: dict[str, dict], letters: dict[str, str]) -> str:
    """Italian label of the author action ``plan`` would undo, e.g. «Porta avanti “Naturale”».

    Shown next to «Annulla». Titles are untrusted text: only quoted, bounded."""
    def name(node_id: str | None) -> str:
        node = nodes_by_id.get(node_id) if node_id else None
        return f"“{node_label(node, letters)}”" if node is not None else "una proposta"

    def count(n: int) -> str:
        return "1 proposta" if n == 1 else f"{n} proposte"

    created = plan["discard"]
    if plan["kind"] == "status":
        rows = plan["revert"]
        verbs = {_status_verb(r["before"], r["after"]) for r in rows}
        if len(rows) == 1:
            label = f"{verbs.pop()} {name(rows[0]['node_id'])}"
        elif len(verbs) == 1:
            label = f"{verbs.pop()} {count(len(rows))}"
        else:
            label = f"Cambia lo stato di {count(len(rows))}"
    elif plan["kind"] == "derive":
        if len(created) == 1:
            origin = (nodes_by_id.get(created[0]) or {}).get("derived_from")
            label = f"Modifica {name(origin)}"
        else:
            label = f"Modifica {count(len(created))}"
    else:
        label = f"Aggiungi {name(created[0])}" if len(created) == 1 else f"Aggiungi {count(len(created))}"
    return _short(label, MAX_UNDO_LABEL_CHARS)


def limit_ok(count: int, key: str) -> bool:
    return count <= LIMITS[key]
