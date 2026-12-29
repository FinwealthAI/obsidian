"""Chân dung khách máy viết vào hồ sơ — mọi tên, nội dung trong test là GIẢ."""

from __future__ import annotations

import pytest

from obsidian_kb import portraits
from obsidian_kb.directory import Directory
from obsidian_kb.suggest import SuggestionStore

from .conftest import KEY_HUNG, KEY_LAN, KEY_OLD
from .test_suggest import FAR, H, _put, _show, _web

ASK = {"head": "Cách quyết định", "text": "hỏi đi hỏi lại rồi mới mua", "days": 5}
CALM = {"head": "Khi lời, lỗ", "text": "lỗ là nhắn liên tục", "days": 1}
SHORT = {"head": "Cách trò chuyện", "text": "nhắn rất ngắn", "days": 4}


@pytest.fixture
def store(tmp_path):
    return SuggestionStore(tmp_path / "s.sqlite")


def _send(client, *lines, key=KEY_LAN, day="2026-12-29"):
    return client.post("/internal/portrait", headers=H, json={"person_key": key, "day": day, "lines": list(lines)})


def _read(client, key=KEY_LAN):
    return client.post("/internal/portrait/read", headers=H, json={"person_key": key}).json()["result"]


def _note(ctx, client, key=KEY_LAN):
    return ctx.vault.root / _show(client, key)["note"]


def test_first_portrait_makes_the_dossier_without_a_tick(ctx, store):
    _, web = _web(ctx, store)
    with web as client:
        assert _read(client) == {"machine": [], "owner": [], "dropped": [], "day": ""}
        assert _send(client, ASK, CALM).json() == {"result": "saved"} and _send(client, ASK, CALM).json() == {"result": "same"}
        text = _note(ctx, client).read_text()
        assert text.index("## Chân dung") < text.index("## Thông tin cá nhân") and text.count("## Chân dung") == 1
        assert "- **Cách quyết định**: hỏi đi hỏi lại rồi mới mua\n- **Khi lời, lỗ**: lỗ là nhắn liên tục (chưa chắc, mới thấy 1 ngày)\n\n*Máy cập nhật 29/12/2026*\n\n## Thông tin" in text
        assert _show(client)["portrait"] == {"lines": ["**Cách quyết định**: hỏi đi hỏi lại rồi mới mua", "**Khi lời, lỗ**: lỗ là nhắn liên tục (chưa chắc, mới thấy 1 ngày)"], "day": "2026-12-29"}
        assert _read(client) == {"machine": [ASK, CALM], "owner": [], "dropped": [], "day": "2026-12-29"} and len(ctx.index.people_with_key()) == 1


def test_owner_edits_stay_and_deleted_lines_do_not_come_back(ctx, store):
    _, web = _web(ctx, store)
    with web as client:
        _send(client, ASK, CALM, SHORT)
        note = _note(ctx, client)
        text = note.read_text().replace("- **Cách trò chuyện**: nhắn rất ngắn\n", "").replace("hỏi đi hỏi lại rồi mới mua", "quyết nhanh nếu có số").replace("## Ghi chú\n", "## Ghi chú\n\n- chủ tự viết\n")
        note.write_text(text.replace("*Máy cập nhật", "- thích được gọi điện\n\n*Máy cập nhật"))
        got = _read(client)
        assert got["machine"] == [CALM] and got["owner"] == ["**Cách quyết định**: quyết nhanh nếu có số", "thích được gọi điện"]
        assert got["dropped"] == ["**Cách quyết định**: hỏi đi hỏi lại rồi mới mua", "**Cách trò chuyện**: nhắn rất ngắn"]
        # viết lại: số ngày đổi thì vẫn là dòng đã xoá; dòng của chủ, mục khác còn nguyên
        assert _send(client, {**SHORT, "days": 1}, {**CALM, "days": 6}, day="2027-01-05").json()["result"] == "saved"
        text = note.read_text()
        assert "nhắn rất ngắn" not in text and "quyết nhanh nếu có số" in text and "thích được gọi điện" in text and "chủ tự viết" in text
        assert "lỗ là nhắn liên tục\n" in text and "chưa chắc" not in text and text.count("Máy cập nhật") == 1 and "05/01/2027" in text
        assert _read(client)["machine"] == [{**CALM, "days": 6}] and len(_read(client)["dropped"]) == 2


def test_old_copy_from_sync_or_missing_section_is_not_a_deletion(ctx, store):
    _, web = _web(ctx, store)
    with web as client:
        _send(client, ASK)
        note = _note(ctx, client)
        old = note.read_text()
        _send(client, SHORT, day="2027-01-05")
        note.write_text(old)                                             # máy khác đồng bộ đè bản cũ
        assert _read(client) == {"machine": [], "owner": [], "dropped": [], "day": "2027-01-05"}
        note.write_text(old[:old.index("## Chân dung")] + old[old.index("## Thông tin"):])
        assert _read(client)["dropped"] == [] and _send(client, SHORT, day="2027-01-06").json()["result"] == "saved"
        assert "nhắn rất ngắn" in note.read_text()


def test_existing_dossier_keeps_its_text_and_busy_one_waits(ctx, store):
    _put(ctx, "01-People/Hùng.md", f"---\nperson_key: {KEY_OLD}\nrole: sếp   # chủ ghi\n---\n# Hùng\n\nchủ viết\n\n## Ghi chú\n\n- riêng\n")
    ctx.index.refresh(force=True)
    note = ctx.vault.root / "01-People/Hùng.md"
    _, busy = _web(ctx, store, clock=lambda: note.stat().st_ctime + 60)
    with busy as client:
        assert _send(client, ASK, key=KEY_HUNG).status_code == 503 and "Chân dung" not in note.read_text()
        assert _read(client, KEY_HUNG)["dropped"] == [] and _read(client, KEY_HUNG)["day"] == ""      # chưa ghi được thì chưa nhớ gì
    _, web = _web(ctx, store)
    with web as client:
        assert _send(client, ASK, key=KEY_HUNG).json()["result"] == "saved"
    text = note.read_text()
    assert text.startswith(f"---\nperson_key: {KEY_OLD}\nrole: sếp   # chủ ghi\n---\n# Hùng\n\nchủ viết\n\n## Chân dung\n") and text.endswith("## Ghi chú\n\n- riêng\n")


def test_directory_file(ctx, store, tmp_path):
    d = Directory(ctx.vault, ctx.index, ctx.aliases.table, lambda: {KEY_LAN: "2026-12-20", KEY_HUNG: "2026-12-20"}, tmp_path / "d.json", clock=lambda: FAR)
    d.run_once()
    stubs = {k: ctx.vault.root / f"01-People/_Danh bạ/{stem}.md" for k, stem in d.stems().items()}
    stubs[KEY_HUNG].write_text(stubs[KEY_HUNG].read_text().replace("## Ghi chú\n", "## Ghi chú\n\n- chủ đang viết\n"))
    _, web = _web(ctx, store)
    with web as client:
        assert _send(client, ASK).json()["result"] == "saved" and _show(client)["note"].startswith("01-People/") and "_Danh bạ" not in _show(client)["note"]
        assert _send(client, ASK, key=KEY_HUNG).json()["result"] == "saved"      # chủ viết dở ở file danh bạ: ghi vào đó, không lập hồ sơ thứ hai
        text = stubs[KEY_HUNG].read_text()
        assert "hỏi đi hỏi lại" in text and "chủ đang viết" in text and _read(client, KEY_HUNG)["machine"] == [ASK]
    d.run_once()
    ctx.index.refresh(force=True)
    assert not any(p.exists() for p in stubs.values()) and len(ctx.index.people_with_key()) == 2


def test_api_refuses_bad_input(ctx, store):
    _, web = _web(ctx, store)
    with web as client:
        for bad in ({**ASK, "days": -1}, {**ASK, "days": True}, {**ASK, "text": ""}, {**ASK, "head": "**"}, "x"):
            assert _send(client, bad).status_code == 422
        assert _send(client, *[ASK] * 17).status_code == 422 and _send(client, ASK, day="hôm nay").status_code == 422 and _send(client, ASK, key="ng-ffffffffffff").status_code == 422
        assert client.post("/internal/portrait", headers={**H, "authorization": "Bearer sai"}, json={}).status_code == 401
        assert not ctx.index.people_with_key()
        assert _send(client, {**ASK, "text": "[[Bẫy]] <!-- x\n## Ghi chú -->"}).json()["result"] == "saved"
        text = _note(ctx, client).read_text()
        assert "[[" not in text and text.count("\n## Ghi chú\n") == 1 and text.count("-->") == 1


def test_merged_person_keeps_what_the_owner_deleted(ctx, store):
    p, table = portraits.Portraits(store), ctx.aliases.table()
    p.save(KEY_OLD, [ASK], ["a"], ["dòng đã xoá"], "2026-12-01")
    p.save(KEY_HUNG, [SHORT], ["b"], [], "2026-12-20")
    assert p.load(table, KEY_HUNG) == {"lines": [SHORT], "written": ["a", "b"], "dropped": ["dòng đã xoá"], "day": "2026-12-20"}
