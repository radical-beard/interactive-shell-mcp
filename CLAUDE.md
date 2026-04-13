# CLAUDE.md — interactive-shell-mcp

## Overview

MCP server that lets AI agents drive interactive terminal programs (vim, ssh, python REPL, etc.) via persistent PTY sessions. Single Python file (`server.py`), ~380 lines. Four tools: start, snapshot, input, stop.

Transport: stdio. Server name: `FastMCP("interactive-shell")`.

## Architecture

### ScreenBuffer (software terminal emulator)

A rows x cols grid of characters that processes raw terminal output. This is NOT a passthrough — it is a minimal ANSI terminal emulator that maintains cursor position and interprets escape sequences so snapshots always reflect the current screen state.

Key behavior:
- `feed(data)` processes one character at a time: printable chars go into the grid at (row, col), control chars (\r, \n, \b, \t) move the cursor
- CSI escape sequences (`\x1b[...X`) are collected character-by-character and dispatched to `_apply_csi()` when a final byte in `CSI_FINALS` is seen
- `snapshot()` returns non-empty lines as `[{line: int, text: str}]` with 1-based line numbers. Non-printable characters are stripped via regex before returning.

Supported CSI commands: cursor movement (A/B/C/D), cursor positioning (H/f), erase display (J), erase line (K), delete chars (P), insert chars (@), insert lines (L), delete lines (M). Private-mode sequences (CSI ? ...) are parsed but currently no-op.

### PtySession (PTY lifecycle)

Manages one child process via `pty.fork()`:
- `start()` forks, sets TERM=xterm-256color, cds to working dir, execs via `sh -lc <command>`
- A background daemon thread (`_reader_loop`) polls the master fd with `select()` (100ms timeout), reads chunks, and feeds them to `ScreenBuffer.feed()` under a `threading.Lock`
- `snapshot()` acquires the lock and calls `ScreenBuffer.snapshot()`
- `send_input()` parses the input payload and writes raw bytes to the master fd
- `stop()` sends SIGTERM to the child process

Thread safety: The `self.lock` mutex protects all ScreenBuffer access. The reader thread holds it during `feed()`, snapshot holds it during `snapshot()`. Input writing (`os.write`) does not need the lock — it writes to the master fd, not the screen buffer.

### Key Parsing System

Three-layer input parsing in `parse_input_payload()`:
1. **Backslash escapes**: `\n`, `\r`, `\t`, `\\`, `\<` (literal angle bracket)
2. **Angle-bracket tokens**: `<CR>`, `<C-c>`, `<UP>`, etc. — looked up in `KEY_MAP` or parsed by `parse_key_token()` for control combos
3. **Plain text**: everything else is typed literally

`parse_key_token()` handles two cases:
- Direct lookup in `KEY_MAP` (named keys like CR, UP, F1)
- Control key parsing: `C-x` computes `chr(ord(x) & 0x1F)`. `C-S-x` (Ctrl+Shift) strips the `S-` prefix and does the same (Shift has no effect on the control byte for letters)

### MCP Server

Global `sessions: dict[str, PtySession]` stores active sessions. Session IDs are either user-provided or auto-generated UUIDs. The server enforces minimum dimensions (rows >= 10, cols >= 40).

`interactive_shell_start` sleeps 0.3s after fork to let the child render initial output before returning.

## Running

```
uv run --script server.py
```

Dependencies are declared inline via PEP 723 script metadata: `mcp[cli]>=1.0`, `pydantic>=2`.

## Testing

No automated test suite. Test manually:

1. Add server to `~/.claude.json` (see README.md)
2. Start a session, send input, take snapshots, verify output, stop
3. See `.claude/commands/test.md` for the full manual workflow

When modifying ScreenBuffer or key parsing, test with programs that use heavy escape sequences (vim, htop, less) to catch regressions.

## Coding Standards

- Single file — do not split into modules unless it grows past ~600 lines
- Type hints on all function signatures
- Keep ScreenBuffer focused on terminal emulation; keep MCP tool functions thin (parse args, delegate, return JSON)
- All tool return values are JSON strings (not dicts) — this is a FastMCP convention
- New special keys go in `KEY_MAP` dict and may need `parse_key_token()` updates for modifier combos
- No hardcoded paths or user-specific values
