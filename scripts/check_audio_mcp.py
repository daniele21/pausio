"""Smoke-test the local Pausio stdio bridge without a Studio grant or project data."""

import json
import subprocess
import sys
from pathlib import Path


def main():
    messages = [
        ("initialize", {}),
        ("tools/list", {}),
        ("tools/call", {"name": "pausio_get_capabilities", "arguments": {}}),
        (
            "tools/call",
            {
                "name": "pausio_get_capabilities",
                "arguments": {"command_types": ["audio.mixer.configure"]},
            },
        ),
    ]
    data = "".join(
        json.dumps({"jsonrpc": "2.0", "id": i, "method": m, "params": p}) + "\n"
        for i, (m, p) in enumerate(messages, 1)
    )
    proc = subprocess.run(
        [sys.executable, "-m", "pausio", "mcp"],
        input=data,
        text=True,
        capture_output=True,
        timeout=15,
        check=True,
    )
    results = {r["id"]: r["result"] for r in map(json.loads, proc.stdout.splitlines())}
    tools = {t["name"]: t for t in results[2]["tools"]}
    summary = results[3]["structuredContent"]
    descriptors = results[4]["structuredContent"]["command_descriptors"]
    if not (
        summary["feature_flags"].get("smart_mix", {}).get("available")
        and summary["feature_flags"].get("sound_quality", {}).get("available")
        and "pausio_check_sound_quality" in tools
        and "pausio_plan_sound_direction" in tools
        and "smart_mix"
        in tools["pausio_save_sound_profile"]["inputSchema"]["properties"]["settings"]["properties"]
        and "smart_mix" in descriptors[0]["payload"]["properties"]
        and len(tools) == summary["tool_count"]
    ):
        raise SystemExit("Bridge locale privo di M4 o M5. Controlla la versione installata.")
    print("Bridge stdio locale verificato.")
    print("Eseguibile previsto", Path(sys.executable).parent / "pausio")
    print("Tool", len(tools), "· fingerprint", summary["tools_fingerprint"])
    print("Confronta il fingerprint con pausio_get_capabilities sul tunnel dopo il riavvio.")


if __name__ == "__main__":
    main()
