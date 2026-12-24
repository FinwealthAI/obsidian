"""Bài học soạn tin (POST /internal/lessons, đọc lại qua draft-context) — mọi tên, nội dung là GIẢ."""

from __future__ import annotations

import asyncio
import dataclasses

import pytest
from starlette.testclient import TestClient

from obsidian_kb import care, lessons
from obsidian_kb.gaps import GapStore
from obsidian_kb.server import Ctx, build_read, create_app, draft_context
from obsidian_kb.suggest import SuggestionStore

from .conftest import KEY_HUNG, KEY_LAN, KEY_OLD
from .test_care import REL, item, text

TOPIC = "04-Me/_Bài học soạn tin/Thị trường.md"


def save(ctx, add=(), remove=(), **who):
    return lessons.save(ctx.vault, ctx.aliases.cached_table(), {**(who or {"person_key": KEY_HUNG}), "day": "2026-12-24", "add": list(add), "remove": list(remove)})


def test_person_lessons_live_with_the_weekly_summary(ctx):
    care.save(ctx.vault, ctx.index, ctx.aliases.cached_table(), item())
    assert save(ctx, ["Bỏ câu chào dài"]) == "saved" and save(ctx, ["Bỏ câu chào dài"]) == "same"
    assert save(ctx, ["Kết bằng một câu hỏi"], person_key=KEY_OLD) == "saved"               # mã cũ đã gộp vẫn ra đúng người
    got = text(ctx)
    assert got.index("## Hiện tại") < got.index("## Lưu ý khi soạn") < got.index("Kết bằng") < got.index("- Bỏ câu chào dài (24/12/2026)") < got.index("## 2026-12-14")
    assert care.save(ctx.vault, ctx.index, ctx.aliases.cached_table(), item(**{"from": "2026-12-21", "to": "2026-12-28"})) == "saved"
    got = text(ctx)
    assert got.count(lessons.HEAD) == got.count(lessons.NOTE) == 1 and "2026-12-28" in got                 # bản tổng hợp tuần không xoá lưu ý
    out = draft_context(ctx, KEY_HUNG)
    assert out["lessons"] == ["Kết bằng một câu hỏi", "Bỏ câu chào dài"] and out["subject_lessons"] == [] and draft_context(ctx, KEY_LAN)["lessons"] == []


def test_owner_edits_win(ctx):
    save(ctx, ["Viết dưới ba câu", "Không dùng biểu tượng"])
    path = ctx.vault.root / REL
    path.write_text(text(ctx).replace("- Viết dưới ba câu (24/12/2026)", "- Viết dưới năm câu\n- Gọi anh Hùng Mẫu là sếp"), encoding="utf-8")
    assert save(ctx, ["Nói ý chính trước"], ["Viết dưới năm câu dài", "Không dùng biểu tượng"]) == "saved"
    assert lessons.lines_of(text(ctx)) == ["Nói ý chính trước", "Viết dưới năm câu", "Gọi anh Hùng Mẫu là sếp"]
    assert "Hùng" not in str(draft_context(ctx, KEY_HUNG)["lessons"])                                      # ra ngoài thì vẫn che tên
    assert text(ctx).startswith(f"---\nperson_key: {KEY_HUNG}\n---\n# Chăm sóc: anh Hùng Mẫu")


def test_subject_note(ctx):
    assert save(ctx, remove=["x y z"], subject="Thị trường") == "same" and ctx.vault.read_machine(TOPIC)[0] is None
    assert save(ctx, ["Nêu mốc thời gian của số liệu"], subject="Thị trường") == "saved"
    assert draft_context(ctx, "", "Thị trường")["subject_lessons"] == ["Nêu mốc thời gian của số liệu"] and draft_context(ctx, "", "../x")["subject_lessons"] == []
    assert save(ctx, remove=["Nêu mốc thời gian của số liệu"], subject="Thị trường") == "saved" and draft_context(ctx, "", "Thị trường")["subject_lessons"] == []


def test_text_cannot_break_the_note(ctx):
    save(ctx, ["## 2026-01-01 → 2026-01-08\n- giả", "<!-- x --> [[Ai]] `= dv` <% tp %>"])
    got = text(ctx)
    assert got.count("\n## ") == 1 and "[[" not in got and "`" not in got and "<%" not in got


@pytest.mark.parametrize("bad", [{"subject": "Khác"}, {"person_key": KEY_HUNG, "subject": "Thị trường"}, {"person_key": "../x"}, {"person_key": "ng-000000000000"},
                                 {"subject": "Thị trường", "add": "x"}, {"subject": "Thị trường", "add": ["a b c"] * 6}, {"subject": "Thị trường", "day": "nay"}, {"person_key": 5}])
def test_bad_items_are_refused(ctx, bad):
    with pytest.raises(lessons.Invalid):
        lessons.save(ctx.vault, ctx.aliases.cached_table(), {"day": "2026-12-24", "add": ["Viết ngắn"], **bad})


def test_api_and_assistant_cannot_read(ctx):
    s = dataclasses.replace(ctx.settings, internal_token="k" * 32, autolink_interval_s=0)
    c = Ctx(s, ctx.vault, ctx.index, ctx.aliases, gaps=GapStore(":memory:"), store=SuggestionStore(":memory:"))
    h, body = {"host": "127.0.0.1:8750", "authorization": "Bearer " + "k" * 32}, {"subject": "Thị trường", "day": "2026-12-24", "add": ["Viết BIMAT ngắn"]}
    with TestClient(create_app(c), base_url="http://127.0.0.1:8750") as client:
        assert client.post("/internal/lessons", headers={**h, "authorization": "Bearer sai"}, json=body).status_code == 401
        assert client.post("/internal/lessons", headers=h, json={**body, "subject": "Khác"}).status_code == 422
        assert client.post("/internal/lessons", headers=h, json=body).json() == {"result": "saved"}
        assert client.post("/internal/draft-context", headers=h, json={"person_key": "", "subject": "Thị trường"}).json()["subject_lessons"] == ["Viết BIMAT ngắn"]
    ctx.index.refresh(force=True)
    for name, args in (("search_notes", {"query": "BIMAT"}), ("read_note", {"path": TOPIC})):
        try:
            out = str(asyncio.run(build_read(ctx).call_tool(name, args)))
        except Exception as exc:  # noqa: BLE001 — tool từ chối
            out = str(exc)
        assert "BIMAT ngắn" not in out


def test_unreadable_vault_is_not_an_empty_list(ctx, monkeypatch):
    """Kho đang bận: trả None để comm-radar không hiểu nhầm là chủ đã xoá lưu ý."""
    save(ctx, ["Bỏ câu chào dài"])
    save(ctx, ["Nói ý chính trước"], subject="Thị trường")

    def busy(rel):
        raise lessons.VaultError("đang sao lưu")
    monkeypatch.setattr(ctx.vault, "read_machine", busy)
    out = draft_context(ctx, KEY_HUNG, "Thị trường")
    assert out["lessons"] is None and out["subject_lessons"] is None
