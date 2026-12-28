"""Minimal, local-only MCP stdio bridge to a running Pausio Studio instance.

The external chat model is responsible for editorial decisions. This process
neither runs a model nor connects to a model API. It exposes a deliberately
small subset of Pausio's existing validated Studio operations. A separate,
authenticated remote gateway (not implemented here) is required for browser
chat products that cannot launch a local stdio connector.

This is a feasibility spike, not a public network server.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
import urllib.error
import urllib.request
from typing import Any, TextIO

from pausio.mcp_tool_catalog import (SESSION_TOOLS, MONTAGE_TOOLS, TOOLS, PRODUCTION_TOOL_NAMES, REMOVED_TOOL_NAMES,
                                      capabilities_report, check_production_arguments, tool_argument_branch)
from pausio.production_contract import ERROR_CODES
from pausio.montage_command_catalog import CommandLookupError
from pausio.scene_templates import catalog as scene_template_catalog
from pausio.scene_recipes import catalog as scene_recipe_catalog
from pausio.hyperframes_templates import catalog as hyperframes_catalog
from pausio.mcp_observation import VisualContextError, mcp_image_result
from pausio.mcp_audio_observation import AudioContextError, mcp_audio_result
from pausio.mcp_assets import AssetToolError

PROTOCOL_VERSION = "2025-03-26"
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
# v3 tools that read media or measure renders synchronously in Studio.
SLOW_PRODUCTION_TOOLS = ("pausio_get_proposal_frame", "pausio_get_proposal_audio", "pausio_get_evidence",
                         "pausio_get_readiness", "pausio_compare_proposals")


class MCPToolError(ValueError):
    """User-visible tool error without leaking server paths or private data."""


class ProductionToolError(MCPToolError):
    """Bounded v3 tool error carrying the contract ``code`` (and details)."""

    def __init__(self, payload: Any):
        payload = payload if isinstance(payload, dict) else {}
        code = payload.get("code") if payload.get("code") in ERROR_CODES else "internal"
        message = payload.get("error") if isinstance(payload.get("error"), str) else "Richiesta non riuscita."
        self.payload = {"error": message[:300], "code": code}
        details = payload.get("details")
        if isinstance(details, list):
            self.payload["details"] = [
                {"index": d.get("index") if type(d.get("index")) is int else None,
                 "field": str(d.get("field", ""))[:120], "message": str(d.get("message", ""))[:300]}
                for d in details[:32] if isinstance(d, dict)]
        latest = payload.get("latest")
        if latest is not None and len(json.dumps(latest, ensure_ascii=False)) <= 4096:
            self.payload["latest"] = latest
        super().__init__(f"{code}: {self.payload['error']}")

    def text(self) -> str:
        extra = {k: self.payload[k] for k in ("details", "latest") if k in self.payload}
        return str(self) + ("\n" + json.dumps(extra, ensure_ascii=False) if extra else "")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class StudioClient:
    def __init__(self, port: int | None, *, data_dir: Path | None = None):
        if port is not None and (type(port) is not int or not 1 <= port <= 65535):
            raise ValueError("studio_port must be 1..65535")
        self._port = port
        self._data_dir = data_dir
        # A loopback MCP bridge must never obey proxy environment variables.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    @property
    def _base(self) -> str:
        port = self._port
        if port is None:
            from pausio.service_discovery import discover
            from pausio.studio_persistence import default_studio_directory
            try:
                port = discover(self._data_dir or default_studio_directory())
            except (OSError, ValueError) as exc:
                raise MCPToolError("Pausio Studio discovery unavailable; start Studio or check its data directory") from exc
        return f"http://127.0.0.1:{port}"

    def request(self, method: str, path: str, payload: dict | None = None) -> dict:
        # Every tool goes through the one Studio dispatch that checks the
        # project-scoped AI Director grant (session_access / production_access).
        if method not in {"GET", "POST"} or path != "/api/library/session-tools":
            raise MCPToolError("Unapproved Studio endpoint")
        if method == "GET" and payload is not None:
            raise MCPToolError("GET payload not allowed")
        if method == "POST" and not isinstance(payload, dict):
            raise MCPToolError("POST requires an object")
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Accept": "application/json"}
        if data is not None:
            headers.update({"Content-Type": "application/json", "X-Pausio-Client": "studio"})
        req = urllib.request.Request(self._base + path, data=data, headers=headers, method=method)
        try:
            timeout = 35 if path == "/api/library/session-tools" and payload and payload.get("operation") in (
                "pausio_check_sound_quality","pausio_get_take_frame","pausio_get_take_audio",
                *SLOW_PRODUCTION_TOOLS) else 15
            with self._opener.open(req, timeout=timeout) as resp:
                raw = resp.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            # Only bounded, known Studio validation error messages are returned.
            msg = "Studio rejected the request"
            try:
                detail = json.loads(exc.read(4096))
                if isinstance(detail, dict) and isinstance(detail.get("error"), str):
                    msg = detail["error"][:300]
            except (ValueError, UnicodeDecodeError, OSError):
                pass
            raise MCPToolError(msg) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise MCPToolError("Pausio Studio is not reachable on the selected loopback port") from exc
        if len(raw) > MAX_RESPONSE_BYTES:
            raise MCPToolError("Studio response exceeds the MCP safety limit")
        try:
            result = json.loads(raw)
        except (UnicodeDecodeError, ValueError) as exc:
            raise MCPToolError("Invalid JSON response from Pausio Studio") from exc
        if not isinstance(result, dict):
            raise MCPToolError("Unexpected Studio response")
        return result


def call_tool(name: str, arguments: dict, studio: StudioClient) -> dict:
    if not isinstance(arguments, dict):
        raise MCPToolError("Tool arguments must be an object")
    if name in PRODUCTION_TOOL_NAMES:
        # v3 proposal tree: strict schema check here and again in Studio
        # (production_access), project-scoped grant only.
        try:
            check_production_arguments(name, arguments)
        except ValueError as exc:
            raise ProductionToolError({"code": "invalid_argument", "error": str(exc)}) from None
        result = studio.request("POST", "/api/library/session-tools", {"operation": name, "arguments": arguments})
        if set(result) == {"tool_error"}:
            raise ProductionToolError(result["tool_error"])
        return result
    for tool in [*SESSION_TOOLS, *MONTAGE_TOOLS, *(t for t in TOOLS if t["name"] == "pausio_list_shared_samples")]:
        if name == tool["name"]:
            schema = tool["inputSchema"]
            if set(arguments) & {"variant", "revision", "version", "clip_id"} and not set(arguments) <= set(schema["properties"]):
                raise MCPToolError("variant, revision, version and clip_id were removed with the legacy editors: "
                                   "send the project scope only (tool_argument_branches in pausio_get_capabilities)")
            if not set(schema.get("required", schema["properties"])) <= set(arguments) <= set(schema["properties"]):
                raise MCPToolError("Invalid session arguments")
            # Exactly one declared argument branch of the project grant; Studio
            # checks the branch again and never trusts the bridge.
            try:
                tool_argument_branch(name, arguments)
            except ValueError as exc:
                raise MCPToolError(str(exc)[:300]) from None
            return studio.request("POST", "/api/library/session-tools", {"operation": name, "arguments": arguments})
    if name == "pausio_get_scene_templates":
        if arguments:
            raise MCPToolError("This tool does not accept arguments")
        return {"templates": scene_template_catalog(), "timebase": "output",
                "min_duration_ms": 900, "max_duration_ms": 12000,
                "max_scenes": 16, "audio": "Original voice and existing mix remain.",
                "recipes": scene_recipe_catalog(),
                # Recipes of pausio_generate_hyperframes_asset (pinned registry).
                "hyperframes": hyperframes_catalog()}
    if name == "pausio_get_capabilities":
        try:
            return capabilities_report(arguments)
        except CommandLookupError as exc:
            raise MCPToolError(str(exc)) from None
    if name == "pausio_read_shared_sample":
        import re
        if (set(arguments) != {"scope","sample_id","kind"}
                or not all(isinstance(v,str) for v in arguments.values())
                or not re.fullmatch("[a-f0-9]{32}",arguments["scope"])
                or not re.fullmatch("s0[1-6]",arguments["sample_id"])
                or arguments["kind"] not in ("frames","audio")):
            raise MCPToolError("Invalid sample request")
        return studio.request("POST", "/api/library/session-tools", {"operation": name, "arguments": arguments})
    if name in REMOVED_TOOL_NAMES:
        raise MCPToolError(f"{name} was removed with the legacy editors; see pausio_get_capabilities "
                           "(removed_tools) for its v3 replacement")
    raise MCPToolError("Unknown Pausio tool")


def response_for(message: Any, studio: StudioClient) -> dict | None:
    if not isinstance(message, dict):
        return {"jsonrpc": "2.0", "id": None,
                "error": {"code": -32600, "message": "Invalid JSON-RPC request"}}
    if "id" not in message:  # notifications must never produce a response
        return None
    ident = message["id"]
    method, params = message.get("method"), message.get("params", {})
    if not isinstance(params, dict):
        return {"jsonrpc": "2.0", "id": ident,
                "error": {"code": -32602, "message": "Invalid params"}}
    if method == "initialize":
        result = {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "pausio-local-mcp", "version": "0.1.0-spike"},
            "instructions": "This connector is local-only. ChatGPT/Claude handle creative analysis. Pausio edits remain deterministic and require human approval before final export.",
        }
        return {"jsonrpc": "2.0", "id": ident, "result": result}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": ident, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": ident, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments", {})
        try:
            result = call_tool(name, args, studio)
            if name == "pausio_read_shared_sample":
                output = mcp_image_result(result) if args["kind"]=="frames" else mcp_audio_result(result)
                return {"jsonrpc":"2.0","id":ident,"result":output}
            if name in ("pausio_get_take_frame", "pausio_get_proposal_frame"):
                return {"jsonrpc": "2.0", "id": ident,
                        "result": mcp_image_result(result)}
            if name in ("pausio_get_take_audio", "pausio_audition_brand_sound", "pausio_get_proposal_audio"):
                return {"jsonrpc": "2.0", "id": ident,
                        "result": mcp_audio_result(result)}
            return {"jsonrpc": "2.0", "id": ident, "result": {
                "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                "structuredContent": result,
                "isError": False,
            }}
        except ProductionToolError as exc:
            return {"jsonrpc": "2.0", "id": ident, "result": {
                "content": [{"type": "text", "text": exc.text()}],
                "structuredContent": exc.payload, "isError": True}}
        except (MCPToolError, AssetToolError, VisualContextError, AudioContextError) as exc:
            return {"jsonrpc": "2.0", "id": ident, "result": {
                "content": [{"type": "text", "text": str(exc)}], "isError": True
            }}
    return {"jsonrpc": "2.0", "id": ident,
            "error": {"code": -32601, "message": "Method not found"}}


def serve_stdio(port: int | None, input_stream: TextIO = sys.stdin,
                output_stream: TextIO = sys.stdout, *, data_dir: Path | None = None) -> None:
    studio = StudioClient(port, data_dir=data_dir)
    # MCP stdio protocol uses one JSON-RPC object per line; stdout is ONLY MCP.
    for line in input_stream:
        if len(line) > 1_000_000:
            output_stream.write(json.dumps({"jsonrpc": "2.0", "id": None,
                "error": {"code": -32700, "message": "Message too large"}}) + "\n")
            output_stream.flush()
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            output_stream.write(json.dumps({"jsonrpc": "2.0", "id": None,
                "error": {"code": -32700, "message": "Parse error"}}) + "\n")
            output_stream.flush()
            continue
        reply = response_for(message, studio)
        if reply is not None:
            output_stream.write(json.dumps(reply, ensure_ascii=False, separators=(",", ":")) + "\n")
            output_stream.flush()
