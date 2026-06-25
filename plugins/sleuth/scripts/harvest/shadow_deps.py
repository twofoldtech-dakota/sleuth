"""
shadow_deps.py — find undeclared external dependencies.

A shadow dependency is anything a primitive silently relies on that nothing
declares: an env var no settings file sets, an MCP tool whose server is absent
from .mcp.json, a hardcoded absolute path, a baked-in URL. These are precisely
what breaks when the harness moves machines or is handed to Charles/Tyler, and
they are the difference between 'instantiate against a new client layer' and
'copy-paste-and-diverge'.

We err toward reporting and let synthesis triage. Each finding cites file:line.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from frontmatter import Primitive

ENV_PATTERNS = [
    re.compile(r"\$\{([A-Z][A-Z0-9_]{2,})\}"),
    re.compile(r"\$([A-Z][A-Z0-9_]{2,})\b"),
    re.compile(r"os\.environ(?:\.get)?\(\s*['\"]([A-Z][A-Z0-9_]{2,})['\"]"),
    re.compile(r"process\.env\.([A-Z][A-Z0-9_]{2,})\b"),
    re.compile(r"getenv\(\s*['\"]([A-Z][A-Z0-9_]{2,})['\"]"),
]

# mcp__<server>__<tool>
MCP_TOOL = re.compile(r"mcp__([A-Za-z0-9][A-Za-z0-9_.-]*)__([A-Za-z0-9_.-]+)")

ABS_PATH = re.compile(r"(?<![\w])(?:[A-Za-z]:\\[\w\\ .-]+|/(?:Users|home|mnt|opt|var)/[\w/.-]+)")

URL = re.compile(r"https?://[^\s'\"<>)]+")

# Names assigned locally in the same body are NOT external dependencies.
ASSIGNED = re.compile(
    r"(?m)^\s*(?:export\s+|local\s+|declare\s+|readonly\s+)?([A-Z][A-Z0-9_]{2,})\s*=",
)
READ_INTO = re.compile(r"\bread\s+(?:-r\s+)?([A-Z][A-Z0-9_]{2,})\b")
FOR_LOOP = re.compile(r"\bfor\s+([A-Z][A-Z0-9_]{2,})\s+in\b")


def _locally_assigned(text: str) -> set[str]:
    names = set(ASSIGNED.findall(text))
    names |= set(READ_INTO.findall(text))
    names |= set(FOR_LOOP.findall(text))
    return names

# Env vars Claude Code injects itself — never count these as shadow.
KNOWN_RUNTIME_ENV = {
    "CLAUDE_PROJECT_DIR", "CLAUDE_PLUGIN_ROOT", "CLAUDE_FILE_PATH",
    "CLAUDE_TOOL_INPUT", "CLAUDE_ENV_FILE", "HOME", "PATH", "PWD",
    "CLAUDE_CODE_SUBAGENT_MODEL", "CLAUDE_TOOL_INPUT_FILE_PATH",
}

# Hosts that are infrastructure, not client-specific secrets to flag loudly.
BENIGN_URL_HOSTS = (
    "docs.anthropic.com", "docs.claude.com", "github.com",
    "json.schemastore.org", "schemastore.org",
)


@dataclass
class ShadowFinding:
    primitive: str
    kind: str
    path: str
    dep_type: str          # env | mcp_server | abs_path | url
    token: str
    line: int
    declared: bool
    note: str = ""


def _line_of(body: str, idx: int, base_line: int) -> int:
    return base_line + body[:idx].count("\n")


def scan_shadow_deps(
    prims: list[Primitive],
    declared_mcp_servers: set[str],
    declared_env: set[str],
) -> list[ShadowFinding]:
    findings: list[ShadowFinding] = []

    scannables = [p for p in prims if p.kind in ("skill", "agent", "command", "hook")]
    for p in scannables:
        text = p.body if p.body else ""
        # For hooks, the 'body' we attach is the script source / command string.
        base = p.body_start_line
        assigned = _locally_assigned(text)

        # --- env vars --------------------------------------------------------
        for rx in ENV_PATTERNS:
            for m in rx.finditer(text):
                var = m.group(1)
                if var in KNOWN_RUNTIME_ENV or var in assigned:
                    continue
                declared = var in declared_env
                findings.append(ShadowFinding(
                    primitive=p.name, kind=p.kind, path=p.path,
                    dep_type="env", token=var,
                    line=_line_of(text, m.start(), base),
                    declared=declared,
                    note="" if declared else
                         "env var is read but set by no settings file: undeclared dependency",
                ))

        # --- MCP tools -------------------------------------------------------
        for m in MCP_TOOL.finditer(text):
            server = m.group(1)
            declared = server in declared_mcp_servers
            findings.append(ShadowFinding(
                primitive=p.name, kind=p.kind, path=p.path,
                dep_type="mcp_server", token=server,
                line=_line_of(text, m.start(), base),
                declared=declared,
                note="" if declared else
                     f"references MCP server '{server}' not declared in .mcp.json: "
                     f"will fail on any machine without that server configured",
            ))

        # --- absolute paths --------------------------------------------------
        for m in ABS_PATH.finditer(text):
            findings.append(ShadowFinding(
                primitive=p.name, kind=p.kind, path=p.path,
                dep_type="abs_path", token=m.group(0),
                line=_line_of(text, m.start(), base),
                declared=False,
                note="hardcoded absolute path: not portable across machines/users",
            ))

        # --- urls (informational unless they look client-specific) -----------
        for m in URL.finditer(text):
            url = m.group(0)
            if any(h in url for h in BENIGN_URL_HOSTS):
                continue
            findings.append(ShadowFinding(
                primitive=p.name, kind=p.kind, path=p.path,
                dep_type="url", token=url,
                line=_line_of(text, m.start(), base),
                declared=False,
                note="baked-in endpoint: confirm it is environment-agnostic",
            ))

    return findings
