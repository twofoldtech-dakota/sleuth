"""
frontmatter.py — zero-dependency parsing of Claude Code primitives.

Deliberately stdlib-only. The shipped harvester must run in arbitrary client
environments (McCormick boxes, teammates' machines) without a `pip install`
step, so we hand-parse the small, well-shaped frontmatter Claude Code uses
rather than taking a PyYAML dependency.

We only need a tiny subset of YAML: `key: value` scalars and simple
`key: a, b, c` / block-style lists, between `---` fences. Anything fancier is
captured as a raw string and left for the synthesis layer to read.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


FENCE = re.compile(r"^---\s*$")


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str, int]:
    """Return (frontmatter_dict, body, body_start_line).

    body_start_line is 1-indexed and points at the first line of the body, so
    findings can cite `file:line` for body content accurately.
    """
    lines = text.splitlines()
    if not lines or not FENCE.match(lines[0]):
        return {}, text, 1

    fm_lines: list[str] = []
    end = None
    for i in range(1, len(lines)):
        if FENCE.match(lines[i]):
            end = i
            break
        fm_lines.append(lines[i])

    if end is None:
        # Unterminated frontmatter: treat whole file as body.
        return {}, text, 1

    fm = _parse_scalar_block(fm_lines)
    body = "\n".join(lines[end + 1:])
    body_start_line = end + 2  # 1-indexed line of first body line
    return fm, body, body_start_line


def _parse_scalar_block(fm_lines: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    key = None
    block_list: list[str] | None = None

    for raw in fm_lines:
        line = raw.rstrip()
        if not line.strip():
            continue

        # block-list continuation: "  - item"
        m_item = re.match(r"^\s*-\s+(.*)$", line)
        if m_item is not None and key is not None:
            if block_list is None:
                block_list = []
            block_list.append(_coerce(m_item.group(1)))
            out[key] = block_list
            continue

        m_kv = re.match(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$", line)
        if m_kv is None:
            continue
        # flush any in-progress block list
        block_list = None
        key = m_kv.group(1).strip()
        val = m_kv.group(2).strip()

        if val == "":
            # value may be a following block list; default to empty string
            out[key] = ""
        elif "," in val and not val.startswith(("'", '"')):
            out[key] = [_coerce(p.strip()) for p in val.split(",") if p.strip()]
        else:
            out[key] = _coerce(val)

    return out


def _coerce(v: str) -> Any:
    v = v.strip()
    if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
        return v[1:-1]
    if v.lower() in ("true", "false"):
        return v.lower() == "true"
    return v


@dataclass
class Primitive:
    """A single Claude Code capability discovered on disk."""

    kind: str                  # skill | command | agent | hook | mcp_server | claude_md
    name: str                  # canonical name used for cross-reference matching
    path: str                  # absolute path (the harvest root is stripped at report time)
    description: str = ""
    body: str = ""
    body_start_line: int = 1
    frontmatter: dict[str, Any] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)  # kind-specific payload

    def rel(self, root: str) -> str:
        try:
            return os.path.relpath(self.path, root)
        except ValueError:
            return self.path


def load_markdown_primitive(path: Path, kind: str, root: Path) -> Primitive:
    text = path.read_text(encoding="utf-8", errors="replace")
    fm, body, body_line = parse_frontmatter(text)

    if kind == "skill":
        name = str(fm.get("name") or path.parent.name)
    else:  # command | agent
        name = str(fm.get("name") or path.stem)

    return Primitive(
        kind=kind,
        name=name,
        path=str(path),
        description=str(fm.get("description") or ""),
        body=body,
        body_start_line=body_line,
        frontmatter=fm,
    )
