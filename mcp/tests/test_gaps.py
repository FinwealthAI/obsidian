"""Quy trình nên ghi — mọi chủ đề, tên trong test là GIẢ."""

from __future__ import annotations

import dataclasses
from datetime import date, datetime, timedelta

import pytest
from starlette.testclient import TestClient

from obsidian_kb.gaps import GapStore, Invalid, accept, clean_topic
from obsidian_kb.server import Ctx, build_read, create_app

from .conftest import call

TODAY = date(2026, 12, 21)


def test_clean_topic_and_store_counts_per_day():
    assert clean_topic("  gia hạn hợp đồng thuê? ") == "gia hạn hợp đồng thuê"
    for bad in ("", "[[x]]", "# tiêu đề", "a" * 81):
        with pytest.raises(Invalid):
            clean_topic(bad)
    g = GapStore(":memory:", clock=lambda: datetime(2026, 12, 21, 12).timestamp())   # cố định "hôm nay"
    assert g.add("Gia hạn hợp đồng thuê", "2026-12-01", "asked") == "new"
    assert g.add("gia han hop dong (thue)", "2026-12-15", "asked") == "seen"        # cùng chủ đề (bỏ dấu, dấu câu)
    assert g.add("mở tài khoản cho khách", "2026-12-20", "missed") == "new"
    got = g.recent(TODAY, 30)
    assert [(r["topic"], r["asked"], r["missed"]) for r in got] == [("Gia hạn hợp đồng thuê", 2, 0)]
    assert g.recent(TODAY, 10) == []                                                 # lần đầu đã quá 10 ngày
    assert accept(g, [{"topic": "x y", "day": "2026-12-20"}, {"topic": "[[z]]", "day": "2026-12-20"},
                      {"topic": "a", "day": "20/12"}, "rác"]) == ["new", "invalid", "invalid", "invalid"]
    with pytest.raises(Invalid):
        accept(g, [])
    with pytest.raises(Invalid):
        g.add("tương lai", "2099-01-01", "asked")
    # tìm không thấy: một lần / ngày; câu có bí danh người hay quá ngắn thì bỏ
    assert g.add_miss("quyết toán thuế TNCN", "2026-12-20") == "new"
    assert g.add_miss("quyết toán thuế TNCN", "2026-12-20") == "seen"
    assert g.add_miss("hợp đồng NG-7K2QD", "2026-12-20") is None and g.add_miss("abc", "2026-12-20") is None
    assert "quyết toán thuế TNCN" not in [r["topic"] for r in g.recent(TODAY, 30)]
    g.add_miss("quyết toán thuế TNCN", "2026-12-21")
    assert "quyết toán thuế TNCN" in [r["topic"] for r in g.recent(TODAY, 30)]
    # thôi hỏi > 7 ngày: thôi nhắc
    g.add("đăng ký xe", "2026-12-01", "asked")
    g.add("đăng ký xe", "2026-12-02", "asked")
    assert "đăng ký xe" not in [r["topic"] for r in g.recent(TODAY, 30)]


def test_sqlite_files_private(tmp_path):
    import os
    GapStore(tmp_path / "g.sqlite").add("x y", "2026-12-20", "asked")
    for p in tmp_path.iterdir():
        assert oct(os.stat(p).st_mode & 0o777) == "0o600", p.name


def test_search_miss_counts_and_tool_skips_covered(ctx):
    ctx.gaps = GapStore(":memory:")
    read = build_read(ctx)
    for _ in range(2):                                                              # cùng ngày: chỉ đếm một
        assert call(read, "search_notes", {"query": "hoàn ứng công tác", "folder": "03-Policies"})["count"] == 0
    call(read, "search_notes", {"query": "hoàn ứng công tác"})                      # không lọc 03-Policies: không đếm
    assert call(read, "get_process_gaps")["count"] == 0
    ctx.gaps.add("hoàn ứng công tác", (ctx.today() - timedelta(days=3)).isoformat(), "missed")
    ctx.gaps.add("gia hạn hợp đồng thuê", ctx.today().isoformat(), "asked")
    ctx.gaps.add("gia hạn hợp đồng thuê", ctx.today().isoformat(), "asked")
    got = call(read, "get_process_gaps")
    assert {(g["topic"], g["asked_others"], g["not_found"]) for g in got["gaps"]} == {
        ("hoàn ứng công tác", 0, 2), ("gia hạn hợp đồng thuê", 2, 0)}
    (ctx.vault.root / "03-Policies/Quy trình gia hạn hợp đồng thuê.md").write_text("# Gia hạn\n\nB1 …\n")
    ctx.index.refresh(force=True)
    assert [g["topic"] for g in call(read, "get_process_gaps")["gaps"]] == ["hoàn ứng công tác"]


def test_process_questions_api(ctx):
    h = {"host": "127.0.0.1:8750", "authorization": "Bearer " + "k" * 32}
    gaps = GapStore(":memory:")
    s = dataclasses.replace(ctx.settings, internal_token="k" * 32, autolink_interval_s=0)
    c = Ctx(s, ctx.vault, ctx.index, ctx.aliases, gaps=gaps)
    with TestClient(create_app(c), base_url="http://127.0.0.1:8750") as client:
        assert client.post("/internal/process-questions", headers={**h, "authorization": "Bearer sai"},
                           json={"items": [{"topic": "x", "day": "2026-12-20"}]}).status_code == 401
        assert client.post("/internal/process-questions", headers={**h, "host": "evil:1"},
                           json={"items": []}).status_code == 421
        r = client.post("/internal/process-questions", headers=h,
                        json={"items": [{"topic": "đóng BHXH online", "day": "2026-12-20"}]})
        assert r.json() == {"results": ["new"]} and gaps.counts() == 1
        assert client.post("/internal/process-questions", headers=h, json={"items": []}).status_code == 422
    c = Ctx(dataclasses.replace(s, internal_token=""), ctx.vault, ctx.index, ctx.aliases, gaps=gaps)
    with TestClient(create_app(c), base_url="http://127.0.0.1:8750") as client:
        assert client.post("/internal/process-questions", headers=h, json={"items": []}).status_code == 404
