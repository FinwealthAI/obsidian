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
import re
import sys
import unicodedata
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


SOURCE_RE = re.compile(r"^[pc]\d{1,12}$")
MAX_TEXT = 500


def one_line(value: Any, limit: int = MAX_TEXT) -> str:
    """Chữ CHỦ đã nhập / đã duyệt ở comm-radar: chỉ chuẩn hoá một dòng (không lọc chặt như gợi ý LLM — không bỏ dữ liệu)."""
    s = unicodedata.normalize("NFC", str(value or ""))
    return " ".join("".join(ch if ch.isprintable() else " " for ch in s).split())[:limit]


def _items(facts: list[dict], rep: Report) -> tuple[list[dict], list[dict], list[dict]]:
    """→ (đã xác nhận, chờ duyệt, đã bỏ) dạng {kind, value, day}. Đã xác nhận: chỉ chuẩn hoá; gợi ý: lọc chặt."""
    ok, pend, rej = [], [], []
    for f in facts:
        state = f.get("state")
        try:
            kind = str(f.get("kind") or "")
            if kind not in KINDS or state not in ("confirmed", "pending", "rejected"):
                raise Invalid("loại / trạng thái")
            day = clean_day(f.get("date")) if kind in ("birthday", "anniversary") else ""
            if kind == "birthday":
                value = ""
            elif state == "confirmed":
                value = one_line(f.get("value"))
            else:
                value = clean_value(f.get("value"))
            if kind != "birthday" and not value:
                raise Invalid("trống")
        except Invalid:
            rep.skipped_items += 1
            continue
        {"confirmed": ok, "pending": pend, "rejected": rej}[state].append({"kind": kind, "value": value, "day": day, "source": "nhập"})
    return ok, pend, rej


def _event_lines(events: list[Any], rep: Report) -> list[str]:
    out = []
    for e in events:
        title = one_line(e.get("title")) if isinstance(e, dict) else ""
        if not title:
            rep.skipped_items += 1
            continue
        note = one_line(e.get("note"))
        out.append(f"{one_line(e.get('day'), 10)}: {title}" + (f" — {note}" if note else ""))
    return out


def _find(index: Index, table: AliasTable, key: str, source_id: str) -> str | None:
    """Hồ sơ có sẵn của người này: theo mã (cả mã cũ đã gộp), không có thì theo comm_radar_id do lần nhập trước ghi."""
    if key:
        keys = [key, *(o for o in table.moved if table.current_key(o) == key)]
        rows = [r for k in keys for r in index.people_notes(k)]
        if rows:
            return rows[0]["path"]
    if source_id:
        for r in index.recent("01-People", None, 100000):
            if str(json.loads(r["fm"] or "{}").get("comm_radar_id") or "") == source_id:
                return r["path"]
    return None


def run(data: dict[str, Any], vault: Vault, index: Index, table: AliasTable, store: SuggestionStore | None, *,
        dry_run: bool, today: str) -> Report:
    rep = Report()
    index.refresh(force=True)
    planned: set[str] = set()          # tên file sẽ tạo trong lượt này (cả chạy thử): hai người trùng tên không gộp
    for p in data.get("people") or []:
        if not isinstance(p, dict):
            continue
        title = one_line(p.get("title"), 100)
        names = [n for n in (one_line(x, 100) for x in p.get("names") or [] if isinstance(x, str)) if n][:10]
        key = str(p.get("person_key") or "")
        key = table.current_key(key) if PERSON_KEY_RE.match(key) else ""
        source_id = str(p.get("source_id") or "")
        source_id = source_id if SOURCE_RE.match(source_id) else ""
        ok, pend, rej = _items(p.get("facts") or [], rep)
        lines = _event_lines(p.get("events") or [], rep)
        rel = _find(index, table, key, source_id)
        created = rel is None
        if created:
            try:
                name = safe_filename(title or (names[0] if names else ""))
            except VaultError:
                rep.errors.append(f"(không tên, {len(ok)} mục)")
                continue
            rel = f"01-People/{name}.md"
            n = 0
            while vault.exists(rel) or rel in planned:     # trùng tên người khác (kể cả hồ sơ person_key: none)
                n += 1
                tag = key or source_id or "comm-radar"
                rel = f"01-People/{safe_filename(f'{name} {tag}' + (f' {n}' if n > 1 else ''))}.md"
            planned.add(rel)
        if not key:
            rep.no_key.append(rel)
            rep.skipped_items += len(pend) + len(rej)      # gợi ý gắn theo mã người: chưa có mã thì bỏ

        def change(cur: str | None, ok=ok, lines=lines, key=key, title=title, names=names, sid=source_id) -> str:
            if cur is None:
                fm, body = new_dossier(key, title or names[0], names, today)
                if sid:
                    fm["comm_radar_id"] = sid
                cur = join_frontmatter(fm, body)
            text = apply_items(cur, ok)
            if lines:
                def add(sect: str) -> str:
                    for line in lines:
                        sect = append_once(sect, line)
                    return sect
                text = edit_section(text, "Hoạt động", add)
            return text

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
        rep.events += len(lines)
    return rep


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Chuyển hồ sơ người cũ từ comm-radar sang Obsidian")
    ap.add_argument("--dry-run", action="store_true", help="chỉ báo sẽ làm gì, không ghi")
    args = ap.parse_args(argv)
    s: Settings = load()
    token = os.environ.get("COMM_RADAR_EXPORT_TOKEN", "")
    if len(token) < 32:
        raise SystemExit("thiếu COMM_RADAR_EXPORT_TOKEN (= PROFILE_EXPORT_TOKEN của comm-radar)")
    url = os.environ.get("COMM_RADAR_EXPORT_URL") or s.aliases_url.rsplit("/internal/", 1)[0] \
        + "/internal/person-profiles/export"
    data = fetch(url, token)
    vault = Vault(s.vault_dir, s.git_dir, s.lock_file)
    index = Index(vault, ":memory:", min_interval_s=0)      # chỉ mục riêng: không đụng chỉ mục của MCP đang chạy
    table = SharedAliases(s.aliases_url, s.aliases_token, s.aliases_cache).table()
    store = SuggestionStore(s.data_dir / "suggestions.sqlite") if s.internal_token and not args.dry_run else None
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
