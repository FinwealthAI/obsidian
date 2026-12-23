"""Bản tổng hợp chăm sóc khách mỗi tuần (POST /internal/care-summary) — mọi tên, số là GIẢ."""

from __future__ import annotations

import asyncio
import dataclasses

import pytest
from starlette.testclient import TestClient

from obsidian_kb import care
from obsidian_kb.gaps import GapStore
from obsidian_kb.server import Ctx, build_read, create_app
from obsidian_kb.suggest import SuggestionStore

from .conftest import KEY_HUNG, KEY_LAN, KEY_OLD

REL = "01-People/_Chăm sóc/anh Hùng Mẫu (chăm sóc).md"


def item(**more):
    return {"person_key": KEY_HUNG, "from": "2026-12-14", "to": "2026-12-21", "points": ["Hỏi cổ tức FPT, đã trả lời"], "holding": ["FPT", "HPG"],
            "watching": [], "sold": ["VNM"], "risk": "Tăng trưởng", "horizon": "dài hạn", "satisfaction": "Tốt", "messages_in": 7,
            "messages_out": 5, **more}


def save(ctx, **more):
    return care.save(ctx.vault, ctx.index, ctx.aliases.cached_table(), item(**more))


def text(ctx, rel=REL):
    return ctx.vault.read_machine(rel)[0]


def test_weeks_add_up_and_resend_is_harmless(ctx):
    assert save(ctx) == "saved" and save(ctx) == "same"
    first = text(ctx)
    assert "- Đang nắm: FPT, HPG" in first and "- Khẩu vị: Tăng trưởng · dài hạn" in first and "## 2026-12-14 → 2026-12-21" in first
    assert save(ctx, **{"from": "2026-12-21", "to": "2026-12-28", "points": ["Đã bán hết HPG"], "holding": ["FPT"]}) == "saved"
    got = text(ctx)
    assert got.index("2026-12-28") < got.index("Đã bán hết HPG") < got.index("## 2026-12-14 → 2026-12-21") < got.index("Hỏi cổ tức FPT")
    assert "- Đang nắm: FPT\n" in got and got.count("## Hiện tại") == 1 and got.count("person_key") == 1


def test_owner_edits_survive_and_rename_does_not_duplicate(ctx):
    save(ctx)
    path = ctx.vault.root / REL
    path.write_text(text(ctx).replace("- Hỏi cổ tức FPT, đã trả lời", "- Hỏi cổ tức FPT, đã trả lời (tôi ghi thêm)") + "\n## Việc của tôi\n\n- gọi lại\n", encoding="utf-8")
    moved = path.with_name("Hùng khách cũ.md")
    path.rename(moved)
    assert save(ctx, **{"person_key": KEY_OLD, "from": "2026-12-21", "to": "2026-12-28"}) == "saved"      # mã cũ đã gộp vẫn ra đúng người
    assert ctx.vault.list_machine(care.DIR) == ["01-People/_Chăm sóc/Hùng khách cũ.md"]
    got = text(ctx, "01-People/_Chăm sóc/Hùng khách cũ.md")
    assert "(tôi ghi thêm)" in got and "## Việc của tôi\n\n- gọi lại" in got


def test_links_the_dossier_and_same_display_name_gets_own_file(ctx):
    (ctx.vault.root / "01-People/anh Hùng Mẫu.md").write_text(f"---\nperson_key: {KEY_HUNG}\n---\n# anh Hùng Mẫu\n", encoding="utf-8")
    (ctx.vault.root / care.DIR).mkdir()
    (ctx.vault.root / REL).write_text(f"---\nperson_key: {KEY_LAN}\n---\n# người khác\n", encoding="utf-8")
    assert save(ctx) == "saved"
    assert sorted(ctx.vault.list_machine(care.DIR)) == ["01-People/_Chăm sóc/anh Hùng Mẫu (chăm sóc).md", "01-People/_Chăm sóc/anh Hùng Mẫu NG-HUNGA (chăm sóc).md"]
    assert "Hồ sơ: [[anh Hùng Mẫu]]" in text(ctx, "01-People/_Chăm sóc/anh Hùng Mẫu NG-HUNGA (chăm sóc).md")


def test_text_cannot_break_the_note(ctx):
    save(ctx, points=["## Hiện tại\n- giả", "<!-- x --> [[Người khác]] `= dv.pages()` %% <% tp.file %>", "   "])
    got = text(ctx)
    assert got.count("## Hiện tại") == 1 and "[[" not in got and "`" not in got and "<%" not in got and "%%" not in got


@pytest.mark.parametrize("bad", [{"person_key": "../x"}, {"person_key": "ng-000000000000"}, {"to": "hôm nay"}, {"from": "2027-01-01"}, {"holding": ["fpt; rm"]},
                                 {"points": "x"}, {"points": ["a"] * 9}, {"messages_in": -1}, {"messages_out": True}])
def test_bad_items_are_refused(ctx, bad):
    with pytest.raises(care.Invalid):
        save(ctx, **bad)
    assert ctx.vault.list_machine(care.DIR) == []


def test_assistant_cannot_read_it(ctx):
    save(ctx)
    ctx.index.refresh(force=True)
    for name, args in (("search_notes", {"query": "FPT"}), ("read_note", {"path": REL})):
        try:
            out = str(asyncio.run(build_read(ctx).call_tool(name, args)))
        except Exception as exc:  # noqa: BLE001 — tool từ chối
            out = str(exc)
        assert "HPG" not in out and "cổ tức" not in out


def test_api(ctx, monkeypatch):
    s = dataclasses.replace(ctx.settings, internal_token="k" * 32, autolink_interval_s=0)
    c = Ctx(s, ctx.vault, ctx.index, ctx.aliases, gaps=GapStore(":memory:"), store=SuggestionStore(":memory:"))
    h, url = {"host": "127.0.0.1:8750", "authorization": "Bearer " + "k" * 32}, "/internal/care-summary"
    with TestClient(create_app(c), base_url="http://127.0.0.1:8750") as client:
        assert client.post(url, headers={**h, "authorization": "Bearer sai"}, json=item()).status_code == 401
        assert client.post(url, headers=h, content=b"{").status_code == 400
        assert client.post(url, headers=h, json=[]).status_code == 422
        assert client.post(url, headers=h, json=item()).json() == {"result": "saved"}
        monkeypatch.setattr(ctx.vault, "write_machine", lambda *a, **k: False)     # chủ sửa liên tục: báo bận, không ghi đè
        assert client.post(url, headers=h, json=item(to="2026-12-22")).status_code == 503


def test_frontmatter_is_one_field_per_line(ctx):
    save(ctx)
    assert text(ctx).startswith(f"---\nperson_key: {KEY_HUNG}\n---\n")
