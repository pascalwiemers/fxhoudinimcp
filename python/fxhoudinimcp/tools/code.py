"""MCP tools for code execution inside Houdini.

Exposes 4 tools for running Python code, HScript commands, evaluating
expressions, and reading Houdini environment variables.
"""

from __future__ import annotations

# Built-in
from typing import Any

# Third-party
from fxhoudinimcp._sdk import Context

# Internal
from fxhoudinimcp.server import _get_bridge, mcp

###### code.execute_python


@mcp.tool()
async def execute_python(
    ctx: Context,
    code: str,
    justification: str = "",
    return_expression: str | None = None,
) -> dict:
    """Execute Python code inside Houdini when no dedicated tool fits.

    Prefer dedicated tools (build_network, set_parameters, inspect_vop_network,
    inspect_render_stage, cook_node) for routine work; use execute_python for
    specialized hou.* / pxr.* queries or atomic multi-step operations.

    Args:
        code: Python source code to execute.
        justification: Optional brief note explaining why Python is used.
        return_expression: Python expression to evaluate after execution.
    """
    bridge = _get_bridge(ctx)
    payload: dict[str, Any] = {"code": code}
    if return_expression is not None:
        payload["return_expression"] = return_expression
    result = await bridge.execute("code.execute_python", payload)
    if isinstance(result, dict) and justification:
        result["justification"] = justification
    return result


###### code.execute_hscript


@mcp.tool()
async def reload_plugin(ctx: Context) -> dict:
    """Re-import the plugin's Houdini-side code without restarting Houdini.

    For developing this server: after editing its handlers, this picks the
    edit up in the running session. The MCP server's own tool definitions are
    not reloaded; the client has to reconnect for those.
    """
    bridge = _get_bridge(ctx)
    return await bridge.execute("code.reload_plugin", {})


@mcp.tool()
async def execute_hscript(ctx: Context, command: str) -> dict:
    """Execute an HScript command in Houdini.

    Args:
        command: HScript command string to execute.
    """
    bridge = _get_bridge(ctx)
    return await bridge.execute("code.execute_hscript", {"command": command})


###### code.evaluate_expression


@mcp.tool()
async def evaluate_expression(ctx: Context, expression: str, language: str = "hscript") -> dict:
    """Evaluate an expression in Houdini and return its result.

    Args:
        expression: Expression string to evaluate.
        language: Expression language, "hscript" or "python".
    """
    bridge = _get_bridge(ctx)
    return await bridge.execute(
        "code.evaluate_expression",
        {"expression": expression, "language": language},
    )


###### code.get_env_variable


@mcp.tool()
async def get_env_variable(ctx: Context, var_name: str) -> dict:
    """Get a Houdini environment variable value.

    Args:
        var_name: Name of the environment variable.
    """
    bridge = _get_bridge(ctx)
    return await bridge.execute("code.get_env_variable", {"var_name": var_name})


@mcp.tool()
async def get_file_references(ctx: Context, include_missing_only: bool = False) -> dict:
    """Every file path the scene references, with the parameter holding it and whether it exists.

    Args:
        ctx: MCP context.
        include_missing_only: Only report paths that are missing on disk.
    """
    bridge = _get_bridge(ctx)
    return await bridge.execute(
        "code.get_file_references", {"include_missing_only": include_missing_only}
    )


@mcp.tool()
async def set_update_mode(ctx: Context, mode: str | None = None) -> dict:
    """Set Houdini's cook update mode, or read it when called with no mode.

    "manual" before a long build stops every parameter change from re-cooking;
    set "auto" back afterwards.

    Args:
        ctx: MCP context.
        mode: "auto", "on_mouse_up" or "manual". Omit to read.
    """
    bridge = _get_bridge(ctx)
    params: dict = {}
    if mode is not None:
        params["mode"] = mode
    return await bridge.execute("code.set_update_mode", params)
