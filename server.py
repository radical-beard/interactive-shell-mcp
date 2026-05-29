#!/usr/bin/env python3
"""Interactive Shell MCP Server — lets agents drive interactive terminal programs.

Exposes four tools:
  interactive_shell_start    — launch a command in a persistent terminal session
  interactive_shell_snapshot — capture the current screen as lines of text
  interactive_shell_input    — send keystrokes / special keys
  interactive_shell_stop     — terminate the session

Requires: mcp, pydantic
Run via: uv run --script server.py
"""
# /// script
# requires-python = ">=3.10"
# dependencies = ["mcp[cli]>=1.0", "pydantic>=2"]
# ///
from __future__ import annotations

import asyncio
import fcntl
import json
import os
import pty
import re
import select
import struct
import termios
import threading
import time
from pathlib import Path
from uuid import uuid4

from mcp.server.fastmcp import FastMCP

# ── screen buffer ──────────────────────────────────────────────

CSI_FINALS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz@")


class ScreenBuffer:
    def __init__(self, rows: int, cols: int) -> None:
        self.rows = rows
        self.cols = cols
        self.lines: list[list[str]] = [[" "] * cols for _ in range(rows)]
        self.row = 0
        self.col = 0
        self._escape = ""
        self._in_escape = False

    def feed(self, data: str) -> None:
        for ch in data:
            if self._in_escape:
                self._escape += ch
                if self._escape.startswith("["):
                    if ch in CSI_FINALS:
                        self._apply_csi(self._escape)
                        self._escape = ""
                        self._in_escape = False
                else:
                    self._escape = ""
                    self._in_escape = False
                continue
            if ch == "\x1b":
                self._in_escape = True
                self._escape = ""
                continue
            if ch == "\r":
                self.col = 0
                continue
            if ch == "\n":
                self._newline()
                continue
            if ch == "\b":
                self.col = max(0, self.col - 1)
                continue
            if ch == "\t":
                self.col = min(self.cols - 1, ((self.col // 8) + 1) * 8)
                continue
            if ord(ch) < 32:
                continue
            self.lines[self.row][self.col] = ch
            if self.col + 1 >= self.cols:
                self.col = 0
                self._newline()
            else:
                self.col += 1

    def _newline(self) -> None:
        if self.row + 1 >= self.rows:
            self.lines.pop(0)
            self.lines.append([" "] * self.cols)
        else:
            self.row += 1

    def _apply_csi(self, seq: str) -> None:
        final = seq[-1]
        params = seq[1:-1]
        private = params.startswith("?")
        if private:
            params = params[1:]
        nums = [
            int(part) if part.isdigit() else 0
            for part in params.split(";")
            if part or params == ""
        ]
        nums = nums or [0]
        if final == "A":
            self.row = max(0, self.row - (nums[0] or 1))
        elif final == "B":
            self.row = min(self.rows - 1, self.row + (nums[0] or 1))
        elif final == "C":
            self.col = min(self.cols - 1, self.col + (nums[0] or 1))
        elif final == "D":
            self.col = max(0, self.col - (nums[0] or 1))
        elif final in {"H", "f"}:
            row = (nums[0] or 1) - 1
            col = (nums[1] if len(nums) > 1 else 1) - 1
            self.row = min(max(0, row), self.rows - 1)
            self.col = min(max(0, col), self.cols - 1)
        elif final == "J":
            mode = nums[0]
            if mode == 0:
                for i in range(self.col, self.cols):
                    self.lines[self.row][i] = " "
                for row in range(self.row + 1, self.rows):
                    self.lines[row] = [" "] * self.cols
            elif mode == 1:
                for row in range(0, self.row):
                    self.lines[row] = [" "] * self.cols
                for i in range(0, self.col + 1):
                    self.lines[self.row][i] = " "
            elif mode == 2:
                self.lines = [[" "] * self.cols for _ in range(self.rows)]
        elif final == "K":
            mode = nums[0]
            if mode in {0, 2}:
                start = 0 if mode == 2 else self.col
                for i in range(start, self.cols):
                    self.lines[self.row][i] = " "
        elif final == "P":
            count = nums[0] or 1
            line = self.lines[self.row]
            for _ in range(count):
                if self.col < self.cols:
                    line.pop(self.col)
                    line.append(" ")
        elif final == "@":
            count = nums[0] or 1
            line = self.lines[self.row]
            for _ in range(count):
                line.insert(self.col, " ")
                line.pop()
        elif final == "L":
            count = nums[0] or 1
            for _ in range(count):
                self.lines.insert(self.row, [" "] * self.cols)
                self.lines.pop()
        elif final == "M":
            count = nums[0] or 1
            for _ in range(count):
                self.lines.pop(self.row)
                self.lines.append([" "] * self.cols)

    def snapshot(self) -> list[dict]:
        result = []
        for i, raw in enumerate("".join(line) for line in self.lines):
            collapsed = re.sub(r"[^A-Za-z0-9\s\-_/.:,()[\]{}!?@#%&+=*'\"]", "", raw)
            text = collapsed.rstrip()
            if text:
                result.append({"line": i + 1, "text": text})
        return result


# ── key parsing ────────────────────────────────────────────────

KEY_MAP = {
    "CR": "\r", "ENTER": "\r", "ESC": "\x1b", "TAB": "\t",
    "BS": "\x7f", "BACKSPACE": "\x7f",
    "UP": "\x1b[A", "DOWN": "\x1b[B", "RIGHT": "\x1b[C", "LEFT": "\x1b[D",
    "HOME": "\x1b[H", "END": "\x1b[F",
    "PAGEUP": "\x1b[5~", "PAGEDOWN": "\x1b[6~",
    "DELETE": "\x1b[3~", "INSERT": "\x1b[2~",
    "F1": "\x1bOP", "F2": "\x1bOQ", "F3": "\x1bOR", "F4": "\x1bOS",
    "SPACE": " ",
}


def parse_key_token(token: str) -> str | None:
    upper = token.upper()
    if upper in KEY_MAP:
        return KEY_MAP[upper]
    if upper.startswith("C-"):
        key = upper[2:]
        if key.startswith("S-"):
            key = key[2:]
        if len(key) == 1 and key.isalpha():
            return chr(ord(key.lower()) & 0x1F)
    return None


def parse_input_payload(text: str) -> bytes:
    out: list[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            i += 1
            if i >= len(text):
                out.append("\\")
                break
            nxt = text[i]
            if nxt == "n": out.append("\n")
            elif nxt == "r": out.append("\r")
            elif nxt == "t": out.append("\t")
            else: out.append(nxt)
            i += 1
            continue
        if ch == "<":
            end = text.find(">", i + 1)
            if end != -1:
                token = text[i + 1 : end]
                translated = parse_key_token(token)
                if translated is not None:
                    out.append(translated)
                    i = end + 1
                    continue
        out.append(ch)
        i += 1
    return "".join(out).encode("utf-8")


# ── PTY session ────────────────────────────────────────────────

class PtySession:
    def __init__(self, command: list[str], cwd: str, rows: int, cols: int) -> None:
        self.command = command
        self.cwd = cwd
        self.rows = rows
        self.cols = cols
        self.screen = ScreenBuffer(rows, cols)
        self.alive = True
        self.master_fd: int | None = None
        self.pid: int | None = None
        self.lock = threading.Lock()
        self._reader_thread: threading.Thread | None = None

    def start(self) -> None:
        pid, master_fd = pty.fork()
        if pid == 0:
            os.environ.setdefault("TERM", "xterm-256color")
            os.chdir(self.cwd)
            os.execvp(self.command[0], self.command)
        self.pid = pid
        self.master_fd = master_fd
        winsize = struct.pack("HHHH", self.rows, self.cols, 0, 0)
        fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ, winsize)
        self._reader_thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._reader_thread.start()

    def _reader_loop(self) -> None:
        while self.alive:
            master_fd = self.master_fd
            if master_fd is None:
                break
            try:
                ready, _, _ = select.select([master_fd], [], [], 0.1)
            except OSError:
                self.alive = False
                break
            if master_fd not in ready:
                continue
            try:
                data = os.read(master_fd, 4096)
            except OSError:
                self.alive = False
                break
            if not data:
                self.alive = False
                break
            text = data.decode("utf-8", errors="ignore")
            with self.lock:
                self.screen.feed(text)

    def snapshot(self) -> list[dict]:
        with self.lock:
            return self.screen.snapshot()

    def send_input(self, payload: str) -> None:
        raw = parse_input_payload(payload)
        if self.master_fd is not None:
            os.write(self.master_fd, raw)

    def stop(self) -> None:
        self.alive = False
        pid = self.pid
        master_fd = self.master_fd
        self.master_fd = None
        if pid:
            try:
                os.kill(pid, 15)
            except OSError:
                pass
        if master_fd is not None:
            try:
                os.close(master_fd)
            except OSError:
                pass
        if self._reader_thread is not None and self._reader_thread is not threading.current_thread():
            self._reader_thread.join(timeout=0.2)
        if pid:
            deadline = time.time() + 1.0
            while time.time() < deadline:
                try:
                    waited, _ = os.waitpid(pid, os.WNOHANG)
                except ChildProcessError:
                    break
                if waited == pid:
                    break
                time.sleep(0.05)


# ── MCP server ─────────────────────────────────────────────────

mcp = FastMCP("interactive-shell")
sessions: dict[str, PtySession] = {}


@mcp.tool()
def interactive_shell_start(
    command: str,
    cwd: str = "/tmp",
    rows: int = 30,
    cols: int = 120,
    session: str = "",
) -> str:
    """Start a persistent interactive terminal session.

    Args:
        command: Shell command to run.
        cwd: Working directory for the process.
        rows: Terminal rows (default 30).
        cols: Terminal columns (default 120).
        session: Optional stable session id. Generated if omitted.

    Returns:
        JSON with session id, pid, rows, cols.
    """
    sid = session.strip() or str(uuid4())
    rows = max(10, rows)
    cols = max(40, cols)
    old = sessions.pop(sid, None)
    if old is not None:
        old.stop()
    sess = PtySession(["sh", "-lc", command], cwd, rows, cols)
    sess.start()
    # Give the process a moment to render initial output
    time.sleep(0.3)
    sessions[sid] = sess
    return json.dumps({
        "session": sid,
        "pid": sess.pid,
        "rows": rows,
        "cols": cols,
        "alive": sess.alive,
    })


@mcp.tool()
def interactive_shell_snapshot(session: str) -> str:
    """Capture the current screen content of a terminal session.

    Args:
        session: Session id from interactive_shell_start.

    Returns:
        JSON with lines array, each having line number and text.
    """
    sess = sessions.get(session)
    if not sess:
        return json.dumps({"error": f"no session: {session}"})
    lines = sess.snapshot()
    return json.dumps({"ok": True, "alive": sess.alive, "lines": lines})


@mcp.tool()
def interactive_shell_input(session: str, input: str) -> str:
    """Send text and special keys to a terminal session.

    Plain text is typed literally. Use angle-bracket tokens for special keys:
    <CR>, <ENTER>, <ESC>, <TAB>, <UP>, <DOWN>, <LEFT>, <RIGHT>,
    <HOME>, <END>, <PAGEUP>, <PAGEDOWN>, <DELETE>, <SPACE>,
    <C-c>, <C-d>, <C-z>, <C-S-t> (Ctrl+Shift+T).

    Escape sequences: \\n (newline), \\r (CR), \\t (tab), \\< (literal <).

    Args:
        session: Session id from interactive_shell_start.
        input: Input payload with plain text and key tokens.

    Returns:
        JSON confirmation.
    """
    sess = sessions.get(session)
    if not sess:
        return json.dumps({"error": f"no session: {session}"})
    sess.send_input(input)
    return json.dumps({"ok": True})


@mcp.tool()
def interactive_shell_stop(session: str) -> str:
    """Stop a terminal session and terminate its child process.

    Args:
        session: Session id from interactive_shell_start.

    Returns:
        JSON confirmation.
    """
    sess = sessions.pop(session, None)
    if not sess:
        return json.dumps({"error": f"no session: {session}"})
    sess.stop()
    return json.dumps({"ok": True, "stopped": True})


if __name__ == "__main__":
    mcp.run(transport="stdio")
