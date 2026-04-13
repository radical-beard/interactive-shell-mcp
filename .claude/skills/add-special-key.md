# Skill: Add a Special Key to interactive-shell-mcp

## When to use

When you need to add support for a new special key (e.g., F5-F12, media keys, or a new named alias) to the key parsing system.

## Steps

### 1. Add to KEY_MAP

Open `server.py` and find the `KEY_MAP` dictionary (around line 160). Add a new entry:

```python
KEY_MAP = {
    # ... existing entries ...
    "NEWKEY": "\x1b[ESCAPE_SEQUENCE",  # add your key here
}
```

The value must be the raw ANSI escape sequence the terminal expects. Common patterns:
- Named function keys: `\x1bO` + letter (e.g., F1 = `\x1bOP`)
- Numbered function keys: `\x1b[NN~` (e.g., F5 = `\x1b[15~`)
- Navigation keys: `\x1b[N~` (e.g., Delete = `\x1b[3~`)
- Simple named keys: raw character (e.g., Space = `" "`, Tab = `"\t"`)

To find the correct escape sequence for a key, check the xterm documentation or run `cat -v` in a terminal and press the key.

### 2. Check if parse_key_token() needs changes

If the new key is a simple named key (no modifiers), adding it to `KEY_MAP` is sufficient -- `parse_key_token()` does a direct lookup.

If the key involves a new modifier pattern (beyond the existing `C-` and `C-S-` prefixes), you must update `parse_key_token()` to handle the new prefix. For example, to add Alt/Meta support:

```python
def parse_key_token(token: str) -> str | None:
    upper = token.upper()
    if upper in KEY_MAP:
        return KEY_MAP[upper]
    if upper.startswith("C-"):
        # ... existing control key logic ...
    if upper.startswith("M-"):
        # Alt/Meta: send ESC + key
        key = upper[2:]
        if len(key) == 1 and key.isalpha():
            return f"\x1b{key.lower()}"
    return None
```

### 3. Update documentation

Add the new key to:
- The docstring of `interactive_shell_input()` in `server.py`
- The key syntax reference table in `README.md`

### 4. Test manually

1. Run the server: `uv run --script server.py`
2. Start a session with a program that responds to the key
3. Send the key using `interactive_shell_input(session="...", input="<NEWKEY>")`
4. Snapshot and verify the program responded correctly
