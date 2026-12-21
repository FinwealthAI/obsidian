"""Chuyển hồ sơ người cũ từ comm-radar sang Obsidian (MỘT LẦN; chạy lại được, không nhân đôi).

    python -m obsidian_kb.migrate --dry-run     # chỉ báo sẽ làm gì
    python -m obsidian_kb.migrate               # ghi thật

Token: biến môi trường COMM_RADAR_EXPORT_TOKEN (= PROFILE_EXPORT_TOKEN của comm-radar, chỉ bật lúc chuyển) — deploy/
import-profiles.sh hỏi ẩn. URL: COMM_RADAR_EXPORT_URL (mặc định cùng máy chủ với COMM_RADAR_ALIASES_URL).

- Người có mã (person_key) và đã có hồ sơ 01-People → ghi THÊM vào hồ sơ đó (không đè chữ của chủ); chưa có → tạo
  `01-People/<tên>.md` (trùng tên file người khác → thêm mã). Người chưa có mã → vẫn tạo hồ sơ (không mã), máy tự gắn
  mã sau (autolink); dry-run liệt kê.
- Mục đã xác nhận → Thông tin cá nhân / Phong cách / birthday / anniversaries; hoạt động → mục Hoạt động.
- Gợi ý chưa duyệt → file duyệt `_Gợi ý hồ sơ.md` (cần KB_INTERNAL_TOKEN đã bật); gợi ý đã bỏ → nhớ để không hiện lại.
- Hồ sơ đang bị sửa (version đổi giữa lúc đọc và ghi) → bỏ qua, chạy lại sau.
In ra đường dẫn hồ sơ (cho chủ đọc trên máy mình), không ghi log nội dung.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .aliases import AliasTable, SharedAliases
from .config import Settings, load
from .index import PERSON_KEY_RE, Index
from .people import append_once, edit_section, new_dossier
from .suggest import KINDS, Invalid, SuggestionStore, apply_items, clean_day, clean_value
from .vault import Conflict, Vault, VaultError, join_frontmatter, safe_filename


@dataclass
class Report:
    updated: list[str] = field(default_factory=list)
    created: list[str] = field(default_factory=list)
    no_key: list[str] = field(default_factory=list)
    busy: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    facts: int = 0
    events: int = 0
    pending: int = 0
    rejected: int = 0
    skipped_items: int = 0


def fetch(url: str, token: str, opener=urllib.request.urlopen) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    try:
        with opener(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"comm-radar trả mã {exc.code} (đã đặt PROFILE_EXPORT_TOKEN và khởi động lại comm-radar?)")
    except (urllib.error.URLError, OSError, ValueError):
        raise SystemExit("không lấy được dữ liệu từ comm-radar")


def _items(facts: list[dict], rep: Report) -> tuple[list[dict], list[dict], list[dict]]:
    """→ (đã xác nhận, chờ duyệt, đã bỏ) dạng {kind, value, day} đã làm sạch."""
    ok, pend, rej = [], [], []
    for f in facts:
        try:
            kind = str(f.get("kind") or "")
            if kind not in KINDS:
                raise Invalid("loại")
            day = clean_day(f.get("date")) if kind in ("birthday", "anniversary") else ""
            value = clean_value(f.get("value")) if kind != "birthday" else ""
        except Invalid:
            rep.skipped_items += 1
            continue
        item = {"kind": kind, "value": value, "day": day}
        {"confirmed": ok, "pending": pend, "rejected": rej}.get(f.get("state"), []).append(item)
    return ok, pend, rej


def _events(text: str, events: list[dict], rep: Report) -> str:
    def add(sect: str) -> str:
        for e in events:
            try:
                title = clean_value(e.get("title"))
                note = clean_value(e.get("note")) if e.get("note") else ""
            except Invalid:
                rep.skipped_items += 1
                continue
            day = str(e.get("day") or "")[:10]
            sect = append_once(sect, f"{day}: {title}" + (f" — {note}" if note else ""))
        return sect
    return edit_section(text, "Hoạt động", add)


def run(data: dict[str, Any], vault: Vault, index: Index, table: AliasTable, store: SuggestionStore | None, *,
        dry_run: bool, today: str) -> Report:
    rep = Report()
    index.refresh(force=True)
    for p in data.get("people") or []:
        if not isinstance(p, dict):
            continue
        title = " ".join(str(p.get("title") or "").split())[:100]
        names = [n for n in (" ".join(str(x).split()) for x in p.get("names") or [] if isinstance(x, str)) if n][:10]
        key = str(p.get("person_key") or "")
        key = table.current_key(key) if PERSON_KEY_RE.match(key) else ""
        ok, pend, rej = _items(p.get("facts") or [], rep)
        events = [e for e in p.get("events") or [] if isinstance(e, dict)]
        keys = [key, *(o for o in table.moved if table.current_key(o) == key)] if key else []
        rows = [r for k in keys for r in index.people_notes(k)]
        if rows:
            rel, created = rows[0]["path"], False
        else:
            try:
                name = safe_filename(title or (names[0] if names else ""))
            except VaultError:
                rep.errors.append(f"(không tên, {len(ok)} mục)")
                continue
            rel, created = f"01-People/{name}.md", True
            if vault.exists(rel):
                other = index.note(rel)
                if not key and other is not None and not other["person_key"]:
                    created = False      # cùng tên, cùng chưa có mã: hồ sơ do lần nhập trước tạo → ghi thêm, không tạo đôi
                else:
                    rel = f"01-People/{safe_filename(name + ' ' + (key or 'comm-radar'))}.md"
                    created = not vault.exists(rel)
            if not key:
                rep.no_key.append(rel)
                rep.skipped_items += len(pend) + len(rej)     # gợi ý gắn theo mã người: chưa có mã thì bỏ

        def change(cur: str | None, ok=ok, events=events, key=key, title=title, names=names) -> str:
            if cur is None:
                fm, body = new_dossier(key, title or names[0], names, today)
                cur = join_frontmatter(fm, body)
            text = apply_items(cur, ok)
            return _events(text, events, rep) if events else text

        if not dry_run:
            try:
                if created:
                    vault.edit(rel, change, create_only=True, message="nhập hồ sơ từ comm-radar")
                else:
                    _, version = vault.read(rel)
                    vault.edit(rel, change, expect_version=version, require_version=True,
                               message="nhập hồ sơ từ comm-radar")
            except Conflict:
                rep.busy.append(rel)
                continue
            except VaultError as exc:
                rep.errors.append(f"{rel}: {exc}")
                continue
            index.refresh(force=True)
            if store is not None and key:
                for it in pend:
                    rep.pending += store.add(key, it["kind"], it["value"], it["day"], source="nhập") == "new"
                for it in rej:
                    rep.rejected += store.add(key, it["kind"], it["value"], it["day"], source="nhập",
                                              state="rejected") == "new"
        (rep.created if created else rep.updated).append(rel)
        rep.facts += len(ok)
        rep.events += len(events)
    return rep


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Chuyển hồ sơ người cũ từ comm-radar sang Obsidian")
    ap.add_argument("--dry-run", action="store_true", help="chỉ báo sẽ làm gì, không ghi")
    args = ap.parse_args(argv)
    s: Settings = load()
    token = os.environ.get("COMM_RADAR_EXPORT_TOKEN", "")
    if len(token) < 24:
        raise SystemExit("thiếu COMM_RADAR_EXPORT_TOKEN (= PROFILE_EXPORT_TOKEN của comm-radar)")
    url = os.environ.get("COMM_RADAR_EXPORT_URL") or s.aliases_url.rsplit("/internal/", 1)[0] \
        + "/internal/person-profiles/export"
    data = fetch(url, token)
    vault = Vault(s.vault_dir, s.git_dir, s.lock_file)
    index = Index(vault, ":memory:", min_interval_s=0)      # chỉ mục riêng: không đụng chỉ mục của MCP đang chạy
    table = SharedAliases(s.aliases_url, s.aliases_token, s.aliases_cache).table()
    store = SuggestionStore(s.data_dir / "suggestions.sqlite") if s.internal_token else None
    rep = run(data, vault, index, table, store, dry_run=args.dry_run,
              today=datetime.now(s.tz).date().isoformat())
    head = "CHẠY THỬ — chưa ghi gì" if args.dry_run else "ĐÃ GHI"
    print(f"{head}: {len(data.get('people') or [])} người từ comm-radar")
    print(f"  hồ sơ thêm vào: {len(rep.updated)}, tạo mới: {len(rep.created)}; {rep.facts} mục, {rep.events} hoạt động")
    if not args.dry_run:
        print(f"  gợi ý chờ duyệt đưa vào file duyệt: {rep.pending}; gợi ý đã bỏ (nhớ để không hiện lại): {rep.rejected}"
              + ("" if store else " — KB_INTERNAL_TOKEN chưa bật: CHƯA chuyển gợi ý, bật rồi chạy lại"))
    if rep.skipped_items:
        print(f"  bỏ {rep.skipped_items} mục sai dạng")
    for label, lst in (("Tạo mới", rep.created), ("Chưa có mã người (máy tự gắn sau)", rep.no_key),
                       ("Hồ sơ đang bị sửa — chạy lại sau", rep.busy), ("Lỗi", rep.errors)):
        if lst:
            print(f"  {label}:")
            for x in lst:
                print(f"    - {x}")
    return 1 if (rep.busy or rep.errors) and not args.dry_run else 0


if __name__ == "__main__":
    sys.exit(main())
