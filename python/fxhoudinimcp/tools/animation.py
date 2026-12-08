"""MCP tool definitions for animation operations."""

from __future__ import annotations

# Built-in
from typing import Any

# Third-party
from fxhoudinimcp._sdk import Context

# Internal
from fxhoudinimcp.server import _get_bridge, mcp


@mcp.tool()
async def set_keyframe(
    ctx: Context,
    node_path: str,
    parm_name: str,
    frame: float,
    value: float,
    slope: float | None = None,
    accel: float | None = None,
) -> dict:
    """Set a single keyframe on a parameter.

    Args:
        node_path: Node path.
        parm_name: Parameter name.
        frame: Frame number.
        value: Value at this keyframe.
        slope: Tangent slope.
        accel: Acceleration.
    """
    bridge = _get_bridge(ctx)
    params: dict[str, Any] = {
        "node_path": node_path,
        "parm_name": parm_name,
        "frame": frame,
        "value": value,
    }
    if slope is not None:
        params["slope"] = slope
    if accel is not None:
        params["accel"] = accel
    return await bridge.execute("animation.set_keyframe", params)


@mcp.tool()
async def set_keyframes(
    ctx: Context,
    node_path: str,
    parm_name: str,
    keyframes: list[dict],
) -> dict:
    """Batch-set multiple keyframes on a parameter.

    Args:
        node_path: Node path.
        parm_name: Parameter name.
        keyframes: List of dicts with "frame", "value", and optionally "slope"/"accel".
    """
    bridge = _get_bridge(ctx)
    return await bridge.execute(
        "animation.set_keyframes",
        {
            "node_path": node_path,
            "parm_name": parm_name,
            "keyframes": keyframes,
        },
    )


@mcp.tool()
async def delete_keyframe(
    ctx: Context,
    node_path: str,
    parm_name: str,
    frame: float,
) -> dict:
    """Delete a keyframe at a specific frame.

    Args:
        node_path: Node path.
        parm_name: Parameter name.
        frame: Frame number to delete.
    """
    bridge = _get_bridge(ctx)
    return await bridge.execute(
        "animation.delete_keyframe",
        {"node_path": node_path, "parm_name": parm_name, "frame": frame},
    )


@mcp.tool()
async def get_keyframes(
    ctx: Context,
    node_path: str,
    parm_name: str,
) -> dict:
    """Get all keyframes on a parameter.

    Args:
        node_path: Node path.
        parm_name: Parameter name.
    """
    bridge = _get_bridge(ctx)
    return await bridge.execute(
        "animation.get_keyframes",
        {"node_path": node_path, "parm_name": parm_name},
    )


@mcp.tool()
async def set_frame(ctx: Context, frame: float) -> dict:
    """Set the current frame in the timeline.

    Args:
        frame: Frame number.
    """
    bridge = _get_bridge(ctx)
    return await bridge.execute("animation.set_frame", {"frame": frame})


@mcp.tool()
async def get_frame(ctx: Context) -> dict:
    """Get the current frame and FPS."""
    bridge = _get_bridge(ctx)
    return await bridge.execute("animation.get_frame", {})


@mcp.tool()
async def set_frame_range(ctx: Context, start: float, end: float) -> dict:
    """Set the global frame range.

    Args:
        start: Start frame.
        end: End frame.
    """
    bridge = _get_bridge(ctx)
    return await bridge.execute(
        "animation.set_frame_range",
        {"start": start, "end": end},
    )


@mcp.tool()
async def set_playback_range(ctx: Context, start: float, end: float) -> dict:
    """Set the playback range (green bar in the timeline).

    A range past the global frame range widens the global range to hold it
    (a graphical Houdini would clamp the playback range silently); the reply
    then has `frame_range_widened` with the global range before and after.
    That moves $FSTART/$FEND, so ROPs and caches left at their default range
    follow it.

    Args:
        start: Start frame.
        end: End frame.
    """
    bridge = _get_bridge(ctx)
    return await bridge.execute(
        "animation.set_playback_range",
        {"start": start, "end": end},
    )


@mcp.tool()
async def playbar_control(
    ctx: Context,
    action: str,
    real_time: bool | None = None,
    fps: float | None = None,
) -> dict:
    """Control playback: play, stop, or reverse.

    Args:
        action: One of "play", "stop", or "reverse".
        real_time: Enable or disable real-time playback.
        fps: Frames per second.
    """
    bridge = _get_bridge(ctx)
    params: dict[str, Any] = {"action": action}
    if real_time is not None:
        params["real_time"] = real_time
    if fps is not None:
        params["fps"] = fps
    return await bridge.execute("animation.playbar_control", params)


@mcp.tool()
async def sample_transforms(
    ctx: Context,
    node_paths: list[str],
    frames: list[float] | None = None,
    lop_node_path: str | None = None,
) -> dict:
    """Sample world transforms for OBJ nodes or Solaris USD prims across frames in one call.

    Restores the original playbar frame afterwards. When *lop_node_path* is
    supplied, *node_paths* are USD prim paths on that LOP's stage.

    Args:
        node_paths: List of OBJ node paths (or USD prim paths if lop_node_path is set).
        frames: List of frames to sample (default: current frame only).
        lop_node_path: Optional LOP node path to sample USD prim transforms on.
    """
    bridge = _get_bridge(ctx)
    params: dict[str, Any] = {"node_paths": node_paths}
    if frames is not None:
        params["frames"] = frames
    if lop_node_path is not None:
        params["lop_node_path"] = lop_node_path
    return await bridge.execute("animation.sample_transforms", params)
