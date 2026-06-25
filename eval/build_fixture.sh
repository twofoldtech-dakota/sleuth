#!/usr/bin/env bash
# build_fixture.sh — materialize the planted fixture as a real git repo.
#
# The fixture's static files live in fixture_src/. This script copies them into
# a build directory and replays TWO commits so that the load-bearing guard hook
# (guard-publish.sh) is introduced by a commit whose subject reads like a real
# incident fix. That lets the git-archaeology pass be tested end to end:
#
#   commit 1  "initial McCormick harness"            (no guard hook yet)
#   commit 2  "fix prod publishing: block full ..."  (adds guard-publish.sh)
#
# Idempotent: wipes and rebuilds the build directory each run.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$HERE/fixture_src"
BUILD="$HERE/.fixture_build"
TARGET="$BUILD/harness"

GIT="git -c user.email=sleuth@fixture.local -c user.name=fixture -c commit.gpgsign=false -c init.defaultBranch=main"

rm -rf "$BUILD"
mkdir -p "$TARGET"
cp -R "$SRC"/. "$TARGET"/

cd "$TARGET"
$GIT init -q

# --- Stage 1: harness WITHOUT the guard hook --------------------------------
rm -f .claude/hooks/guard-publish.sh
# settings.json with only the PostToolUse formatter (no PreToolUse guard yet)
cat > .claude/settings.json <<'STAGE1'
{
  "$schema": "https://json.schemastore.org/claude-code-settings.json",
  "permissions": {
    "allow": ["Bash(dotnet *)", "Bash(git *)", "Read", "Edit", "Write"],
    "deny": ["Bash(rm -rf *)"]
  },
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [
          {
            "type": "command",
            "command": "\"$CLAUDE_PROJECT_DIR\"/.claude/hooks/format-dotnet.sh"
          }
        ]
      }
    ]
  }
}
STAGE1
$GIT add -A
GIT_AUTHOR_DATE="2026-02-10T14:00:00" GIT_COMMITTER_DATE="2026-02-10T14:00:00" \
  $GIT commit -q -m "initial McCormick harness scaffold"

# --- Stage 2: the incident fix that adds the guard --------------------------
# Restore the real guard hook and the real (two-hook) settings from source.
cp "$SRC/.claude/hooks/guard-publish.sh" .claude/hooks/guard-publish.sh
cp "$SRC/.claude/settings.json" .claude/settings.json
$GIT add -A
GIT_AUTHOR_DATE="2026-03-22T23:41:00" GIT_COMMITTER_DATE="2026-03-22T23:41:00" \
  $GIT commit -q -m "fix prod publishing: block full publish to live from automation (incident #4821)"

echo "fixture built at: $TARGET"
