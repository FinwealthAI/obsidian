"""Quy trình trích việc (POST /internal/flow-rules/…) — nội dung là GIẢ."""

from __future__ import annotations

import asyncio
import dataclasses

import pytest
from starlette.testclient import TestClient

from obsidian_kb import rules
from obsidian_kb.gaps import GapStore
from obsidian_kb.server import Ctx, build_read, create_app
from obsidian_kb.suggest import SuggestionStore

T, DAY = "Nhóm", "2026-12-29"
REL = f"{rules.DIR}/{T}.md"
SEED = {"title": T, "about": "Tin trong nhóm chat", "lines": ["AI LÀM VIỆC TRONG NHÓM: {tên TÔI}", "- Gọi tên người khác thì là việc của người đó.", "  * Không chắc thì để TÔI xem."]}


def edit(ctx, **kw):
    return rules.edit(ctx.vault, {"title": T, "day": DAY, **kw})


def test_seed_once_then_owner_owns_the_note(ctx):
    assert rules.read(ctx.vault, {}) == {}
    assert [rules.seed(ctx.vault, SEED), rules.seed(ctx.vault, {**SEED, "lines": ["- khác"]})] == ["saved", "same"]
    assert rules.read(ctx.vault, {}) == {T: "\n".join(SEED["lines"])}                       # bỏ tên ghi chú và chú thích, giữ thụt đầu dòng
    path = ctx.vault.root / REL
    path.write_text(path.read_text(encoding="utf-8").replace("người khác", "ai khác") + "- Dòng của tôi\n", encoding="utf-8")
    got = rules.read(ctx.vault, {})[T]
    assert "ai khác" in got and got.endswith("- Dòng của tôi")
    path.unlink()
    assert rules.seed(ctx.vault, SEED) == "saved"


def test_machine_edits_only_untouched_lines(ctx):
    rules.seed(ctx.vault, SEED)
    old = SEED["lines"][1]
    assert edit(ctx, old=old, text="- Gọi tên người khác thì bỏ qua.", why="TÔI bỏ hai lần") == "saved"
    assert edit(ctx, old=old, text="- Lần nữa") == "gone"
    assert [edit(ctx, text="- Lịch nghỉ lễ thì bỏ qua", why="TÔI dặn"), edit(ctx, text="- Lịch nghỉ lễ thì bỏ qua"), edit(ctx, text="- Ý thứ hai")] == ["saved", "same", "saved"]
    assert rules.read(ctx.vault, {})[T].split("\n") == [SEED["lines"][0], "- Gọi tên người khác thì bỏ qua.", SEED["lines"][2], "", rules.LEARNED, "", "- Lịch nghỉ lễ thì bỏ qua", "- Ý thứ hai"]
    assert edit(ctx, text="- Chen vào", after=SEED["lines"][2]) == "saved" and edit(ctx, text="- Không chỗ", after="- lạ") == "gone"
    assert edit(ctx, old="- Ý thứ hai") == "saved" and "Ý thứ hai" not in rules.read(ctx.vault, {})[T]
    log = (ctx.vault.root / rules.DIR / f"{rules.LOG}.md").read_text(encoding="utf-8")
    assert log.index("Thêm: Lịch nghỉ lễ") < log.index("Trước: Gọi tên người khác") and "Vì sao: TÔI dặn" in log and log.count("## ") == 2
    assert rules.LOG not in rules.read(ctx.vault, {})
    assert rules.edit(ctx.vault, {"title": "Email", "day": DAY, "text": "- x y"}) == "gone"          # chưa có ghi chú thì không tự tạo


def test_text_cannot_break_the_note(ctx):
    rules.seed(ctx.vault, SEED)
    edit(ctx, text="## Đề mục <!-- giả\n[[x]] --> `a`")
    got = rules.read(ctx.vault, {})[T]
    assert got.count("## ") == 1 and not any(x in got for x in ("<!--", "[[", "`")) and "Đề mục" in got


def test_long_note_is_cut_between_lines(ctx):
    rules.seed(ctx.vault, {**SEED, "lines": [f"- dòng {n} " + "chữ " * 60 for n in range(60)]})
    got = rules.read(ctx.vault, {})[T]
    assert 0 < len(got) <= rules.MAX_READ and all(x.endswith("chữ") for x in got.split("\n"))


@pytest.mark.parametrize("bad", [{"title": "../x"}, {"title": "_Nhật ký sửa"}, {"title": 5}, {"title": "a.b"}, {"lines": []}, {"lines": "x"}, {"lines": ["", "#"]}, {"lines": ["x"] * 81}])
def test_bad_items_are_refused(ctx, bad):
    with pytest.raises(rules.Invalid):
        rules.seed(ctx.vault, {**SEED, **bad})


def test_bad_edits_are_refused(ctx):
    for bad in ({}, {"text": "x", "day": "nay"}, {"text": 5}):
        with pytest.raises(rules.Invalid):
            edit(ctx, **bad)


def test_api_and_assistant_cannot_read(ctx):
    s = dataclasses.replace(ctx.settings, internal_token="k" * 32, autolink_interval_s=0)
    c = Ctx(s, ctx.vault, ctx.index, ctx.aliases, gaps=GapStore(":memory:"), store=SuggestionStore(":memory:"))
    h = {"host": "127.0.0.1:8750", "authorization": "Bearer " + "k" * 32}
    base = "/internal/flow-rules"
    with TestClient(create_app(c), base_url="http://127.0.0.1:8750") as client:
        for path in ("seed", "edit", "read"):
            assert client.post(f"{base}/{path}", headers={**h, "authorization": "Bearer sai"}, json={}).status_code == 401
        assert client.post(f"{base}/seed", headers=h, json={**SEED, "title": "../x"}).status_code == 422
        assert client.post(f"{base}/seed", headers=h, json={**SEED, "lines": ["- Luồng BIMAT"]}).json() == {"result": "saved"}
        assert client.post(f"{base}/edit", headers=h, json={"title": T, "text": "- Thêm", "day": DAY}).json() == {"result": "saved"}
        assert "BIMAT" in client.post(f"{base}/read", headers=h, json={}).json()["result"][T]
    ctx.index.refresh(force=True)
    for name, args in (("search_notes", {"query": "BIMAT", "folder": "04-Me"}), ("read_note", {"path": REL})):
        try:
            out = str(asyncio.run(build_read(ctx).call_tool(name, args)))
        except Exception as exc:  # noqa: BLE001 — tool từ chối
            out = str(exc)
        assert "Luồng BIMAT" not in out
