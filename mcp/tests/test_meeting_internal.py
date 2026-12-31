"""Kiểm thử POST /internal/meeting-note của obsidian-kb — mọi tên, nội dung là GIẢ."""

from __future__ import annotations

import dataclasses
import logging
from concurrent.futures import ThreadPoolExecutor

import pytest
from starlette.testclient import TestClient

from obsidian_kb.config import ConfigError, load
from obsidian_kb.gaps import GapStore
from obsidian_kb.server import Ctx, create_app
from obsidian_kb.suggest import SuggestionStore


def _make_client(ctx, **over):
    s = dataclasses.replace(ctx.settings, **{"internal_token": "k" * 32, "autolink_interval_s": 0, **over})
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

        r2 = client.post("/internal/meeting-note", headers=h, json={**body, "content": "Cuộc họp khác."})
        assert r2.status_code == 200 and r2.json()["duplicate"] is False
        assert r2.json()["path"] == "02-Meetings/2026-12-31 Họp quý 4 giả lập (2).md"

        r3 = client.post("/internal/meeting-note", headers=h, json={**body, "content": "Cuộc thứ ba.", "auto_rename": False})
        assert r3.status_code == 409


URL = "/internal/meeting-note"


def _notes(ctx):
    return sorted(p.name for p in (ctx.vault.root / "02-Meetings").glob("*.md"))


def test_resend_returns_existing_note(ctx):
    client, h = _make_client(ctx)
    before = len(_notes(ctx))
    with client:
        first = client.post(URL, headers=h, json={"title": "Gửi lại", "content": "Một."}).json()
        again = client.post(URL, headers=h, json={"title": "Gửi lại", "content": "Một."}).json()
        assert (first["duplicate"], again["duplicate"], again["path"]) == (False, True, first["path"])

        # có source_id: chép lại lời khác đi, chủ đã sửa và đổi tên vẫn là một bản ghi
        a = client.post(URL, headers=h, json={"title": "Có mã", "content": "Lần một.", "source_id": "Anh Giả.m4a"}).json()
        p = ctx.vault.root / a["path"]
        text = p.read_text(encoding="utf-8")
        assert "Anh Giả" not in text                         # chỉ giữ mã băm
        moved = p.with_name("2026-12-31 Chủ đổi tên.md")
        moved.write_text(text + "Chủ thêm.\n", encoding="utf-8")
        p.unlink()
        b = client.post(URL, headers=h, json={"title": "Có mã", "content": "Lần hai.", "source_id": "Anh Giả.m4a"}).json()
        assert b["duplicate"] is True and b["path"].endswith("Chủ đổi tên.md")
        assert "Chủ thêm." in moved.read_text(encoding="utf-8")
        assert len(_notes(ctx)) == before + 2

        moved.unlink()                                       # chủ xoá rồi gửi lại: ghi mới
        assert client.post(URL, headers=h, json={"title": "Có mã", "source_id": "Anh Giả.m4a"}).json()["duplicate"] is False
        assert client.post(URL, headers=h, json={"title": "x", "source_id": 5}).status_code == 422


def test_concurrent_resend_writes_once(ctx):
    client, h = _make_client(ctx)
    before = len(_notes(ctx))
    with client, ThreadPoolExecutor(4) as pool:
        got = list(pool.map(lambda _: client.post(URL, headers=h, json={"title": "Cùng lúc"}).json(), range(4)))
    assert len({g["path"] for g in got}) == 1 and sum(not g["duplicate"] for g in got) == 1
    assert len(_notes(ctx)) == before + 1


def test_meeting_token_opens_only_this_api(ctx):
    client, h = _make_client(ctx, meeting_token="m" * 32)
    mine = {**h, "authorization": "Bearer " + "m" * 32}
    with client:
        assert client.post(URL, headers=mine, json={"title": "Token riêng"}).status_code == 200
        assert client.post(URL, headers=h, json={"title": "Token chung"}).status_code == 401
        for path in ("/internal/draft-context", "/internal/person-suggestions", "/internal/process-questions"):
            assert client.post(path, headers=mine, json={}).status_code == 401
    off, h = _make_client(ctx, internal_token="")
    with off:
        assert off.post(URL, headers=h, json={"title": "Tắt"}).status_code == 404


def test_meeting_token_config(tmp_path):
    env = {"MCP_READ_TOKEN": "r" * 32, "KB_INTERNAL_TOKEN": "k" * 32, "COMM_RADAR_ALIASES_TOKEN": "a" * 32}
    none = tmp_path / "khong-co.env"
    assert load(env, none).meeting_token == ""
    assert load({**env, "KB_MEETING_TOKEN": "m" * 32}, none).meeting_token == "m" * 32
    for bad in ("ngan", "k" * 32, "r" * 32):
        with pytest.raises(ConfigError):
            load({**env, "KB_MEETING_TOKEN": bad}, none)


def test_alias_becomes_name_and_log_has_no_title(ctx, caplog):
    client, h = _make_client(ctx)
    with client, caplog.at_level(logging.INFO, logger="obsidian_kb"):
        got = client.post(URL, headers=h, json={
            "title": "Gọi NG-HUNGA", "attendees": ["NG-HUNGA", "Trần Văn Hùng", "Khách Giả", "Khách Giả"],
            "content": "NG-HUNGA đồng ý, NG-KHONGCO thì chưa."}).json()
    assert got["path"].endswith("Gọi anh Hùng Mẫu.md")
    text = (ctx.vault.root / got["path"]).read_text(encoding="utf-8")
    assert "NG-HUNGA" not in text and "anh Hùng Mẫu đồng ý, NG-KHONGCO thì chưa." in text
    assert "**Người dự:** anh Hùng Mẫu, Khách Giả\n" in text
    assert text.count("ng-a1b2c3d4e5f6") == 1
    ours = [r.getMessage() for r in caplog.records if r.name.startswith("obsidian_kb")]
    assert any("biên bản họp nội bộ" in x for x in ours) and not any("Hùng" in x for x in ours)
