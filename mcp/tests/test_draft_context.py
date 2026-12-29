"""Tư liệu soạn nháp cho comm-radar (POST /internal/draft-context) — mọi tên, nội dung là GIẢ."""

from __future__ import annotations

import dataclasses

from starlette.testclient import TestClient

from obsidian_kb.gaps import GapStore
from obsidian_kb.server import ABOUT_TOTAL, DRAFT_TOTAL, STYLE_NOTE, Ctx, create_app, draft_context
from obsidian_kb.vault import VaultError

from .conftest import KEY_HUNG, KEY_LAN, KEY_OLD


def _write(ctx, rel: str, text: str) -> None:
    path = ctx.vault.root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    ctx.index.refresh(force=True)


def _seed(ctx) -> None:
    _write(ctx, STYLE_NOTE, "# Phong cách chat\n\n<!-- hướng dẫn -->\n- Câu ngắn, xưng em.\n")
    _write(ctx, "04-Me/Tài chính.md", "# Tài chính\n\n- BIMAT tài sản riêng\n")
    _write(ctx, "01-People/anh Hùng Mẫu.md",
           f"---\nperson_key: {KEY_HUNG}\n---\n# anh Hùng Mẫu\n\n## Thông tin cá nhân\n\n- BIMAT gia đình\n\n"
           "## Điểm mạnh / điểm yếu\n\n- BIMAT hay nóng vội\n\n## Lịch sử hợp tác\n\n- 2026-05-02: tư vấn anh Hùng Mẫu "
           "cơ cấu sang nhóm bán lẻ, có chị Lan dự\n\n## Hoạt động\n\n## Chiến lược quan hệ\n\n- BIMAT giữ khoảng cách\n\n"
           "## Ghi chú\n\n- BIMAT nợ tiền\n")
    _write(ctx, "02-Meetings/2026-12-01 Gặp anh Hùng Mẫu.md",
           f"---\nattendees: ['{KEY_OLD}']\n---\n# Gặp\n\n## Bối cảnh\n\nBIMAT riêng của chủ\n\n## Quyết định\n\n"
           "- Xem lại vào quý sau\n")
    _write(ctx, "02-Meetings/2026-12-05 Họp nội bộ.md",
           "---\nattendees: []\n---\n# Họp\n\n## Nội dung chính\n\n- BIMAT bàn về anh Hùng Mẫu\n")


def test_only_style_note_and_shared_history(ctx):
    _seed(ctx)
    out = draft_context(ctx, KEY_HUNG)
    assert out["style"] == "- Câu ngắn, xưng em."
    assert "người này" in out["history"] and "nhóm bán lẻ" in out["history"]
    assert "NG-LANBB" in out["history"]                         # người thứ ba vẫn là bí danh → bên soạn chặn được
    assert out["meetings"] == [{"title": out["meetings"][0]["title"], "text": "Quyết định:\n- Xem lại vào quý sau"}]
    assert "người này" in out["meetings"][0]["title"]
    # nhận xét riêng chỉ nằm ở "about"; 04-Me khác, biên bản người đó không dự, phần Bối cảnh: không bao giờ ra
    about = out.pop("about")
    assert "BIMAT" not in str(out) and "Hùng" not in str(out) and "Lan" not in str(out).replace("NG-LANBB", "")
    assert about == ("Điểm mạnh / điểm yếu:\n- BIMAT hay nóng vội\n\nChiến lược quan hệ:\n- BIMAT giữ khoảng cách\n\n"
                     "Thông tin cá nhân:\n- BIMAT gia đình\n\nGhi chú:\n- BIMAT nợ tiền")


def test_unknown_person_and_missing_style(ctx):
    (ctx.vault.root / STYLE_NOTE).unlink(missing_ok=True)
    empty = {"style": "", "history": "", "about": "", "meetings": [], "lessons": [], "subject_lessons": []}
    unknown = {**empty, "lessons": None}                 # không biết là ai: khác với "chủ đã xoá hết lưu ý"
    assert draft_context(ctx, KEY_LAN) == empty and draft_context(ctx, "ng-khongco") == unknown and draft_context(ctx, "") == unknown


def test_template_note_counts_as_empty(ctx):
    assert (ctx.vault.root / STYLE_NOTE).is_file()             # mẫu có sẵn, chỉ có dòng hướng dẫn
    assert draft_context(ctx, "")["style"] == ""


def test_api_needs_internal_token(ctx):
    _seed(ctx)
    h = {"host": "127.0.0.1:8750", "authorization": "Bearer " + "k" * 32}
    s = dataclasses.replace(ctx.settings, internal_token="k" * 32, autolink_interval_s=0)
    url = "/internal/draft-context"
    from obsidian_kb.suggest import SuggestionStore
    c = Ctx(s, ctx.vault, ctx.index, ctx.aliases, gaps=GapStore(":memory:"), store=SuggestionStore(":memory:"))
    with TestClient(create_app(c), base_url="http://127.0.0.1:8750") as client:
        assert client.post(url, headers={**h, "authorization": "Bearer " + "r" * 32}, json={}).status_code == 401
        assert client.post(url, headers={**h, "host": "evil:1"}, json={}).status_code == 421
        assert client.post(url, headers=h, json={}).status_code == 400
        assert client.post(url, headers=h, content=b"{").status_code == 400
        r = client.post(url, headers=h, json={"person_key": KEY_HUNG})
        assert r.status_code == 200 and r.json()["style"].startswith("- Câu ngắn")
        assert client.get(url, headers=h).status_code == 405


def test_own_alias_replaced_on_word_boundary_and_bad_note_skipped(ctx, monkeypatch):
    _seed(ctx)
    _write(ctx, "01-People/anh Hùng Mẫu.md", f"---\nperson_key: {KEY_HUNG}\n---\n# x\n\n## Lịch sử hợp tác\n\n- KH-H và KH-HA cùng dự, NG-HUNGA nói\n")
    text = draft_context(ctx, KEY_HUNG)["history"]
    assert "người này và KH-HA cùng dự, người này nói" in text
    real = ctx.vault.read

    def read(rel):
        if rel.startswith("02-Meetings"):
            raise VaultError("ghi chú quá lớn")
        return real(rel)
    monkeypatch.setattr(ctx.vault, "read", read)
    out = draft_context(ctx, KEY_HUNG)
    assert out["history"] and out["meetings"] == []


def test_total_length_is_capped(ctx):
    _seed(ctx)
    for d in range(1, 5):
        _write(ctx, f"02-Meetings/2026-12-1{d} Họp {d}.md", f"---\nattendees: ['{KEY_HUNG}']\n---\n# H\n\n"
               + "".join(f"## {name}\n\n" + "- ý dài\n" * 400 for name in ("Nội dung chính", "Quyết định")))
    out = draft_context(ctx, KEY_HUNG)
    assert out["meetings"] and len(out["history"]) + sum(len(x["text"]) for x in out["meetings"]) <= DRAFT_TOTAL


def test_about_is_capped_whole_lines_portrait_first(ctx):
    _write(ctx, "01-People/anh Hùng Mẫu.md", f"---\nperson_key: {KEY_HUNG}\n---\n# x\n\n## Chân dung\n\n<!-- máy viết -->\n\n- **Cách quyết định**: anh Hùng Mẫu hay hỏi chị Lan trước\n\n"
           "*Máy cập nhật 29/12/2026*\n\n## Ghi chú\n\n" + "- ý dài của chủ\n" * 200)
    about = draft_context(ctx, KEY_HUNG)["about"]
    assert about.startswith("Chân dung:\n- **Cách quyết định**: người này hay hỏi NG-LANBB trước\n\nGhi chú:\n")
    assert len(about) <= ABOUT_TOTAL and about.endswith("- ý dài của chủ") and "Máy cập nhật" not in about and "máy viết" not in about
