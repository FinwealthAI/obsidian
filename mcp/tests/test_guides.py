"""Sổ tay "Cách đọc thư" (POST /internal/mail-guides, …/read) — nơi gửi, nội dung là GIẢ."""

from __future__ import annotations

import asyncio
import dataclasses

import pytest
from starlette.testclient import TestClient

from obsidian_kb import guides
from obsidian_kb.gaps import GapStore
from obsidian_kb.server import Ctx, build_read, create_app
from obsidian_kb.suggest import SuggestionStore

ORG = "bank.test"
REL = f"{guides.DIR}/{ORG}.md"


def item(*titles, **lines):
    return {"org": ORG, "day": "2026-12-28", "add": [{"title": t, "lines": lines or {"Đây là": "nạp tiền sang chứng khoán", "Loại": "nạp chứng khoán", "Ghi vào ví": "có"}} for t in titles]}


def test_owner_edits_win_and_machine_only_adds(ctx):
    assert guides.read(ctx.vault, {"org": ORG}) == ""
    assert guides.save(ctx.vault, item("Chuyển tiền chứng khoán")) == "saved" and guides.save(ctx.vault, item("chuyển tiền CHỨNG KHOÁN")) == "same"
    path = ctx.vault.root / REL
    path.write_text(path.read_text(encoding="utf-8").replace("Ghi vào ví: có", "Ghi vào ví: không"), encoding="utf-8")
    assert guides.save(ctx.vault, item("Chuyển tiền chứng khoán", "Biến động số dư")) == "saved"
    got = guides.read(ctx.vault, {"org": ORG})
    assert got.startswith("## Chuyển tiền chứng khoán (28/12/2026)\n\n- Đây là: nạp tiền sang chứng khoán\n- Loại: nạp chứng khoán\n- Ghi vào ví: không")
    assert got.count("## ") == 2 and "<!--" not in got


def test_notes_in_the_old_folder_move_with_owner_edits(ctx):
    old = f"{guides.OLD_DIR}/{ORG}.md"
    ctx.vault.write_machine(old, "# Cách đọc thư: bank.test\n\n## Chuyển tiền (28/12/2026)\n\n- Loại: chủ đã sửa\n", message="x")
    assert "chủ đã sửa" in guides.read(ctx.vault, {"org": ORG}) and guides.DIR.startswith("04-Me/")
    assert not (ctx.vault.root / guides.OLD_DIR).exists() and (ctx.vault.root / REL).is_file()
    ctx.vault.write_machine(old, "## Chuyển tiền (28/12/2026)\n\n- Loại: bản cũ\n\n## Thẻ (28/12/2026)\n\n- Loại: phí\n", message="x")
    assert guides.save(ctx.vault, item("Biến động số dư")) == "saved"                                         # chỗ mới đã có: chỉ thêm mục thiếu
    got = guides.read(ctx.vault, {"org": ORG})
    assert [x in got for x in ("chủ đã sửa", "bản cũ", "Loại: phí", "Biến động số dư")] == [True, False, True, True] and ctx.vault.list_machine(guides.OLD_DIR) == []


def test_owner_corrections_go_into_the_right_section(ctx):
    guides.save(ctx.vault, item("Biên lai", "Biến động số dư"))
    say = {"org": ORG, "day": "2026-12-29", "title": "biên LAI", "text": 'có chữ "nộp tiền" thì Loại là nạp chứng khoán\n## Giả'}
    assert [guides.fix(ctx.vault, say), guides.fix(ctx.vault, {**say, "day": "2026-12-30"})] == ["saved", "same"]
    got = guides.read(ctx.vault, {"org": ORG})
    first, second = got.split("\n\n## ")
    assert first.endswith('- Ghi vào ví: có\n- Bạn đã sửa: có chữ "nộp tiền" thì Loại là nạp chứng khoán ## Giả (29/12/2026)') and "Bạn đã sửa" not in second
    assert guides.fix(ctx.vault, {**say, "title": "Biến động số dư"}) == "saved" and guides.read(ctx.vault, {"org": ORG}).endswith("(29/12/2026)")
    path = ctx.vault.root / REL
    path.write_text(path.read_text(encoding="utf-8").replace("## Biên lai", "## Tên chủ đặt"), encoding="utf-8")
    before = path.read_text(encoding="utf-8")
    assert guides.fix(ctx.vault, say) == "gone" and guides.fix(ctx.vault, {**say, "org": "la.test"}) == "gone" and path.read_text(encoding="utf-8") == before
    with pytest.raises(guides.Invalid):
        guides.fix(ctx.vault, {**say, "text": ""})


def test_text_cannot_break_the_note(ctx):
    guides.save(ctx.vault, item("Thư <!-- lạ\n## Khác", **{"Lưu ý": "một\n## Mục giả\n--> [[x]]", "Lạ": "bỏ"}))
    got = guides.read(ctx.vault, {"org": ORG})
    assert got.count("\n## ") == 0 and "[[" not in got and "Lạ" not in got and "-->" not in got


def test_long_note_keeps_whole_sections(ctx):
    for n in range(6):
        guides.save(ctx.vault, item(*[f"Mẫu {n}-{k}" for k in range(6)], **{k: "chữ " * 70 for k in guides.LABELS}))
    got = guides.read(ctx.vault, {"org": ORG})
    assert 0 < len(got) <= guides.MAX_READ and got.count("- Lưu ý: ") == got.count("## ")


@pytest.mark.parametrize("bad", [{"org": "../x"}, {"org": "a..b"}, {"org": "Bank"}, {"org": 5}, {"add": []}, {"add": ["x"]}, {"add": [{"title": "abc", "lines": {}}]}, {"day": "nay"}])
def test_bad_items_are_refused(ctx, bad):
    with pytest.raises(guides.Invalid):
        guides.save(ctx.vault, {**item("Chuyển tiền"), **bad})


def test_api_and_assistant_cannot_read(ctx):
    s = dataclasses.replace(ctx.settings, internal_token="k" * 32, autolink_interval_s=0)
    c = Ctx(s, ctx.vault, ctx.index, ctx.aliases, gaps=GapStore(":memory:"), store=SuggestionStore(":memory:"))
    h = {"host": "127.0.0.1:8750", "authorization": "Bearer " + "k" * 32}
    with TestClient(create_app(c), base_url="http://127.0.0.1:8750") as client:
        assert client.post("/internal/mail-guides", headers={**h, "authorization": "Bearer sai"}, json=item("Thư BIMAT")).status_code == 401
        assert client.post("/internal/mail-guides/read", headers={**h, "authorization": "Bearer sai"}, json={"org": ORG}).status_code == 401
        assert client.post("/internal/mail-guides", headers=h, json={**item("Thư BIMAT"), "org": "../x"}).status_code == 422
        assert client.post("/internal/mail-guides/fix", headers={**h, "authorization": "Bearer sai"}, json={}).status_code == 401
        assert client.post("/internal/mail-guides/fix", headers=h, json={"org": ORG, "title": "Lạ lắm", "text": "abc", "day": "2026-12-29"}).json() == {"result": "gone"}
        assert client.post("/internal/mail-guides", headers=h, json=item("Thư BIMAT")).json() == {"result": "saved"}
        assert "Thư BIMAT" in client.post("/internal/mail-guides/read", headers=h, json={"org": ORG}).json()["result"]
    ctx.index.refresh(force=True)
    for name, args in (("search_notes", {"query": "BIMAT", "folder": "03-Policies"}), ("read_note", {"path": REL})):
        try:
            out = str(asyncio.run(build_read(ctx).call_tool(name, args)))
        except Exception as exc:  # noqa: BLE001 — tool từ chối
            out = str(exc)
        assert "Thư BIMAT" not in out
