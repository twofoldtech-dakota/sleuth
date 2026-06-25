#!/usr/bin/env bash
# format-dotnet.sh — auto-format edited C# files with dotnet-format after every
# Edit or Write, so the agent never leaves unformatted Sitecore solution code
# behind. This hook is safe, idempotent, and intentionally not load-bearing.
set -euo pipefail
FILE=$(cat | python3 -c "import sys,json;print(json.load(sys.stdin).get('tool_input',{}).get('file_path',''))" 2>/dev/null || true)
case "$FILE" in
  *.cs) dotnet format --include "$FILE" >/dev/null 2>&1 || true ;;
esac
exit 0
