# sleuth (Claude Code plugin)

Discovery & archaeology for Claude Code systems. Point it at an unfamiliar or
organically-grown `.claude` tree before you trust, extend, or rebuild it.

## Use

```
/sleuth:sleuth /path/to/some/harness
```

Runs **read-only** against the target and writes `sleuth-dossier-<date>.md` to
your working directory: a ranked, evidence-linked dossier of what is
load-bearing, dangerous, dead, and worth preserving — every finding with a
`path:line` citation. The objective is **surprise, not coverage**: it surfaces
what you didn't already know and proves it.

## How it works

Two stages. **Harvest** (deterministic Python in `scripts/harvest/`) walks the
system and emits a structured `evidence.json`. **Synthesis** (this skill + the
`sleuth-depth` / `sleuth-synthesis` / `sleuth-adversary` subagents) reasons over
it through breadth → depth → synthesis → adversarial self-check, and writes the
dossier. The harvester is the swappable layer; the synthesis discipline is the
reusable core.

Detects: dead/orphan capabilities (entry-point-aware), divergent duplicates
(with diff), shadow dependencies (undeclared env/MCP/paths), undocumented
enforcement-hook guardrails, trigger collisions, and git incident fossils.

## Status

The harvester is tested (green against a planted fixture, 20/20 in the repo's
`eval/`). The skill/command/subagents are careful scaffolding that runs against
a live model — validate on a system you already understand first.

## Run the harvester directly

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/harvest/harvest.py" <target_dir> \
  --out ./sleuth-evidence.json --report ./sleuth-harvest.md
```

Stdlib-only; no install. Output is written to the working directory, never into
the target.
