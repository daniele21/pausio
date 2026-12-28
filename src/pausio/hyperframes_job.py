"""One Studio application-service workflow for UI and scoped MCP.

Two request shapes share one validated recipe compiler, renderer and importer:

* variant-bound (legacy v11): ``{kind, session, variant, revision, start_ms,
  recipe}``, checked against the variant tape;
* session-level (v3 project grant): ``{kind, session, start_ms, recipe}``.
  There is no tape: the asset joins the session composition catalog and the
  returned command is placed by the Director in a look proposal, whose own
  validation checks ``start_ms`` against the composed path.
"""
from __future__ import annotations

import hashlib
import uuid

from . import composition_assets as assets
from . import hyperframes_templates as templates
from . import hyperframes_render as renderer
from .media_library import LibraryError
from .project_commands import multi_output_clips

MAX_SESSION_START_MS = 3_600_000


def discovery():
    return {**templates.catalog(), "runtime": renderer.availability()}


def prepare(studio, lib, body):
    if isinstance(body, dict) and "variant" not in body and "revision" not in body:
        return _prepare_session(studio, lib, body)
    studio._keys(body, ("kind", "session", "variant", "revision", "start_ms", "recipe"))
    tape = studio._tape(lib, body["session"], body["variant"])
    recipe = templates.validate(body["recipe"])
    clips = multi_output_clips(tape)
    at = body["start_ms"]
    if (type(body["revision"]) is not int or body["revision"] != tape.revision or tape.view.approved
            or not clips or type(at) is not int or at < 0 or at+recipe["duration_ms"] > clips[-1]["output_end_ms"]):
        raise LibraryError("Versione, intervallo o stato del montaggio non valido.")
    lib._space(renderer.MAX_OUTPUT)
    if not renderer.availability()["available"]:
        raise LibraryError(renderer.NOT_READY)
    return {**body, "recipe": recipe}


def _prepare_session(studio, lib, body):
    studio._keys(body, ("kind", "session", "start_ms", "recipe"))
    lib._require_session(body["session"])
    recipe = templates.validate(body["recipe"])
    at = body["start_ms"]
    if type(at) is not int or not 0 <= at <= MAX_SESSION_START_MS:
        raise LibraryError("start_ms non valido (tempo d'uscita in ms).")
    lib._space(renderer.MAX_OUTPUT)
    if not renderer.availability()["available"]:
        raise LibraryError(renderer.NOT_READY)
    return {**body, "recipe": recipe}


def _cancelled(studio, request_scope):
    with studio.lock:
        if studio.closed:
            return True
        if request_scope is None:
            return False
        return (not studio.access.summary().get("active") or studio.access.scope != request_scope
                or not studio.access.asset_upload or not studio.access.prepare)


def run(studio, lib, body, request_scope):
    """Render without holding the Studio state lock. Reauthorize at publication."""
    recipe = body["recipe"]
    session_level = "variant" not in body
    with renderer.render_asset(recipe, cancelled=lambda: _cancelled(studio, request_scope)) as (path, meta):
        with studio.lock:
            if _cancelled(studio, request_scope):
                raise LibraryError("Consenso revocato; asset HyperFrames non pubblicato.")
            revision = None
            if session_level:
                # Only the project grant of this very session may publish here.
                if request_scope is not None and (not studio.access.project
                                                  or studio.access.session != body["session"]):
                    raise LibraryError("Consenso revocato; asset HyperFrames non pubblicato.")
            else:
                tape = studio._tape(lib, body["session"], body["variant"])
                if tape.revision != body["revision"] or tape.view.approved:
                    raise LibraryError("Il montaggio è cambiato; rigenera l'asset.")
                revision = tape.revision
                if request_scope is not None:
                    studio.access.montage.check_tape(studio.access, tape)
            if request_scope is not None:
                studio.access.refresh_composition(lib)
                with path.open("rb") as f:
                    sha = hashlib.file_digest(f, "sha256").hexdigest()
                if (sha not in studio.access.composition
                        and any(r["sha256"] == sha for r in assets.catalog(lib, body["session"]))):
                    raise LibraryError("Asset esistente non autorizzato.")
            role = meta["role"]
            name = f"hyperframes-{meta['template']}-{meta['recipe_sha256'][:12]}" + (".png" if role == "image" else ".mp4")
            with path.open("rb") as f:
                row = assets.ingest(lib, body["session"], name, f, path.stat().st_size, role,
                                    provenance="created_for_user")
            if request_scope is not None:
                studio.access.composition = studio.access.composition | {row["sha256"]}
            placement = {"id": uuid.uuid4().hex, "asset_sha256": row["sha256"], "filename": row["filename"],
                         "start_ms": body["start_ms"], "duration_ms": meta["duration_ms"], **meta["placement"]}
            if role == "video":
                placement["source_start_ms"] = 0
            location = {"session": body["session"]} if session_level else {
                "session": body["session"], "variant": body["variant"], "revision": revision}
            return {**location,
                    "asset": {k: row[k] for k in ("sha256", "filename", "role", "width", "height",
                                                   "size_bytes", "duration_ms", "provenance")},
                    **meta, "placed": False,
                    "command": {"type": f"{role}.overlay.add", "payload": {role: placement}}}
