# Pausio Tunnel for macOS

A small native menu-bar utility (macOS 13+) for the **existing official OpenAI
tunnel-client profile**. No Studio launch, editor, public server, media access,
or new MCP tool. The profile must already be configured for Pausio's stdio MCP
bridge. Configure Port 8765 (or the actual Studio port) in that profile.

## Install on your Mac

1. Install the official full [tunnel-client](https://github.com/openai/tunnel-client/releases).
   Configure your existing named profile, e.g. `pausio`, following the
   [secure tunnel guide](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels).
   Use a restricted runtime key with Tunnels Read + Use, not an admin key.
   Keep the existing tunnel ID and connector. Do not point the tunnel at Studio HTTP.
2. With Xcode Command Line Tools installed, check out the current PR branch
   and run `bash macos/PausioTunnel/build.sh` from the repository root.
   The output is `macos/PausioTunnel/build/Pausio Tunnel.app`. Copy it to
   Applications and open it. This is a local ad-hoc-signed development build,
   not a notarized public distribution. A separately built development artifact
   is also available on the PR's macOS Actions run.
3. Stop any previous terminal/managed tunnel process for this same profile.
   In the menu bar, open **Impostazioni…** and enter the executable's absolute
   path and profile name. The default profile is `pausio`. The app uses the
   standard official client profile directory (or an inherited
   TUNNEL_CLIENT_PROFILE_DIR if launched from an environment providing it).
   The optional runtime key goes directly into macOS Keychain. Leave it empty
   if the profile already resolves its own key reference; leaving the field empty
   preserves a previously saved key. Do not enter a key in chat or commit it.
4. Click **Connetti**. Check status and the official **Apri log del tunnel**.
   **Disconnetti**, **Riavvia tunnel** and **Esci** control only the process
   managed by this utility. It cannot adopt a tunnel launched elsewhere.
   **Apri utility al login** starts the menu-bar utility only; no automatic
   remote connection.

## Status and privacy

The utility starts `tunnel-client run --profile …` with a private per-run
health URL file and loopback ephemeral port. It enables the official local
admin UI and polls its version-1 detailed health snapshot every three seconds.
Green means live, ready and a successful control-plane poll observed within
120 seconds with zero consecutive failures. It does not prove a ChatGPT tool
call or that a stdio child has completed discovery. Older/unknown health
schemas, stale successes, errors and unavailable signals show an amber
diagnostic state. See upstream
[health contract](https://github.com/openai/tunnel-client/blob/master/docs/health.md).
No automatic restarts. The worker guard stops its own foreground tunnel when
the UI closes its pipe (including abnormal UI exit); it rejects another guard
while it owns the per-user lock. The app does not search for or kill unrelated
processes. The raw client stream is discarded; live detailed logs are accessed
only via the client's own loopback UI. The utility retains up to 40 safe
lifecycle events in memory and shows a process exit code if startup fails.
Use official `tunnel-client doctor --profile pausio --explain` locally for
startup troubleshooting. Profile choices are local preferences; the runtime
key is never stored in preferences, arguments, or logs.

This utility does not change any Studio/MCP permissions, sample grants,
or export approval. Local monitoring is not proof of account-level compatibility.
The real ChatGPT tunnel still needs a successful user-host tool call.

## Verification

Hosted macOS CI builds and ad-hoc-signs the app, tests the health schema and
loopback parsing, validates process arguments/env and exercises the actual
worker with a synthetic executable. No runtime credential is required in CI.
Manual Mac mini checks remain: menu appearance, Keychain prompt, login item
and a real tunnel/client call.
