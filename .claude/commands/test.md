# Manual Test Workflow

Run through this workflow to verify the interactive-shell-mcp server is working correctly.

## Prerequisites

Ensure the server is configured in `~/.claude.json` and accessible as an MCP server.

## Test Steps

### 1. Start a session

Call `interactive_shell_start` with a simple command:

```
interactive_shell_start(command="bash", cwd="/tmp", session="test-session")
```

Verify the response contains `session`, `pid`, `rows`, `cols`, and `alive: true`.

### 2. Take initial snapshot

```
interactive_shell_snapshot(session="test-session")
```

Verify you see a bash prompt (or at least some non-empty output). Check that `alive` is true.

### 3. Send a simple command

```
interactive_shell_input(session="test-session", input="echo hello-world<CR>")
```

Verify the response is `{ok: true}`.

### 4. Snapshot to verify output

```
interactive_shell_snapshot(session="test-session")
```

Verify the lines include `echo hello-world` (the command) and `hello-world` (the output).

### 5. Test special keys

Send Ctrl+C to interrupt:

```
interactive_shell_input(session="test-session", input="sleep 999<CR>")
```

Wait a moment, then:

```
interactive_shell_input(session="test-session", input="<C-c>")
```

Snapshot and verify the sleep was interrupted and you're back at a prompt.

### 6. Test an interactive program (optional)

```
interactive_shell_start(command="python3", session="test-python")
interactive_shell_snapshot(session="test-python")
interactive_shell_input(session="test-python", input="2 + 2<CR>")
interactive_shell_snapshot(session="test-python")
```

Verify the snapshot includes `4` in the output.

```
interactive_shell_input(session="test-python", input="exit()<CR>")
interactive_shell_stop(session="test-python")
```

### 7. Stop the session

```
interactive_shell_stop(session="test-session")
```

Verify the response is `{ok: true, stopped: true}`.

### 8. Verify cleanup

```
interactive_shell_snapshot(session="test-session")
```

Should return an error since the session no longer exists.

## What to watch for

- Snapshots should contain readable text, not garbled escape sequences
- The `alive` field should accurately reflect whether the child process is running
- Special keys like `<CR>`, `<C-c>`, `<TAB>` should behave as expected
- Stopping a session should terminate the child process
