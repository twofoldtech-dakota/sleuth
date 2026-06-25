# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

A **Claude Code plugin marketplace** (`scan`) whose one published plugin is **sleuth**: discovery & archaeology for Claude Code systems. Sleuth points at an unfamiliar `.claude` tree and produces a ranked, evidence-linked *System Dossier* of what is load-bearing, dangerous, dead, and worth preserving — read-only on whatever it studies.

The repo has no app, build step, package manager, or third-party dependencies. It is markdown prompt files, JSON manifests, and stdlib-only Python.

**Install boundary (load-bearing):** only `plugins/sleuth/` is copied when the plugin is installed. Everything else — `eval/`, the root `README.md`, this file — is dev-time only and never loads as plugin content. Keep test/fixture machinery out of `plugins/sleuth/`, and keep the harvester self-contained there (no imports outside `scripts/harvest/`).

## Commands

The dev toolchain needs **Python + git**, plus a **Git for Windows** install on Windows (the eval shells out to bash for the fixture builder and to `git` for the archaeology pass). The same command works from **PowerShell or Git Bash with no setup** — `run_eval.py`'s `_resolve_bash()` auto-discovers Git Bash and prepends Git's Unix tools to the subprocess PATH. (Two Windows hazards it absorbs: a bare `bash` resolves to the `System32` WSL launcher, which `CreateProcess` reaches before any PATH entry; and a bash/git launched from PowerShell otherwise lacks `dirname`/`rm`/`cp`/`git` on PATH. Set `SLEUTH_BASH` to a `bash.exe` to override discovery.)

```bash
# Run the eval — builds the fixture (with git history) and asserts harvester output. Expects 20/20.
cd eval && python run_eval.py        # use python3 on Linux/macOS

# Run the harvester directly against any target containing a .claude tree:
python3 plugins/sleuth/scripts/harvest/harvest.py <target_dir> \
  --out ./evidence.json --report ./report.md

# Hot-test the plugin in a live Claude Code session without installing:
claude --plugin-dir ./plugins/sleuth     # then /reload-plugins, then /sleuth:sleuth <target>
```

The eval is the **only** automated test. There is no separate lint or build. `python3` resolves on this machine; fall back to `python` if it does not (the harvester is stdlib-only, so either works).

## Two-stage architecture (the core idea)

The whole design is a deliberate split, and the seam between the stages is `evidence.json`:

1. **Harvest — deterministic, tested.** `plugins/sleuth/scripts/harvest/*.py` walks the system and emits one structured `evidence.json` (plus a human-readable report). It states *what was found*, never *what it means*. This is the swappable layer.
2. **Synthesis — frontier reasoning, prompt artifacts.** The `sleuth` skill + three subagents read the evidence and produce judgment. This is the reusable core.

Keeping harvest output structured and noise-free is the entire reason for the split: the reasoning layer consumes the evidence file, **not** raw file dumps.

### Harvester internals (`plugins/sleuth/scripts/harvest/`)

`harvest.py` is the orchestrator: it finds every `.claude` root, collects primitives (skills, commands, agents, hooks, `CLAUDE.md`, MCP/env declarations) via `frontmatter.py`, runs the analytic passes, and assembles `evidence.json`. The passes:

- `frontmatter.py` — zero-dependency parser for the small YAML subset Claude Code uses, and the `Primitive` dataclass every pass operates on.
- `descriptions.py` — scores how *triggerable* a skill/agent description is (the description is the routing mechanism, so a vague one is a buried capability) and detects trigger collisions.
- `graph.py` — builds the invocation graph and classifies reachability. **This pass depends on `descriptions.py`:** a skill/agent is only "dead" if it has no inbound edge, isn't named in CLAUDE.md, AND its description is too weak to auto-delegate. Commands (user-typed) and hooks (event-fired) are entry points — **never** dead by reachability. This entry-point discrimination is the hard part; the graph must not cry wolf.
- `duplicates.py` — finds primitives that began as copies and have *diverged*, surfacing the concrete diff (the landmine is a near-identical pair differing in one behavioral line).
- `shadow_deps.py` — undeclared external dependencies: env vars no settings file sets, MCP servers absent from `.mcp.json`, hardcoded absolute paths, baked-in URLs. (Filters out Claude Code's own runtime env and benign infra hosts.)
- `gitarch.py` — mines commit history to recover *why* a primitive exists (a hook added in a "fix prod publishing" commit is an incident fossil). Degrades gracefully and tags recovered rationale as **inferred**, never author-confirmed, when the target isn't a git repo.

### Synthesis layer (`plugins/sleuth/{skills,commands,agents}/`)

The `/sleuth:sleuth` command (`commands/sleuth.md`) orchestrates four passes per the `skills/sleuth/SKILL.md` methodology: **breadth** (run harvester) → **depth** (`sleuth-depth` reads the high-signal worklist in full) → **synthesis** (`sleuth-synthesis` writes the six-section dossier) → **adversarial self-check** (`sleuth-adversary` attacks every finding to falsify it). The adversarial pass is described as the single biggest quality lever — don't collapse it into synthesis.

Non-negotiable invariants for this layer (enforced by prompt, easy to break when editing): **read-only on the analyzed tree** (the only file written is the dossier, outside that tree); **every finding cites `path:line` or a commit SHA**; **observed vs. inferred is always explicit** ("dead", "load-bearing", "rationale" are inferences).

## The eval discipline (how this project compounds)

`eval/fixture_src/` is a planted `.claude` tree containing **six defects (P1–P6) and discrimination controls (N1–N5)**. `build_fixture.sh` replays it as a real two-commit git repo so the git-archaeology pass can be tested end to end (the second commit's incident-style subject is the fossil under test). `run_eval.py` asserts both halves: every plant is found **and** no control is tripped — a detector that flags everything passes the plants and fails the controls, so the discrimination checks matter as much as the plants.

When a real run misses something or fires a false positive, **encode it as a new planted defect or control in `eval/fixture_src/` plus a new assertion in `run_eval.py`.** The harvester then can never silently regress on that case. Treat the eval as permanent regression infrastructure, not a one-time check.

## Publishing config

The repo is wired for the GitHub repo **`twofoldtech-dakota/sleuth`**: marketplace `name` `scan` + `owner.name` `twofoldtech-dakota` in `.claude-plugin/marketplace.json`, and `repository` `https://github.com/twofoldtech-dakota/sleuth` (must stay a **string** URL — an object form fails plugin-schema validation) + `author` in `plugins/sleuth/.claude-plugin/plugin.json`. Install resolves via `/plugin marketplace add twofoldtech-dakota/sleuth` then `/plugin install sleuth@scan` (the marketplace `name` is what follows `@`, not the repo name). If you fork into a different repo, re-set all three.
