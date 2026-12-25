"""Volatile read grant for one Studio-reviewed evidence package."""
import base64
import time
import uuid

from pausio.media_library import LibraryError


class PackSharing:
    def __init__(self):
        self.reads = {"audio": [], "frames": []}
        self.revoke()

    def revoke(self):
        self.scope = None
        self.permissions = ()

    def grant(self, body):
        keys = {"session", "token", "frames", "audio"}
        if set(body) != keys or any(type(body[k]) is not bool for k in ("frames","audio")):
            raise LibraryError("Consenso non valido.")
        self.revoke()
        self.permissions = tuple(k for k in ("frames","audio") if body[k])
        if self.permissions:
            self.scope = uuid.uuid4().hex
        return {"permissions": self.permissions}

    def observe(self, pack, body):
        if not self.scope or not pack or time.monotonic() >= pack.expires_at:
            raise LibraryError("Nessun pacchetto autorizzato in Studio.")
        samples = pack.manifest["samples"]
        if not body:
            return {"scope": self.scope, "timebase":"original-source-ms",
                    "samples":[{**{k:s[k] for k in ("asset_id","sample_id","start_ms","end_ms")},
                                "available":[kind for kind in self.permissions if any(
                                    f["kind"] == ("frame" if kind=="frames" else "audio") for f in s["files"])]}
                               for s in samples]}
        if set(body) != {"scope","sample_id","kind"} or body["scope"] != self.scope or body["kind"] not in self.permissions:
            raise LibraryError("Ambito o consenso non valido.")
        sample = next((s for s in samples if s["sample_id"] == body["sample_id"]), None)
        if not sample:
            raise LibraryError("Campione sconosciuto.")
        kind = body["kind"]
        files = [f for f in sample["files"] if f["kind"] == ("frame" if kind=="frames" else "audio")]
        if not files:
            raise LibraryError("Campione non disponibile.")
        now = time.monotonic()
        reads = [t for t in self.reads[kind] if now-t < 60]
        if len(reads)+len(files) > (12 if kind=="frames" else 4):
            raise LibraryError("Limite di lettura raggiunto. Attendi un minuto.")
        self.reads[kind] = reads+[now]*len(files)
        result = {k:sample[k] for k in ("asset_id","sample_id","start_ms","end_ms")}
        result["timebase"] = "original-source-ms"
        def data(f):
            return base64.b64encode(pack.files[f["file"]][1]).decode("ascii")
        if kind == "frames":
            result["frames"] = [{"at_ms":f["requested_ms"],"mimeType":"image/jpeg","data_base64":data(f)} for f in files]
        else:
            result["data_base64"] = data(files[0])
            result["decoded_duration_ms"] = files[0]["decoded_duration_ms"]
        return result
