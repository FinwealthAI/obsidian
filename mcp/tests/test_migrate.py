"""Chuyển hồ sơ người cũ từ comm-radar — mọi tên, ngày, nội dung là GIẢ."""

from __future__ import annotations

import pytest

from obsidian_kb.aliases import AliasTable
from obsidian_kb.migrate import run
from obsidian_kb.suggest import SuggestionStore
from obsidian_kb.vault import split_frontmatter

from .conftest import KEY_HUNG, KEY_LAN, KEY_OLD, TABLE

T = AliasTable.parse(TABLE)
DATA = {"people": [
    {"person_key": KEY_OLD, "title": "Hùng Mẫu", "names": ["Hùng Mẫu", "Anh Hùng"], "followed": True,
     "facts": [{"kind": "birthday", "value": "Ngày sinh", "date": "1990-05-12", "state": "confirmed", "hits": 1},
               {"kind": "interest", "value": "cầu lông", "date": "", "state": "confirmed", "hits": 1},
               {"kind": "anniversary", "value": "ngày cưới", "date": "12-20", "state": "confirmed", "hits": 1},
               {"kind": "preference", "value": "không ăn cay", "date": "", "state": "pending", "hits": 2},
               {"kind": "interest", "value": "golf", "date": "", "state": "rejected", "hits": 1},
               {"kind": "note", "value": "[[bẫy]]", "date": "", "state": "confirmed", "hits": 1}],
     "events": [{"day": "2026-11-30", "title": "Đánh cầu lông", "note": "sân quận 3"}]},
    {"person_key": KEY_LAN, "title": "Chị Lan", "names": ["Chị Lan"], "followed": True, "facts": [], "events": []},
    {"person_key": "", "title": "Anh Tuấn", "names": ["Anh Tuấn"], "followed": True,
     "facts": [{"kind": "work", "value": "kế toán", "date": "", "state": "confirmed", "hits": 1}], "events": []},
]}


def _put(ctx, rel, text):
    p = ctx.vault.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture
def store(tmp_path):
    return SuggestionStore(tmp_path / "s.sqlite")


def test_dry_run_writes_nothing(ctx, store):
    before = sorted(p.name for p in (ctx.vault.root / "01-People").iterdir())
    rep = run(DATA, ctx.vault, ctx.index, T, store, dry_run=True, today="2026-12-21")
    assert sorted(p.name for p in (ctx.vault.root / "01-People").iterdir()) == before
    assert sorted(rep.created) == ["01-People/Anh Tuấn.md", "01-People/Chị Lan.md", "01-People/Hùng Mẫu.md"]
    assert rep.no_key == ["01-People/Anh Tuấn.md"] and store.counts()["pending"] == 0


def test_import_merges_into_existing_and_is_idempotent(ctx, store):
    # chủ đã có hồ sơ Hùng (mã cũ đã gộp) với chữ riêng → chỉ ghi thêm
    _put(ctx, "01-People/Anh Hùng.md", f"---\nperson_key: {KEY_OLD}\nrole: sếp\n---\n# Anh Hùng\n\n"
         "## Thông tin cá nhân\n\n- Gia đình: hai con\n\n## Ghi chú\n\nchữ của chủ\n")
    rep = run(DATA, ctx.vault, ctx.index, T, store, dry_run=False, today="2026-12-21")
    assert rep.updated == ["01-People/Anh Hùng.md"] and not rep.busy and not rep.errors
    hung = (ctx.vault.root / "01-People/Anh Hùng.md").read_text()
    fm, body = split_frontmatter(hung)
    assert fm["birthday"] == "12/05/1990" and fm["anniversaries"] == ["20/12: ngày cưới"] and fm["role"] == "sếp"
    assert "- Gia đình: hai con\n- Sở thích: cầu lông" in body and "chữ của chủ" in body
    assert "- 2026-11-30: Đánh cầu lông — sân quận 3" in body and "bẫy" not in body
    lan = split_frontmatter((ctx.vault.root / "01-People/Chị Lan.md").read_text())[0]
    assert lan["person_key"] == KEY_LAN and lan["aliases"] == ["Chị Lan"]
    tuan = split_frontmatter((ctx.vault.root / "01-People/Anh Tuấn.md").read_text())
    assert tuan[0]["person_key"] is None and "- Công việc: kế toán" in tuan[1]
    assert store.counts() == {"pending": 1, "approved": 0, "applied": 0, "rejected": 1}
    assert store.by_state("pending")[0]["person_key"] == KEY_HUNG
    # chạy lại: không nhân đôi dòng, không tạo hồ sơ thứ hai
    snap = {p.name: p.read_text() for p in (ctx.vault.root / "01-People").iterdir()}
    rep2 = run(DATA, ctx.vault, ctx.index, T, store, dry_run=False, today="2026-12-21")
    assert not rep2.created and {p.name: p.read_text() for p in (ctx.vault.root / "01-People").iterdir()} == snap
    assert store.counts()["pending"] == 1


def test_same_name_other_person_gets_suffix(ctx, store):
    _put(ctx, "01-People/Chị Lan.md", f"---\nperson_key: {KEY_HUNG}\n---\n# Chị Lan khác\n")
    rep = run({"people": [DATA["people"][1]]}, ctx.vault, ctx.index, T, store, dry_run=False, today="2026-12-21")
    assert rep.created == [f"01-People/Chị Lan {KEY_LAN}.md"]
    assert (ctx.vault.root / "01-People/Chị Lan.md").read_text() == f"---\nperson_key: {KEY_HUNG}\n---\n# Chị Lan khác\n"
