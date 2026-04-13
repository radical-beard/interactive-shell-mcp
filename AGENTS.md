# AGENTS.md — interactive-shell-mcp

## Mandatory Reading

Before making changes, read:
- `CLAUDE.md` — architecture, threading model, key parsing system
- `server.py` — the entire codebase (single file, ~380 lines)

## Commands

Run the MCP server (stdio transport):
```
uv run --script server.py
```

No build step. No test suite. Dependencies are declared inline in the script metadata.

## Project Structure

```
server.py          # entire codebase — MCP server, PTY management, screen buffer, key parsing
CLAUDE.md          # development reference
AGENTS.md          # this file
README.md          # usage documentation
```

This is a single-file project. Do not split it into modules.

## Code Style

- Python 3.10+, type hints on all signatures
- `from __future__ import annotations` for modern union syntax
- Keep tool functions thin: validate input, delegate to PtySession, return `json.dumps()`
- ScreenBuffer methods operate on `self.lines` (the character grid) directly — no abstraction layers
- CSI sequence handling lives in `_apply_csi()` — add new sequences there with a new `elif final == "X":` branch
- New special keys: add to `KEY_MAP` dict; modifier combos may need `parse_key_token()` updates
- No external dependencies beyond `mcp[cli]` and `pydantic`

## Boundaries

- This server is generic terminal infrastructure. It has no knowledge of any specific application (crucible, etc.)
- Do not add application-specific logic or tool names
- Do not add file I/O, network access, or persistent state beyond the in-memory `sessions` dict
- Do not change the transport from stdio without explicit instruction
- Keep the PTY/thread model simple: one reader thread per session, one Lock per session
