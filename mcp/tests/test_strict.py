"""Tham số sai tên phải báo lỗi, không lặng lẽ bỏ qua."""

import asyncio

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from obsidian_kb.server import build_read, build_write


def test_wrong_filter_name_is_refused_with_the_right_one(read):
    with pytest.raises(ToolError, match=r"CHƯA chạy: không có tham số folders \(có phải folder\?\)"):
        read("search_notes", query="mẫu", folders="01")


def test_a_write_with_a_wrong_name_does_not_run(write, ctx):
    before = {p: p.read_bytes() for p in ctx.vault.root.rglob("*.md")}
    assert before
    with pytest.raises(ToolError, match="không có tham số noi_dung") as e:
        write("update_person_note", person="NG-HUNGA", section="Ghi chú", text="x", noi_dung="bí mật")
    assert "bí mật" not in str(e.value)          # lỗi chỉ nêu tên, không nêu giá trị
    assert before == {p: p.read_bytes() for p in ctx.vault.root.rglob("*.md")}


def test_schema_stays_plain_for_gemini(ctx):
    for srv in (build_read(ctx), build_write(ctx)):
        for tool in asyncio.run(srv.list_tools()):
            assert "additionalProperties" not in tool.input_schema, tool.name
