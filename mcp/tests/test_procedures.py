"""Tra quy trình trong 03-Policies, và che thêm số, địa chỉ — mọi nội dung là GIẢ."""

from __future__ import annotations

import dataclasses

import pytest
from starlette.testclient import TestClient

from obsidian_kb import procedures
from obsidian_kb.aliases import AliasTable
from obsidian_kb.gaps import GapStore
from obsidian_kb.masking import Masker
from obsidian_kb.server import Ctx, create_app
from obsidian_kb.suggest import SuggestionStore

from .conftest import KEY_HUNG, TABLE


def _write(ctx, rel: str, text: str) -> None:
    (ctx.vault.root / rel).write_text(text, encoding="utf-8")


@pytest.fixture
def seeded(ctx):
    _write(ctx, "03-Policies/Chuyển khoản chứng khoán.md", "---\nstatus: active\nupdated: 2026-12-01\n---\n# Chuyển khoản chứng khoán ra công ty khác\n\n"
           "Khách nộp phiếu tại quầy, địa chỉ: 12 Lê Lợi, quận 1. Phí 0,5 đồng một cổ phiếu, tối đa 500.000 đồng. Hỏi anh Hùng Mẫu, STK 123456789012.\n\n"
           "## Lịch sử thay đổi\n\n- BIMAT bản cũ\n")
    _write(ctx, "03-Policies/Ứng trước tiền bán.md", "---\nstatus: active\n---\n# Ứng trước tiền bán\n\nTiền về sau hai ngày. Muốn dùng ngay thì vào mục Tiền, chọn Ứng trước.\n")
    _write(ctx, "03-Policies/Hoàn ứng công tác.md", "# Hoàn ứng công tác phí\n\nNộp hoá đơn cho kế toán trong 7 ngày.\n")
    _write(ctx, "03-Policies/Ứng trước cũ.md", "---\nstatus: deprecated\n---\n# Ứng trước tiền bán bản cũ\n\nBIMAT gọi tổng đài để ứng trước tiền bán.\n")
    _write(ctx, "02-Meetings/2026-12-01 Ứng trước.md", "# Họp về ứng trước tiền bán\n\nBIMAT nội bộ\n")
    return ctx


def _titles(ctx, *asked):
    return [n["title"] for n in procedures.find(ctx.index, ctx.masker(), list(asked))]


def test_finds_by_meaningful_words_not_every_word(seeded):
    assert _titles(seeded, "Bán xong bao lâu thì dùng được tiền, có ứng trước được không?", "ứng trước")[0] == "Ứng trước tiền bán"
    assert _titles(seeded, "Muốn chuyển cổ phiếu sang công ty chứng khoán khác thì phí thế nào?", "chuyển khoản chứng khoán", "phí")[0].startswith("Chuyển khoản")
    assert _titles(seeded, "Cuối tuần này đi ăn không?") == [] and _titles(seeded, "") == []


def test_only_live_policies_masked_but_office_address_kept(seeded):
    out = str(procedures.find(seeded.index, seeded.masker(), ["ứng trước tiền bán", "chuyển khoản chứng khoán"]))
    assert "BIMAT" not in out and "Hùng" not in out and "123456789012" not in out      # bản cũ, lịch sử sửa, thư mục khác, tên, số tài khoản
    assert "12 Lê Lợi" in out and "0,5 đồng" in out


def test_long_note_keeps_the_relevant_steps(ctx):
    filler = "\n\n".join(f"## Mục {i}\n\nNội dung chung số {i} " + "chữ đệm " * 60 for i in range(20))
    _write(ctx, "03-Policies/Sổ tay.md", f"# Sổ tay giao dịch\n\n{filler}\n\n## Đổi mã PIN\n\nVào mục Bảo mật.\n\nNhập mã cũ rồi mã mới.\n")
    text = procedures.find(ctx.index, ctx.masker(), ["đổi mã PIN thế nào"])[0]["text"]
    assert len(text) <= procedures.TOTAL and "## Đổi mã PIN" in text and "Vào mục Bảo mật" in text and "mã cũ" in text


def test_assistant_search_falls_back_and_counts_a_miss_once(seeded, read):
    seeded.gaps = GapStore(":memory:")
    out = read("search_notes", query="khách cần ứng trước gấp trong hôm nay", folder="03-Policies")
    assert out["notes"][0]["title"] == "Ứng trước tiền bán" and "gần nhất" in out["hint"]
    assert not seeded.gaps.recent(seeded.today(), 30, 1)
    assert read("search_notes", query="gia hạn thuê xe", folder="03-Policies")["count"] == 0
    assert seeded.gaps.recent(seeded.today(), 30, 1)[0]["topic"] == "gia hạn thuê xe"
    assert read("search_notes", query="khách cần ứng trước gấp trong hôm nay")["count"] == 0          # thư mục khác giữ cách tìm cũ


def test_endpoint(seeded, tmp_path):
    s = dataclasses.replace(seeded.settings, internal_token="i" * 32)
    app = create_app(Ctx(s, seeded.vault, seeded.index, seeded.aliases, store=SuggestionStore(tmp_path / "s.sqlite")))
    with TestClient(app, base_url="http://127.0.0.1:8750") as c:
        def post(body, token="i" * 32):
            return c.post("/internal/procedures", json=body, headers={"authorization": f"Bearer {token}"})
        assert post({"question": "x"}, "sai").status_code == 401
        assert post({"keywords": ["phí"]}).status_code == 400 and post({"question": 5}).status_code == 400 and post({"question": " "}).status_code == 400
        got = post({"question": "Ứng trước tiền bán thế nào?", "keywords": ["ứng trước"]}).json()["notes"]
        assert got[0]["title"] == "Ứng trước tiền bán" and "mục Tiền" in got[0]["text"]
        assert post({"question": "Hôm nay trời đẹp"}).json() == {"notes": []}


def test_masks_bare_account_birth_and_address():
    m = Masker(AliasTable.parse(TABLE))
    out = m.mask("Chuyển vào 19034567891011. TK 068C123456. Sinh ngày 12 tháng 5 năm 1990.\nNhà ở 12/5 Nguyễn Trãi, phường 3, quận 5 nhé\n"
                 "Địa chỉ: 8 Trần Phú, Hà Nội\nTrần Vân Hùng gọi. Thẻ 4111 1111 1111 1111")
    for lost in ("1903", "068C", "1990", "Nguyễn Trãi", "Trần Phú", "Vân Hùng", "4111"):
        assert lost not in out
    kept = "Vốn 1500000000, doanh thu 12.345.678.901 đồng, phát sinh 12/05/2026, các năm 2024 2025 2026, gặp 3 người ở quận 1"
    assert m.mask(kept) == kept


def test_overwrite_with_a_masked_label_is_refused(ctx, read, write):
    _write(ctx, "01-People/anh Hùng Mẫu.md", f"---\nperson_key: {KEY_HUNG}\n---\n# anh Hùng Mẫu\n\n## Ghi chú\n\nNhà ở số 8 Trần Phú, phường 1, quận 5\n")
    seen = read("get_person_dossier", person="NG-HUNGA", full=True)
    version = seen["people_notes"][0]["version"]
    assert "Trần Phú" not in str(seen)
    out = write("update_person_note", person="NG-HUNGA", section="Ghi chú", text="Nhà ở [ĐỊA CHỈ]\nThích cà phê", mode="replace", version=version)
    assert not out["ok"] and "[ĐỊA CHỈ]" in out["error"] and "Trần Phú" in (ctx.vault.root / "01-People/anh Hùng Mẫu.md").read_text()
    assert write("update_person_note", person="NG-HUNGA", section="Ghi chú", text="Thích cà phê")["ok"]
    _write(ctx, "03-Policies/Hỏi đáp.md", "# Hỏi đáp\n\nGọi 0901 234 567\n")
    note = read("read_note", path="03-Policies/Hỏi đáp.md")
    out = write("upsert_policy", title="Hỏi đáp", content="Gọi [SĐT] giờ hành chính", change_note="rõ giờ", version=note["version"])
    assert not out["ok"] and "0901" in (ctx.vault.root / "03-Policies/Hỏi đáp.md").read_text()
