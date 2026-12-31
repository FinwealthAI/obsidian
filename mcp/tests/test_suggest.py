"""Gợi ý hồ sơ người — mọi tên, mã, nội dung trong test là GIẢ."""

from __future__ import annotations

import dataclasses
import os

import pytest
from starlette.testclient import TestClient

from obsidian_kb.aliases import AliasTable
from obsidian_kb.directory import Directory
from obsidian_kb.server import Ctx, create_app
from obsidian_kb.suggest import (REVIEW, Invalid, Reviewer, SuggestionStore, accept, apply_items, clean_day,
                                 clean_value)
from obsidian_kb.vault import split_frontmatter

from .conftest import KEY_HUNG, KEY_LAN, KEY_OLD, TABLE

T = AliasTable.parse(TABLE)
FAR = 1e12          # đồng hồ giả: mọi file đã "đứng yên"


def _put(ctx, rel, text, age_s=4000):
    p = ctx.vault.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    t = 1_000_000.0 - age_s
    os.utime(p, (t, t))


@pytest.fixture
def store(tmp_path):
    return SuggestionStore(tmp_path / "s.sqlite")


@pytest.fixture
def people(ctx):
    _put(ctx, "01-People/Hùng.md", f"---\nperson_key: {KEY_OLD}\nrole: sếp\n---\n# Hùng\n\n## Thông tin cá nhân\n\n"
         "## Phong cách làm việc\n\n- thích số liệu\n\n## Ghi chú\n")
    ctx.index.refresh(force=True)
    return ctx


def test_clean_value_and_day():
    assert clean_value("  chơi\n golf\t ") == "chơi golf"
    for bad in ("[[Link]]", "a --- b", "x ^g12", "- [x] lừa", "# tiêu đề", "a" * 201, "<!-- x -->", "a\\b"):
        with pytest.raises(Invalid):
            clean_value(bad)
    assert clean_day("05-12") == "12/05" and clean_day("1990-05-12") == "12/05/1990"
    for bad in ("12/05", "13-40", "2300-01-01", ""):
        with pytest.raises(Invalid):
            clean_day(bad)


def test_store_dedup_rejected_and_limits(store):
    assert store.add(KEY_LAN, "interest", "Golf") == "new"
    assert store.add(KEY_LAN, "interest", "gôlf ") == "seen"          # chuẩn hoá: bỏ dấu, hoa thường
    sid = store.by_state("pending")[0]["id"]
    assert store.by_state("pending")[0]["hits"] == 2
    store.mark([sid], "rejected", only_from=("pending",))
    assert store.add(KEY_LAN, "interest", "golf") == "rejected"      # chủ đã bỏ: không hiện lại
    for i in range(20):
        store.add(KEY_HUNG, "note", f"ý {i}")
    assert store.add(KEY_HUNG, "note", "thêm") == "full"
    assert store.counts() == {"pending": 20, "approved": 0, "applied": 0, "rejected": 1}


def test_accept_validates_and_follows_merged_key(people, store):
    items = [
        {"person_key": KEY_HUNG, "kind": "interest", "value": "tennis"},
        {"person_key": KEY_LAN, "kind": "interest", "value": "x"},                 # chưa có hồ sơ
        {"person_key": "ng-xyz", "kind": "interest", "value": "x"},
        {"person_key": KEY_HUNG, "kind": "hack", "value": "x"},
        {"person_key": KEY_HUNG, "kind": "family", "value": "[[Bẫy]]"},
        {"person_key": KEY_HUNG, "kind": "birthday", "value": "", "date": "05-12"},
        {"person_key": KEY_HUNG, "kind": "anniversary", "value": "ngày cưới", "date": "bad"},
        "rác",
    ]
    assert accept(store, people.index, T, items) == ["new", "not_followed", "invalid", "invalid", "invalid", "new",
                                                      "invalid", "invalid"]
    # hồ sơ (mang mã cũ đã gộp) lưu dưới mã hiện tại
    assert {r["person_key"] for r in store.by_state("pending")} == {KEY_HUNG}
    with pytest.raises(Invalid):
        accept(store, people.index, T, [{}] * 51)


def test_accept_skips_birthday_when_owner_wrote_one(ctx, store):
    _put(ctx, "01-People/Lan.md", f"---\nperson_key: {KEY_LAN}\nbirthday: 01/02\n---\n# Lan\n")
    ctx.index.refresh(force=True)
    assert accept(store, ctx.index, T, [{"person_key": KEY_LAN, "kind": "birthday", "value": "", "date": "05-12"}]) \
        == ["seen"]


def test_apply_items_sections_and_dates(store):
    for kind, value, day in (("interest", "tennis", ""), ("style", "trả lời ngắn", ""), ("birthday", "", "12/05"),
                             ("anniversary", "ngày cưới", "20/10/2015")):
        store.add(KEY_HUNG, kind, value, day, state="approved")
    src = "---\nperson_key: x\nrole: sếp\n---\n# Hùng\n\n## Thông tin cá nhân\n\n## Phong cách làm việc\n\n- cũ\n"
    out = apply_items(src, store.by_state("approved"))
    fm, body = split_frontmatter(out)
    assert fm["birthday"] == "12/05" and fm["anniversaries"] == ["20/10: ngày cưới"] and fm["role"] == "sếp"
    assert "## Thông tin cá nhân\n\n- Sở thích: tennis\n" in body
    assert "- cũ\n- trả lời ngắn\n" in body
    # không có ngày → không viết lại frontmatter (giữ nguyên cách chủ viết)
    store2 = [r for r in store.by_state("approved") if r["kind"] == "interest"]
    src2 = "---\nrole:   'sếp'   # ghi chú của chủ\n---\n# H\n"
    assert apply_items(src2, store2).startswith("---\nrole:   'sếp'   # ghi chú của chủ\n---\n")


def test_review_flow_tick_apply_reject(people, store):
    rv = Reviewer(people.vault, people.index, store, lambda: T, clock=lambda: FAR)
    accept(store, people.index, T, [{"person_key": KEY_HUNG, "kind": "interest", "value": "tennis"},
                                    {"person_key": KEY_HUNG, "kind": "work", "value": "kế toán trưởng"}])
    assert rv.run_once()["wrote"] == 1
    review = people.vault.root / REVIEW
    text = review.read_text()
    assert "## [[Hùng]]" in text and "- [ ] Sở thích: tennis ^g1" in text and "- [ ] Công việc: kế toán trưởng ^g2" in text
    # chủ tick trên iPhone: [x] nhận, [-] bỏ
    review.write_text(text.replace("- [ ] Sở thích", "- [x] Sở thích").replace("- [ ] Công việc", "- [-] Công việc"))
    res = rv.run_once()
    assert res == {"approved": 1, "rejected": 1, "applied": 1, "wrote": 1}
    dossier = (people.vault.root / "01-People/Hùng.md").read_text()
    assert "- Sở thích: tennis" in dossier and "kế toán" not in dossier
    assert "Không có gợi ý nào." in review.read_text()
    assert store.counts() == {"pending": 0, "approved": 0, "applied": 1, "rejected": 1}


def test_deleted_line_is_not_rejection_and_busy_dossier_waits(people, store):
    accept(store, people.index, T, [{"person_key": KEY_HUNG, "kind": "interest", "value": "tennis"}])
    rv = Reviewer(people.vault, people.index, store, lambda: T, clock=lambda: FAR)
    rv.run_once()
    review = people.vault.root / REVIEW
    review.write_text("# trống\n")                          # Remotely Save đè bản cũ: mất dòng
    rv.run_once()
    assert store.counts()["pending"] == 1 and "^g1" in review.read_text()
    # tick, nhưng hồ sơ vừa sửa (chưa đứng yên 30 phút) → giữ "approved", hiện "chờ ghi"
    review.write_text(review.read_text().replace("- [ ]", "- [x]"))
    st = (people.vault.root / "01-People/Hùng.md").stat()
    busy = Reviewer(people.vault, people.index, store, lambda: T, clock=lambda: max(st.st_mtime, st.st_ctime) + 60,
                    file_quiet_s=0)
    assert busy.run_once()["applied"] == 0
    assert store.counts()["approved"] == 1 and "chờ ghi vào hồ sơ ^g1" in review.read_text()


def test_review_file_not_rewritten_while_owner_syncing(people, store):
    accept(store, people.index, T, [{"person_key": KEY_HUNG, "kind": "interest", "value": "tennis"}])
    Reviewer(people.vault, people.index, store, lambda: T, clock=lambda: FAR).run_once()
    review = people.vault.root / REVIEW
    review.write_text(review.read_text() + "\nchủ vừa gõ\n")
    st = review.stat()
    rv = Reviewer(people.vault, people.index, store, lambda: T, clock=lambda: max(st.st_mtime, st.st_ctime) + 10)
    assert rv.run_once()["wrote"] == 0 and review.read_text().endswith("chủ vừa gõ\n")
    # write_machine với expect: file đổi sau khi máy đọc → không ghi
    assert people.vault.write_machine(REVIEW, "x", message="m", expect=b"khac") is False


def test_review_area_hidden_from_agent(people, store):
    from obsidian_kb.vault import VaultError
    accept(store, people.index, T, [{"person_key": KEY_HUNG, "kind": "interest", "value": "tennis"}])
    Reviewer(people.vault, people.index, store, lambda: T, clock=lambda: FAR).run_once()
    people.index.refresh(force=True)
    assert REVIEW not in people.index.all_paths()
    with pytest.raises(VaultError):
        people.vault.read(REVIEW)


def _client(ctx, store, token="k" * 32):
    s = dataclasses.replace(ctx.settings, internal_token=token, autolink_interval_s=0)
    c = Ctx(s, ctx.vault, ctx.index, ctx.aliases, None, store, None)
    return TestClient(create_app(c), base_url="http://127.0.0.1:8750")


def test_internal_api_auth_host_and_flow(people, store):
    h = {"host": "127.0.0.1:8750", "authorization": "Bearer " + "k" * 32}
    with _client(people, store) as client:
        assert client.get("/internal/people", headers={**h, "authorization": "Bearer sai"}).status_code == 401
        assert client.get("/internal/people", headers={**h, "authorization": "Bearer " + "r" * 32}).status_code == 401
        assert client.get("/internal/people", headers={**h, "host": "evil:8750"}).status_code == 421
        assert client.get("/internal/people", headers=h).json() == {"people": [KEY_HUNG], "pending": {}}
        r = client.post("/internal/person-suggestions", headers=h,
                        json={"items": [{"person_key": KEY_HUNG, "kind": "preference", "value": "không ăn cay"}]})
        assert r.json() == {"results": ["new"]}
        assert client.get("/internal/people", headers=h).json()["pending"] == {KEY_HUNG: 1}
        assert client.post("/internal/person-suggestions", headers=h, content=b"{").status_code == 400
        assert client.post("/internal/person-suggestions", headers=h, json={"items": "x"}).status_code == 422
        assert client.get("/healthz").json()["people"]["suggestions"]["pending"] == 1
    with _client(people, store, token="") as client:            # chưa đặt token → API tắt
        assert client.get("/internal/people", headers=h).status_code == 404


def test_birthdays_give_only_person_keys(people, store):
    from datetime import date

    from obsidian_kb.dates import birthday_keys
    h = {"host": "127.0.0.1:8750", "authorization": "Bearer " + "k" * 32}
    with _client(people, store) as client:
        assert client.get("/internal/birthdays", headers={**h, "authorization": "Bearer sai"}).status_code == 401
        got = client.get("/internal/birthdays", headers=h)
        assert got.status_code == 200 and set(got.json()) == {"today", "known"}
    rows = [("a", {"birthday": "24/12/1980"}), ("b", {"birthday": "29/02"}), ("c", {"birthday": ""}), ("d", {}), ("", {"birthday": "24/12"})]
    assert birthday_keys(rows, date(2026, 12, 24)) == {"today": ["a"], "known": ["a", "b"]}
    assert birthday_keys(rows, date(2027, 2, 28))["today"] == ["b"]


def test_review_fixes_from_neon(people, store, tmp_path):
    from obsidian_kb.aliases import AliasUnavailable, SharedAliases
    from obsidian_kb.people import append_line, edit_section
    from obsidian_kb.vault import VaultError
    # API nội bộ không gọi mạng: chưa có bảng nào → lỗi ngay, không gọi opener
    def boom(*a, **k):
        raise AssertionError("không được gọi comm-radar")
    sa = SharedAliases("http://x/internal/aliases", "t" * 32, tmp_path / "none.json", opener=boom)
    with pytest.raises(AliasUnavailable):
        sa.cached_table()
    # YAML lỗi → không nhân đôi frontmatter
    store.add(KEY_HUNG, "interest", "tennis", state="approved")
    with pytest.raises(VaultError):
        apply_items("---\nrole: [\n---\n# H\n", store.by_state("approved"))
    # CRLF: không thêm mục trùng
    out = edit_section("# H\r\n\r\n## Ghi chú\r\n\r\n- cũ\r\n", "Ghi chú", lambda s: append_line(s, "mới"))
    assert out.count("## Ghi chú") == 1 and "- cũ\n- mới" in out.replace("\r", "")
    with pytest.raises(Invalid):
        clean_day("2023-02-29")
    assert clean_day("2024-02-29") == "29/02/2024"
    with pytest.raises(Invalid):
        clean_value("[x] giả checkbox")


def test_no_review_file_without_suggestions(people, store):
    rv = Reviewer(people.vault, people.index, store, lambda: T, clock=lambda: FAR)
    assert rv.run_once()["wrote"] == 0 and not (people.vault.root / REVIEW).exists()


def test_zalo_birthday_is_written_without_a_tick(ctx, people, store):
    table = ctx.aliases.table()
    zalo = {"kind": "birthday", "date": "1990-05-12", "auto": True, "source": "zalo"}
    old = table.current_key(KEY_OLD)
    assert accept(store, ctx.index, table, [{"person_key": old, "kind": "birthday", "date": "05-12"}]) == ["new"]      # đang chờ tick
    assert accept(store, ctx.index, table, [{**zalo, "person_key": old}]) == ["seen"]
    assert [r["state"] for r in store.by_state("approved")] == ["approved"]
    rv = Reviewer(ctx.vault, ctx.index, store, lambda: table, clock=lambda: FAR)
    assert rv.run_once()["applied"] == 1
    assert "birthday: 12/05" in ctx.vault.read("01-People/Hùng.md")[0]
    # hồ sơ đã có ngày sinh: không bao giờ đè
    assert accept(store, ctx.index, table, [{**zalo, "person_key": old, "date": "1991-06-01"}]) == ["seen"] and not store.by_state("approved")
    # nguồn lạ, hoặc không phải ngày sinh, thì vẫn theo đường duyệt
    assert accept(store, ctx.index, table, [{**zalo, "person_key": KEY_LAN, "source": "facebook"},
                                            {**zalo, "person_key": KEY_LAN, "kind": "interest", "value": "golf"}]) == ["not_followed"] * 2


def test_zalo_birthday_fills_directory_file_which_becomes_a_dossier(ctx, store, tmp_path):
    table = ctx.aliases.table()
    d = Directory(ctx.vault, ctx.index, lambda: AliasTable([table.by_key(KEY_LAN)]), lambda: {KEY_LAN: "2026-12-20"}, tmp_path / "d.json", clock=lambda: FAR)
    assert accept(store, ctx.index, table, [{"person_key": KEY_LAN, "kind": "birthday", "date": "1990-05-12", "auto": True, "source": "zalo"}]) == ["new"]
    rv = Reviewer(ctx.vault, ctx.index, store, lambda: table, clock=lambda: FAR)
    assert rv.run_once()["applied"] == 0 and store.by_state("approved")          # chưa có file danh bạ: chờ
    assert d.run_once().created == 1
    assert rv.run_once()["applied"] == 1
    assert d.run_once().promoted == 1
    ctx.index.refresh(force=True)
    [row] = [r for r in ctx.index.people_with_key() if r["person_key"] == KEY_LAN]
    assert "birthday: 12/05/1990" in ctx.vault.read(row["path"])[0]


def _tick(ctx):
    review = ctx.vault.root / REVIEW
    review.write_text(review.read_text().replace("- [ ]", "- [x]"))


def _follow(kind="interest", value="golf", **kw):
    return {"person_key": KEY_LAN, "kind": kind, "value": value, "followed": True, **kw}


def test_followed_person_without_dossier_waits_for_a_tick_then_gets_one(ctx, store):
    table = ctx.aliases.table()
    assert accept(store, ctx.index, table, [_follow(), _follow("birthday", "", date="01-01"),
                                            _follow(followed="yes"), {**_follow(), "person_key": "ng-ffffffffffff"}]) \
        == ["new", "new", "not_followed", "not_followed"]              # cờ sai kiểu, người không có trong bảng bí danh
    rv = Reviewer(ctx.vault, ctx.index, store, lambda: table, clock=lambda: FAR)
    assert rv.run_once()["applied"] == 0 and store.counts()["pending"] == 2
    text = (ctx.vault.root / REVIEW).read_text()
    assert "Chưa có hồ sơ" in text and "- [ ] Sở thích: golf" in text and "- [ ] Ngày sinh: 01/01" in text
    assert not ctx.index.people_with_key()                              # chưa tick: không lập gì
    _tick(ctx)
    assert rv.run_once()["applied"] == 2
    [row] = ctx.index.people_with_key()
    got = ctx.vault.read(row["path"])[0]
    assert row["person_key"] == KEY_LAN and "- Sở thích: golf" in got and "birthday: 01/01" in got
    assert "Không có gợi ý nào." in (ctx.vault.root / REVIEW).read_text()


def test_tick_goes_into_the_directory_file_when_there_is_one(ctx, store, tmp_path):
    table = ctx.aliases.table()
    d = Directory(ctx.vault, ctx.index, lambda: AliasTable([table.by_key(KEY_LAN)]), lambda: {KEY_LAN: "2026-12-20"}, tmp_path / "d.json", clock=lambda: FAR)
    assert d.run_once().created == 1
    accept(store, ctx.index, table, [_follow()])
    rv = Reviewer(ctx.vault, ctx.index, store, lambda: table, clock=lambda: FAR)
    rv.run_once()
    [stem] = d.stems().values()
    assert f"## [[{stem}]]" in (ctx.vault.root / REVIEW).read_text()
    _tick(ctx)
    now = max(p.stat().st_ctime for p in (ctx.vault.root / "01-People/_Danh bạ").iterdir())
    busy = Reviewer(ctx.vault, ctx.index, store, lambda: table, clock=lambda: now + 60)
    assert busy.run_once()["applied"] == 0 and not ctx.index.people_with_key()      # chủ đang viết file đó: đợi, không lập bản thứ hai
    assert rv.run_once()["applied"] == 1 and d.run_once().promoted == 1
    ctx.index.refresh(force=True)
    [row] = ctx.index.people_with_key()
    assert "- Sở thích: golf" in ctx.vault.read(row["path"])[0]


def test_no_second_dossier_while_one_waits_for_its_person_key(ctx, store):
    table = ctx.aliases.table()
    label = table.by_key(KEY_LAN).label
    _put(ctx, f"01-People/{label}.md", f"# {label}\n\nchủ vừa viết\n")
    accept(store, ctx.index, table, [_follow()])
    rv = Reviewer(ctx.vault, ctx.index, store, lambda: table, clock=lambda: FAR)
    rv.run_once()
    _tick(ctx)
    assert rv.run_once()["applied"] == 0 and store.counts()["approved"] == 1
    _put(ctx, f"01-People/{label}.md", f"---\nperson_key: {KEY_LAN}\n---\n# {label}\n\nchủ vừa viết\n")
    ctx.index.refresh(force=True)
    assert rv.run_once()["applied"] == 1
    assert len([p for p in (ctx.vault.root / "01-People").glob("*.md") if not p.name.startswith("_")]) == 1


def test_deleted_dossier_is_not_brought_back_by_old_suggestions(people, store):
    accept(store, people.index, T, [{"person_key": KEY_HUNG, "kind": "interest", "value": "tennis"}])
    rv = Reviewer(people.vault, people.index, store, lambda: T, clock=lambda: FAR)
    rv.run_once()
    _tick(people)
    (people.vault.root / "01-People/Hùng.md").unlink()
    people.index.refresh(force=True)
    assert rv.run_once()["applied"] == 0 and not people.index.people_with_key()


def test_tick_for_something_already_in_the_directory_file_is_done(ctx, store, tmp_path):
    table = ctx.aliases.table()
    d = Directory(ctx.vault, ctx.index, lambda: AliasTable([table.by_key(KEY_LAN)]), lambda: {KEY_LAN: "2026-12-20"}, tmp_path / "d.json", clock=lambda: FAR)
    d.run_once()
    store.add(KEY_LAN, "interest", "golf", state="approved", source="followed")
    [stub] = (ctx.vault.root / "01-People/_Danh bạ").iterdir()
    stub.write_text(apply_items(stub.read_text(), store.by_state("approved")))
    assert Reviewer(ctx.vault, ctx.index, store, lambda: table, clock=lambda: FAR).run_once()["applied"] == 1


# ------------------------------------------------------------------ chủ nhập, bấm nhận ở trang của khách bên comm-radar
def _web(ctx, store, clock=lambda: FAR):
    rv = Reviewer(ctx.vault, ctx.index, store, ctx.aliases.table, clock=clock)
    s = dataclasses.replace(ctx.settings, internal_token="k" * 32, autolink_interval_s=0)
    return rv, TestClient(create_app(Ctx(s, ctx.vault, ctx.index, ctx.aliases, None, store, rv)), base_url="http://127.0.0.1:8750")


H = {"host": "127.0.0.1:8750", "authorization": "Bearer " + "k" * 32}


def _save(client, key=KEY_LAN, **body):
    return client.post("/internal/person-profile/save", headers=H, json={"person_key": key, **body})


def _show(client, key=KEY_LAN):
    return client.post("/internal/person-profile", headers=H, json={"person_key": key}).json()["result"]


def test_owner_entry_makes_the_dossier_at_once(ctx, store):
    _, web = _web(ctx, store)
    with web as client:
        assert _show(client) == {"note": "", "facts": [], "portrait": {"lines": [], "day": ""}, "pending": [], "waiting": []}
        got = _save(client, add=[{"kind": "family", "value": "hai con gái"}, {"kind": "birthday", "date": "1990-05-12"}, {"kind": "anniversary", "value": "ngày cưới", "date": "10-20"}])
        assert got.json() == {"result": {"applied": 3, "waiting": 0}}
        got = _show(client)
        assert got["note"].startswith("01-People/") and got["facts"] == ["Ngày sinh: 12/05/1990", "Kỷ niệm: 20/10 ngày cưới", "Gia đình: hai con gái"]
        # hồ sơ vừa sửa xong: chủ bấm thì vẫn ghi ngay, ngày sinh mới thay ngày cũ
        assert _save(client, add=[{"kind": "birthday", "date": "1991-06-13"}, {"kind": "style", "value": "thích số liệu trước"}]).json()["result"] == {"applied": 2, "waiting": 0}
        assert _show(client)["facts"] == ["Ngày sinh: 13/06/1991", "Kỷ niệm: 20/10 ngày cưới", "Gia đình: hai con gái", "thích số liệu trước"]
        assert len(ctx.index.people_with_key()) == 1


def test_owner_accepts_and_drops_suggestions_of_that_person_only(ctx, people, store):
    _, web = _web(ctx, store)
    accept(store, ctx.index, ctx.aliases.table(), [_follow(), _follow("work", "kế toán"), {"person_key": KEY_HUNG, "kind": "interest", "value": "tennis"}])
    ids = {r["value"]: r["id"] for r in store.by_state("pending")}
    with web as client:
        assert [p["text"] for p in _show(client)["pending"]] == ["Sở thích: golf", "Công việc: kế toán"]
        assert _save(client, accept=[ids["golf"], ids["tennis"]], drop=[ids["kế toán"], "x", True]).json()["result"] == {"applied": 1, "waiting": 0}
        assert _show(client)["facts"] == ["Sở thích: golf"] and _show(client)["pending"] == []
        assert store.counts() == {"pending": 1, "approved": 0, "applied": 1, "rejected": 1}        # của người khác thì còn nguyên
        # ý đã bỏ mà chủ tự nhập lại: ghi
        assert _save(client, add=[{"kind": "work", "value": "kế toán"}]).json()["result"]["applied"] == 1


def test_owner_entry_replaces_an_untouched_directory_file_but_not_a_half_written_one(ctx, store, tmp_path):
    d = Directory(ctx.vault, ctx.index, ctx.aliases.table, lambda: {KEY_LAN: "2026-12-20", KEY_HUNG: "2026-12-20"}, tmp_path / "d.json", clock=lambda: FAR)
    assert d.run_once().created == 2
    stubs = {k: ctx.vault.root / f"01-People/_Danh bạ/{stem}.md" for k, stem in d.stems().items()}
    stubs[KEY_HUNG].write_text(stubs[KEY_HUNG].read_text().replace("## Ghi chú\n", "## Ghi chú\n\n- chủ đang viết\n"))
    now = max(p.stat().st_ctime for p in stubs.values()) + 60
    rv, web = _web(ctx, store, clock=lambda: now)
    with web as client:
        assert _save(client, add=[{"kind": "interest", "value": "golf"}]).json()["result"] == {"applied": 1, "waiting": 0}
        assert _save(client, KEY_HUNG, add=[{"kind": "interest", "value": "cờ"}]).json()["result"] == {"applied": 0, "waiting": 1}
        assert _show(client, KEY_HUNG)["waiting"] == ["Sở thích: cờ"] and "chủ đang viết" in _show(client, KEY_HUNG)["facts"]
    # chủ viết xong: file danh bạ thành hồ sơ, điều đang chờ được ghi nốt
    got = d.run_once()
    assert (got.removed, got.promoted) == (1, 1) and not any(p.exists() for p in stubs.values())
    ctx.index.refresh(force=True)
    assert rv.run_once()["applied"] == 1 and {"Sở thích: cờ", "chủ đang viết"} <= set(rv.person(ctx.aliases.table(), KEY_HUNG)["facts"])


def test_profile_api_refuses_bad_input_whole(ctx, store):
    _, web = _web(ctx, store)
    with web as client:
        for body in ({"add": [{"kind": "interest", "value": "golf"}, {"kind": "hack", "value": "x"}]}, {"add": [{"kind": "family", "value": "[[Bẫy]]"}]},
                     {"add": [{"kind": "birthday", "date": "31-31"}]}, {"add": [{"kind": "note", "value": " "}]}, {"add": "x"}, {"accept": "x"}):
            assert _save(client, **body).status_code == 422
        assert _save(client, "ng-ffffffffffff").status_code == 422 and _save(client, "../x").status_code == 422
        assert client.post("/internal/person-profile", headers={**H, "authorization": "Bearer sai"}, json={"person_key": KEY_LAN}).status_code == 401
    assert not any(store.counts().values()) and not ctx.index.people_with_key()
