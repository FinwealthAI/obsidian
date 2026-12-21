"""Tự gắn `person_key` cho hồ sơ người: chủ chỉ đặt tên file là tên người, KHÔNG phải nhớ / gõ mã ng-….

Mỗi lượt (luồng nền của MCP, 5 phút/lần):
- Hồ sơ 01-People chưa có `person_key` và chủ đã NGỪNG SỬA ≥ `quiet_s` (mặc định 30 phút: đang gõ trên iPhone thì không
  đụng, tránh xung đột Remotely Save) → gửi tên file + tiêu đề + `aliases` tới comm-radar `POST /internal/aliases/match`
  (code khớp trước, không chắc thì LLM trên máy xét khi GPU rảnh).
- Mọi tên của hồ sơ chỉ về ĐÚNG MỘT người (và chưa hồ sơ nào khác giữ mã đó) → ghi `person_key` vào frontmatter MỘT lần
  (sửa đúng dòng đó, giữ nguyên phần còn lại; khớp nhờ LLM thì thêm `person_key_by: llm` để chủ soát). File đổi trong lúc
  chờ API → huỷ, lượt sau làm lại.
- Không nhận ra / nhiều người / trùng hồ sơ → KHÔNG đụng file của chủ; liệt kê trong file máy quản lý
  `01-People/_Chưa nhận ra.md` (chỉ chủ xem trên Obsidian, MCP không đọc vùng "_"). Chủ sửa ở bảng bí danh comm-radar
  (một nơi duy nhất) hoặc ghi `person_key: none` cho người không có trong comm-radar.
Log chỉ ghi số đếm, không ghi tên người / tên file.
"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .aliases import AliasTable
from .index import PERSON_KEY_RE, Index, title_of
from .vault import FRONTMATTER_RE, Conflict, Vault, VaultError, machine_owned, nfc, split_frontmatter

log = logging.getLogger(__name__)

PEOPLE = "01-People"
REPORT = f"{PEOPLE}/_Chưa nhận ra.md"
NONE_VALUES = {"none", "không", "khong", "no", "-"}
MATCHED = ("code", "llm")
MAX_NAMES = 10
REASONS = {
    "nomatch": "không thấy trong bảng bí danh comm-radar",
    "pending": "comm-radar đang nhờ LLM xét, chờ lượt sau",
    "many": "các tên chỉ về nhiều người khác nhau",
    "taken": "người này đã có hồ sơ khác",
    "badkey": "person_key sai dạng (đúng dạng ng-… hoặc none)",
    "badfm": "frontmatter (phần --- đầu file) sai cú pháp YAML",
    "error": "không đọc / ghi được file (vd không phải UTF-8)",
}


class MatchUnavailable(RuntimeError):
    pass


class NameMatcher:
    """POST /internal/aliases/match — cùng token đọc bảng bí danh. Trả {tên: (key, by)}."""

    def __init__(self, url: str, token: str, *, timeout_s: float = 15.0,
                 opener: Callable[..., Any] = urllib.request.urlopen):
        self.url, self.token, self.timeout_s, self._open = url, token, timeout_s, opener

    def __call__(self, names: list[str]) -> dict[str, tuple[str, str]]:
        out: dict[str, tuple[str, str]] = {}
        for i in range(0, len(names), 100):
            body = json.dumps({"names": names[i:i + 100]}).encode()
            req = urllib.request.Request(self.url, data=body, method="POST", headers={
                "Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
            try:
                with self._open(req, timeout=self.timeout_s) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                raise MatchUnavailable(f"comm-radar trả mã {exc.code}") from None
            except (urllib.error.URLError, TimeoutError, OSError, ValueError):
                raise MatchUnavailable("không hỏi được comm-radar") from None
            for m in data.get("matches") or [] if isinstance(data, dict) else []:
                if isinstance(m, dict) and isinstance(m.get("name"), str):
                    out[nfc(m["name"])] = (str(m.get("key") or ""), str(m.get("by") or ""))
        return out


def match_url(aliases_url: str) -> str:
    return aliases_url.rstrip("/") + "/match"


def names_of(rel: str, fm: dict[str, Any], body: str) -> list[str]:
    """Tên để hỏi: tên file, tiêu đề H1, aliases (bỏ trùng, bỏ chỗ trống của mẫu)."""
    raw: list[Any] = [Path(rel).stem, title_of(rel, fm, body)]
    al = fm.get("aliases")
    raw += [al] if isinstance(al, str) else list(al) if isinstance(al, list) else []
    out: list[str] = []
    for n in raw:
        n = " ".join(nfc(str(n or "")).split())
        if n and "{{" not in n and len(n) <= 100 and n.lower() not in {x.lower() for x in out}:
            out.append(n)
    return out[:MAX_NAMES]


def set_person_key(text: str, key: str, *, by_llm: bool) -> str:
    """Ghi person_key vào frontmatter, chỉ sửa / thêm đúng dòng đó (giữ nguyên cách chủ viết phần còn lại)."""
    m = FRONTMATTER_RE.match(text)
    nl = "\r\n" if m and "\r\n" in m.group(0) else "\n"
    lines = nl.join([f"person_key: {key}"] + (["person_key_by: llm"] if by_llm else []))
    if not m:
        return "---\n" + lines + "\n---\n" + text
    inner = m.group(1)
    if inner is None:                                   # frontmatter rỗng "---\n---"
        return "---" + nl + lines + nl + "---" + nl + text[m.end():]
    inner = re.sub(r"^person_key_by[ \t]*:[^\r\n]*(?:\r?\n|\Z)", "", inner, flags=re.M)
    pat = re.compile(r"^person_key[ \t]*:[^\r\n]*(?=\r?$)", re.M)     # re.M: "$" không khớp trước "\r\n"
    if pat.search(inner):
        inner = pat.sub(lambda _m: lines, inner, count=1)
    else:
        inner = lines + (nl + inner if inner else "")
    return text[:m.start(1)] + inner.rstrip("\r\n") + text[m.end(1):]


@dataclass
class Result:
    linked: int = 0
    waiting: int = 0           # chưa đủ yên / đang chờ LLM
    unresolved: list[tuple[str, str]] = field(default_factory=list)   # (đường dẫn, lý do)


def frontmatter_broken(text: str) -> bool:
    """Có khối --- nhưng YAML lỗi / không phải dict (split_frontmatter nuốt lỗi và trả {})."""
    m = FRONTMATTER_RE.match(text)
    if not m or not (m.group(1) or "").strip():
        return False
    try:
        return not isinstance(yaml.safe_load(m.group(1)), dict)
    except yaml.YAMLError:
        return True


def _key_state(fm: dict[str, Any]) -> str:
    """'' chưa có | 'none' chủ bảo bỏ qua | 'ok' đúng dạng | 'bad' sai dạng."""
    v = fm.get("person_key")
    s = "" if v is None else str(v).strip()
    if not s:
        return ""
    if s.lower() in NONE_VALUES:
        return "none"
    return "ok" if PERSON_KEY_RE.match(s) else "bad"


class AutoLinker:
    def __init__(self, vault: Vault, index: Index, table: Callable[[], AliasTable], match: Callable[[list[str]], dict],
                 *, quiet_s: float = 1800.0, clock: Callable[[], float] = time.time):
        self.vault, self.index, self.table, self.match = vault, index, table, match
        self.quiet_s, self.clock = quiet_s, clock
        self.last: Result | None = None

    def run_once(self) -> Result:
        res = Result()
        self.index.refresh(force=True)
        table = self.table()
        now = self.clock()
        todo: list[tuple[str, str, list[str]]] = []      # (đường dẫn, version, tên)
        for rel in sorted(self.index.all_paths()):
            if not rel.startswith(PEOPLE + "/") or machine_owned(rel):
                continue
            try:
                p = self.vault.path(rel)
                st = p.stat()
                text, version = self.vault.read(rel)
            except (VaultError, OSError):
                continue
            if frontmatter_broken(text):
                res.unresolved.append((rel, "badfm"))
                continue
            fm, body = split_frontmatter(text)
            state = _key_state(fm)
            if state in ("ok", "none"):
                continue
            if state == "bad":
                res.unresolved.append((rel, "badkey"))
                continue
            if now - max(st.st_mtime, st.st_ctime) < self.quiet_s:
                res.waiting += 1
                continue
            names = names_of(rel, fm, body)
            if names:
                todo.append((rel, version, names))
        if todo:
            found = self.match(sorted({n for _, _, ns in todo for n in ns}))
            taken: set[str] = set()          # mã vừa gắn trong lượt này (chỉ mục chưa thấy)
            for rel, version, names in todo:
                self._one(rel, version, names, found, table, res, taken)
            if res.linked:
                self.index.refresh(force=True)
        self.last = res
        return res

    def _one(self, rel: str, version: str, names: list[str], found: dict, table: AliasTable, res: Result,
             taken: set[str]) -> None:
        keys: dict[str, set[str]] = {}
        pending = False
        for n in names:
            key, by = found.get(n, ("", ""))
            if key and by in MATCHED and PERSON_KEY_RE.match(table.current_key(key)):
                keys.setdefault(table.current_key(key), set()).add(by)
            pending = pending or by == "pending"
        if len(keys) > 1:
            res.unresolved.append((rel, "many"))
            return
        if pending or not keys:      # còn tên chờ LLM: chờ đủ kết quả (có thể ra người khác → "many")
            if pending:
                res.waiting += 1
            res.unresolved.append((rel, "pending" if pending else "nomatch"))
            return
        key, bys = next(iter(keys.items()))
        same = {key} | {old for old in table.moved if table.current_key(old) == key}   # cả mã cũ đã gộp
        if same & taken or any(r["path"] != rel for k in same for r in self.index.people_notes(k)):
            res.unresolved.append((rel, "taken"))
            return
        try:
            self.vault.edit(rel, lambda cur: set_person_key(cur or "", key, by_llm="code" not in bys),
                            expect_version=version, require_version=True, message="auto: gắn mã người")
        except Conflict:
            res.waiting += 1         # chủ vừa sửa / xoá / đổi tên trong lúc chờ comm-radar: lượt sau
            return
        except VaultError as exc:    # một file hỏng không làm hỏng cả lượt; log không ghi tên file
            log.warning("gắn mã người: bỏ một file (%s)", type(exc).__name__)
            res.unresolved.append((rel, "error"))
            return
        taken.add(key)
        res.linked += 1

    def report_text(self, res: Result) -> str:
        lines = ["# Hồ sơ chưa nhận ra người", "",
                 "> [!info] Máy tự viết lại file này mỗi 5 phút — sửa ở đây sẽ mất.",
                 "> Hồ sơ người chỉ cần đặt tên file là tên người; máy tự gắn mã sau khi anh ngừng sửa 30 phút.",
                 "> Dòng nào dưới đây: thêm đúng tên đó vào bảng bí danh trên web comm-radar (trang Bí danh), hoặc thêm",
                 "> `aliases:` trong hồ sơ bằng tên người đó đang có ở comm-radar, hoặc ghi `person_key: none` nếu",
                 "> người này không có trong comm-radar.", ""]
        if not res.unresolved:
            lines.append("Không có hồ sơ nào cần xử lý.")
        for rel, why in sorted(res.unresolved):
            lines.append(f"- [[{Path(rel).stem}]] — {REASONS[why]}")
        return "\n".join(lines) + "\n"

    def write_report(self, res: Result) -> bool:
        return self.vault.write_machine(REPORT, self.report_text(res), message="auto: hồ sơ chưa nhận ra")

    def tick(self) -> Result | None:
        """Một lượt cho luồng nền: lỗi (comm-radar tắt, chưa có bảng, kho bận) thì log và chờ lượt sau."""
        try:
            res = self.run_once()
            self.write_report(res)
        except Exception as exc:     # luồng nền không được chết; log không ghi tên / nội dung
            log.warning("gắn mã người: bỏ lượt (%s)", type(exc).__name__)
            return None
        if res.linked or res.unresolved:
            log.info("gắn mã người: đã gắn %d, chưa nhận ra %d, đang chờ %d", res.linked, len(res.unresolved),
                     res.waiting)
        return res
