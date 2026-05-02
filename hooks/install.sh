#!/usr/bin/env bash
# install.sh — Adds the CTUD Stop hook to ~/.claude/settings.json
# Idempotent: safe to run multiple times; installs the hook at most once.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOOK_SCRIPT="$SCRIPT_DIR/stop_hook.py"
SETTINGS_FILE="$HOME/.claude/settings.json"

# Ensure the target hook script exists
if [[ ! -f "$HOOK_SCRIPT" ]]; then
  echo "ERROR: Hook script not found at $HOOK_SCRIPT" >&2
  exit 1
fi

# Ensure Python 3 is available
if ! command -v python3 &>/dev/null; then
  echo "ERROR: python3 not found on PATH" >&2
  exit 1
fi

# Create ~/.claude/settings.json with an empty object if it doesn't exist yet
mkdir -p "$(dirname "$SETTINGS_FILE")"
if [[ ! -f "$SETTINGS_FILE" ]]; then
  echo '{}' > "$SETTINGS_FILE"
fi

HOOK_COMMAND="python3 $HOOK_SCRIPT"

# Check whether the hook is already registered (idempotency guard)
if python3 - <<'PYEOF'
import json, sys

settings_path = sys.argv[1]
hook_command  = sys.argv[2]

with open(settings_path) as f:
    settings = json.load(f)

hooks = settings.get("hooks", {})
stop_hooks = hooks.get("Stop", [])

for entry in stop_hooks:
    # entry may be a string command or an object with a "command" key
    cmd = entry if isinstance(entry, str) else entry.get("command", "")
    if hook_command in cmd:
        sys.exit(0)   # already present → exit 0 (truthy in Python, but we use shell $?)

sys.exit(1)  # not present
PYEOF
"$SETTINGS_FILE" "$HOOK_COMMAND" 2>/dev/null; then
  echo "CTUD Stop hook is already installed in $SETTINGS_FILE — nothing to do."
  exit 0
fi

# Inject the hook using Python (handles arbitrary existing JSON safely)
python3 - <<PYEOF
import json, sys

settings_path = sys.argv[1]
hook_command  = sys.argv[2]

with open(settings_path) as f:
    settings = json.load(f)

settings.setdefault("hooks", {})
settings["hooks"].setdefault("Stop", [])

settings["hooks"]["Stop"].append({"command": hook_command})

with open(settings_path, "w") as f:
    json.dump(settings, f, indent=2)
    f.write("\n")
PYEOF
"$SETTINGS_FILE" "$HOOK_COMMAND"

echo "CTUD Stop hook installed successfully."
echo "  Settings file : $SETTINGS_FILE"
echo "  Hook command  : $HOOK_COMMAND"
