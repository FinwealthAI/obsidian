"""Bảng bí danh CHUNG do comm-radar giữ: chỉ ĐỌC qua `GET /internal/aliases` (token ALIASES_READ_TOKEN), giữ bản sao
(bộ nhớ + tệp 600) để comm-radar tắt vẫn che được. Chưa TỪNG có bảng (không API, không bản sao) → AliasUnavailable:
máy chủ không trả nội dung ghi chú (fail-closed, như central-brain).

Mỗi mục: key (mã người cố định ng-…), alias (mã NG-… hoặc bí danh cũ chủ gõ), names, display (tên thường gọi),
phones, emails, previous_aliases. `moved`: mã người cũ → mã còn lại sau khi gộp. Log không ghi tên người.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)


class AliasUnavailable(RuntimeError):
    pass


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", " ".join(str(text or "").split()))


@dataclass(frozen=True)
class Entry:
    key: str
    alias: str
    names: tuple[str, ...]
    display: str = ""
    phones: tuple[str, ...] = ()
    emails: tuple[str, ...] = ()
    previous_aliases: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        """Tên ghi ra file cho chủ đọc: tên thường gọi, không có thì cách gọi đầu."""
        return self.display or (self.names[0] if self.names else self.alias)


def _strs(value: Any, limit: int = 50, max_len: int = 120) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(s for s in (nfc(v) for v in value if isinstance(v, str)) if s and len(s) <= max_len)[:limit]


@dataclass
class AliasTable:
    entries: list[Entry] = field(default_factory=list)
    moved: dict[str, str] = field(default_factory=dict)
    version: Any = None

    @classmethod
    def parse(cls, body: Any) -> "AliasTable":
        if not isinstance(body, dict) or not isinstance(body.get("entries"), list):
            raise ValueError("bảng bí danh không đúng dạng")
        entries = []
        for raw in body["entries"]:
            if not isinstance(raw, dict):
                continue
            alias = nfc(raw.get("alias") or "")
            if not alias or len(alias) > 40:
                continue
            key = str(raw.get("key") or "").strip()
            entries.append(Entry(key=key if len(key) <= 40 else "", alias=alias, names=_strs(raw.get("names")),
                                 display=nfc(raw.get("display") or "")[:100], phones=_strs(raw.get("phones")),
                                 emails=_strs(raw.get("emails")),
                                 previous_aliases=_strs(raw.get("previous_aliases"), max_len=40)))
        moved_raw = body.get("moved") if isinstance(body.get("moved"), dict) else {}
        moved = {str(k): str(v) for k, v in moved_raw.items() if isinstance(k, str) and isinstance(v, str) and k and v}
        return cls(entries=entries, moved=moved, version=body.get("version"))

    def current_key(self, key: str) -> str:
        """Mã người cũ (đã gộp) → mã còn sống; đi tối đa 10 bước, chống vòng."""
        seen: set[str] = set()
        while key in self.moved and key not in seen and len(seen) < 10:
            seen.add(key)
            key = self.moved[key]
        return key

    def by_key(self, key: str) -> Entry | None:
        key = self.current_key(key)
        return next((e for e in self.entries if e.key and e.key == key), None)

    def by_alias(self, alias: str) -> Entry | None:
        """Mã hiện tại hoặc bí danh cũ (không phân biệt hoa thường) → mục."""
        a = nfc(alias).lower()
        if not a:
            return None
        for e in self.entries:
            if e.alias.lower() == a or any(p.lower() == a for p in e.previous_aliases):
                return e
        return None


class SharedAliases:
    """Hỏi lại API sau mỗi `ttl_s`; lỗi thì giữ bảng đang có, rồi bản sao trên đĩa; không có gì → AliasUnavailable."""

    def __init__(self, url: str, token: str, cache_file: Path | None, *, ttl_s: float = 60.0, timeout_s: float = 2.0,
                 clock: Callable[[], float] = time.monotonic, opener: Callable[..., Any] = urllib.request.urlopen):
        self.url, self.token, self.cache_file = url, token, cache_file
        self.ttl_s, self.timeout_s = ttl_s, timeout_s
        self._clock, self._open = clock, opener
        self._lock = threading.Lock()
        self._table: AliasTable | None = None
        self._checked_at: float | None = None
        self._state = ""

    def _note(self, state: str) -> None:
        if state != self._state:
            self._state = state
            log.warning("bảng bí danh: %s", state)

    def _fetch(self) -> tuple[dict, AliasTable]:
        req = urllib.request.Request(self.url, headers={"Authorization": f"Bearer {self.token}",
                                                        "Accept": "application/json"})
        try:
            with self._open(req, timeout=self.timeout_s) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise AliasUnavailable(f"comm-radar trả mã {exc.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise AliasUnavailable("không kết nối được comm-radar") from None
        except ValueError:
            raise AliasUnavailable("comm-radar trả dữ liệu không phải JSON") from None
        try:
            return body, AliasTable.parse(body)
        except ValueError as exc:
            raise AliasUnavailable(str(exc)) from None

    def _read_cache(self) -> AliasTable | None:
        if not self.cache_file:
            return None
        try:
            return AliasTable.parse(json.loads(self.cache_file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return None

    def _write_cache(self, body: dict) -> None:
        if not self.cache_file:
            return
        path = self.cache_file
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"entries": body.get("entries", []), "moved": body.get("moved") or {},
                           "version": body.get("version")}, fh, ensure_ascii=False)
            os.replace(tmp, path)
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            self._note(f"không ghi được bản sao ({type(exc).__name__})")

    def cached_table(self) -> AliasTable:
        """Bảng đang giữ trong bộ nhớ hoặc bản sao trên đĩa — KHÔNG gọi mạng (API nội bộ do comm-radar gọi vào không
        được gọi ngược comm-radar). Chưa có gì → AliasUnavailable."""
        with self._lock:
            if self._table is None:
                self._table = self._read_cache()
            if self._table is None:
                raise AliasUnavailable("chưa có bảng bí danh (chưa từng tải được, không có bản sao)")
            return self._table

    def table(self) -> AliasTable:
        with self._lock:
            now = self._clock()
            wait = self.ttl_s if self._table is not None else min(self.ttl_s, 5.0)   # chưa có bảng: thử lại sớm
            if self._checked_at is None or now - self._checked_at >= wait:
                self._checked_at = now
                try:
                    body, table = self._fetch()
                    self._table = table
                    self._write_cache(body)
                    self._note(f"đã nhận bảng ({len(table.entries)} mục, phiên bản {table.version})")
                except AliasUnavailable as exc:
                    if self._table is None:
                        self._table = self._read_cache()
                    self._note(f"{exc}; {'dùng bản đang giữ' if self._table else 'CHƯA có bảng — chặn trả nội dung'}")
            if self._table is None:
                raise AliasUnavailable("chưa có bảng bí danh từ comm-radar (chưa từng tải được, không có bản sao)")
            return self._table
