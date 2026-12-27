"""One quality scan per Studio. Never hold the Studio lock while decoding audio."""

from dataclasses import dataclass

from . import editorial_workflow_store as store
from . import sound_library, sound_profile
from .media_library import LibraryError


def _snapshot(studio, args, access):
    from .editorial_workflow_service import _check_revision, _resolve_context

    key = "scope" if access is not None else "session"
    studio._keys(args, (key, "variant", "revision", "version"))
    with studio.library() as lib:
        session, variant, tape, *_ = _resolve_context(studio, lib, args, access, key=key)
        _check_revision(tape, args["revision"])
        if studio.closed or not tape.view.clips:
            raise LibraryError("Seleziona un montaggio con almeno una clip.")
        store.ensure_tables(lib.db)
        row = lib.db.execute(
            "SELECT profile_id FROM editorial_brand_v2 WHERE session=? AND variant=?",
            (session, variant),
        ).fetchone()
        brand = row[0] if row else sound_profile.BRAND
        outro = lib.db.execute(
            "SELECT template FROM editorial_outro_v1 WHERE session=? AND variant=? AND profile_id=?",
            (session, variant, brand),
        ).fetchone()
        profile = sound_profile.read(lib.db, session, variant, outro[0] if outro else "A")
        profile["profile_id"] = brand
        if type(args["version"]) is not int or profile["version"] != args["version"]:
            raise LibraryError("Profilo audio cambiato. Ricarica e riprova.")
        if access is not None and not access.montage.share_state(tape, access)["audio"]:
            raise LibraryError("Serve il consenso audio del Director.")
        preview = None
        stamp = None
        if studio._ready(lib, session, variant, tape, "preview"):
            preview = studio._artifact(lib, session, variant, tape, "preview")
            info = preview.stat()
            stamp = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        available = sound_library.shared_catalog(lib)
        return tape, profile, available, preview, stamp


@dataclass(frozen=True)
class QualityRequest:
    args: dict

    def run(self, studio, access=None):
        from .sound_quality import report

        if not studio.quality_lock.acquire(blocking=False):
            raise LibraryError("Controllo audio già in corso.")
        try:
            with studio.lock:
                tape, profile, available, preview, stamp = _snapshot(studio, self.args, access)
                if access is not None and preview is not None:
                    if not access.director_capacity("audio"):
                        raise LibraryError("Limite audio raggiunto.")
                    access.limit(access.montage.audio_reads, 4)
                    access.director_record("audio")
            result = report(tape, profile, available, preview)
            with studio.lock:
                _, latest, assets, current, now = _snapshot(studio, self.args, access)
                if (
                    latest != profile
                    or current != preview
                    or now != stamp
                    or assets.keys() != available.keys()
                ):
                    raise LibraryError(
                        "Montaggio, profilo o anteprima cambiati. Ripeti il controllo."
                    )
            return {
                **result,
                "revision": tape.revision,
                "variant": self.args["variant"],
                "intensity": profile["settings"]["intensity"],
                "brand": profile["profile_id"],
                "version": profile["version"],
                "preview_available": preview is not None,
            }
        except OSError as exc:
            raise LibraryError("Anteprima non disponibile. Rigenerala e riprova.") from exc
        finally:
            studio.quality_lock.release()
