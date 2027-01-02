from __future__ import annotations

import json
import os
import subprocess
import unicodedata
from pathlib import Path

import pytest

from obsidian_kb import name_rule
from obsidian_kb.aliases import AliasTable, AliasUnavailable, SharedAliases
from obsidian_kb.index import fold
from obsidian_kb.masking import Masker
from obsidian_kb.vault import Conflict, VaultError
from tests.conftest import KEY_HUNG, KEY_OLD, TABLE


@pytest.fixture
def m():
    return Masker(AliasTable.parse(TABLE))


def test_mask_names_keys_links_contacts(m):
    text = (f"Họp với Trần Văn Hùng ([[{KEY_HUNG}|anh Hùng Mẫu]]), mã {KEY_OLD}, mã lạ ng-abcdefabcdef. "
            "Gọi 0912.345.678 hoặc 0987654321, mail hung.mau@example.com, x@y.vn. "
            "CCCD 012345678901, STK: 1903 4567 8901, ngày sinh 12/05/1990. Giá 12.000.000.000 đồng. Ông Bảy lạ.")
    out = m.mask(text)
    assert "Hùng" not in out and "ng-" not in out and "Trần" not in out
    assert out.count("NG-HUNGA") == 5            # tên, nhãn link, mã cũ đã gộp, SĐT trong bảng, email trong bảng
    assert "[mã người]" in out and "[SĐT]" in out and "[EMAIL]" in out
    assert "[SỐ GIẤY TỜ]" in out and "[SỐ TÀI KHOẢN]" in out and "[NGÀY SINH]" in out and "1990" not in out
    assert "12.000.000.000" in out              # số tiền không thành SĐT
    assert "Ông Bảy lạ" in out                  # tên ngoài bảng đi nguyên văn (quyết định của chủ)


def test_mask_nfd_input(m):
    assert m.mask(unicodedata.normalize("NFD", "gặp Nguyễn Thị Lan")) == "gặp NG-LANBB"


def test_unmask_aliases_previous_and_links(m):
    assert m.unmask("NG-HUNGA và KH-H, ng-hunga, NG-LANBB") == "anh Hùng Mẫu và anh Hùng Mẫu, anh Hùng Mẫu, chị Lan"
    links = {KEY_HUNG: KEY_HUNG}
    assert m.unmask("gặp NG-HUNGA", links.get) == f"gặp [[{KEY_HUNG}|anh Hùng Mẫu]]"
    assert m.mask(m.unmask("gặp NG-HUNGA", links.get)) == "gặp NG-HUNGA"   # đi một vòng giữ nguyên


def test_fold_keeps_length():
    s = "Đặng Thị Ánh Tuyết — quy trình"
    assert len(fold(s)) == len(s) and fold(s).startswith("dang thi anh tuyet")


def test_shared_aliases_fail_closed_then_cache(tmp_path):
    cache = tmp_path / "c.json"

    def down(*_a, **_k):
        raise OSError("tắt")

    sa = SharedAliases("http://x", "t" * 32, cache, opener=down)
    with pytest.raises(AliasUnavailable):
        sa.table()                               # chưa từng có bảng, không bản sao → chặn
    cache.write_text('{"entries": [{"key": "ng-a1b2c3d4e5f6", "alias": "NG-A", "names": ["Tên Giả"]}]}')
    sa2 = SharedAliases("http://x", "t" * 32, cache, opener=down)
    assert sa2.table().entries[0].alias == "NG-A"


def test_shared_aliases_writes_cache_600(tmp_path):
    import io
    import json

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    cache = tmp_path / "c.json"
    sa = SharedAliases("http://x", "t" * 32, cache, opener=lambda *a, **k: Resp(json.dumps(TABLE).encode()))
    assert len(sa.table().entries) == 2
    assert oct(cache.stat().st_mode & 0o777) == "0o600"


@pytest.mark.parametrize("bad", ["../x.md", "/etc/passwd", ".obsidian/app.json", "02-Meetings/.x.md",
                                 "02-Meetings/a.txt", "khac/a.md", "02-Meetings/../../a.md", "02-Meetings\\a.md", ""])
def test_vault_rejects_bad_paths(ctx, bad):
    with pytest.raises(VaultError):
        ctx.vault.path(bad)


def test_vault_rejects_symlink(ctx, tmp_path):
    outside = tmp_path / "ngoai"
    outside.mkdir()
    (outside / "bi-mat.md").write_text("bí mật")
    os.symlink(outside, ctx.vault.root / "02-Meetings" / "lien-ket")
    with pytest.raises(VaultError):
        ctx.vault.read("02-Meetings/lien-ket/bi-mat.md")
    assert all("lien-ket" not in rel for rel, _ in ctx.vault.iter_notes())


def test_vault_edit_version_conflict_and_git(ctx):
    rel, v1 = ctx.vault.edit("03-Policies/A.md", lambda cur: "một\n", create_only=True, message="t")
    with pytest.raises(Conflict):
        ctx.vault.edit("03-Policies/A.md", lambda cur: "x", create_only=True)
    (ctx.vault.root / "03-Policies/A.md").write_text("chủ sửa trên iPhone\n")       # đổi sau lần đọc
    with pytest.raises(Conflict):
        ctx.vault.edit("03-Policies/A.md", lambda cur: "đè", expect_version=v1, require_version=True)
    assert (ctx.vault.root / "03-Policies/A.md").read_text() == "chủ sửa trên iPhone\n"
    log = subprocess.run(["git", "--git-dir", str(ctx.vault.git_dir), "log", "--oneline"], capture_output=True,
                         text=True).stdout
    assert log.count("\n") == 1                  # một commit cho lần ghi qua MCP
    assert not [p for p in (ctx.vault.root / "03-Policies").iterdir() if p.name.endswith(".tmp")]


def test_vault_nfd_filename_from_iphone(ctx):
    nfd = unicodedata.normalize("NFD", "Quy trình hoàn ứng.md")
    (ctx.vault.root / "03-Policies" / nfd).write_text("# Q\n")
    text, _ = ctx.vault.read("03-Policies/Quy trình hoàn ứng.md")
    assert text == "# Q\n"


def test_mask_value_sensitive_keys_and_numbers(m):
    from datetime import date
    fm = {"stk": 1234567890, "Số tài khoản": "0123-456", "ngay_sinh": date(1990, 1, 2), "Ngày sinh": "02/01/1990",
          "CCCD": "001090012345", "sđt": "0912 345 678", "phone": "0999888777", "Email": "la@example.org",
          "ghi_chu": 123456789012, "so_luong": 12, "type": "họp", "done": True}
    out = m.mask_value(fm)
    assert out["stk"] == out["Số tài khoản"] == "[SỐ TÀI KHOẢN]"
    assert out["ngay_sinh"] == out["Ngày sinh"] == "[NGÀY SINH]" and out["CCCD"] == "[SỐ GIẤY TỜ]"
    assert out["sđt"] == "NG-HUNGA" and out["phone"] == "[SĐT]" and out["Email"] == "[EMAIL]"
    assert "123456789012" not in str(out["ghi_chu"])            # số 12 chữ số viết liền (YAML ra int) vẫn bị che
    assert out["so_luong"] == 12 and out["type"] == "họp" and out["done"] is True
    assert m.mask_value({"liên hệ": [{"phone": "0999888777"}]}) == {"liên hệ": [{"phone": "[SĐT]"}]}


def test_split_frontmatter_crlf_and_empty():
    from obsidian_kb.vault import split_frontmatter
    assert split_frontmatter("---\r\ntype: họp\r\n---\r\n# A\r\n") == ({"type": "họp"}, "# A\r\n")
    assert split_frontmatter("---\n---\n# B\n") == ({}, "# B\n")
    assert split_frontmatter("---\nx: 1\n---") == ({"x": 1}, "")
    assert split_frontmatter("# không có\n---\nx: 1\n") == ({}, "# không có\n---\nx: 1\n")


def test_shared_aliases_retries_soon_when_never_loaded(tmp_path):
    now = [0.0]
    calls = []

    def down(*_a, **_k):
        calls.append(now[0])
        raise OSError("tắt")

    sa = SharedAliases("http://x", "t" * 32, tmp_path / "c.json", ttl_s=300, clock=lambda: now[0], opener=down)
    for t in (0, 1, 6, 12):
        now[0] = t
        with pytest.raises(AliasUnavailable):
            sa.table()
    assert calls == [0, 6, 12]                    # chưa có bảng: thử lại sau 5 giây, không đợi hết 300 giây


def test_create_never_leaves_empty_or_tmp_file(ctx, monkeypatch):
    import obsidian_kb.vault as vmod
    (ctx.vault.root / "03-Policies/B.md").write_text("có sẵn\n")
    with pytest.raises(Conflict):
        ctx.vault.edit("03-Policies/B.md", lambda cur: "mới\n", create_only=True)
    assert (ctx.vault.root / "03-Policies/B.md").read_text() == "có sẵn\n"

    def boom(*_a, **_k):
        raise OSError("đầy đĩa")
    monkeypatch.setattr(vmod.os, "fsync", boom)
    with pytest.raises(OSError):
        ctx.vault.edit("03-Policies/C.md", lambda cur: "mới\n", create_only=True)
    assert sorted(p.name for p in (ctx.vault.root / "03-Policies").iterdir()) == [".keep", "B.md"]


def test_mask_more_pii_forms(m):
    t = m.mask("CCCD 001 090 012 345, CMND: 123456789, hộ chiếu C1234567, số TK 0123456789, TK: 1903 1234 5678")
    assert t.count("[SỐ GIẤY TỜ]") == 3 and t.count("[SỐ TÀI KHOẢN]") == 2
    assert not any(d in t for d in ("012 345", "123456789", "1234567", "0123456789", "5678"))
    assert m.mask("Họp 2 tiếng, TK 2026, giá 12.000.000 đồng") == "Họp 2 tiếng, TK 2026, giá 12.000.000 đồng"


@pytest.mark.parametrize("text, want", [
    ("gọi (+84) 912 345 678 nhé", "gọi NG-HUNGA nhé"), ("(+84)912345678", "NG-HUNGA"), ("(0912) 345 678", "NG-HUNGA"),
    ("(028) 3812 3456", "[SĐT]"), ("(028)-3812 3456", "[SĐT]"), ("(028) - 38123456", "[SĐT]"), ("tổng đài (84) 28 3812 3456.", "tổng đài [SĐT]."),
    ("giá 12.000.000.000 đồng", "giá 12.000.000.000 đồng"), ("(2026) 12 khách", "(2026) 12 khách"), ("mục (01) 250.000 đồng", "mục (01) 250.000 đồng")])
def test_phone_with_area_code_in_parentheses(m, text, want):
    """Cùng các dạng với comm-radar, alias-guard và paperless: sửa một bên thì sửa cả bốn."""
    assert m.mask(text) == want


def test_mask_unaccented_full_name_only(m):
    assert m.mask("Gặp Tran Van Hung và tran van hung") == "Gặp NG-HUNGA và NG-HUNGA"
    assert m.mask("Hung thịnh, lan toả") == "Hung thịnh, lan toả"          # một chữ không dấu: không đoán


def test_mask_value_nested_sensitive(m):
    out = m.mask_value({"stk": {"ngan_hang": "VCB", "so": "12345678"}, "giấy tờ": ["001090012345"],
                        "liên hệ": {"sđt": ["0912 345 678"]}})
    assert out["stk"] == "[SỐ TÀI KHOẢN]" and out["giấy tờ"] == "[SỐ GIẤY TỜ]"
    assert out["liên hệ"] == {"sđt": ["NG-HUNGA"]}


def test_lock_busy_reports_quickly(ctx):
    import fcntl
    import time

    import obsidian_kb.vault as vmod
    assert vmod.LOCK_TIMEOUT_S < 20                     # ngắn hơn requestTimeoutMs của central-brain
    ctx.vault.lock_file.parent.mkdir(parents=True, exist_ok=True)
    holder = os.open(ctx.vault.lock_file, os.O_RDWR | os.O_CREAT, 0o600)   # như snapshot.sh / backup.sh đang giữ
    try:
        fcntl.flock(holder, fcntl.LOCK_EX)
        t0 = time.monotonic()
        with pytest.raises(VaultError, match="bận"):
            with ctx.vault.locked(timeout_s=0.3):
                pass
        assert time.monotonic() - t0 < 2
    finally:
        os.close(holder)


def test_sync_conflict_copies_hidden(ctx):
    for name in ("A.md", "A.sync-conflict-20261221-1.md", "B.conflict.md"):
        (ctx.vault.root / "03-Policies" / name).write_text("# x\n")
    assert sorted(rel for rel, _ in ctx.vault.iter_notes() if rel.startswith("03-")) == ["03-Policies/A.md"]


def test_edit_non_utf8_is_clean_error(ctx):
    (ctx.vault.root / "03-Policies/Hỏng.md").write_bytes(b"# x\n\xff\xfe\n")
    with pytest.raises(VaultError, match="UTF-8"):
        ctx.vault.edit("03-Policies/Hỏng.md", lambda cur: "y")


def test_git_failure_after_write_still_ok(ctx):
    (ctx.vault.git_dir / "index.lock").write_text("")   # git kẹt
    rel, _ = ctx.vault.edit("03-Policies/G.md", lambda cur: "mới\n", create_only=True, message="t")
    assert (ctx.vault.root / "03-Policies/G.md").read_text() == "mới\n"


def test_backup_status(tmp_path):
    import json
    import time

    from obsidian_kb.server import backup_status
    assert backup_status(None)["configured"] is False
    bk = tmp_path / "bk"
    assert backup_status(bk) == {"configured": True, "age_h": None, "remote": False, "remote_age_h": None}
    bk.mkdir()
    f = bk / "obsidian-kb-20261221-024000.tar.age"
    f.write_bytes(b"x")
    now = time.time()
    os.utime(f, (now - 7200, now - 7200))
    (bk / ".obsidian-kb-status.json").write_text(json.dumps(
        {"local_ok_at": "2026-12-21T02:40:00+07:00", "remote": True, "remote_ok_at": "2026-12-21T02:40:05+07:00"}))
    st = backup_status(bk, now)
    assert st["age_h"] == 2.0 and st["remote"] is True and st["remote_age_h"] is not None
    (bk / ".obsidian-kb-status.json").write_text("{hỏng")
    assert backup_status(bk, now)["remote"] is False


def test_one_name_rule_shared_with_the_other_projects():
    """Cùng ca kiểm với comm-radar và central-brain (alias_cases.json); name_rule.py là bản chép y hệt của comm-radar."""
    shared = json.loads((Path(__file__).parent / "alias_cases.json").read_text(encoding="utf-8"))
    m = Masker(AliasTable.parse({"entries": shared["entries"]}))
    for raw, expected in shared["cases"]:
        assert m.mask(raw) == expected
    assert name_rule.WORD_PHRASES == set(shared["word_phrases"]) and name_rule.PLAIN_PHRASES == set(shared["plain_phrases"])
    assert name_rule.COMMON_WORDS == set(shared["common_words"])


def test_everyday_words_are_not_people():
    m = Masker(AliasTable.parse({"entries": [
        {"alias": "NG-TAIIA", "names": ["Tài"]}, {"alias": "NG-NGOAI", "names": ["Ông Ngoại"]}, {"alias": "NG-THANH", "names": ["Lê Thị Tư"], "display": "Cô Tư", "previous_aliases": ["Thanh", "tư", "KH-T1"]}]}))
    assert m.mask("Tài liệu nằm ngoài tủ, tài khoản ngoại tệ") == "Tài liệu nằm ngoài tủ, tài khoản ngoại tệ"
    assert m.mask("Tài gửi rồi, anh tài và ông ngoại đã nhận") == "NG-TAIIA gửi rồi, anh NG-TAIIA và NG-NGOAI đã nhận"
    # liên kết tới hồ sơ: đích đã chỉ rõ là ai
    m = Masker(AliasTable.parse({"entries": [{"key": KEY_HUNG, "alias": "NG-THANH", "names": ["Cô Thanh", "Lê Thị Tư"], "display": "Cô Tư", "previous_aliases": ["Thanh", "tư", "KH-T1"]}]}))
    assert m.mask(f"gặp [[01-People/{KEY_HUNG}|Thanh]], [[Cô Thanh|Thanh]] và [[Biểu phí|phí Thanh toán]]") == "gặp NG-THANH, NG-THANH và phí Thanh toán"
    assert m.unmask("Nguyễn Thanh Hải gặp Thanh") == "Nguyễn Thanh Hải gặp Cô Tư"
    # ghi vào vault: bí danh cũ trùng chữ thường không được biến chữ thường thành tên người
    assert m.unmask("Thanh toán tư vấn, thanh lý, Thanh đã nhận, ng-thanh và kh-t1") == "Thanh toán tư vấn, thanh lý, Cô Tư đã nhận, Cô Tư và Cô Tư"
