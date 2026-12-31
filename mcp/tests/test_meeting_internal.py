"""Kiểm thử POST /internal/meeting-note của obsidian-kb — mọi tên, nội dung là GIẢ."""

from __future__ import annotations

import dataclasses

from starlette.testclient import TestClient

from obsidian_kb.gaps import GapStore
from obsidian_kb.server import Ctx, create_app
from obsidian_kb.suggest import SuggestionStore


def _make_client(ctx):
    s = dataclasses.replace(ctx.settings, internal_token="k" * 32, autolink_interval_s=0)
    c = Ctx(s, ctx.vault, ctx.index, ctx.aliases, gaps=GapStore(":memory:"), store=SuggestionStore(":memory:"))
    headers = {"host": "127.0.0.1:8750", "authorization": "Bearer " + "k" * 32}
    return TestClient(create_app(c), base_url="http://127.0.0.1:8750"), headers


def test_meeting_note_auth_and_validation(ctx):
    client, h = _make_client(ctx)
    with client:
        assert client.post("/internal/meeting-note", headers={**h, "authorization": "Bearer sai"},
                           json={"title": "Họp thử"}).status_code == 401
        assert client.post("/internal/meeting-note", headers={**h, "host": "evil:8750"},
                           json={"title": "Họp thử"}).status_code == 421
        assert client.post("/internal/meeting-note", headers=h, json={"title": "   "}).status_code == 422
        assert client.post("/internal/meeting-note", headers=h,
                           json={"title": "Họp thử", "kind": "khác"}).status_code == 422


def test_meeting_note_create_and_auto_rename(ctx):
    client, h = _make_client(ctx)
    body = {
        "title": "Họp quý 4 giả lập",
        "day": "2026-12-31",
        "kind": "họp",
        "attendees": ["Khách Giả"],
        "context": "Ghi âm 10 phút.",
        "content": "Nội dung đoạn một.\n\nNội dung đoạn hai.",
        "decisions": "Theo dõi thêm.",
        "followups": "Gửi bản tóm tắt.",
    }
    with client:
        r1 = client.post("/internal/meeting-note", headers=h, json=body)
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["ok"] is True
        assert d1["path"] == "02-Meetings/2026-12-31 Họp quý 4 giả lập.md"
        text = (ctx.vault.root / d1["path"]).read_text(encoding="utf-8")
        assert "date: '2026-12-31'" in text or "date: 2026-12-31" in text
        assert "type: họp" in text
        assert "**Người dự:** Khách Giả" in text
        assert "## Bối cảnh" in text and "Ghi âm 10 phút." in text
        assert "## Nội dung chính" in text and "Nội dung đoạn hai." in text
        assert "## Quyết định" in text and "## Việc phát sinh" in text

        r2 = client.post("/internal/meeting-note", headers=h, json=body)
        assert r2.status_code == 200
        assert r2.json()["path"] == "02-Meetings/2026-12-31 Họp quý 4 giả lập (2).md"

        r3 = client.post("/internal/meeting-note", headers=h, json={**body, "auto_rename": False})
        assert r3.status_code == 409
