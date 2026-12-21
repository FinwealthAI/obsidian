"""Tự gắn person_key — mọi tên, mã trong test là GIẢ."""

from __future__ import annotations

import os
import subprocess

import pytest

from obsidian_kb.aliases import AliasTable
from obsidian_kb.autolink import REPORT, AutoLinker, MatchUnavailable, NameMatcher, match_url, names_of, set_person_key
from obsidian_kb.vault import VaultError, split_frontmatter

from .conftest import KEY_HUNG, KEY_LAN, KEY_OLD, TABLE

OLD = 10_000.0          # mtime "đã lâu" để qua cửa sổ yên lặng


def _put(ctx, rel: str, text: str, *, age_s: float = 4000) -> None:
    p = ctx.vault.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    t = 1_000_000.0 - age_s
    os.utime(p, (t, t))


class Fake:
    def __init__(self, answers: dict[str, tuple[str, str]]):
        self.answers, self.calls = answers, []

    def __call__(self, names):
        self.calls.append(list(names))
        return {n: self.answers.get(n, ("", "")) for n in names}


def _linker(ctx, answers, **kw):
    fake = Fake(answers)
    # ctime luôn là "bây giờ" khi test ghi file: đồng hồ giả đặt xa để chỉ mtime/ctime cũ mới qua cửa sổ
    clock = kw.pop("clock", lambda: 1e12)
    return AutoLinker(ctx.vault, ctx.index, lambda: AliasTable.parse(TABLE), fake, clock=clock, **kw), fake


def test_set_person_key_keeps_owner_text():
    src = "---\nperson_key:\naliases: [Hùng]\nrole: \"sếp\"\n---\n# Hùng\n\nghi chú\n"
    out = set_person_key(src, KEY_HUNG, by_llm=False)
    assert out == src.replace("person_key:\n", f"person_key: {KEY_HUNG}\n")
    fm, body = split_frontmatter(set_person_key(src, KEY_HUNG, by_llm=True))
    assert fm["person_key"] == KEY_HUNG and fm["person_key_by"] == "llm" and fm["role"] == "sếp"
    assert body == "# Hùng\n\nghi chú\n"
    # không có frontmatter / frontmatter rỗng / CRLF / không có dòng person_key
    assert split_frontmatter(set_person_key("# A\n", KEY_LAN, by_llm=False))[0] == {"person_key": KEY_LAN}
    assert split_frontmatter(set_person_key("---\n---\n# A\n", KEY_LAN, by_llm=False)) == ({"person_key": KEY_LAN}, "# A\n")
    crlf = set_person_key("---\r\nrole: x\r\n---\r\nthân\r\n", KEY_LAN, by_llm=True)
    assert crlf == f"---\r\nperson_key: {KEY_LAN}\r\nperson_key_by: llm\r\nrole: x\r\n---\r\nthân\r\n"
    # dòng person_key_by cũ không bị nhân đôi
    twice = set_person_key("---\nperson_key:\nperson_key_by: llm\n---\nx", KEY_LAN, by_llm=True)
    assert twice.count("person_key_by") == 1 and split_frontmatter(twice)[0]["person_key"] == KEY_LAN


def test_names_of():
    fm = {"aliases": ["Hùng Mẫu", "hùng mẫu", "{{x}}"]}
    assert names_of("01-People/Trần Văn Hùng.md", fm, "# Anh Hùng\n") == ["Trần Văn Hùng", "Anh Hùng", "Hùng Mẫu"]
    assert names_of("01-People/X.md", {"aliases": "Y"}, "") == ["X", "Y"]


def test_links_unique_match_once_and_commits(ctx):
    _put(ctx, "01-People/Trần Văn Hùng.md", "---\nperson_key:\nrole: \n---\n# Trần Văn Hùng\n")
    linker, fake = _linker(ctx, {"Trần Văn Hùng": (KEY_HUNG, "code")})
    res = linker.run_once()
    assert res.linked == 1 and res.unresolved == []
    text = (ctx.vault.root / "01-People/Trần Văn Hùng.md").read_text()
    assert f"person_key: {KEY_HUNG}" in text and "person_key_by" not in text
    log = subprocess.run(["git", f"--git-dir={ctx.settings.git_dir}", "log", "--format=%s"], capture_output=True,
                         text=True).stdout
    assert "auto: gắn mã người" in log
    assert ctx.index.person_stem(KEY_HUNG) == "Trần Văn Hùng"
    # lượt sau: đã có mã → không hỏi lại comm-radar
    fake.calls.clear()
    assert linker.run_once().linked == 0 and fake.calls == []


def test_llm_match_marked_and_moved_key_followed(ctx):
    _put(ctx, "01-People/Hùng.md", "# Hùng\n")
    linker, _ = _linker(ctx, {"Hùng": (KEY_OLD, "llm")})
    assert linker.run_once().linked == 1
    fm, _ = split_frontmatter((ctx.vault.root / "01-People/Hùng.md").read_text())
    assert fm == {"person_key": KEY_HUNG, "person_key_by": "llm"}      # mã cũ đã gộp → mã còn sống


def test_quiet_window_skips_recent_edits(ctx):
    _put(ctx, "01-People/Lan.md", "# Lan\n")
    st = (ctx.vault.root / "01-People/Lan.md").stat()
    recent = max(st.st_mtime, st.st_ctime) + 60          # mới sửa 1 phút trước
    linker, fake = _linker(ctx, {"Lan": (KEY_LAN, "code")}, clock=lambda: recent)
    res = linker.run_once()
    assert res.linked == 0 and res.waiting == 1 and fake.calls == []


@pytest.mark.parametrize("answers,reason", [
    ({}, "nomatch"),
    ({"Bà Ba": ("", "pending")}, "pending"),
    ({"Bà Ba": (KEY_HUNG, "code"), "Ba Lan": (KEY_LAN, "llm")}, "many"),
])
def test_unresolved_never_touches_owner_file(ctx, answers, reason):
    src = "---\naliases: [Ba Lan]\n---\n# Bà Ba\n"
    _put(ctx, "01-People/Bà Ba.md", src)
    linker, _ = _linker(ctx, answers)
    res = linker.run_once()
    assert res.linked == 0 and res.unresolved == [("01-People/Bà Ba.md", reason)]
    assert (ctx.vault.root / "01-People/Bà Ba.md").read_text() == src
    assert linker.write_report(res) is True
    report = (ctx.vault.root / REPORT).read_text()
    assert "[[Bà Ba]]" in report
    assert linker.write_report(res) is False            # nội dung không đổi → không ghi / commit lại


def test_taken_by_other_note_and_none_and_bad(ctx):
    _put(ctx, "01-People/A.md", f"---\nperson_key: {KEY_LAN}\n---\n# A\n")
    _put(ctx, "01-People/B.md", "# B\n")
    _put(ctx, "01-People/C.md", "---\nperson_key: none\n---\n# C\n")
    _put(ctx, "01-People/D.md", "---\nperson_key: abc\n---\n# D\n")
    linker, fake = _linker(ctx, {"B": (KEY_LAN, "code")})
    res = linker.run_once()
    assert sorted(res.unresolved) == [("01-People/B.md", "taken"), ("01-People/D.md", "badkey")]
    assert all("C" not in c for call in fake.calls for c in call)


def test_owner_edit_during_match_cancels_write(ctx):
    _put(ctx, "01-People/Lan.md", "# Lan\n")

    def editing(names):
        (ctx.vault.root / "01-People/Lan.md").write_text("# Lan\n\nchủ vừa gõ thêm\n")
        return {n: (KEY_LAN, "code") for n in names}

    linker = AutoLinker(ctx.vault, ctx.index, lambda: AliasTable.parse(TABLE), editing, clock=lambda: 1e12)
    res = linker.run_once()
    assert res.linked == 0 and res.waiting == 1
    assert (ctx.vault.root / "01-People/Lan.md").read_text() == "# Lan\n\nchủ vừa gõ thêm\n"


def test_machine_area_hidden_from_agent(ctx):
    linker, _ = _linker(ctx, {})
    linker.write_report(linker.run_once())
    ctx.index.refresh(force=True)
    assert not any(p.startswith("01-People/_") for p in ctx.index.all_paths())
    with pytest.raises(VaultError):
        ctx.vault.read(REPORT)
    with pytest.raises(VaultError):
        ctx.vault.edit(REPORT, lambda cur: "x")
    with pytest.raises(VaultError):
        ctx.vault.edit("01-People/_radar/x.md", lambda cur: "x")
    with pytest.raises(VaultError):          # write_machine chỉ ghi vùng "_"
        ctx.vault.write_machine("01-People/Lan.md", "x", message="m")


def test_tick_survives_comm_radar_down(ctx):
    def down(_names):
        raise MatchUnavailable("tắt")

    _put(ctx, "01-People/Lan.md", "# Lan\n")
    linker = AutoLinker(ctx.vault, ctx.index, lambda: AliasTable.parse(TABLE), down, clock=lambda: 1e12)
    assert linker.tick() is None and not (ctx.vault.root / REPORT).exists()


def test_name_matcher_posts_batches():
    seen = []

    class Resp:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return self.body

    def opener(req, timeout):
        import json
        names = json.loads(req.data)["names"]
        seen.append((req.full_url, req.get_header("Authorization"), len(names)))
        return Resp(json.dumps({"matches": [{"name": n, "key": KEY_LAN, "alias": "NG-X", "by": "code"}
                                            for n in names]}).encode())

    m = NameMatcher(match_url("http://127.0.0.1:8710/internal/aliases"), "t" * 32, opener=opener)
    out = m([f"n{i}" for i in range(150)])
    assert len(out) == 150 and out["n3"] == (KEY_LAN, "code")
    assert seen == [("http://127.0.0.1:8710/internal/aliases/match", "Bearer " + "t" * 32, 100),
                    ("http://127.0.0.1:8710/internal/aliases/match", "Bearer " + "t" * 32, 50)]


def test_two_notes_same_person_only_first_linked(ctx):
    _put(ctx, "01-People/Lan.md", "# Lan\n")
    _put(ctx, "01-People/Chị Lan.md", "# Chị Lan\n")
    linker, _ = _linker(ctx, {"Lan": (KEY_LAN, "code"), "Chị Lan": (KEY_LAN, "code")})
    res = linker.run_once()
    assert res.linked == 1 and res.unresolved == [("01-People/Lan.md", "taken")]


def test_crlf_existing_empty_person_key_replaced_not_duplicated():
    src = "---\r\nperson_key:\r\nrole: x\r\n---\r\nthân\r\n"
    out = set_person_key(src, KEY_LAN, by_llm=False)
    assert out == f"---\r\nperson_key: {KEY_LAN}\r\nrole: x\r\n---\r\nthân\r\n"
    assert out.count("person_key") == 1


def test_owner_deletes_note_during_match_no_ghost_file(ctx):
    _put(ctx, "01-People/Lan.md", "# Lan\n")

    def deleting(names):
        (ctx.vault.root / "01-People/Lan.md").unlink()
        return {n: (KEY_LAN, "code") for n in names}

    linker = AutoLinker(ctx.vault, ctx.index, lambda: AliasTable.parse(TABLE), deleting, clock=lambda: 1e12)
    res = linker.run_once()
    assert res.linked == 0 and not (ctx.vault.root / "01-People/Lan.md").exists()


def test_note_holding_old_merged_key_counts_as_taken(ctx):
    _put(ctx, "01-People/Cũ.md", f"---\nperson_key: {KEY_OLD}\n---\n# Cũ\n")
    _put(ctx, "01-People/Hùng.md", "# Hùng\n")
    linker, _ = _linker(ctx, {"Hùng": (KEY_HUNG, "code")})
    assert linker.run_once().unresolved == [("01-People/Hùng.md", "taken")]


def test_broken_yaml_and_pending_alias_and_bad_key_from_api(ctx):
    _put(ctx, "01-People/Hỏng.md", "---\nperson_key: [\n---\n# Hỏng\n")
    _put(ctx, "01-People/Lan.md", "---\naliases: [Lan Mẫu]\n---\n# Lan\n")
    _put(ctx, "01-People/X.md", "# X\n")
    linker, fake = _linker(ctx, {"Lan": (KEY_LAN, "code"), "Lan Mẫu": ("", "pending"), "X": ("ng-zz\n", "code")})
    res = linker.run_once()
    assert sorted(res.unresolved) == [("01-People/Hỏng.md", "badfm"), ("01-People/Lan.md", "pending"),
                                      ("01-People/X.md", "nomatch")]
    assert res.linked == 0 and all("Hỏng" not in c for call in fake.calls for c in call)


def test_autolink_interval_floor():
    from obsidian_kb.config import _interval
    assert _interval(0) == 0 and _interval(-5) == 0 and _interval(1) == 30 and _interval(300) == 300


def test_edit_with_version_on_missing_file_is_conflict(ctx):
    from obsidian_kb.vault import Conflict
    with pytest.raises(Conflict):
        ctx.vault.edit("01-People/Không có.md", lambda cur: "x", expect_version="abc")
    assert not (ctx.vault.root / "01-People/Không có.md").exists()
