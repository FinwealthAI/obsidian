from __future__ import annotations

import pytest

from tests.conftest import KEY_HUNG, KEY_OLD, FakeAliases


def _put(ctx, rel, text):
    p = ctx.vault.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture
def notes(ctx):
    _put(ctx, f"01-People/{KEY_OLD}.md", f"---\nperson_key: {KEY_OLD}\naliases: [anh Hùng Mẫu]\n---\n# anh Hùng Mẫu\n\n"
         "## Phong cách làm việc\n\nThích số liệu, gọi 0912345678.\n")
    _put(ctx, "02-Meetings/2026-12-01 Họp quý với Trần Văn Hùng.md",
         f"---\ndate: 2026-12-01\ntype: họp\nattendees: [{KEY_HUNG}]\n---\n# Họp quý với Trần Văn Hùng\n\n"
         "## Quyết định\n\nChốt phương án đầu tư trái phiếu.\n")
    _put(ctx, "02-Meetings/2026-11-20 Gặp chị Lan.md", "# Gặp chị Lan\n\nBàn hợp đồng thuê văn phòng.\n")
    _put(ctx, "03-Policies/Quy trình hoàn ứng.md", "---\nstatus: active\n---\n# Quy trình hoàn ứng\n\n"
         "Nộp hoá đơn trong 5 ngày.\n\n## Lịch sử thay đổi\n\n- 2026-01-01: tạo mới\n")
    return ctx


def test_list_and_search_masked(read, notes):
    out = read("list_notes", folder="02-Meetings")
    assert out["count"] == 2 and "Hùng" not in str(out) and "Lan" not in str(out)
    assert {n["path"] for n in out["notes"]} == {"02-Meetings/2026-12-01 Họp quý với NG-HUNGA.md",
                                                "02-Meetings/2026-11-20 Gặp NG-LANBB.md"}
    hit = read("search_notes", query="trai phieu")                    # không dấu khớp có dấu
    assert hit["count"] == 1 and "trái phiếu" in hit["notes"][0]["snippet"]
    by_alias = read("search_notes", query="NG-LANBB hợp đồng")      # bí danh → tìm theo tên thật
    assert by_alias["count"] == 1 and by_alias["notes"][0]["path"].endswith("Gặp NG-LANBB.md")
    assert "Lan" not in str(by_alias)


def test_read_note_by_masked_path(read, notes):
    out = read("read_note", path="02-Meetings/2026-12-01 Họp quý với NG-HUNGA.md")
    assert out["frontmatter"]["attendees"] == ["NG-HUNGA"]          # ng-… → NG-…
    assert "Hùng" not in str(out) and len(out["version"]) == 16
    assert read("read_note", path="../../etc/passwd")["ok"] is False


def test_dossier_follows_moved_key(read, notes):
    out = read("get_person_dossier", person="KH-H")                  # bí danh cũ
    assert out["person"] == "NG-HUNGA" and len(out["people_notes"]) == 1
    assert out["people_notes"][0]["frontmatter"]["person_key"] == "NG-HUNGA"
    assert "[SĐT]" not in str(out) and "0912" not in str(out)        # SĐT trong bảng → bí danh
    assert [m["path"] for m in out["meetings"]] == ["02-Meetings/2026-12-01 Họp quý với NG-HUNGA.md"]
    assert "ng-" not in str(out) and "Hùng" not in str(out)


def test_no_alias_table_blocks_content(ctx, read, notes):
    ctx.aliases = FakeAliases(None)
    for tool, kw in (("list_notes", {}), ("search_notes", {"query": "hoàn ứng"}),
                     ("read_note", {"path": "03-Policies/Quy trình hoàn ứng.md"}),
                     ("get_person_dossier", {"person": "NG-HUNGA"})):
        out = read(tool, **kw)
        assert out["ok"] is False and "bí danh" in out["error"] and "hoàn ứng" not in str(out.get("notes", ""))


def test_append_inbox_unmasks_and_appends(ctx, write, notes):
    a = write("append_inbox", text="Gọi NG-HUNGA về trái phiếu")
    b = write("append_inbox", text="Hỏi NG-LANBB\nvề hợp đồng")
    assert a["ok"] and b["ok"] and a["path"] == b["path"]
    text = (ctx.vault.root / ctx.vault.check(a["path"])).read_text()
    assert f"[[{KEY_OLD}|anh Hùng Mẫu]]" in text                     # có hồ sơ → liên kết theo tên file hồ sơ
    assert "chị Lan\n  về hợp đồng" in text and text.startswith("# Inbox ")


def test_create_meeting_note_never_overwrites(ctx, write, read):
    out = write("create_meeting_note", title="Họp với NG-HUNGA", day="21/12/2026", attendees=["NG-HUNGA", "Khách lạ"],
                decisions="Chốt NG-HUNGA phụ trách", followups="Gửi báo giá")
    assert out["ok"] and out["path"] == "02-Meetings/2026-12-21 Họp với NG-HUNGA.md"
    raw = (ctx.vault.root / "02-Meetings/2026-12-21 Họp với anh Hùng Mẫu.md").read_text()
    assert f"attendees:\n- {KEY_HUNG}" in raw or f"attendees: [{KEY_HUNG}]" in raw
    assert "Khách lạ" in raw and "Chốt anh Hùng Mẫu phụ trách" in raw
    again = write("create_meeting_note", title="Họp với NG-HUNGA", day="2026-12-21")
    assert again["ok"] is False and again.get("conflict")


def test_upsert_policy_requires_version_and_keeps_history(ctx, write, read, notes):
    path = "03-Policies/Quy trình hoàn ứng.md"
    no_ver = write("upsert_policy", title="Quy trình hoàn ứng", content="Nộp trong 3 ngày.", change_note="rút ngắn")
    assert no_ver["ok"] is False and no_ver.get("conflict")
    v = read("read_note", path=path)["version"]
    ok = write("upsert_policy", title="Quy trình hoàn ứng", content="Nộp trong 3 ngày.", change_note="rút ngắn",
               version=v)
    assert ok["ok"]
    text = (ctx.vault.root / path).read_text()
    assert "Nộp trong 3 ngày." in text and "5 ngày" not in text
    assert "- 2026-01-01: tạo mới" in text and ": rút ngắn" in text and "status: active" in text
    stale = write("upsert_policy", title="Quy trình hoàn ứng", content="x", change_note="y", version=v)
    assert stale["ok"] is False and stale.get("conflict")
    new = write("upsert_policy", title="Quy trình mới", content="Bước 1.", change_note="tạo mới")
    assert new["ok"]


def test_update_person_note_create_append_replace(ctx, write, read):
    a = write("update_person_note", person="NG-LANBB", section="Lịch sử hợp tác", text="Ký hợp đồng thuê")
    assert a["ok"] and a["path"] == "01-People/NG-LANBB.md"
    raw = (ctx.vault.root / "01-People/ng-0f0e0d0c0b0a.md").read_text()
    assert "person_key: ng-0f0e0d0c0b0a" in raw and "# chị Lan" in raw and ": Ký hợp đồng thuê" in raw
    b = write("update_person_note", person="NG-LANBB", section="Lịch sử hợp tác", text="Gia hạn")
    assert b["ok"]
    raw = (ctx.vault.root / "01-People/ng-0f0e0d0c0b0a.md").read_text()
    sect = raw.split("## Lịch sử hợp tác")[1].split("## ")[0]
    assert "Ký hợp đồng thuê" in sect and "Gia hạn" in sect
    no_ver = write("update_person_note", person="NG-LANBB", section="Ghi chú", text="x", mode="replace")
    assert no_ver["ok"] is False
    rep = write("update_person_note", person="NG-LANBB", section="Ghi chú", text="Chỉ dòng này", mode="replace",
                version=b["version"])
    assert rep["ok"]
    raw = (ctx.vault.root / "01-People/ng-0f0e0d0c0b0a.md").read_text()
    assert raw.split("## Ghi chú")[1].strip() == "Chỉ dòng này" and "Gia hạn" in raw
    assert write("update_person_note", person="Người Lạ", section="Ghi chú", text="x")["ok"] is False


def test_write_rejected_without_alias_table(ctx, write):
    ctx.aliases = FakeAliases(None)
    assert write("append_inbox", text="x")["ok"] is False
    assert not list((ctx.vault.root / "00-Inbox").glob("2*.md"))
