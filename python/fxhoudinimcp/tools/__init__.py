"""MCP tool modules for FXHoudini-MCP.

Importing this package registers the enabled MCP tools with the server.
Each submodule uses the ``@mcp.tool()`` decorator at import time.

Set ``FXHOUDINIMCP_TOOLSETS`` (e.g. ``studio``, ``solaris``, ``core``, or
``studio,+dops,-shelf``) to load only a subset of modules and reduce LLM schema
token overhead. Defaults to all modules when unset.
"""

from __future__ import annotations

# Built-in
import importlib

# Internal
from fxhoudinimcp.toolsets import ALL_MODULES, enabled_modules

_selected = enabled_modules()
for _mod_name in ALL_MODULES:
    if _mod_name in _selected:
        importlib.import_module(f"fxhoudinimcp.tools.{_mod_name}")
