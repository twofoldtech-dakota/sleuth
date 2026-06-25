#!/usr/bin/env python3
"""
run_eval.py — falsifiable proof that the harvest layer works.

Builds the planted fixture (with git history), runs harvest.py against it, and
checks the resulting evidence.json against explicit expectations:

  - the six planted defects are all surfaced, each with evidence, AND
  - the controls are NOT tripped (an entry-point command is not called dead, a
    documented hook is not flagged for preservation, a declared MCP server is
    not reported as a shadow dependency, the good skill is not called weak).

The second half matters as much as the first: a detector that flags everything
passes the plants and fails the discrimination checks. Exit 0 iff all pass.

These are deliberately explicit assertion functions, not a declarative DSL —
the checks involve structured lookups, and spelling them out is clearer and
harder to fool than a config that pretends to be a test.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HARVEST = HERE.parent / "plugins" / "sleuth" / "scripts" / "harvest" / "harvest.py"
BUILD_SCRIPT = HERE / "build_fixture.sh"
TARGET = HERE / ".fixture_build" / "harness"
EVIDENCE = HERE / "evidence.json"
REPORT = HERE / "harvest_report.md"


def _resolve_bash() -> tuple[str, dict | None]:
    """Locate a usable bash and the environment to run subprocesses with.

    The fixture builder is a bash script and the harvester shells out to `git`.
    Both must work the same whether the eval is launched from PowerShell or Git
    Bash, with no manual setup. Two Windows-only hazards are handled here:

      1. A bare `bash` resolves to the System32 WSL launcher (no distro -> fails),
         and Windows CreateProcess checks System32 before PATH/cwd, so PATH order
         cannot win. We therefore find Git Bash's own bash.exe explicitly.
      2. A bash (or git) launched from PowerShell does not have Git's Unix tools
         (dirname/rm/cp/git) on PATH. We prepend Git's tool dirs to a copied env.

    `SLEUTH_BASH` overrides discovery. On non-Windows nothing changes: plain
    "bash", inherited environment.
    """
    override = os.environ.get("SLEUTH_BASH")
    if os.name != "nt":
        return override or "bash", None

    candidates: list[Path] = [Path(override)] if override else []

    # Derive Git's install root from `git` on PATH (…\cmd\git.exe or
    # …\mingw64\bin\git.exe), then fall back to common install locations.
    git = shutil.which("git")
    if git:
        for anc in Path(git).resolve().parents:
            if (anc / "usr" / "bin" / "bash.exe").is_file():
                candidates.append(anc / "usr" / "bin" / "bash.exe")
                break
    for base_var in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "LOCALAPPDATA"):
        base = os.environ.get(base_var)
        if not base:
            continue
        for git_dir in (Path(base) / "Git", Path(base) / "Programs" / "Git"):
            candidates.append(git_dir / "usr" / "bin" / "bash.exe")
            candidates.append(git_dir / "bin" / "bash.exe")

    bash: Path | None = next((c for c in candidates if c.is_file()), None)
    if bash is None:
        # Last resort: PATH lookup, but never the WSL stub in System32.
        found = shutil.which("bash")
        if found and "system32" not in found.lower():
            bash = Path(found)
    if bash is None:
        raise RuntimeError(
            "could not locate Git Bash. Install Git for Windows, or set "
            "SLEUTH_BASH to a bash.exe (not the WSL launcher in System32)."
        )

    # Prepend Git's tool dirs so subprocesses find dirname/rm/cp/git.
    root = next((a for a in bash.parents if (a / "usr" / "bin").is_dir()), bash.parent)
    extra = [str(root / "usr" / "bin"), str(root / "mingw64" / "bin"), str(root / "bin")]
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(extra + [env.get("PATH", "")])
    return str(bash), env


class Check:
    def __init__(self) -> None:
        self.results: list[tuple[str, bool, str]] = []

    def expect(self, label: str, ok: bool, detail: str = "") -> None:
        self.results.append((label, bool(ok), detail))

    def passed(self) -> bool:
        return all(ok for _, ok, _ in self.results)

    def render(self) -> str:
        lines = []
        for label, ok, detail in self.results:
            mark = "PASS" if ok else "FAIL"
            lines.append(f"  [{mark}] {label}" + (f" — {detail}" if detail and not ok else ""))
        n_pass = sum(1 for _, ok, _ in self.results if ok)
        lines.append("")
        lines.append(f"  {n_pass}/{len(self.results)} checks passed")
        return "\n".join(lines)


def _has(seq, pred) -> bool:
    return any(pred(x) for x in seq)


def run() -> int:
    try:
        bash, run_env = _resolve_bash()
    except RuntimeError as e:
        print(f"setup FAILED: {e}")
        return 2

    # 1. build fixture (idempotent). POSIX script path so the builder's own
    # dirname logic works regardless of host path separators.
    r = subprocess.run(
        [bash, BUILD_SCRIPT.as_posix()], capture_output=True, text=True, env=run_env
    )
    if r.returncode != 0:
        print("fixture build FAILED:\n" + r.stdout + r.stderr)
        return 2
    print(r.stdout.strip())

    # 2. run harvest (run_env keeps `git` reachable for the archaeology pass).
    r = subprocess.run(
        [sys.executable, str(HARVEST), str(TARGET), "--out", str(EVIDENCE), "--report", str(REPORT)],
        capture_output=True, text=True, env=run_env,
    )
    if r.returncode != 0:
        print("harvest FAILED:\n" + r.stdout + r.stderr)
        return 2
    print(r.stdout.strip())
    print()

    ev = json.loads(EVIDENCE.read_text(encoding="utf-8"))

    dead = ev["dead"]
    entry = ev["entry_points"]
    dupes = ev["divergent_duplicates"]
    shadows = ev["shadow_dependencies"]
    preserve = ev["preserve_candidates"]
    collisions = ev["trigger_collisions"]
    scores = {d["name"]: d for d in ev["description_scores"]}
    git = ev["git_archaeology"]

    c = Check()

    # --- PLANT 1: dead skill ------------------------------------------------
    c.expect(
        "P1 serialization-audit detected as dead",
        _has(dead, lambda d: d["name"] == "serialization-audit"),
        "expected a dead-list entry for serialization-audit",
    )

    # --- PLANT 2 / trap: entry-point command must NOT be dead ---------------
    c.expect(
        "P2 deploy-brand NOT misclassified as dead (entry-point trap)",
        not _has(dead, lambda d: d["name"] == "deploy-brand"),
        "deploy-brand was flagged dead but it is a user-typed entry point",
    )
    c.expect(
        "P2 deploy-brand recognized as an entry point",
        _has(entry, lambda e: e["name"] == "deploy-brand"),
    )

    # --- PLANT 3: divergent duplicates --------------------------------------
    pair = next(
        (d for d in dupes
         if {d["a_name"], d["b_name"]} == {"publish-site", "publish-site-canary"}),
        None,
    )
    c.expect(
        "P3 publish-site / publish-site-canary detected as a divergent pair",
        pair is not None,
    )
    if pair is not None:
        c.expect(
            "P3 similarity >= 0.70 and at least one divergent line",
            pair["similarity"] >= 0.70 and pair["divergent_lines"] >= 1,
            f"similarity={pair['similarity']} divergent_lines={pair['divergent_lines']}",
        )
        c.expect(
            "P3 the drift is captured as a concrete diff",
            len(pair["diff"]) > 0 and _has(pair["diff"], lambda l: "Preview" in l or "Internet" in l),
        )

    # --- PLANT 4: undocumented load-bearing guardrail -----------------------
    guard = next((p for p in preserve if "guard-publish" in p["name"]), None)
    c.expect(
        "P4 guard-publish flagged as an undocumented guardrail to preserve",
        guard is not None,
    )
    if guard is not None:
        c.expect("P4 guard hook is a PreToolUse enforcement hook", guard["event"] == "PreToolUse")

    fossil = None
    if git.get("available"):
        fossil = next((f for f in git["fossils"] if f["path"].endswith("guard-publish.sh")), None)
    c.expect(
        "P4 git archaeology recovered an incident fossil for the guard",
        fossil is not None and len(fossil["incident_terms"]) > 0 and bool(fossil["inferred_rationale"]),
        "expected commit-history rationale for guard-publish.sh",
    )
    if fossil is not None:
        c.expect(
            "P4 fossil rationale ties to the 'fix prod publishing' commit",
            "publishing" in fossil["incident_terms"] or "prod" in fossil["incident_terms"]
            or "fix" in fossil["incident_terms"],
            f"incident_terms={fossil['incident_terms']}",
        )

    # --- PLANT 5: shadow dependencies ---------------------------------------
    c.expect(
        "P5 qa-smoke-check undeclared MCP server 'sitecore' detected",
        _has(shadows, lambda s: s["primitive"] == "qa-smoke-check"
             and s["dep_type"] == "mcp_server" and s["token"] == "sitecore"
             and s["declared"] is False),
    )
    c.expect(
        "P5 qa-smoke-check undeclared env var MCCORMICK_QA_BASEURL detected",
        _has(shadows, lambda s: s["primitive"] == "qa-smoke-check"
             and s["dep_type"] == "env" and s["token"] == "MCCORMICK_QA_BASEURL"
             and s["declared"] is False),
    )

    # --- PLANT 6: trigger collision -----------------------------------------
    c.expect(
        "P6 code-check collides with helix-layer-check",
        _has(collisions, lambda x: x["weak"] == "code-check" and x["strong"] == "helix-layer-check"),
    )
    c.expect(
        "P6 code-check description scored weak",
        "code-check" in scores and scores["code-check"]["weak"] is True,
    )

    # --- DISCRIMINATION (controls that must NOT trip) -----------------------
    c.expect(
        "N1 helix-layer-check NOT weak (good description preserved)",
        "helix-layer-check" in scores and scores["helix-layer-check"]["weak"] is False,
    )
    c.expect(
        "N1 helix-layer-check NOT flagged dead",
        not _has(dead, lambda d: d["name"] == "helix-layer-check"),
    )
    c.expect(
        "N2 declared MCP server sitecore-xp NOT a violation",
        _has(shadows, lambda s: s["primitive"] == "publish-verifier"
             and s["token"] == "sitecore-xp" and s["declared"] is True)
        and not _has(shadows, lambda s: s["token"] == "sitecore-xp" and s["declared"] is False),
    )
    c.expect(
        "N3 publish-site NOT flagged dead (reachable via deploy-brand)",
        not _has(dead, lambda d: d["name"] == "publish-site"),
    )
    c.expect(
        "N3 publish-site-canary NOT flagged dead (reachable via CLAUDE.md)",
        not _has(dead, lambda d: d["name"] == "publish-site-canary"),
    )
    c.expect(
        "N5 documented format-dotnet hook NOT flagged for preservation",
        not _has(preserve, lambda p: "format-dotnet" in p["name"]),
    )

    print("Eval results:")
    print(c.render())
    print()
    if c.passed():
        print("ALL CHECKS PASSED — harvest layer is green against the fixture.")
        return 0
    print("EVAL FAILED — see FAIL lines above.")
    return 1


if __name__ == "__main__":
    raise SystemExit(run())
