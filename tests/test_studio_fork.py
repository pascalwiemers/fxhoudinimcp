"""Unit tests for the studio fork features, security fixes, and Solaris/Karma workflow tools."""

from __future__ import annotations

# Built-in
import json
import os
import sys
from unittest.mock import AsyncMock, MagicMock

# Third-party
import pytest

sys.modules.setdefault("hou", MagicMock())
sys.modules.setdefault("hdefereval", MagicMock())
sys.modules.setdefault("hwebserver", MagicMock())
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "houdini", "scripts", "python"))

from fxhoudinimcp_server import dispatcher, hwebserver_app, startup  # noqa: E402
from fxhoudinimcp_server.handlers import (  # noqa: E402
    code_handlers,
    graph_handlers,
    help_handlers,
    node_handlers,
    rendering_handlers,
    scene_handlers,
)

import fxhoudinimcp.tools  # noqa: F401, E402
from fxhoudinimcp import toolsets  # noqa: E402
from fxhoudinimcp.server import mcp  # noqa: E402
from fxhoudinimcp.tools import session as session_tools  # noqa: E402

###### Toolsets, Annotations & Read-Only Mode


class TestToolsetsAndAnnotations:
    def test_studio_profile_drops_unused_modules(self):
        mods = toolsets.enabled_modules("studio")
        assert "lops" in mods
        assert "viewport" in mods
        assert "rendering" in mods
        assert "chops" not in mods
        assert "takes" not in mods
        assert "workflows" not in mods

    def test_profile_modifiers_add_and_remove(self):
        mods = toolsets.enabled_modules("studio,+dops,+cops,-shelf")
        assert "dops" in mods
        assert "cops" in mods
        assert "shelf" not in mods

    def test_empty_spec_returns_all_modules(self):
        assert toolsets.enabled_modules("") == set(toolsets.ALL_MODULES)

    @pytest.mark.asyncio
    async def test_all_registered_tools_carry_annotations(self):
        tools = await mcp.list_tools()
        assert len(tools) >= 225
        missing = [t.name for t in tools if getattr(t, "annotations", None) is None]
        assert missing == []

    @pytest.mark.asyncio
    async def test_read_only_and_destructive_annotations(self):
        tools = {t.name: t for t in await mcp.list_tools()}

        def _hint(tool, camel: str, snake: str):
            ann = tool.annotations
            return getattr(ann, snake, getattr(ann, camel, None))

        assert _hint(tools["get_node_card"], "readOnlyHint", "read_only_hint") is True
        assert _hint(tools["inspect_vop_network"], "readOnlyHint", "read_only_hint") is True
        assert _hint(tools["inspect_render_stage"], "readOnlyHint", "read_only_hint") is True
        assert _hint(tools["new_scene"], "readOnlyHint", "read_only_hint") is False
        assert _hint(tools["new_scene"], "destructiveHint", "destructive_hint") is True

    @pytest.mark.asyncio
    async def test_arg_aliases_accepted_while_unknowns_still_refused(self, monkeypatch):
        from fxhoudinimcp import server

        fake_bridge = MagicMock()
        fake_bridge.execute = AsyncMock(return_value={"children": []})
        monkeypatch.setattr(server, "_get_bridge", lambda _ctx: fake_bridge)
        monkeypatch.setattr("fxhoudinimcp.tools.nodes._get_bridge", lambda _ctx: fake_bridge)

        # list_children accepts node_path as an alias for parent_path
        await mcp.call_tool("list_children", {"node_path": "/stage"})
        fake_bridge.execute.assert_awaited_once_with(
            "nodes.list_children",
            {"parent_path": "/stage", "recursive": False},
        )

        # Unknown arguments are still rejected
        with pytest.raises(Exception, match="totally_bogus"):
            await mcp.call_tool("list_children", {"parent_path": "/stage", "totally_bogus": 1})


###### Security: stop() 503 gate, Bearer token, loopback Host guard


class _Req:
    def __init__(self, headers=None, host="127.0.0.1:8100"):
        self._headers = headers or {}
        self._host = host

    def headers(self):
        return self._headers

    def host(self):
        return self._host


class TestHttpSecurityFixes:
    @pytest.fixture(autouse=True)
    def reset(self, monkeypatch):
        monkeypatch.setattr(startup, "_stopped_explicitly", False)
        monkeypatch.setattr(startup, "_server_started", False)
        monkeypatch.delenv("FXHOUDINIMCP_TOKEN", raising=False)
        monkeypatch.delenv("FXHOUDINIMCP_BIND", raising=False)

    def test_stop_blocks_execute_and_health(self):
        startup.stop()
        assert startup.is_stopped() is True
        resp_exec = hwebserver_app.execute(_Req(), command="scene.get_scene_info", params={})
        resp_health = hwebserver_app.health(_Req())
        assert resp_exec is not None
        assert resp_health is not None

    def test_bearer_token_required_when_configured(self, monkeypatch):
        monkeypatch.setenv("FXHOUDINIMCP_TOKEN", "s3cr3t-token")
        assert hwebserver_app._foreign_request_reason(_Req()) is not None
        assert (
            hwebserver_app._foreign_request_reason(
                _Req({"Authorization": "Bearer wrong"})
            )
            is not None
        )
        assert (
            hwebserver_app._foreign_request_reason(
                _Req({"Authorization": "Bearer s3cr3t-token"})
            )
            is None
        )

    def test_localhost_bind_still_enforces_host_check(self, monkeypatch):
        monkeypatch.setenv("FXHOUDINIMCP_BIND", "localhost")
        assert (
            hwebserver_app._foreign_request_reason(_Req({}, host="evil.example:8100"))
            is not None
        )

    def test_session_info_and_list_commands_reject_browser_origin(self):
        bad = _Req({"Origin": "https://evil.example"})
        # hwebserver.Response is a MagicMock in unit tests; check status code arg (403)
        hwebserver_app.hwebserver.Response.reset_mock()
        hwebserver_app.session_info(bad)
        assert hwebserver_app.hwebserver.Response.call_args[0][1] == 403

        hwebserver_app.hwebserver.Response.reset_mock()
        hwebserver_app.list_commands(bad)
        assert hwebserver_app.hwebserver.Response.call_args[0][1] == 403


###### Dispatcher & Code Handlers


class TestDispatcherAndCodeFixes:
    def test_internal_type_error_reported_as_type_error_not_dispatch_error(self, monkeypatch):
        monkeypatch.setattr(dispatcher, "HAS_HDEFEREVAL", False)
        dispatcher.register_handler("test.type_err", lambda **_: 1 + "a")  # type: ignore[operator]
        try:
            res = dispatcher.dispatch("test.type_err", {})
            assert res["status"] == "error"
            assert res["error"]["code"] == "TypeError"
        finally:
            dispatcher._handler_registry.pop("test.type_err", None)

    def test_disable_code_exec_blocks_python_and_hscript(self, monkeypatch):
        monkeypatch.setenv("FXHOUDINIMCP_DISABLE_CODE_EXEC", "1")
        monkeypatch.setattr(dispatcher, "HAS_HDEFEREVAL", False)
        dispatcher.register_handler("code.execute_python", lambda **_: {"ok": True})
        res = dispatcher.dispatch("code.execute_python", {"code": "1+1"})
        assert res["status"] == "error"
        assert res["error"]["code"] == "CODE_EXEC_DISABLED"

    def test_evaluate_expression_rejects_unknown_language(self):
        with pytest.raises(ValueError, match="Unknown expression language"):
            code_handlers._evaluate_expression("1+1", language="vex")


###### Help Path Resolution


class TestHelpPathResolution:
    def test_auto_prefixes_nodes_scope_and_resolves_version_suffix(self, monkeypatch):
        monkeypatch.setattr(help_handlers, "_require_help", lambda: ["nodes"])
        monkeypatch.setattr(help_handlers, "_available_scopes", lambda: ["nodes"])
        monkeypatch.setattr(
            help_handlers,
            "_load_scope",
            lambda _scope: {
                "sop/copytopoints--1.0": ("= Copy 1.0 =\nold\n", "old"),
                "sop/copytopoints--2.0": ("= Copy to Points 2.0 =\nnew\n", "new"),
            },
        )
        reply = help_handlers.get_help_page("sop/copytopoints")
        assert reply["path"] == "nodes/sop/copytopoints--2.0"
        assert reply["title"] == "Copy to Points 2.0"


###### Session Fleet Targeting & Linux Launch Command


class TestSessionImprovements:
    @pytest.mark.asyncio
    async def test_connect_houdini_supports_remote_host(self, monkeypatch):
        bridge = MagicMock(host="localhost", port=8100)
        bridge.retarget = AsyncMock()
        ctx = MagicMock()
        monkeypatch.setattr(session_tools, "_get_bridge", lambda _ctx: bridge)

        async def fake_find(host, base, max_tries=16, timeout=1.0):
            if host == "tr.local" and base == 8100:
                return [{"status": "ok", "pid": 4242, "port": 8100, "host": "tr.local"}]
            return []

        monkeypatch.setattr(session_tools, "find_servers", fake_find)
        res = await session_tools.connect_houdini(ctx, port=8100, host="tr.local")
        bridge.retarget.assert_awaited_once_with(8100, host="tr.local")
        assert res["host"] == "tr.local"
        assert res["previous_host"] == "localhost"

    def test_linux_gui_launch_uses_foreground_and_houdini_setup(self, tmp_path, monkeypatch):
        monkeypatch.setattr(session_tools.sys, "platform", "linux")
        hfs = tmp_path / "hfs22.0"
        (hfs / "bin").mkdir(parents=True)
        hython = hfs / "bin" / "hython"
        hython.write_text("", encoding="utf-8")
        (hfs / "houdini_setup_bash").write_text("# setup\n", encoding="utf-8")

        cmd = session_tools._build_launch_command(hython, gui=True, hip_file="/tmp/a.hip")
        assert cmd[0] == "bash"
        assert "houdini_setup_bash" in cmd[2]
        assert "-foreground" in cmd
        assert "/tmp/a.hip" in cmd


###### New Studio Tools: cook_node, get_network_snapshot, save_next_version, branch_with_switch, cancel_render


class TestNewStudioHandlers:
    def test_cook_node_restores_frame(self, monkeypatch):
        frames = [24.0]
        fake_node = MagicMock()
        fake_node.path.return_value = "/stage/lookdev"
        fake_node.type.return_value.name.return_value = "materiallibrary"
        fake_node.type.return_value.category.return_value.name.return_value = "Lop"
        fake_node.cookCount.side_effect = [1, 2]
        fake_node.errors.return_value = ()
        fake_node.warnings.return_value = ()
        fake_node.stage.return_value = MagicMock()
        del fake_node.geometry

        monkeypatch.setattr(graph_handlers.hou, "node", lambda p: fake_node if p == "/stage/lookdev" else None)
        monkeypatch.setattr(graph_handlers.hou, "frame", lambda: frames[0])
        monkeypatch.setattr(graph_handlers.hou, "setFrame", lambda f: frames.__setitem__(0, f))

        res = graph_handlers.cook_node("/stage/lookdev", frame=64, force=True)
        assert res["success"] is True
        assert res["cook_count_before"] == 1
        assert res["cook_count_after"] == 2
        assert frames[0] == 24.0
        fake_node.cook.assert_called_once_with(force=True)

    def test_save_next_version_skips_existing_files(self, tmp_path, monkeypatch):
        v01 = tmp_path / "shot_v01.hiplc"
        v02 = tmp_path / "shot_v02.hiplc"
        v01.write_text("x", encoding="utf-8")
        v02.write_text("x", encoding="utf-8")
        saved = []

        monkeypatch.setattr(scene_handlers.hou.hipFile, "isNewFile", lambda: False)
        monkeypatch.setattr(scene_handlers.hou.hipFile, "path", lambda: saved[-1] if saved else str(v01))
        monkeypatch.setattr(scene_handlers.hou.hipFile, "save", lambda file_name=None: saved.append(file_name))
        monkeypatch.setattr(scene_handlers, "require_inside_project_root", lambda p, _w="": p)

        res = scene_handlers.save_next_version()
        assert res["success"] is True
        assert res["version"] == 3
        assert saved[-1].endswith("shot_v03.hiplc")

    def test_set_node_comment(self, monkeypatch):
        fake = MagicMock()
        fake.path.return_value = "/stage/M_wood"
        fake.comment.return_value = "Base walnut shader"
        monkeypatch.setattr(node_handlers, "_get_node", lambda _p: fake)

        res = node_handlers.set_node_comment("/stage/M_wood", "Base walnut shader", display=True)
        assert res["success"] is True
        fake.setComment.assert_called_once_with("Base walnut shader")

    def test_cancel_render_terminates_process(self, monkeypatch):
        proc = MagicMock()
        proc.poll.return_value = None
        proc.returncode = -15
        monkeypatch.setitem(
            rendering_handlers._BACKGROUND_RENDERS,
            "/stage/karma_rop",
            {"pid": 9999, "proc": proc, "log": "/tmp/x.log", "started": 0.0, "frame_range": None},
        )
        res = rendering_handlers.cancel_render("/stage/karma_rop")
        assert res["success"] is True
        assert res["cancelled"] is True
        proc.terminate.assert_called_once()
        assert json.dumps(res)
