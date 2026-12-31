"""Danh bạ gợi ý tên: gõ `[[` + tên trong Obsidian là ra người (kể cả người chưa có hồ sơ).

Máy dựng `01-People/_Danh bạ/<tên thường gọi>.md` (vùng máy quản lý: agent / MCP không đọc, chỉ mục không chứa) cho
MỌI người trong bảng bí danh chung của comm-radar mà CHƯA có hồ sơ 01-People, kể cả người lâu không nhắn. Ngày liên lạc
(comm-radar `GET /internal/people/recent`, chỉ mã người + ngày) chỉ để xếp ai được tạo trước. Tên file = tên hiển thị trong bảng bí danh chung; `aliases` để trống (chỉ chủ thêm cách gọi), nên gõ `[[`
ra MỘT dòng cho mỗi người, không liệt kê mọi tên các liên hệ đã gộp.

- Liên kết `[[Tên]]` vẫn đúng khi người đó có hồ sơ: hồ sơ mới mang cùng tên file, máy xoá file danh bạ.
- Chủ viết vào file danh bạ (thêm ý vào một mục, điền ngày sinh…) → sau `quiet_s` không sửa, máy chuyển nguyên văn
  thành hồ sơ thật `01-People/<tên>.md` (đã có person_key, không cần gắn mã).
- Chủ xoá file danh bạ → không tạo lại người đó.
- Người không còn trong bảng bí danh / đã có hồ sơ → máy xoá file (chỉ khi chủ chưa viết gì vào).
"Chưa viết gì" xét theo NỘI DUNG (thân đúng mẫu, frontmatter trống), không theo trạng thái lưu: mất file trạng thái
cũng không biến cả danh bạ thành hồ sơ. Log chỉ số đếm.
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .aliases import AliasTable
from .autolink import frontmatter_broken, set_person_key
from .index import Index
from .people import new_dossier
from .vault import Vault, VaultError, join_frontmatter, nfc, safe_filename, split_frontmatter

log = logging.getLogger(__name__)

PEOPLE = "01-People"
DIR = f"{PEOPLE}/_Danh bạ"
DAYS = 90
MAX_STUBS = 2000
ALIASES_V = 2               # trạng thái < 2: file danh bạ cũ còn mọi tên đã gộp trong `aliases` → dọn một lần
# KHÔNG sửa chữ trong NOTE: `untouched` so nguyên văn, đổi một chữ là mọi file danh bạ đang có bị coi như chủ đã viết
# vào và bị chuyển hết thành hồ sơ.
NOTE = ("<!-- Danh bạ gợi ý tên (máy tạo: người liên lạc 90 ngày gần đây, chưa có hồ sơ). Gõ [[ rồi tên ở ghi chú "
        "khác để liên kết. Viết vào các mục dưới → sau 30 phút không sửa, máy chuyển thành hồ sơ thật trong "
        "01-People. Xoá file này = không tạo lại. -->")
TEMPLATE_FM = ("person_key", "aliases", "role", "birthday", "anniversaries")
MAX_CREATE = 100            # mỗi lượt: lần đầu dựng dần, không giữ khoá kho lâu


class Unavailable(RuntimeError):
    pass


def recent_url(aliases_url: str, days: int = DAYS) -> str | None:
    base = aliases_url.rstrip("/")
    if not base.endswith("/internal/aliases"):
        return None
    return base[: -len("/internal/aliases")] + f"/internal/people/recent?days={days}"


class RecentPeople:
    """GET /internal/people/recent — cùng token đọc bảng bí danh. Trả {mã người: 'YYYY-MM-DD'}."""

    def __init__(self, url: str, token: str, *, timeout_s: float = 15.0,
                 opener: Callable[..., Any] = urllib.request.urlopen):
        self.url, self.token, self.timeout_s, self._open = url, token, timeout_s, opener

    def __call__(self) -> dict[str, str]:
        req = urllib.request.Request(self.url, method="GET", headers={"Authorization": f"Bearer {self.token}"})
        try:
            with self._open(req, timeout=self.timeout_s) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise Unavailable(f"comm-radar trả mã {exc.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            raise Unavailable("không hỏi được comm-radar") from None
        out: dict[str, str] = {}
        for p in (data.get("people") if isinstance(data, dict) else None) or []:
            if isinstance(p, dict) and isinstance(p.get("key"), str):
                out[p["key"]] = str(p.get("last_seen") or "")
        return out


def stub_body(label: str) -> str:
    _fm, body = new_dossier("", label, [], "")
    head, rest = body.split("\n", 1)
    return f"{head}\n\n{NOTE}\n{rest}"


def render(key: str, label: str) -> str:
    fm, _ = new_dossier(key, label, [], "")
    fm.pop("updated", None)
    return join_frontmatter(fm, stub_body(label))


def untouched(text: str) -> bool:
    """Chủ chưa viết gì: frontmatter chỉ có các khoá của mẫu (vai trò / ngày trống), thân đúng mẫu theo H1 của file.
    Sửa `aliases` không tính là viết (máy giữ nguyên khi đổi mã)."""
    if frontmatter_broken(text):
        return False
    fm, body = split_frontmatter(text)
    if any(fm.get(k) for k in fm if k not in ("person_key", "aliases")):
        return False
    first = body.lstrip().split("\n", 1)[0].strip()
    if not first.startswith("# "):
        return False
    norm = lambda s: "\n".join(line.rstrip() for line in s.replace("\r\n", "\n").strip().split("\n"))  # noqa: E731
    return norm(body) == norm(stub_body(first[2:].strip()))


def drop_machine_aliases(text: str, names: list[str]) -> str | None:
    """Bỏ khỏi `aliases` các tên máy từng ghi (tên file, tên trong bảng bí danh); giữ cách gọi chủ tự thêm.
    Không đổi gì → None."""
    fm, body = split_frontmatter(text)
    al = fm.get("aliases")
    al = [al] if isinstance(al, str) else list(al or []) if isinstance(al, list) else None
    if al is None:
        return None
    drop = {nfc(n).casefold() for n in names}
    keep = [a for a in al if nfc(str(a)).casefold() not in drop]
    if keep == al:
        return None
    return join_frontmatter({**fm, "aliases": keep}, body)


def _stem(cand: str) -> str | None:
    try:
        s = safe_filename(cand).lstrip("_ ")      # "_" đầu tên = vùng máy quản lý: hồ sơ sau này không ghi được
    except VaultError:
        return None
    return s or None


def _strip_note(text: str) -> str:
    return text.replace(NOTE + "\r\n", "").replace(NOTE + "\n", "").replace(NOTE, "")


@dataclass
class Result:
    created: int = 0
    updated: int = 0
    removed: int = 0
    promoted: int = 0
    waiting: int = 0
    dismissed: int = 0
    conflict: int = 0
    total: int = 0


@dataclass
class _File:
    rel: str
    text: str
    raw: bytes
    key: str
    untouched: bool


class Directory:
    def __init__(self, vault: Vault, index: Index, table: Callable[[], AliasTable], recent: Callable[[], dict],
                 state_file: Path, *, quiet_s: float = 1800.0, clock: Callable[[], float] = time.time):
        self.vault, self.index, self.table, self.recent = vault, index, table, recent
        self.state_file, self.quiet_s, self.clock = Path(state_file), quiet_s, clock
        self.last: Result | None = None
        self._stems: dict[str, str] | None = None

    # ------------------------------------------------------------------ trạng thái
    def _load(self) -> dict[str, Any]:
        try:
            st = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"written": {}, "dismissed": [], "v": 1}
        written = st.get("written") if isinstance(st.get("written"), dict) else {}
        dismissed = st.get("dismissed") if isinstance(st.get("dismissed"), list) else []
        v = st.get("v") if isinstance(st.get("v"), int) else 1
        return {"written": {str(k): str(v) for k, v in written.items()},
                "dismissed": sorted({str(k) for k in dismissed}), "v": v}

    def _save(self, st: dict[str, Any]) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_name(self.state_file.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)      # tên thật: không có lúc nào 0644
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(st, ensure_ascii=False))
        os.replace(tmp, self.state_file)
        self._stems = {key: Path(rel).stem for rel, key in st["written"].items()}

    def stems(self) -> dict[str, str]:
        """Mã người → tên file danh bạ (không .md), để nhận ra `[[Tên]]` trong biên bản trỏ vào ai. Nhớ trong RAM."""
        if self._stems is None:
            self._stems = {key: Path(rel).stem for rel, key in self._load()["written"].items()}
        return dict(self._stems)

    # ------------------------------------------------------------------ một lượt
    def _scan(self, table: AliasTable) -> list[_File]:
        out = []
        for rel in self.vault.list_machine(DIR):
            try:
                text, raw = self.vault.read_machine(rel)
            except VaultError:
                continue
            if text is None:
                continue
            key = str(split_frontmatter(text)[0].get("person_key") or "") if not frontmatter_broken(text) else ""
            out.append(_File(rel, text, raw, table.current_key(key) if key else "", untouched(text)))
        return out

    def _desired(self, table: AliasTable, recent: dict[str, str], dismissed: set[str], files: list[_File],
                 has_dossier: set[str]) -> dict[str, str]:
        """Đường dẫn → mã người, cho người cần có file danh bạ. File chủ đang viết dở giữ chỗ (tên + người)."""
        taken = {Path(p).stem.casefold() for p in self.index.all_paths()}       # liên kết theo tên file: cả kho
        busy = {f.key for f in files if not f.untouched and f.key}
        taken |= {Path(f.rel).stem.casefold() for f in files if not f.untouched}
        current = {Path(f.rel).stem.casefold(): f.rel for f in files if f.untouched}
        seen: dict[str, str] = {}
        for k, day in recent.items():
            ck = table.current_key(k)
            seen[ck] = max(day, seen.get(ck, ""))
        # mục không có tên nào thì chỉ có mã NG-…: gõ tên không ra được, bỏ
        people = {e.key: e for e in table.entries if e.key and (e.display or e.names)
                  and not (e.key in has_dossier or e.key in dismissed or e.key in busy)}
        keys = sorted(people, key=lambda k: (seen.get(k, ""), k), reverse=True)[:MAX_STUBS]       # gần đây trước
        cands = {k: [s for s in map(_stem, (people[k].label, f"{people[k].label} {people[k].alias}")) if s] for k in keys}
        out: dict[str, str] = {}
        done: set[str] = set()
        # hai người trùng tên: ai đang giữ tên file nào thì giữ nguyên, không thì [[Tên]] đã viết sẽ trỏ sang người kia
        for f in files:
            stem = Path(f.rel).stem.casefold()
            if f.untouched and f.key not in done and stem not in taken \
                    and stem in {c.casefold() for c in cands.get(f.key, ())}:
                taken.add(stem)
                done.add(f.key)
                out[f.rel] = f.key
        for key in keys:
            if key in done:
                continue
            for stem in cands[key]:
                if stem.casefold() in taken:
                    continue
                taken.add(stem.casefold())
                # file cũ chỉ khác hoa / thường (hoặc NFD): dùng lại đúng tên đang có, không tạo file thứ hai
                out[current.get(stem.casefold(), f"{DIR}/{stem}.md")] = key
                break
        return out

    def _promote(self, f: _File, has_dossier: set[str], res: Result) -> bool:
        """File danh bạ chủ đã viết vào → hồ sơ thật 01-People/<tên>.md (nguyên văn, bỏ dòng chú thích máy)."""
        body = _strip_note(f.text)
        if f.key and f.key in has_dossier:
            # đã có hồ sơ (vd iPhone đẩy lại file danh bạ sau khi máy chuyển): không nhân đôi hồ sơ. Giống hệt → bỏ
            same = any(self._same(r["path"], body) for r in self.index.people_notes(f.key))
            if same and self.vault.remove_machine(f.rel, message="danh bạ: bỏ bản trùng hồ sơ", expect=f.raw,
                                                  commit=False):
                res.removed += 1
                return True
            res.conflict += 1
            return False
        stem = Path(f.rel).stem
        taken = {Path(p).stem.casefold() for p in self.index.all_paths()}
        dest = next((f"{PEOPLE}/{s}.md" for s in (stem, *(f"{stem} {n}" for n in range(2, 100)))
                     if s.casefold() not in taken), None)
        if dest is None:
            res.conflict += 1
            return False
        if self.vault.promote_machine(f.rel, dest, body, expect=f.raw, message="danh bạ: lập hồ sơ từ danh bạ"):
            res.promoted += 1
            return True
        return False                                       # vừa đổi (chủ đang đồng bộ): lượt sau

    def _same(self, rel: str, body: str) -> bool:
        try:
            return self.vault.read(rel)[0].replace("\r\n", "\n").strip() == body.replace("\r\n", "\n").strip()
        except (VaultError, OSError):
            return False

    def run_once(self) -> Result:
        res = Result()
        table = self.table()
        recent = self.recent()                             # comm-radar tắt → Unavailable: không đổi gì
        st = self._load()
        written: dict[str, str] = st["written"]
        dismissed = {table.current_key(k) for k in st["dismissed"]}
        files = self._scan(table)
        on_disk = {nfc(f.rel).casefold() for f in files}
        # chủ xoá file máy đã tạo → không tạo lại người đó
        for rel in [r for r in written if nfc(r).casefold() not in on_disk]:
            dismissed.add(table.current_key(written.pop(rel)))
            res.dismissed += 1
        self.index.refresh(force=True)
        has_dossier = {table.current_key(r["person_key"]) for r in self.index.people_with_key()}
        desired = self._desired(table, recent, dismissed, files, has_dossier)
        now = self.clock()
        clean = st["v"] < ALIASES_V
        cleaned_all = True
        for f in files:
            try:
                if not f.untouched:
                    try:
                        stt = self.vault.machine_path(f.rel).stat()
                    except OSError:
                        continue
                    if now - max(stt.st_mtime, stt.st_ctime) < self.quiet_s:
                        res.waiting += 1
                        written[f.rel] = f.key or written.get(f.rel, "")
                        continue
                    if self._promote(f, has_dossier, res):
                        written.pop(f.rel, None)
                    else:
                        written[f.rel] = f.key or written.get(f.rel, "")
                    continue
                key = desired.get(f.rel)
                if key is None:
                    if self.vault.remove_machine(f.rel, message="danh bạ: bỏ", expect=f.raw, commit=False):
                        written.pop(f.rel, None)
                        res.removed += 1
                    continue
                text = f.text
                if clean:                                  # bản cũ: bỏ mọi tên đã gộp khỏi aliases, giữ tên chủ thêm
                    e = table.by_key(key)
                    names = [Path(f.rel).stem] + ([e.label, *e.names] if e else [])
                    text = drop_machine_aliases(text, names) or text
                if f.key != key or str(split_frontmatter(text)[0].get("person_key") or "") != key:
                    # gộp người / mã cũ: chỉ đổi dòng person_key, giữ cách gọi chủ tự thêm vào aliases
                    text = set_person_key(text, key, by_llm=False)
                if text != f.text:
                    if self.vault.write_machine(f.rel, text, message="danh bạ", expect=f.raw, commit=False):
                        res.updated += 1
                    elif clean:
                        cleaned_all = False               # chủ vừa sửa: lượt sau dọn tiếp
                written[f.rel] = key
            except (VaultError, OSError) as exc:           # một file lỗi không làm hỏng cả lượt
                cleaned_all = False
                log.warning("danh bạ: bỏ qua một file (%s)", type(exc).__name__)
        have = {nfc(f.rel).casefold() for f in files}
        for rel, key in desired.items():
            if nfc(rel).casefold() in have or res.created >= MAX_CREATE:
                continue
            e = table.by_key(key)
            if e is None:
                continue
            try:
                if self.vault.write_machine(rel, render(key, e.label),
                                            message="danh bạ", expect=None, commit=False):
                    written[rel] = key
                    res.created += 1
            except (VaultError, OSError) as exc:
                log.warning("danh bạ: không tạo được một file (%s)", type(exc).__name__)
        written = {r: k for r, k in written.items() if k}
        res.total = len(written)
        self._save({"written": dict(sorted(written.items())), "dismissed": sorted(dismissed),
                    "v": ALIASES_V if (not clean or cleaned_all) else st["v"]})
        if res.created or res.updated or res.removed or res.promoted:
            self.vault.commit_dir(DIR, "danh bạ gợi ý tên")
        return res

    def tick(self) -> Result | None:
        try:
            res = self.run_once()
        except Exception as exc:          # luồng nền không được chết; log không ghi tên / nội dung
            log.warning("danh bạ: bỏ lượt (%s)", type(exc).__name__)
            return None
        self.last = res
        if res.created or res.updated or res.removed or res.promoted or res.dismissed or res.conflict:
            log.info("danh bạ: tạo %d, sửa %d, bỏ %d, lập hồ sơ %d, chủ xoá %d, chờ %d, trùng hồ sơ %d, tổng %d",
                     res.created, res.updated, res.removed, res.promoted, res.dismissed, res.waiting, res.conflict,
                     res.total)
        return res
