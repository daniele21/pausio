"""One volatile, scoped Studio grant. Call under SessionStudio.lock."""
from collections import deque
import time
import uuid

from . import library_jobs, composition_assets
from .local_asr import DEFAULT_ASR_MODEL
from .media_library import LibraryError
from .montage_access import MontageAccess, MONTAGE_OPERATIONS
from . import montage_variants


class SessionAccess:
    DIRECTOR_LIMITS = {"frames": 120, "audio": 40, "batches": 60}

    def __init__(self):
        self.scope = None
        self.until = None
        self.reads = deque()
        self.starts = deque()
        self.stages = deque()
        self.uploads = deque()
        self.variant_writes = deque()
        self.montage = MontageAccess()
        self.full_director = False
        self.edit = False
        self.variant = None
        self.variants = set()
        self.agent_variants = set()

    def grant(self, studio, body):
        extended = isinstance(body, dict) and ("variant" in body or "edit" in body)
        studio._keys(body, ("session", "assets", "text", "prepare", "variant", "edit", *(k for k in ("composition", "asset_upload", "director", "director_until_revoked") if k in body)) if extended else
                     ("session", "assets", "text", "prepare"))
        if extended and (type(body["edit"]) is not bool or not body["edit"]):
            raise LibraryError("Consenso di montaggio non valido.")
        if studio.closed or not isinstance(body["session"], str) or any(
                type(body[k]) is not bool for k in ("text", "prepare")):
            raise LibraryError("Consenso non valido.")
        director = body.get("director")
        # A distinct, explicit v3 same-origin action grants the entire bounded
        # editing workflow. Never reinterpret an older restricted grant.
        full = director == "full"
        if full:
            if any(k in body for k in ("composition", "asset_upload", "director_until_revoked")):
                raise LibraryError("AI Director completo non accetta permessi separati.")
            director = {"frames": True, "audio": True}
        if "director" in body:
            if (not extended or not body["text"] or not body["prepare"] or not isinstance(director, dict)
                    or set(director) != {"frames", "audio"} or any(type(v) is not bool for v in director.values())):
                raise LibraryError("Consenso AI Director non valido.")
        # Only the explicit, same-origin Studio grant may select a process-bound
        # Director lifetime. No MCP operation can set or renew this preference.
        until_revoked = full or body.get("director_until_revoked", False)
        if "director_until_revoked" in body and (director is None or type(until_revoked) is not bool):
            raise LibraryError("Durata AI Director non valida.")
        composition = full or body.get("composition", False)
        if type(composition) is not bool or (composition and not extended):
            raise LibraryError("Consenso asset non valido.")
        upload = full or body.get("asset_upload", False)
        if type(upload) is not bool or (upload and (not extended or not composition)):
            raise LibraryError("Importazione AI richiede un consenso asset separato.")
        with studio.library() as lib:
            authorized = frozenset(row["sha256"] for row in composition_assets.catalog(lib, body["session"])) if composition else frozenset()
            studio._assets(lib, body["session"], body["assets"])
            if extended:
                tape = studio._tape(lib, body["session"], body["variant"])
                if director is not None and tape.view.approved:
                    raise LibraryError("AI Director richiede una variante non confermata.")
                selected = set(body["assets"])
                if any(c["source"]["sha256"] not in selected for c in tape.view.clips) or any(
                        c["sha256"] not in selected for c in tape.view.source_captions):
                    raise LibraryError("Includi tutti i take del montaggio e dei sottotitoli.")
            project_variants = set(montage_variants._names(lib, body["session"])) if full else set()
        self.montage.clear()
        self.edit = extended
        self.director = director
        self.full_director = full
        self.director_reads = {"frames": 0, "audio": 0}
        self.director_batches = 0
        self.director_usage = {k: deque() for k in self.DIRECTOR_LIMITS}
        self.variant = body.get("variant")
        # Full AI Director covers every unapproved draft in the granted project
        # (including human-created drafts); restricted grants stay single-variant.
        self.variants = (project_variants | {self.variant}) if full else ({self.variant} if extended else set())
        self.agent_variants = set()
        self.composition = authorized
        self.asset_upload = upload
        self.assets = frozenset(body["assets"])
        self.session = body["session"]
        self.text = body["text"]
        self.prepare = body["prepare"]
        self.scope = uuid.uuid4().hex
        self.until = None if until_revoked else time.monotonic() + (3600 if director is not None else 900)
        self.reads.clear()
        self.starts.clear()
        self.stages.clear()
        self.uploads.clear()
        self.variant_writes.clear()
        return self.summary()

    def revoke(self):
        self.scope = None
        self.montage.clear()
        return {"active": False}

    def summary(self):
        now = time.monotonic()
        if not self.scope or (self.until is not None and now >= self.until):
            return self.revoke()
        return {"active": True, "session": self.session, "count": len(self.assets),
                "text": self.text, "prepare": self.prepare, "seconds": None if self.until is None else int(self.until-now),
                **({"edit": True, "variant": self.variant, "variants": sorted(self.variants), "composition_count": len(self.composition), "asset_upload": self.asset_upload} if self.edit else {}),
                **({"director": dict(self.director), "director_batches": self.director_batches,
                    "director_reads": dict(self.director_reads), "until_revoked": self.until is None,
                    "full_director": self.full_director} if self.director is not None else {})}

    def refresh_composition(self, lib):
        if self.full_director and self.scope:
            self.composition = frozenset(row["sha256"] for row in composition_assets.catalog(lib, self.session))
            self.variants = set(montage_variants._names(lib, self.session)) | ({self.variant} if self.variant else set())

    def director_capacity(self, kind, count=1):
        limit = self.DIRECTOR_LIMITS[kind]
        if not self.full_director:
            used = self.director_batches if kind == "batches" else self.director_reads[kind]
            return used + count <= limit
        queue = self.director_usage[kind]
        now = time.monotonic()
        while queue and queue[0] <= now - 3600:
            queue.popleft()
        return len(queue) + count <= limit

    def director_record(self, kind, count=1):
        if self.full_director:
            self.director_usage[kind].extend([time.monotonic()] * count)
        if kind == "batches":
            self.director_batches += count
        else:
            self.director_reads[kind] += count

    @staticmethod
    def limit(queue, count):
        now = time.monotonic()
        while queue and queue[0] <= now - 60:
            queue.popleft()
        if len(queue) >= count:
            raise LibraryError("Limite raggiunto. Riprova tra un minuto.")
        queue.append(now)

    def check(self, asset):
        if not isinstance(asset, str) or asset not in self.assets:
            raise LibraryError("Take non autorizzato.")

    def handle(self, studio, body):
        studio._keys(body, ("operation", "arguments"))
        op, args = body["operation"], body["arguments"]
        info = self.summary()
        if op == "pausio_list_sessions":
            studio._keys(args, ())
            if not self.scope:
                return {"sessions": []}
            self.limit(self.reads, 60)
            if self.full_director:
                with studio.library() as lib:
                    self.refresh_composition(lib)
                info = self.summary()
            return {"sessions": [{**info, "scope": self.scope}]}
        if not self.scope or not isinstance(args, dict) or args.get("scope") != self.scope:
            raise LibraryError("Autorizza i take in Studio.")
        self.limit(self.reads, 60)
        if op in montage_variants.VARIANT_OPERATIONS:
            return montage_variants.handle(self, studio, op, args)
        if op in MONTAGE_OPERATIONS:
            montage_variants.select(self, args, studio)
            return self.montage.handle(self, studio, op, args)
        if op == "pausio_list_takes":
            studio._keys(args, ("scope",))
            with studio.library() as lib:
                takes = [{"asset_id": t["asset_id"], "duration_ms": t["metadata"]["duration_ms"],
                          "has_audio": t["metadata"]["has_audio"],
                          "ready": sorted({d["kind"] for d in t["derived"] if d["present"]
                                           and d["kind"] in ("proxy", "audio-qc", "transcript")}),
                          **({"transcript_caches": [d["cache_key"] for d in t["derived"]
                              if d["present"] and d["kind"] == "transcript"]} if self.text else {})}
                         for t in lib.list_media(self.session) if t["asset_id"] in self.assets]
            job = None
            if studio.job_scope == self.scope:
                job = {k: studio.job[k] for k in ("kind", "status", "done", "total", "failed")}
            return {"takes": takes, "job": job}
        if op == "pausio_get_take_evidence":
            studio._keys(args, ("scope", "asset_id", "include_transcript"))
            self.check(args["asset_id"])
            text = args["include_transcript"]
            if type(text) is not bool or (text and not self.text):
                raise LibraryError("Testo non autorizzato.")
            take = studio.evidence({"session": self.session, "assets": [args["asset_id"]],
                                    "include_transcripts": text})["takes"][0]
            return {k: take[k] for k in ("asset_id", "duration_ms", "has_audio", "audio_qc", "transcript")}
        if not self.prepare:
            raise LibraryError("Preparazione non autorizzata.")
        if op in ("pausio_prepare_takes","pausio_prepare_take_proxies","pausio_prepare_take_transcripts"):
            if op == "pausio_prepare_takes":
                studio._keys(args, ("scope", "assets", "kind"))
                kind = args["kind"]
            elif op == "pausio_prepare_take_proxies":
                studio._keys(args, ("scope", "assets", "profile"))
                kind = "proxy"
            else:
                studio._keys(args, ("scope", "assets", "model", "language"))
                kind = "transcript"
            if kind not in ("proxy", "audio-qc", "transcript") or not isinstance(args["assets"], list):
                raise LibraryError("Preparazione non valida.")
            for asset in args["assets"]:
                self.check(asset)
            with studio.library() as lib:
                previous = library_jobs.summary(lib, self.session)
                if previous and previous["status"] != "done":
                    raise LibraryError("Completa o elimina prima il lotto in Studio.")
            request = dict(session=self.session, assets=args["assets"], kind=kind)
            if kind == "proxy":
                request.update(profile=args.get("profile","360p"))
            if kind == "transcript":
                request.update(model=args.get("model",DEFAULT_ASR_MODEL), language=args.get("language","it"))
        elif op == "pausio_prepare_samples":
            studio._keys(args, ("scope", "windows", "frames", "audio"))
            if studio.pack or not isinstance(args["windows"], list):
                raise LibraryError("Verifica intervalli e pacchetto esistente in Studio.")
            for window in args["windows"]:
                studio._keys(window, ("asset_id", "start_ms", "end_ms"))
                self.check(window["asset_id"])
            request = dict(session=self.session, kind="evidence-pack", windows=args["windows"],
                           modalities=dict(frames=args["frames"], audio=args["audio"], motion=False),
                           include_transcripts=False)
        else:
            raise LibraryError("Operazione non valida.")
        self.limit(self.starts, 4)
        studio.start_job(request, request_scope=self.scope)
        return {"accepted": True, "kind": request["kind"], "shared_media": False}
