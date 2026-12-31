"""Danh bạ gợi ý tên — mọi tên, mã trong test là GIẢ."""

from __future__ import annotations

import os
import subprocess
import time

from obsidian_kb.aliases import AliasTable
from obsidian_kb.directory import (DIR, NOTE, Directory, RecentPeople, drop_machine_aliases, recent_url,
                                   render, untouched)
from obsidian_kb.server import build_write
from obsidian_kb.vault import split_frontmatter

from .conftest import KEY_HUNG, KEY_LAN, KEY_OLD, TABLE, call

HUNG = f"{DIR}/anh Hùng Mẫu.md"
LAN = f"{DIR}/chị Lan.md"


ONLY_HUNG = {**TABLE, "entries": [TABLE["entries"][0]]}


def _dir(ctx, recent, *, clock=lambda: 1e12):
    """Bảng bí danh chỉ gồm người có trong `recent`."""
    full = AliasTable.parse(TABLE)
    keys = {full.current_key(k) for k in recent}
    table = {**TABLE, "entries": [e for e in TABLE["entries"] if e["key"] in keys]}
    d = Directory(ctx.vault, ctx.index, lambda: AliasTable.parse(table), lambda: dict(recent),
                  ctx.settings.data_dir / "directory.json", quiet_s=1800, clock=clock)
    ctx.directory = d
    return d


def _git_log(ctx):
    return subprocess.run(["git", f"--git-dir={ctx.settings.git_dir}", "log", "--format=%s"], capture_output=True,
                          text=True).stdout


def _age(ctx, rel, age_s=4000):
    p = ctx.vault.root / rel
    t = 1e12 - age_s
    os.utime(p, (t, t))


def test_recent_url_and_client():
    assert recent_url("http://127.0.0.1:8710/internal/aliases") == \
        "http://127.0.0.1:8710/internal/people/recent?days=90"
    assert recent_url("http://127.0.0.1:9/x") is None

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"people": [{"key": "ng-a1b2c3d4e5f6", "last_seen": "2026-12-01"}, {"x": 1}]}'

    seen = []
    client = RecentPeople("http://h/internal/people/recent?days=90", "t" * 32,
                          opener=lambda req, timeout: (seen.append(req.get_header("Authorization")), Resp())[1])
    assert client() == {KEY_HUNG: "2026-12-01"} and seen == ["Bearer " + "t" * 32]


def test_stub_render_untouched_and_promote_rules():
    text = render(KEY_HUNG, "anh Hùng Mẫu")
    fm, body = split_frontmatter(text)
    assert fm["person_key"] == KEY_HUNG and fm["aliases"] == []          # chỉ tên file: một dòng gợi ý
    assert "updated" not in fm and NOTE in body and "## Thông tin cá nhân" in body
    assert untouched(text) and untouched(text.replace("\n", "\r\n"))
    assert not untouched(text.replace("## Thông tin cá nhân\n", "## Thông tin cá nhân\n\n- thích cờ tướng\n"))
    assert not untouched(text.replace("birthday: ''", "birthday: 12/05"))
    assert not untouched("---\nperson_key: [\n---\n# x\n")


def test_creates_stubs_for_recent_people_without_dossier_one_commit(ctx):
    (ctx.vault.root / "01-People/chị Lan.md").write_text(f"---\nperson_key: {KEY_LAN}\n---\n# chị Lan\n")
    d = _dir(ctx, {KEY_OLD: "2026-12-20", KEY_LAN: "2026-12-19"})          # mã cũ → mã hiện tại
    res = d.run_once()
    assert res.created == 1 and res.total == 1
    assert ctx.vault.list_machine(DIR) == [HUNG]                            # chị Lan đã có hồ sơ: không có file danh bạ
    assert split_frontmatter((ctx.vault.root / HUNG).read_text())[0]["person_key"] == KEY_HUNG
    assert d.stems() == {KEY_HUNG: "anh Hùng Mẫu"}
    assert _git_log(ctx).count("danh bạ gợi ý tên") == 1
    assert not [p for p in ctx.index.all_paths() if "_Danh" in p]            # chỉ mục / MCP không thấy danh bạ
    assert d.run_once().created == 0                                         # lượt sau không đổi gì


def test_name_clash_gets_alias_suffix(ctx):
    (ctx.vault.root / "02-Meetings/anh Hùng Mẫu.md").write_text("# họp\n")
    _dir(ctx, {KEY_HUNG: "2026-12-20"}).run_once()
    assert ctx.vault.list_machine(DIR) == [f"{DIR}/anh Hùng Mẫu NG-HUNGA.md"]


def test_removes_untouched_stub_when_dossier_exists_or_left_the_table(ctx):
    d = _dir(ctx, {KEY_HUNG: "2026-12-20", KEY_LAN: "2026-12-01"})
    d.run_once()
    assert set(ctx.vault.list_machine(DIR)) == {HUNG, LAN}
    (ctx.vault.root / "01-People/anh Hùng Mẫu.md").write_text(f"---\nperson_key: {KEY_HUNG}\n---\n# anh Hùng Mẫu\n")
    d.table = lambda: AliasTable.parse(ONLY_HUNG)                            # chị Lan không còn trong bảng bí danh
    res = d.run_once()
    assert res.removed == 2 and ctx.vault.list_machine(DIR) == [] and d.stems() == {}


def test_owner_deleted_stub_is_not_recreated(ctx):
    d = _dir(ctx, {KEY_HUNG: "2026-12-20"})
    d.run_once()
    (ctx.vault.root / HUNG).unlink()
    res = d.run_once()
    assert res.dismissed == 1 and res.created == 0 and ctx.vault.list_machine(DIR) == []
    assert d.run_once().created == 0


def test_owner_writes_into_stub_promoted_after_quiet(ctx):
    d = _dir(ctx, {KEY_HUNG: "2026-12-20"})
    d.run_once()
    p = ctx.vault.root / HUNG
    p.write_text(p.read_text().replace("## Thông tin cá nhân\n", "## Thông tin cá nhân\n\n- thích cờ tướng\n"))
    d.clock = time.time                                                      # vừa sửa (ctime = bây giờ): chờ
    res = d.run_once()
    d.clock = lambda: 1e12
    assert res.waiting == 1 and res.promoted == 0 and p.exists()
    _age(ctx, HUNG)
    res = d.run_once()
    assert res.promoted == 1 and not p.exists()
    dossier = (ctx.vault.root / "01-People/anh Hùng Mẫu.md").read_text()
    assert "thích cờ tướng" in dossier and NOTE not in dossier
    assert split_frontmatter(dossier)[0]["person_key"] == KEY_HUNG
    ctx.index.refresh(force=True)
    assert ctx.index.person_stem(KEY_HUNG) == "anh Hùng Mẫu"
    assert d.run_once().created == 0                                         # đã có hồ sơ: không tạo lại danh bạ


def test_lost_state_does_not_promote_untouched_stubs(ctx):
    d = _dir(ctx, {KEY_HUNG: "2026-12-20"})
    d.run_once()
    (ctx.settings.data_dir / "directory.json").unlink()
    _age(ctx, HUNG)
    res = d.run_once()
    assert res.promoted == 0 and ctx.vault.list_machine(DIR) == [HUNG]
    assert not (ctx.vault.root / "01-People/anh Hùng Mẫu.md").exists()


def test_comm_radar_down_changes_nothing(ctx):
    d = _dir(ctx, {KEY_HUNG: "2026-12-20"})
    d.run_once()

    def down():
        raise RuntimeError("tắt")

    d.recent = down
    assert d.tick() is None and ctx.vault.list_machine(DIR) == [HUNG]


def test_meeting_attendees_link_to_stub_and_dossier_finds_meeting(ctx, read):
    _dir(ctx, {KEY_HUNG: "2026-12-20"}).run_once()
    write = build_write(ctx)
    out = call(write, "create_meeting_note", {"title": "Cà phê", "day": "2026-12-20", "attendees": ["NG-HUNGA"]})
    assert out["ok"]
    note = next((ctx.vault.root / "02-Meetings").glob("*.md")).read_text()
    fm, body = split_frontmatter(note)
    assert fm["attendees"] == ["[[anh Hùng Mẫu]]"] and "[[anh Hùng Mẫu|" in body
    # chủ tự gõ [[ trong Obsidian (liên kết có |hiện) cũng nhận ra
    (ctx.vault.root / "02-Meetings/2026-12-21 Gọi.md").write_text(
        "---\nattendees:\n  - \"[[anh Hùng Mẫu|anh Hùng]]\"\n---\n# Gọi\n")
    got = read("get_person_dossier", person="NG-HUNGA")
    assert len(got["meetings"]) == 2


def _dir_table(ctx, table, recent, *, clock=lambda: 1e12):
    d = Directory(ctx.vault, ctx.index, lambda: AliasTable.parse(table), lambda: dict(recent),
                  ctx.settings.data_dir / "directory.json", quiet_s=1800, clock=clock)
    ctx.directory = d
    return d


def test_leading_underscore_name_and_state_file_private(ctx):
    t = {"entries": [{"key": KEY_LAN, "alias": "NG-LANBB", "names": ["_Lan_"], "display": ""}], "moved": {}}
    d = _dir_table(ctx, t, {KEY_LAN: "2026-12-20"})
    d.run_once()
    assert ctx.vault.list_machine(DIR) == [f"{DIR}/Lan_.md"]
    assert oct(os.stat(ctx.settings.data_dir / "directory.json").st_mode & 0o777) == "0o600"
    p = ctx.vault.root / DIR / "Lan_.md"
    p.write_text(p.read_text().replace("## Ghi chú\n", "## Ghi chú\n\n- gặp ở hội thảo\n"))
    _age(ctx, f"{DIR}/Lan_.md")
    assert d.run_once().promoted == 1 and (ctx.vault.root / "01-People/Lan_.md").exists()


def test_extra_frontmatter_key_counts_as_owner_writing(ctx):
    d = _dir(ctx, {KEY_HUNG: "2026-12-20"})
    d.run_once()
    p = ctx.vault.root / HUNG
    p.write_text(p.read_text().replace("role: ''", "role: ''\ncompany: Công ty X"))
    assert not untouched(p.read_text())
    d.table = lambda: AliasTable()                                           # không còn trong bảng: không được xoá chữ chủ
    _age(ctx, HUNG)
    res = d.run_once()
    assert res.removed == 0 and res.promoted == 1


def test_repushed_stub_after_promote_not_duplicated(ctx):
    d = _dir(ctx, {KEY_HUNG: "2026-12-20"})
    d.run_once()
    p = ctx.vault.root / HUNG
    edited = p.read_text().replace("## Ghi chú\n", "## Ghi chú\n\n- thích trà\n")
    p.write_text(edited)
    _age(ctx, HUNG)
    assert d.run_once().promoted == 1
    p.write_text(edited)                                                     # iPhone đẩy lại bản cũ
    _age(ctx, HUNG)
    res = d.run_once()
    assert res.removed == 1 and res.promoted == 0 and not p.exists()
    assert not (ctx.vault.root / "01-People/anh Hùng Mẫu 2.md").exists()
    p.write_text(edited.replace("thích trà", "thích cà phê"))               # khác hồ sơ: giữ nguyên, báo trùng
    _age(ctx, HUNG)
    res = d.run_once()
    assert res.conflict == 1 and p.exists() and not (ctx.vault.root / "01-People/anh Hùng Mẫu 2.md").exists()


def test_case_change_reuses_file_and_waiting_file_holds_person(ctx):
    d = _dir(ctx, {KEY_HUNG: "2026-12-20"})
    d.run_once()
    t = {**TABLE, "entries": [{**TABLE["entries"][0], "display": "Anh Hùng Mẫu"}]}
    d.table = lambda: AliasTable.parse(t)
    assert d.run_once().created == 0 and ctx.vault.list_machine(DIR) == [HUNG]     # không tạo file thứ hai
    p = ctx.vault.root / HUNG
    p.write_text(p.read_text().replace("## Ghi chú\n", "## Ghi chú\n\n- x\n"))  # chủ đang viết dở
    d.clock = time.time
    t2 = {**TABLE, "entries": [{**TABLE["entries"][0], "display": "Hùng"}]}
    d.table = lambda: AliasTable.parse(t2)
    res = d.run_once()
    assert res.waiting == 1 and res.created == 0 and ctx.vault.list_machine(DIR) == [HUNG]


def test_merged_key_updates_only_person_key_and_dismiss_follows_merge(ctx):
    t_old = {"entries": [{"key": KEY_OLD, "alias": "NG-OLDXX", "names": ["Hùng Cũ"], "display": ""}], "moved": {}}
    d = _dir_table(ctx, t_old, {KEY_OLD: "2026-12-20"})
    d.run_once()
    rel = f"{DIR}/Hùng Cũ.md"
    p = ctx.vault.root / rel
    p.write_text(p.read_text().replace("aliases: []", "aliases: [Hùng Béo]"))   # chủ thêm cách gọi
    assert untouched(p.read_text())
    t_new = {"entries": [{"key": KEY_HUNG, "alias": "NG-OLDXX", "names": ["Hùng Cũ"], "display": ""}],
             "moved": {KEY_OLD: KEY_HUNG}}
    d.table = lambda: AliasTable.parse(t_new)
    assert d.run_once().updated == 1
    fm = split_frontmatter(p.read_text())[0]
    assert fm["person_key"] == KEY_HUNG and "Hùng Béo" in fm["aliases"]
    p.unlink()
    d.run_once()
    d.recent = lambda: {KEY_OLD: "2026-12-21"}                               # comm-radar còn trả mã cũ
    assert d.run_once().created == 0


def test_attendee_link_without_quotes_is_recognised():
    from obsidian_kb.index import link_target
    assert link_target([["anh Hùng"]]) == "anh hùng"
    assert link_target("[[01-People/_Danh bạ/anh Hùng.md|A]]") == "anh hùng"
    assert link_target(["a", "b"]) == ""


def test_old_stubs_drop_merged_names_once_keep_owner_alias(ctx):
    """Bản cũ ghi mọi tên đã gộp vào aliases → dọn MỘT lần, giữ cách gọi chủ tự thêm; sau đó chủ thêm gì cũng giữ."""
    d = _dir(ctx, {KEY_HUNG: "2026-12-20"})
    d.run_once()
    p = ctx.vault.root / HUNG
    p.write_text(p.read_text().replace("aliases: []", "aliases: [anh Hùng Mẫu, Trần Văn Hùng, Anh Hùng Mẫu, Hùng Béo]"))
    assert untouched(p.read_text())
    st = d.state_file
    st.write_text(st.read_text().replace(', "v": 2', ""))             # trạng thái bản cũ
    assert d.run_once().updated == 1
    fm = split_frontmatter(p.read_text())[0]
    assert fm["aliases"] == ["Hùng Béo"] and fm["person_key"] == KEY_HUNG and untouched(p.read_text())
    assert '"v": 2' in st.read_text()
    p.write_text(p.read_text().replace("aliases: [Hùng Béo]", "aliases: [Hùng Béo, Trần Văn Hùng]"))
    assert d.run_once().updated == 0                                  # đã dọn: không đụng lại cách gọi chủ thêm
    assert "Trần Văn Hùng" in split_frontmatter(p.read_text())[0]["aliases"]


def test_drop_machine_aliases_rules():
    t = "---\nperson_key: x\naliases: [Lan, chị Lan, Lan Béo]\n---\n# chị Lan\n"
    out = drop_machine_aliases(t, ["chị lan", "Lan"])
    assert split_frontmatter(out)[0]["aliases"] == ["Lan Béo"]
    assert drop_machine_aliases(t, ["không có"]) is None
    assert drop_machine_aliases("---\nperson_key: x\n---\n# a\n", ["a"]) is None


def test_everyone_in_alias_table_gets_a_file_even_without_recent_messages(ctx):
    t = {"entries": [*TABLE["entries"], {"key": "ng-111111111111", "alias": "NG-TRONG", "names": []}], "moved": {}}
    d = _dir_table(ctx, t, {})
    assert d.run_once().created == 2
    assert set(ctx.vault.list_machine(DIR)) == {HUNG, LAN}                   # mục không có tên: bỏ
    d.recent = lambda: {KEY_LAN: "2026-12-20"}
    res = d.run_once()
    assert res.created == res.removed == res.updated == 0


def test_recent_people_first_when_over_the_limit(ctx, monkeypatch):
    monkeypatch.setattr("obsidian_kb.directory.MAX_STUBS", 1)
    _dir_table(ctx, TABLE, {KEY_LAN: "2026-12-20"}).run_once()
    assert ctx.vault.list_machine(DIR) == [LAN]


def test_same_name_people_keep_their_files_when_order_changes(ctx):
    """[[Lan]] đã viết phải luôn chỉ về một người, dù người trùng tên vừa nhắn tin."""
    a, b = "ng-aaaaaaaaaaaa", "ng-bbbbbbbbbbbb"
    t = {"entries": [{"key": a, "alias": "NG-AAAAA", "names": ["Lan"]}, {"key": b, "alias": "NG-BBBBB", "names": ["Lan"]}],
         "moved": {}}
    d = _dir_table(ctx, t, {a: "2026-12-20"})
    d.run_once()
    want = {a: "Lan", b: "Lan NG-BBBBB"}
    assert d.stems() == want
    d.recent = lambda: {b: "2026-12-30"}
    d.run_once()
    assert d.stems() == want
    assert split_frontmatter((ctx.vault.root / DIR / "Lan.md").read_text())[0]["person_key"] == a
