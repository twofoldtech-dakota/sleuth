#!/usr/bin/env bash
set -euo pipefail
INPUT=$(cat)
CMD=$(printf '%s' "$INPUT" | python3 -c "import sys,json;print(json.load(sys.stdin).get('tool_input',{}).get('command',''))" 2>/dev/null || true)
if printf '%s' "$CMD" | grep -Eq 'sitecore +publish.*(-Mode +Full|--full|--target +[Ll]ive)'; then
  echo "blocked: full publish to live is not permitted from automation" >&2
  exit 2
fi
exit 0
