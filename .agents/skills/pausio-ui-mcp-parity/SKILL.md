---
name: pausio-ui-mcp-parity
description: Use for every new or changed Studio editing feature, MCP tool, proposal, preview, observation or asset workflow. Keep Pausio AI-native through shared application services, schema, permissions, executable parity tests and honest capability discovery.
---

# One editor, two clients

Read [the capability matrix](../../../docs/UI_MCP_PARITY.md), the command schema,
MCP trust boundary, network abuse and media skills as applicable.

## Mandatory implementation gate

1. Specify the creator's workflow and the agent's equivalent workflow **before**
   implementing either interface. Include source/output timebase, asset IDs,
   revision, validation, UI controls, exact tool arguments, response and consent.
2. Keep the canonical ProjectTape/reducer and application service shared.
   Implement edits as versioned data, not JS-only effects, renderer parameters
   accepted directly from an agent, or separate AI-only state.
3. Expose read/observe, propose, validate/apply and preview feedback as distinct
   operations. Agents can stage reviewed batches or directly apply reversible batches only
   under an explicit AI Director grant. The full Director action includes media and asset import upfront without extra switches or approval; restricted legacy grants remain supported. Preview feedback must still be
   bound to the exact current revision. Final approval/export stays human-only.
4. Update the explicit command allowlist and capability matrix. Never derive
   agent permissions automatically from every new reducer command. A new
   output-affecting command must be either agent-proposable or documented as a
   human-only security gate; test this classification.
5. The same canonical command should replay identically regardless of origin.
   Test actual UI and MCP calls against live loopback Studio, including stale
   revisions, unauthorized take IDs, different variants, malformed commands,
   rollback of the entire batch, consent expiry/revocation, undo/redo,
   actual FFmpeg media results and full Director import and rolling quotas, independent preview/export parity.
6. No feature is considered complete based on a UI control or MCP catalog entry
   alone. Distinguish implemented software, actual connected client support,
   CI/browser status, hardware/real footage quality and unimplemented backlog.
7. For every PR, update docs/UI_MCP_PARITY.md and the tool catalog; report any
   explicit security exception. Do not silently leave a permanent UI-only edit
   or MCP-only feature. Keep source immutable and do not publish raw video,
   private transcripts, media paths or credentials.

The legacy single-source editor and current multi-take editor have separate
capability surfaces; do not report v10 capability as v11 capability.
