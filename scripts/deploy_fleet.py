#!/usr/bin/env python3
"""Deploy pascalwiemers/fxhoudinimcp consistently across all fleet machines.

Reads nodes from /mnt/r/nodectrl/nodes.toml (or --hosts) and uses the shared
nodectrl SSH key (/mnt/r/nodectrl/ssh/id_ed25519) to ensure every machine runs
the exact same commit of the Houdini plugin and MCP server.

Usage:
    python3 scripts/deploy_fleet.py                 # deploy to all fleet nodes
    python3 scripts/deploy_fleet.py --only mini2    # local machine only
    python3 scripts/deploy_fleet.py --toolsets studio
"""

from __future__ import annotations

import argparse
import os
import shlex
import socket
import subprocess
import sys
from pathlib import Path

REPO_URL = "https://github.com/pascalwiemers/fxhoudinimcp.git"
NODES_TOML = Path("/mnt/r/nodectrl/nodes.toml")
SSH_KEY = Path("/mnt/r/nodectrl/ssh/id_ed25519")


def load_nodes(path: Path) -> list[dict[str, str]]:
    """Parse minimal [[node]] entries from nodectrl's nodes.toml without external deps."""
    if not path.is_file():
        return []
    nodes: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line == "[[node]]":
            if current:
                nodes.append(current)
            current = {}
            continue
        if current is not None and "=" in line:
            k, v = line.split("=", 1)
            current[k.strip()] = v.strip().strip('"').strip("'")
    if current:
        nodes.append(current)
    return nodes


def remote_install_script(repo_url: str, branch: str, toolsets: str) -> str:
    """Self-contained bash snippet executed on each target machine."""
    return f"""
set -euo pipefail
REPO_URL={shlex.quote(repo_url)}
BRANCH={shlex.quote(branch)}
TOOLSETS={shlex.quote(toolsets)}
OPT_DIR="$HOME/.local/opt/fxhoudinimcp"

mkdir -p "$HOME/.local/opt" "$HOME/.local/bin"

# Pick system CA bundle when git lacks a compiled-in default (e.g. homebrew/custom git on RHEL/Rocky)
if [ -z "${{GIT_SSL_CAINFO:-}}" ] && [ -r /etc/pki/tls/certs/ca-bundle.crt ]; then
    export GIT_SSL_CAINFO=/etc/pki/tls/certs/ca-bundle.crt
fi

# 1. Sync git checkout at ~/.local/opt/fxhoudinimcp (authoritative Houdini plugin source)
if [ -d "$OPT_DIR/.git" ]; then
    git -C "$OPT_DIR" remote set-url origin "$REPO_URL"
    git -C "$OPT_DIR" fetch --quiet origin "$BRANCH"
    git -C "$OPT_DIR" checkout -q "$BRANCH"
    git -C "$OPT_DIR" reset --hard --quiet "origin/$BRANCH"
else
    rm -rf "$OPT_DIR"
    git clone --quiet --branch "$BRANCH" "$REPO_URL" "$OPT_DIR"
fi
COMMIT="$(git -C "$OPT_DIR" rev-parse --short HEAD)"

# 2. Install MCP server package (prefer uv if available, else venv)
MCP_PYTHON=""
if command -v uv >/dev/null 2>&1; then
    uv tool install --force "$OPT_DIR" >/dev/null
    MCP_PYTHON="$HOME/.local/share/uv/tools/fxhoudinimcp/bin/python"
else
    # Pick newest Python >= 3.10 available on this machine
    PY_BIN=""
    for cand in python3.13 python3.12 python3.11 python3.10 python3; do
        if command -v "$cand" >/dev/null 2>&1; then
            if "$cand" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
                PY_BIN="$(command -v "$cand")"
                break
            fi
        fi
    done
    if [ -n "$PY_BIN" ]; then
        VENV_DIR="$HOME/.local/opt/fxhoudinimcp-venv"
        if [ ! -x "$VENV_DIR/bin/python" ]; then
            "$PY_BIN" -m venv "$VENV_DIR"
        fi
        "$VENV_DIR/bin/pip" install --quiet --upgrade pip >/dev/null 2>&1 || true
        "$VENV_DIR/bin/pip" install --quiet --force-reinstall --no-deps "$OPT_DIR" 2>/dev/null || "$VENV_DIR/bin/pip" install --quiet "$OPT_DIR"
        ln -sf "$VENV_DIR/bin/fxhoudinimcp" "$HOME/.local/bin/fxhoudinimcp"
        MCP_PYTHON="$VENV_DIR/bin/python"
    fi
fi

# 3. Ensure every Houdini packages dir points to $OPT_DIR/houdini (consistent across fleet)
python3 - "$OPT_DIR/houdini" <<'PYEOF'
import json, os, pathlib, sys
plugin_dir = sys.argv[1]
home = pathlib.Path.home()
pkg_data = {{
    "env": [
        {{"FXHOUDINIMCP": plugin_dir}},
        {{"FXHOUDINIMCP_PORT": "8100"}},
        {{"FXHOUDINIMCP_BIND": "127.0.0.1"}},
        {{"FXHOUDINIMCP_AUTOSTART": "1"}},
        {{"FXHOUDINIMCP_AUTO_LAYOUT": "0"}},
        {{"FXHOUDINIMCP_PROJECT_ROOT": ""}},
        {{"FXHOUDINIMCP_TIMEOUT": "120"}},
        {{"FXHOUDINIMCP_OUTPUT_GRACE": "2"}},
    ],
    "path": "$FXHOUDINIMCP",
}}
updated = []
for d in sorted(home.glob("houdini*")):
    if not d.is_dir():
        continue
    pkgs = d / "packages"
    if not pkgs.is_dir():
        continue
    target = pkgs / "fxhoudinimcp.json"
    target.write_text(json.dumps(pkg_data, indent=4) + "\\n", encoding="utf-8")
    updated.append(str(target))
print("packages:", ", ".join(updated) if updated else "none")
PYEOF

# 4. Update Claude Code & Codex MCP configs if present on this machine
if [ -n "$MCP_PYTHON" ]; then
    python3 - "$MCP_PYTHON" "$TOOLSETS" <<'PYEOF'
import json, os, pathlib, re, sys
py_exe, toolsets = sys.argv[1], sys.argv[2]
home = pathlib.Path.home()
env_block = {{"FXHOUDINIMCP_TOOLSETS": toolsets}} if toolsets else {{}}

# Claude Code (~/.claude.json)
claude_json = home / ".claude.json"
if claude_json.is_file():
    data = json.loads(claude_json.read_text(encoding="utf-8"))
    servers = data.setdefault("mcpServers", {{}})
    entry = servers.setdefault("fxhoudini", {{"type": "stdio"}})
    entry["type"] = "stdio"
    entry["command"] = py_exe
    entry["args"] = ["-m", "fxhoudinimcp"]
    entry["env"] = {{**(entry.get("env") or {{}}), **env_block}}
    claude_json.write_text(json.dumps(data, indent=2) + "\\n", encoding="utf-8")
    print("updated:", claude_json)

# Codex (~/.codex/config.toml)
codex_toml = home / ".codex" / "config.toml"
if codex_toml.is_file():
    text = codex_toml.read_text(encoding="utf-8")
    # Remove existing [mcp_servers.fxhoudini] and [mcp_servers.fxhoudini.*] tables
    hdr = re.compile(r"^\\s*\\[\\[?\\s*([^\\]]+?)\\s*\\]\\]?\\s*(#.*)?$")
    out, skip = [], False
    for line in text.splitlines(True):
        m = hdr.match(line)
        if m:
            name = m.group(1).replace('"', "")
            skip = name == "mcp_servers.fxhoudini" or name.startswith("mcp_servers.fxhoudini.")
        if not skip:
            out.append(line)
    cleaned = "".join(out).rstrip("\\n") + "\\n\\n"
    block = [
        "[mcp_servers.fxhoudini]",
        f'command = "{{py_exe}}"',
        'args = ["-m", "fxhoudinimcp"]',
    ]
    if env_block:
        block += ["", "[mcp_servers.fxhoudini.env]"]
        for k, v in env_block.items():
            block.append(f'{{k}} = "{{v}}"')
    codex_toml.write_text(cleaned + "\\n".join(block) + "\\n", encoding="utf-8")
    print("updated:", codex_toml)
PYEOF
fi

echo "OK host=$(hostname) commit=$COMMIT python=${{MCP_PYTHON:-plugin-only}} toolsets=$TOOLSETS"
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Deploy fxhoudinimcp fork across the fleet.")
    parser.add_argument("--repo", default=REPO_URL, help="Git repo URL to deploy")
    parser.add_argument("--branch", default="main", help="Git branch to deploy")
    parser.add_argument(
        "--toolsets",
        default="studio",
        help="FXHOUDINIMCP_TOOLSETS value to configure in client configs (default: studio)",
    )
    parser.add_argument(
        "--only",
        default="",
        help="Comma-separated subset of node names (e.g. mini2,tr)",
    )
    args = parser.parse_args()

    nodes = load_nodes(NODES_TOML)
    if not nodes:
        print(f"No nodes found in {NODES_TOML}; running locally only.", file=sys.stderr)
        nodes = [{"name": socket.gethostname(), "host": "localhost", "user": os.environ["USER"]}]

    only = {n.strip() for n in args.only.split(",") if n.strip()}
    local_host = socket.gethostname().split(".")[0]
    script = remote_install_script(args.repo, args.branch, args.toolsets)

    failures = 0
    for node in nodes:
        name = node["name"]
        if only and name not in only:
            continue
        print(f"\n=== Deploying to {name} ({node['user']}@{node['host']}) ===")
        if name == local_host or node["host"] in ("localhost", "127.0.0.1"):
            proc = subprocess.run(["bash", "-s"], input=script, text=True)
        else:
            ssh_cmd = [
                "ssh",
                "-i",
                str(SSH_KEY),
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=5",
                "-o",
                "StrictHostKeyChecking=accept-new",
                f"{node['user']}@{node['host']}",
                "bash -s",
            ]
            proc = subprocess.run(ssh_cmd, input=script, text=True)
        if proc.returncode != 0:
            print(f"FAILED on {name} (exit {proc.returncode})", file=sys.stderr)
            failures += 1

    print(f"\nFleet deploy complete: {failures} failure(s).")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
