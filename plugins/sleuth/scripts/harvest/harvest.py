#!/usr/bin/env python3
"""
harvest.py — the deterministic recon layer of the sleuth.

Walks a Claude Code system (project .claude/ and/or a directory of plugins),
enumerates every primitive, runs the analytic passes, and writes a single
structured evidence file. That file — NOT raw file dumps — is what the
synthesis (frontier-model) layer consumes. Keeping harvest output structured
and noise-free is the whole point of the two-stage split.

Usage:
    python3 harvest.py <target_dir> [--out <evidence.json>] [--report <report.md>]

Exit code 0 on success. stdlib-only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict, is_dataclass
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from frontmatter import Primitive, load_markdown_primitive  # noqa: E402
from descriptions import score_description, detect_trigger_collisions  # noqa: E402
from graph import build_graph  # noqa: E402
from duplicates import find_divergent_duplicates  # noqa: E402
from shadow_deps import scan_shadow_deps  # noqa: E402
from gitarch import archaeology  # noqa: E402


def _dc(obj):
    if is_dataclass(obj):
        return {k: _dc(v) for k, v in asdict(obj).items()}
    if isinstance(obj, dict):
        return {k: _dc(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_dc(v) for v in obj]
    return obj


def find_claude_roots(target: Path) -> list[Path]:
    """Locate every .claude directory under the target (root + nested + plugins)."""
    roots = []
    if (target / ".claude").is_dir():
        roots.append(target / ".claude")
    if target.name == ".claude":
        roots.append(target)
    for p in target.rglob(".claude"):
        if p.is_dir() and p not in roots:
            roots.append(p)
    # de-dup, stable
    seen, out = set(), []
    for r in roots:
        rp = r.resolve()
        if rp not in seen:
            seen.add(rp)
            out.append(r)
    return out or ([target] if any(target.iterdir()) else [])


def collect_primitives(claude_root: Path, target: Path) -> tuple[list[Primitive], dict]:
    prims: list[Primitive] = []
    meta: dict = {"declared_mcp_servers": set(), "declared_env": set(), "claude_root": str(claude_root)}

    # skills: .claude/skills/<name>/SKILL.md
    skills_dir = claude_root / "skills"
    if skills_dir.is_dir():
        for skill_md in skills_dir.rglob("SKILL.md"):
            prims.append(load_markdown_primitive(skill_md, "skill", target))

    # commands: .claude/commands/*.md
    commands_dir = claude_root / "commands"
    if commands_dir.is_dir():
        for cmd in commands_dir.rglob("*.md"):
            prims.append(load_markdown_primitive(cmd, "command", target))

    # agents: .claude/agents/*.md
    agents_dir = claude_root / "agents"
    if agents_dir.is_dir():
        for ag in agents_dir.rglob("*.md"):
            prims.append(load_markdown_primitive(ag, "agent", target))

    # CLAUDE.md (root of claude_root's parent, and inside claude_root)
    for candidate in [claude_root.parent / "CLAUDE.md", claude_root / "CLAUDE.md"]:
        if candidate.is_file():
            text = candidate.read_text(encoding="utf-8", errors="replace")
            prims.append(Primitive(
                kind="claude_md", name=candidate.name, path=str(candidate),
                description="", body=text, body_start_line=1,
            ))

    # .mcp.json — declared servers
    for mcp_path in [target / ".mcp.json", claude_root / ".mcp.json", claude_root.parent / ".mcp.json"]:
        if mcp_path.is_file():
            try:
                data = json.loads(mcp_path.read_text(encoding="utf-8", errors="replace"))
                servers = data.get("mcpServers", data) if isinstance(data, dict) else {}
                if isinstance(servers, dict):
                    meta["declared_mcp_servers"].update(servers.keys())
            except json.JSONDecodeError:
                pass

    # settings.json — hooks, declared env, declared mcp
    for settings_name in ("settings.json", "settings.local.json"):
        sp = claude_root / settings_name
        if not sp.is_file():
            continue
        try:
            settings = json.loads(sp.read_text(encoding="utf-8", errors="replace"))
        except json.JSONDecodeError:
            continue

        if isinstance(settings.get("env"), dict):
            meta["declared_env"].update(settings["env"].keys())
        if isinstance(settings.get("mcpServers"), dict):
            meta["declared_mcp_servers"].update(settings["mcpServers"].keys())

        hooks = settings.get("hooks", {})
        if isinstance(hooks, dict):
            for event, groups in hooks.items():
                if not isinstance(groups, list):
                    continue
                for gi, group in enumerate(groups):
                    matcher = group.get("matcher", "") if isinstance(group, dict) else ""
                    handlers = group.get("hooks", []) if isinstance(group, dict) else []
                    for hi, handler in enumerate(handlers):
                        if not isinstance(handler, dict):
                            continue
                        cmd = handler.get("command", "")
                        htype = handler.get("type", "")
                        for ev in handler.get("allowedEnvVars", []) or []:
                            meta["declared_env"].add(ev)

                        # Resolve a referenced local script for deeper analysis.
                        script_src, script_path = _resolve_hook_script(cmd, claude_root, target)
                        body_for_scan = cmd + ("\n" + script_src if script_src else "")
                        basename = os.path.basename(script_path) if script_path else f"{event}:{matcher or '*'}"

                        prims.append(Primitive(
                            kind="hook",
                            name=f"{event}/{matcher or '*'}/{basename}",
                            path=script_path or str(sp),
                            description="",
                            body=body_for_scan,
                            body_start_line=1,
                            extra={
                                "event": event,
                                "matcher": matcher,
                                "type": htype,
                                "command": cmd,
                                "script_path": script_path,
                                "enforcement": event in ("PreToolUse", "PostToolUse"),
                                "settings_file": str(sp),
                            },
                        ))

    return prims, meta


def _resolve_hook_script(command: str, claude_root: Path, target: Path) -> tuple[str, str]:
    """If a hook command points at a local script, return (source, abs_path)."""
    if not command:
        return "", ""
    import re
    # crude path extraction: look for a token ending in a script extension
    m = re.search(r"([\w$./{}\\:-]+\.(?:sh|py|js|ts|ps1|rb))", command)
    if not m:
        return "", ""
    raw = m.group(1)
    resolved = (raw
                .replace("${CLAUDE_PROJECT_DIR}", str(target))
                .replace("$CLAUDE_PROJECT_DIR", str(target))
                .replace('"', "").replace("'", ""))
    candidates = [Path(resolved)]
    # also try relative to claude_root and its parent
    tail = resolved.split(".claude/")[-1] if ".claude/" in resolved else os.path.basename(resolved)
    candidates.append(claude_root / tail)
    candidates.append(claude_root / "hooks" / os.path.basename(resolved))
    for c in candidates:
        try:
            if c.is_file():
                return c.read_text(encoding="utf-8", errors="replace"), str(c)
        except OSError:
            continue
    return "", ""


def documented_in_claude_md(token: str, prims: list[Primitive]) -> bool:
    for p in prims:
        if p.kind == "claude_md" and token and token in p.body:
            return True
    return False


def script_has_doc_header(path: str) -> bool:
    if not path or not os.path.isfile(path):
        return False
    try:
        head = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()[:8]
    except OSError:
        return False
    comment_words = 0
    for ln in head:
        s = ln.strip()
        if s.startswith(("#", "//", "/*", "*", "rem ", "REM ")):
            comment_words += len(s.split())
    return comment_words >= 8


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("--out", default="evidence.json")
    ap.add_argument("--report", default="harvest_report.md")
    args = ap.parse_args()

    target = Path(args.target).resolve()
    if not target.exists():
        print(f"target not found: {target}", file=sys.stderr)
        return 1

    claude_roots = find_claude_roots(target)
    all_prims: list[Primitive] = []
    declared_mcp: set[str] = set()
    declared_env: set[str] = set()

    for cr in claude_roots:
        prims, meta = collect_primitives(cr, target)
        all_prims.extend(prims)
        declared_mcp |= set(meta["declared_mcp_servers"])
        declared_env |= set(meta["declared_env"])

    # de-dup primitives by (kind, path)
    seen, prims = set(), []
    for p in all_prims:
        key = (p.kind, p.path, p.name)
        if key not in seen:
            seen.add(key)
            prims.append(p)

    # --- description scoring ------------------------------------------------
    desc_scores = [
        score_description(p.name, p.kind, p.description)
        for p in prims if p.kind in ("skill", "agent")
    ]
    weak_names = {d.name for d in desc_scores if d.weak}
    collisions = detect_trigger_collisions(desc_scores)

    # --- graph / reachability -----------------------------------------------
    graph = build_graph(prims, weak_names)

    # --- divergent duplicates ------------------------------------------------
    dupes = find_divergent_duplicates(prims)

    # --- shadow dependencies -------------------------------------------------
    shadows = scan_shadow_deps(prims, declared_mcp, declared_env)

    # --- undocumented guardrails (preserve candidates) ----------------------
    preserve_candidates = []
    for p in prims:
        if p.kind != "hook":
            continue
        if not p.extra.get("enforcement"):
            continue
        script_path = p.extra.get("script_path") or ""
        documented = (
            documented_in_claude_md(os.path.basename(script_path), prims)
            or documented_in_claude_md(p.extra.get("command", ""), prims)
            or script_has_doc_header(script_path)
        )
        if not documented:
            preserve_candidates.append({
                "name": p.name,
                "event": p.extra.get("event"),
                "matcher": p.extra.get("matcher"),
                "command": p.extra.get("command"),
                "script_path": script_path,
                "path": p.path,
                "why": (
                    "enforcement hook (Pre/PostToolUse) with no documentation: a "
                    "guardrail nothing explains. High risk of being dropped in a "
                    "rebuild. Recover its rationale before touching it."
                ),
            })

    # --- git archaeology -----------------------------------------------------
    file_paths = sorted({
        os.path.relpath(p.path, target)
        for p in prims if p.kind in ("skill", "command", "agent", "hook")
        and os.path.commonpath([os.path.abspath(p.path), str(target)]) == str(target)
    })
    git = archaeology(target, file_paths)

    # --- assemble evidence ---------------------------------------------------
    evidence = {
        "schema": "sleuth.evidence/1",
        "target": str(target),
        "claude_roots": [str(r) for r in claude_roots],
        "declared_mcp_servers": sorted(declared_mcp),
        "declared_env": sorted(declared_env),
        "counts": {
            "skills": sum(1 for p in prims if p.kind == "skill"),
            "commands": sum(1 for p in prims if p.kind == "command"),
            "agents": sum(1 for p in prims if p.kind == "agent"),
            "hooks": sum(1 for p in prims if p.kind == "hook"),
            "claude_md": sum(1 for p in prims if p.kind == "claude_md"),
        },
        "primitives": [
            {
                "kind": p.kind, "name": p.name,
                "path": os.path.relpath(p.path, target) if os.path.isabs(p.path) else p.path,
                "description": p.description,
                "extra": p.extra,
            } for p in prims
        ],
        "description_scores": [_dc(d) for d in desc_scores],
        "trigger_collisions": collisions,
        "graph": {
            "edges": graph.edges,
            "inbound": graph.inbound,
            "referenced_in_claude_md": graph.referenced_in_claude_md,
        },
        "dead": graph.dead,
        "entry_points": graph.entry_points,
        "divergent_duplicates": [_dc(d) for d in dupes],
        "shadow_dependencies": [_dc(s) for s in shadows],
        "preserve_candidates": preserve_candidates,
        "git_archaeology": _dc(git),
        "blind_spots": _blind_spots(git),
    }

    # relativize paths inside nested findings for portability/readability
    evidence = _relativize(evidence, str(target))

    Path(args.out).write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    Path(args.report).write_text(_render_report(evidence), encoding="utf-8")
    print(f"harvest complete: {args.out} ({sum(evidence['counts'].values())} primitives)")
    print(f"  dead={len(evidence['dead'])} dupes={len(evidence['divergent_duplicates'])} "
          f"shadow={len(evidence['shadow_dependencies'])} "
          f"preserve={len(evidence['preserve_candidates'])} "
          f"collisions={len(evidence['trigger_collisions'])}")
    return 0


def _relativize(obj, target: str):
    if isinstance(obj, dict):
        return {k: _relativize(v, target) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_relativize(v, target) for v in obj]
    if isinstance(obj, str) and obj.startswith(target + os.sep):
        return os.path.relpath(obj, target)
    return obj


def _blind_spots(git) -> list[str]:
    bs = [
        "Static analysis only. Skill/agent names constructed at runtime (string "
        "concatenation, variables) are invisible to reference matching, so the "
        "reachability graph may UNDERCOUNT inbound edges and over-report 'dead'.",
        "Auto-delegation is inferred from description quality, not observed. A "
        "'dead' verdict on a strong-description primitive is a hypothesis to "
        "verify against real session logs, not a proven fact.",
        "Duplicate detection is textual. Two primitives that are behaviorally "
        "identical but worded differently will not be flagged; two that look "
        "similar but are intentionally distinct may be.",
        "Description scoring is a heuristic prefilter, not a classifier. Treat "
        "the numeric score as a ranking signal, not a verdict.",
    ]
    if not getattr(git, "available", False):
        bs.append(
            "Git archaeology UNAVAILABLE: " + getattr(git, "reason", "") +
            " Rationale for undocumented artifacts could not be recovered from "
            "history and must be sourced from the author."
        )
    return bs


def _render_report(ev: dict) -> str:
    lines = []
    lines.append("# Harvest report (deterministic layer)\n")
    lines.append(f"- Target: `{ev['target']}`")
    c = ev["counts"]
    lines.append(f"- Inventory: {c['skills']} skills, {c['commands']} commands, "
                 f"{c['agents']} agents, {c['hooks']} hooks, {c['claude_md']} CLAUDE.md")
    lines.append(f"- Declared MCP servers: {', '.join(ev['declared_mcp_servers']) or 'none'}")
    lines.append("")
    lines.append("This is machine output for the synthesis layer. It states what was "
                 "found, not what it means. Findings carry `path:line` evidence.\n")

    def section(title, items):
        lines.append(f"## {title} ({len(items)})\n")

    section("Dead / unreachable", ev["dead"])
    for d in ev["dead"]:
        lines.append(f"- **{d['kind']} `{d['name']}`** — {d['confidence']} confidence — "
                     f"`{d['path']}`\n  - {d['why']}")
    lines.append("")

    section("Entry points (NOT dead — discrimination check)", ev["entry_points"])
    for e in ev["entry_points"]:
        lines.append(f"- {e['kind']} `{e['name']}` — {e['why']}")
    lines.append("")

    section("Divergent duplicates", ev["divergent_duplicates"])
    for d in ev["divergent_duplicates"]:
        lines.append(f"- `{d['a_name']}` vs `{d['b_name']}` — similarity {d['similarity']}, "
                     f"{d['divergent_lines']} divergent lines\n  - `{d['a_path']}` / `{d['b_path']}`")
    lines.append("")

    section("Shadow dependencies", [s for s in ev["shadow_dependencies"] if not s["declared"]])
    for s in ev["shadow_dependencies"]:
        if s["declared"]:
            continue
        lines.append(f"- {s['dep_type']} `{s['token']}` in {s['kind']} `{s['primitive']}` "
                     f"(`{s['path']}:{s['line']}`)\n  - {s['note']}")
    lines.append("")

    section("Undocumented guardrails (preserve candidates)", ev["preserve_candidates"])
    for p in ev["preserve_candidates"]:
        lines.append(f"- {p['event']} hook `{p['name']}` — `{p['path']}`\n  - {p['why']}")
    lines.append("")

    section("Trigger collisions", ev["trigger_collisions"])
    for c2 in ev["trigger_collisions"]:
        lines.append(f"- weak `{c2['weak']}` vs strong `{c2['strong']}` "
                     f"(containment {c2['containment']})\n  - {c2['note']}")
    lines.append("")

    lines.append("## Blind spots\n")
    for b in ev["blind_spots"]:
        lines.append(f"- {b}")
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
