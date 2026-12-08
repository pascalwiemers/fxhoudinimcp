"""Toolset filtering, MCP tool annotations, read-only enforcement, and argument aliases.

Allows slimming the active tool surface per workflow profile via
``FXHOUDINIMCP_TOOLSETS`` (e.g. ``studio``, ``solaris``, ``core``, or
``studio,+dops,-shelf``), attaching MCP ``ToolAnnotations`` to every tool so
clients can safely auto-approve read-only calls, and enforcing hard read-only
mode via ``FXHOUDINIMCP_READ_ONLY=1`` for review/audit agents.
"""

from __future__ import annotations

# Built-in
import os

ALL_MODULES: tuple[str, ...] = (
    "animation",
    "cache",
    "chops",
    "code",
    "context",
    "cops",
    "dops",
    "geometry",
    "graph",
    "hda",
    "help",
    "lops",
    "materials",
    "nodes",
    "parameters",
    "rendering",
    "scene",
    "session",
    "shelf",
    "takes",
    "tops",
    "vex",
    "viewport",
    "workflows",
)

PROFILES: dict[str, tuple[str, ...]] = {
    "all": ALL_MODULES,
    # Tailored for Solaris/MaterialX lookdev + procedural SOP modeling + viewport/render workflows.
    "studio": (
        "animation",
        "code",
        "context",
        "geometry",
        "graph",
        "help",
        "lops",
        "nodes",
        "parameters",
        "rendering",
        "scene",
        "session",
        "shelf",
        "vex",
        "viewport",
    ),
    "solaris": (
        "code",
        "context",
        "graph",
        "help",
        "lops",
        "nodes",
        "parameters",
        "rendering",
        "scene",
        "session",
        "viewport",
    ),
    "core": (
        "code",
        "context",
        "graph",
        "help",
        "nodes",
        "parameters",
        "scene",
        "session",
        "viewport",
    ),
}

# Dev-only tools omitted from trimmed profiles unless FXHOUDINIMCP_DEV=1.
DEV_ONLY_TOOLS: frozenset[str] = frozenset({"reload_plugin"})

# Explicit read-only tool classification (in addition to safe read-only prefixes).
_READ_ONLY_PREFIXES: tuple[str, ...] = (
    "get_",
    "list_",
    "find_",
    "search_",
    "inspect_",
    "sample_",
    "verify_",
    "check_",
    "validate_",
    "describe_",
    "read_",
    "count_",
)

_READ_ONLY_EXPLICIT: frozenset[str] = frozenset(
    {
        "evaluate_expression",
        "capture_screenshot",
        "capture_network_editor",
        "render_viewport",
        "render_quad_view",
        "render_node_network",
        "render_sheet",
        "collect_scene_assets",
    }
)

# Tools whose names start with a read-like prefix or are explicitly mutating/destructive.
_MUTATING_OVERRIDES: frozenset[str] = frozenset(
    {
        "get_simulation_info",  # may advance/cook simulation frames
        "collect_scene_assets",  # mutates disk only when dry_run=False
    }
)

_DESTRUCTIVE_TOOLS: frozenset[str] = frozenset(
    {
        "new_scene",
        "load_scene",
        "delete_node",
        "delete_keyframe",
        "delete_take",
        "delete_spare_parameters",
        "clear_cache",
        "uninstall_hda",
        "execute_python",
        "execute_hscript",
        "run_shelf_tool",
        "stop_houdini",
        "cancel_render",
        "cancel_top_cook",
        "disconnect_input",
    }
)

# Safe per-tool parameter synonym mappings accepted before strict validation.
TOOL_ARG_ALIASES: dict[str, dict[str, str]] = {
    "set_parameters": {"parameters": "params"},
    "list_children": {"node_path": "parent_path"},
    "copy_node": {"source_path": "node_path"},
    "get_network_overview": {"parent_path": "path"},
    "get_shelf_tool_script": {"name": "tool_name"},
}

_TRUTHY = frozenset({"1", "true", "yes", "on"})


def is_read_only_mode() -> bool:
    """True when FXHOUDINIMCP_READ_ONLY enables hard read-only enforcement."""
    return os.environ.get("FXHOUDINIMCP_READ_ONLY", "").strip().lower() in _TRUTHY


def dev_tools_enabled() -> bool:
    """Whether dev-only tools like reload_plugin should be exposed."""
    raw = os.environ.get("FXHOUDINIMCP_DEV", "").strip().lower()
    if raw:
        return raw in _TRUTHY
    # Default: keep everything when toolsets is unset or "all" for backwards compatibility.
    spec = os.environ.get("FXHOUDINIMCP_TOOLSETS", "").strip().lower()
    return not spec or spec == "all"


def enabled_modules(spec: str | None = None) -> set[str]:
    """Resolve ``FXHOUDINIMCP_TOOLSETS`` into a set of tool module names.

    Supports:
    - Unset / empty / ``"all"``: every module in ``ALL_MODULES``.
    - Profile names: ``studio``, ``solaris``, ``core``, ``all``.
    - Explicit module names and additive/subtractive modifiers:
      e.g. ``"studio,+dops,+cops,-shelf"``.
    """
    raw = os.environ.get("FXHOUDINIMCP_TOOLSETS", "") if spec is None else spec
    tokens = [tok.strip().lower() for tok in raw.split(",") if tok.strip()]
    if not tokens:
        return set(ALL_MODULES)

    valid = set(ALL_MODULES)
    selected: set[str] = set()
    for token in tokens:
        if token.startswith("+"):
            target = token[1:]
            if target in PROFILES:
                selected.update(PROFILES[target])
            elif target in valid:
                selected.add(target)
        elif token.startswith("-"):
            target = token[1:]
            if target in PROFILES:
                selected.difference_update(PROFILES[target])
            else:
                selected.discard(target)
        elif token in PROFILES:
            selected.update(PROFILES[token])
        elif token in valid:
            selected.add(token)

    return selected or set(ALL_MODULES)


def is_read_only_tool(name: str) -> bool:
    """Return True if *name* is a read-only inspection/query tool."""
    if name in _MUTATING_OVERRIDES:
        return False
    if name in _DESTRUCTIVE_TOOLS:
        return False
    if name in _READ_ONLY_EXPLICIT:
        return True
    return name.startswith(_READ_ONLY_PREFIXES)


def is_destructive_tool(name: str) -> bool:
    """Return True if *name* can delete, overwrite, or run arbitrary code."""
    return name in _DESTRUCTIVE_TOOLS


def should_register_tool(name: str) -> bool:
    """Whether *name* should be exposed on the MCP server."""
    if name in DEV_ONLY_TOOLS and not dev_tools_enabled():
        return False
    return not (is_read_only_mode() and not is_read_only_tool(name))


def tool_annotation_kwargs(name: str) -> dict[str, bool]:
    """Compute MCP ToolAnnotations flags for tool *name*."""
    read_only = is_read_only_tool(name)
    destructive = is_destructive_tool(name)
    return {
        "readOnlyHint": read_only,
        "destructiveHint": False if read_only else destructive,
        "idempotentHint": read_only,
        "openWorldHint": name in {"start_houdini", "connect_houdini", "execute_python", "execute_hscript"},
    }
