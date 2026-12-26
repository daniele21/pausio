"""Opt-in local Studio batch. Never selects, applies a timeline or exports."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from pausio.service_discovery import discover
from pausio.studio_persistence import default_studio_directory


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def run(port, session="rattle", variant="montaggio"):
    origin = f"http://127.0.0.1:{port}"
    base = {"session": session, "variant": variant}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def request(path, data=None):
        headers = {"X-Pausio-Client": "studio", "Origin": origin, "Content-Type": "application/json"}
        req = urllib.request.Request(origin + "/api/library/" + path,
            data=json.dumps(data).encode() if data is not None else None, headers=headers)
        try:
            with opener.open(req, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            raise SystemExit(error.read(512).decode(errors="replace")) from error

    state = request("workflow-state", base)
    def proposals(s):
        return {(key, a["alternative_id"]) for key, group in s["phases"]["video"]["by_source"].items()
                for a in group["alternatives"]}
    before = proposals(state)
    if not before or state["active_phase"] != "video":
        raise SystemExit("Apri Rattle nella fase Video con proposte disponibili.")
    job = request("workflow-brand", dict(base, workflow_version=state["workflow_version"],
                  revision=state["revision"], profile_id="ibrida_avorio"))
    while job["kind"] == "brand-previews" and job["status"] == "running":
        print(f"Anteprime {job['done']}/{job['total']}", flush=True)
        time.sleep(3)
        job = request("state?" + urllib.parse.urlencode(base))["job"]
    if job["kind"] != "brand-previews" or job["status"] != "done":
        raise SystemExit(job.get("error") or "Coda interrotta. Verifica Studio.")
    after = request("workflow-state", base)
    if (after["tape_digest"] != state["tape_digest"] or proposals(after) != before
            or after["brand_profile"] != "ibrida_avorio"):
        raise SystemExit("Montaggio o proposte cambiati. Controlla Studio.")
    for key, alt in sorted(before):
        group = after["phases"]["video"]["by_source"][key]
        detail = request("workflow-alternative", dict(base, analysis_id=group["analysis_id"], alternative_id=alt))
        if not detail.get("preview_token") or detail["alternative"]["style_profile"] != "ibrida_avorio":
            raise SystemExit(f"Verifica anteprima fallita per {alt}")
    print(f"{len(before)} anteprime verificate · {origin}/workflow/?" + urllib.parse.urlencode(base))


if __name__ == "__main__":
    run(discover(default_studio_directory()))
