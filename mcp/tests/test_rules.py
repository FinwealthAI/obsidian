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


def test_care_notes_live_in_their_own_folder(ctx):
    care = {"area": "care"}
    assert [rules.seed(ctx.vault, SEED), rules.seed(ctx.vault, {**SEED, **care, "lines": ["- Nói ý chính trước"]})] == ["saved", "saved"]      # trùng tên, khác thư mục
    assert rules.read(ctx.vault, care) == {T: "- Nói ý chính trước"} and rules.read(ctx.vault, {})[T] == "\n".join(SEED["lines"])
    assert edit(ctx, **care, text="- Chúc ngắn thôi", why="TÔI sửa ba lần") == "saved"
    assert "Chúc ngắn thôi" in rules.read(ctx.vault, care)[T] and "Chúc ngắn thôi" not in rules.read(ctx.vault, {})[T]
    folder = ctx.vault.root / rules.DIRS["care"]
    assert "TÔI sửa ba lần" in (folder / f"{rules.LOG}.md").read_text(encoding="utf-8") and not (ctx.vault.root / rules.DIR / f"{rules.LOG}.md").exists()
    assert "KHÁCH là khách của bạn" in (folder / f"{T}.md").read_text(encoding="utf-8")
    for bad in ("x", "../", 5, None):
        with pytest.raises(rules.Invalid):
            rules.read(ctx.vault, {"area": bad})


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


# ------------------------------------------------------------------ lỗi Gemini soi ra 28/12/2026
def _write(ctx, text, name=T):
    (ctx.vault.root / rules.DIR / f"{name}.md").write_text(text, encoding="utf-8")


def test_log_failure_does_not_undo_or_repeat_the_edit(ctx):
    rules.seed(ctx.vault, SEED)
    _write(ctx, "x" * 600_000, rules.LOG)                                                             # nhật ký quá lớn: không ghi được, nhưng dòng đã vào ghi chú
    assert edit(ctx, text="- Dòng máy thêm", why="TÔI dặn") == "saved"
    _write(ctx, "# Nhật ký sửa\n\n" + "".join(f"## {n}\n\n- Thêm: a\n\n" for n in range(rules.MAX_ENTRIES + 50)), rules.LOG)
    assert edit(ctx, text="- Dòng nữa", why="TÔI dặn") == "saved"
    log = (ctx.vault.root / rules.DIR / f"{rules.LOG}.md").read_text(encoding="utf-8")
    assert log.count("## ") == rules.MAX_ENTRIES and log.index("Dòng nữa") < log.index("## 0")


def test_comments_and_empty_notes_are_left_alone(ctx):
    rules.seed(ctx.vault, SEED)
    a, b, c = SEED["lines"]
    _write(ctx, f"# {T}\n\n{a}\n<!--\n{b}\n-->\n%% - Tắt tạm %%\n%%\n- Tắt cả cụm\n%%\n# Ngoại lệ\n- Dòng tôi")
    assert rules.read(ctx.vault, {})[T].split("\n") == [a, "# Ngoại lệ", "- Dòng tôi"]
    before = (ctx.vault.root / REL).read_text(encoding="utf-8")
    assert edit(ctx, old=b, text="- Khác") == "gone" and (ctx.vault.root / REL).read_text(encoding="utf-8") == before
    _write(ctx, f"# {T}\n\n{rules.NOTE}\n\n")
    assert edit(ctx, text="- Một dòng") == "gone" and rules.read(ctx.vault, {})[T] == ""


def test_replacing_with_a_line_already_there_drops_the_old_one(ctx):
    rules.seed(ctx.vault, SEED)
    assert edit(ctx, old=SEED["lines"][1], text=SEED["lines"][2]) == "saved"
    assert rules.read(ctx.vault, {})[T].split("\n") == [SEED["lines"][0], SEED["lines"][2]]


def test_new_first_line_goes_to_the_top(ctx):
    rules.seed(ctx.vault, SEED)
    assert edit(ctx, text="- Mở đầu", before=SEED["lines"][0]) == "saved" and edit(ctx, text="- Giữa", after="- không còn", before=SEED["lines"][2]) == "saved"
    assert rules.read(ctx.vault, {})[T].split("\n") == ["- Mở đầu", *SEED["lines"][:2], "- Giữa", SEED["lines"][2]]


def test_decomposed_accents_still_match(ctx):
    import unicodedata
    rules.seed(ctx.vault, SEED)
    _write(ctx, unicodedata.normalize("NFD", (ctx.vault.root / REL).read_text(encoding="utf-8")))
    assert edit(ctx, old=SEED["lines"][1], text="- Đổi rồi") == "saved" and "- Đổi rồi" in rules.read(ctx.vault, {})[T]


def test_one_bad_file_does_not_block_the_rest_and_learned_lines_survive_cutting(ctx):
    rules.seed(ctx.vault, SEED)
    _write(ctx, "x" * 600_000, "Rác")
    assert set(rules.read(ctx.vault, {})) == {T}
    _write(ctx, "chữ " * 5000 + f"\n- hai\n\n{rules.LEARNED}\n\n- Dòng máy học\n")
    got = rules.read(ctx.vault, {})[T]
    assert got.endswith("- Dòng máy học") and got.startswith("chữ chữ") and len(got) <= rules.MAX_READ
