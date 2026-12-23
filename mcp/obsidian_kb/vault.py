"""Đọc / ghi file trong vault an toàn.

- Đường dẫn: tương đối, NFC, chỉ `.md`, chỉ trong các thư mục cho phép, không thành phần ẩn (`.obsidian`, `.trash`,
  `.git`…), không symlink ở bất kỳ cấp nào, sau khi resolve vẫn nằm trong vault.
- Tên file từ iPhone có thể là NFD: so khớp theo NFC.
- Ghi: giữ khoá `vault.lock` (chung với timer chụp git) suốt đọc → kiểm `version` → ghi nguyên tử (tmp + fsync + rename)
  → `git commit` đúng file đó. Tạo mới dùng O_EXCL: không bao giờ đè file trùng tên.
"""

from __future__ import annotations

import fcntl
import hashlib
import logging
import os
import re
import secrets
import subprocess
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger(__name__)

FOLDERS = ("00-Inbox", "01-People", "02-Meetings", "03-Policies", "04-Me", "99-Templates")
WRITABLE = ("00-Inbox", "01-People", "02-Meetings", "03-Policies", "04-Me")
# thông tin của chính chủ (sức khoẻ, tài chính…): KHÔNG vào chỉ mục / search / list / read_note — chỉ get_owner_profile
PRIVATE = ("04-Me",)
MAX_FILE = 512 * 1024
# chờ khoá vault ngắn hơn requestTimeoutMs (20 s) của central-brain: hết giờ thì báo bận, KHÔNG ghi muộn sau khi bên gọi
# đã bỏ cuộc (bên gọi thử lại sẽ thành ghi đôi)
LOCK_TIMEOUT_S = 12.0
FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(?:(.*?)\r?\n)?---[ \t]*(?:\r?\n|\Z)", re.S)
BAD_NAME = set('/\\:*?"<>|#^[]') | {"\0"}


class VaultError(ValueError):
    pass


class Conflict(VaultError):
    """File đã đổi (chủ vừa sửa trên iPhone) hoặc đã có: không ghi đè."""


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text or "")


def version_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def safe_filename(title: str, max_len: int = 100) -> str:
    """Tiêu đề → tên file (không đuôi): bỏ ký tự cấm, gộp khoảng trắng, không bắt đầu bằng dấu chấm."""
    t = "".join(" " if ch in BAD_NAME or ord(ch) < 32 else ch for ch in nfc(title))
    t = " ".join(t.split()).strip(" .")
    if not t:
        raise VaultError("tiêu đề trống")
    return t[:max_len].rstrip(" .")


def split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """'---\\nyaml\\n---\\nthân' → (dict, thân). YAML lỗi → ({}, nguyên văn)."""
    m = FRONTMATTER_RE.match(text)
    if m:
        try:
            data = yaml.safe_load(m.group(1) or "") or {}
            if isinstance(data, dict):
                return data, text[m.end():]
        except yaml.YAMLError:
            pass
    return {}, text


def join_frontmatter(fm: dict[str, Any], body: str) -> str:
    raw = yaml.safe_dump(fm, allow_unicode=True, sort_keys=False, default_flow_style=None).strip()
    if raw.startswith("{") and fm:                   # mọi giá trị đều là chữ/số: PyYAML gói cả khối thành {a: b}, khó đọc và khó sửa tay
        raw = yaml.safe_dump(fm, allow_unicode=True, sort_keys=False, default_flow_style=False).strip()
    return f"---\n{raw}\n---\n{body.lstrip(chr(10))}"


def machine_owned(parts: list[str] | str) -> bool:
    """Đường dẫn (bỏ thư mục gốc) có thành phần bắt đầu bằng "_" → vùng máy quản lý."""
    if isinstance(parts, str):
        parts = parts.split("/")[1:]
    return any(p.startswith("_") for p in parts)


class Vault:
    def __init__(self, root: Path, git_dir: Path | None, lock_file: Path):
        self.root = Path(root)
        self.git_dir = Path(git_dir) if git_dir else None
        self.lock_file = Path(lock_file)

    # ------------------------------------------------------------------ đường dẫn
    def check(self, rel: str, *, writable: bool = False, machine: bool = False) -> str:
        """Kiểm tra và chuẩn hoá đường dẫn tương đối (NFC, '/').

        Vùng MÁY QUẢN LÝ (thành phần bắt đầu bằng "_", vd `01-People/_Chưa nhận ra.md`): máy chủ tự viết lại, agent
        không đọc / ghi (machine=False → từ chối); chỉ write_machine (machine=True) ghi, và chỉ vào vùng đó."""
        rel = nfc(str(rel or "")).strip()
        if not rel or "\0" in rel or "\\" in rel or rel.startswith("/") or len(rel) > 300:
            raise VaultError("đường dẫn không hợp lệ")
        parts = rel.split("/")
        if any(p in ("", ".", "..") or p.startswith(".") for p in parts):
            raise VaultError("đường dẫn không hợp lệ")
        if not rel.endswith(".md"):
            raise VaultError("chỉ đọc / ghi file .md")
        if parts[0] not in (WRITABLE if writable else FOLDERS) or len(parts) < 2:
            raise VaultError("ngoài các thư mục của kho" if not writable else "không ghi vào thư mục này")
        if machine_owned(parts[1:]) != machine:
            raise VaultError("vùng máy quản lý: chỉ máy chủ tự viết" if not machine else "không phải vùng máy quản lý")
        return "/".join(parts)

    def _locate(self, rel: str) -> Path:
        """Đường dẫn thật trên đĩa (khớp NFC/NFD từng cấp); chưa có thì trả đường dẫn NFC. Chặn symlink."""
        cur = self.root
        for part in rel.split("/"):
            nxt = cur / part
            if not os.path.lexists(nxt) and cur.is_dir():
                for child in os.listdir(cur):
                    if nfc(child) == part:
                        nxt = cur / child
                        break
            if os.path.islink(nxt):
                raise VaultError("đường dẫn không hợp lệ (symlink)")
            cur = nxt
        root = self.root.resolve()
        if not (cur.resolve() == root or cur.resolve().is_relative_to(root)):
            raise VaultError("đường dẫn ra ngoài kho")
        return cur

    def path(self, rel: str, *, writable: bool = False) -> Path:
        return self._locate(self.check(rel, writable=writable))

    def exists(self, rel: str) -> bool:
        try:
            return self.path(rel).is_file()
        except VaultError:
            return False

    def iter_notes(self) -> Iterator[tuple[str, os.stat_result]]:
        """(đường dẫn NFC, stat) mọi file .md trong các thư mục cho phép; bỏ file / thư mục ẩn và symlink."""
        for top in FOLDERS:
            if top in PRIVATE:
                continue
            base = self.root / top
            if not base.is_dir() or base.is_symlink():
                continue
            for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
                # "." ẩn; "_" vùng máy quản lý (máy tự viết, agent không đọc — xem check)
                dirnames[:] = [d for d in dirnames if not d.startswith((".", "_"))
                               and not os.path.islink(os.path.join(dirpath, d))]
                for f in filenames:
                    full = os.path.join(dirpath, f)
                    # bản xung đột đồng bộ (vd "x.sync-conflict-…md"): không đưa agent đọc / sửa nhầm; chủ xử lý trên Obsidian
                    if (f.startswith((".", "_")) or not f.endswith(".md") or os.path.islink(full)
                            or ".sync-conflict-" in f or ".conflict" in f.lower()):
                        continue
                    rel = nfc(os.path.relpath(full, self.root).replace(os.sep, "/"))
                    try:
                        yield rel, os.stat(full)
                    except OSError:
                        continue

    # ------------------------------------------------------------------ đọc
    def read(self, rel: str) -> tuple[str, str]:
        p = self.path(rel)
        if not p.is_file():
            raise VaultError("không có ghi chú này")
        data = p.read_bytes()
        if len(data) > MAX_FILE:
            raise VaultError("ghi chú quá lớn")
        return data.decode("utf-8", errors="replace"), version_of(data)

    # ------------------------------------------------------------------ ghi
    @contextmanager
    def locked(self, timeout_s: float = LOCK_TIMEOUT_S):
        self.lock_file.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.lock_file, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            import time
            deadline = time.monotonic() + timeout_s
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > deadline:
                        raise VaultError("kho đang bận (đang chụp / sao lưu), thử lại sau") from None
                    time.sleep(0.1)
            yield
        finally:
            os.close(fd)

    def edit(self, rel: str, change: Callable[[str | None], str], *, expect_version: str | None = None,
             create_only: bool = False, require_version: bool = False, message: str = "") -> tuple[str, str]:
        """Đọc → change(nội dung hiện tại | None nếu chưa có) → ghi. Trả (đường dẫn NFC, version mới).

        create_only: file đã có → Conflict. require_version: file đã có mà version khác / thiếu → Conflict."""
        rel = self.check(rel, writable=True)
        with self.locked():
            p = self._locate(rel)
            current: str | None = None
            if p.exists():
                if create_only:
                    raise Conflict("đã có ghi chú cùng tên")
                data = p.read_bytes()
                if (require_version or expect_version) and expect_version != version_of(data):
                    raise Conflict("ghi chú đã đổi từ lần đọc trước (chủ vừa sửa?) — đọc lại rồi làm lại")
                try:
                    current = data.decode("utf-8")
                except UnicodeDecodeError:
                    raise VaultError("ghi chú không phải UTF-8 hợp lệ: sửa trên Obsidian") from None
            elif expect_version:
                # đã đọc bản có sẵn mà giờ không còn (chủ xoá / đổi tên trên iPhone): không tạo lại file ma
                raise Conflict("ghi chú đã bị xoá hoặc đổi tên từ lần đọc trước")
            new = change(current)
            out = new.encode("utf-8")
            if current is not None and new == current:
                return rel, version_of(out)           # không đổi: không ghi (khỏi đồng bộ lại / reset cửa sổ yên lặng)
            if len(out) > MAX_FILE:
                raise VaultError("ghi chú quá lớn")
            self._write_atomic(p, out, create=current is None)
            self._commit(rel, message or f"mcp: {rel}")
            return rel, version_of(out)

    def machine_path(self, rel: str) -> Path:
        return self._locate(self.check(rel, writable=True, machine=True))

    def read_machine(self, rel: str) -> tuple[str | None, bytes | None]:
        """Đọc file vùng máy quản lý (chủ có thể đã tick trên iPhone). Chưa có → (None, None)."""
        p = self.machine_path(rel)
        if not p.is_file():
            return None, None
        data = p.read_bytes()
        if len(data) > MAX_FILE:
            raise VaultError("ghi chú quá lớn")
        return data.decode("utf-8", errors="replace"), data

    def write_machine(self, rel: str, text: str, *, message: str, expect: Any = ..., commit: bool = True) -> bool:
        """Viết lại một file vùng máy quản lý (chỉ khi nội dung đổi). Trả True nếu đã ghi.

        expect: nội dung (bytes) máy đã đọc trước đó, None = lúc đọc chưa có file; file đã khác (chủ vừa đồng bộ lên
        trong lúc máy xử lý) → không ghi, lượt sau làm lại. Bỏ trống = không kiểm."""
        rel = self.check(rel, writable=True, machine=True)
        data = text.encode("utf-8")
        if len(data) > MAX_FILE:
            raise VaultError("ghi chú quá lớn")
        with self.locked():
            p = self._locate(rel)
            now = p.read_bytes() if p.is_file() else None
            if expect is not ... and now != expect:
                return False
            if now == data:
                return False
            self._write_atomic(p, data, create=not p.exists())
            if commit:
                self._commit(rel, message)
            return True

    def remove_machine(self, rel: str, *, message: str, expect: Any = ..., commit: bool = True) -> bool:
        """Xoá một file vùng máy quản lý (vd người đã gộp). Trả True nếu đã xoá. expect: như write_machine — file đã
        khác bản máy đọc → không xoá."""
        rel = self.check(rel, writable=True, machine=True)
        with self.locked():
            p = self._locate(rel)
            if not p.is_file():
                return False
            if expect is not ... and p.read_bytes() != expect:
                return False
            disk_rel = os.path.relpath(p, self.root)      # tên trên đĩa (có thể NFD) — tính trước khi xoá
            p.unlink()
            if commit:
                self._commit(rel, message, disk_rel=disk_rel)
            return True

    def promote_machine(self, rel: str, dest: str, text: str, *, expect: bytes, message: str) -> bool:
        """Chuyển một file vùng máy quản lý thành ghi chú của chủ (vd danh bạ → hồ sơ) trong MỘT lần khoá: file nguồn
        phải còn đúng bản máy đã đọc (`expect`), đích chưa có (có → Conflict). Ghi đích trước rồi mới xoá nguồn: lỗi giữa
        chừng thì nguồn vẫn còn, không mất chữ chủ viết. Trả False nếu nguồn đã đổi / mất (lượt sau làm lại)."""
        rel = self.check(rel, writable=True, machine=True)
        dest = self.check(dest, writable=True)
        data = text.encode("utf-8")
        if len(data) > MAX_FILE:
            raise VaultError("ghi chú quá lớn")
        with self.locked():
            p = self._locate(rel)
            if not p.is_file() or p.read_bytes() != expect:
                return False
            d = self._locate(dest)
            if os.path.lexists(d):
                raise Conflict("đã có ghi chú cùng tên")
            self._write_atomic(d, data, create=True)
            disk_rel = os.path.relpath(p, self.root)
            p.unlink()
            self._commit(dest, message)
            self._commit(rel, message, disk_rel=disk_rel)
            return True

    def list_machine(self, rel_dir: str) -> list[str]:
        """File .md trong một thư mục vùng máy quản lý (không đệ quy, bỏ symlink / file ẩn), đường dẫn NFC."""
        probe = self.check(f"{rel_dir}/x.md", writable=True, machine=True)
        d = self._locate(probe).parent
        if not d.is_dir() or os.path.islink(d):
            return []
        out = []
        for child in sorted(os.listdir(d)):
            p = d / child
            if child.startswith(".") or not child.endswith(".md") or os.path.islink(p) or not p.is_file():
                continue
            out.append(f"{probe.rsplit('/', 1)[0]}/{nfc(child)}")
        return out

    def commit_dir(self, rel_dir: str, message: str) -> None:
        """Một commit cho mọi thay đổi trong thư mục (máy ghi nhiều file một lượt với commit=False)."""
        if not self.git_dir or not self.git_dir.is_dir():
            return
        probe = self.check(f"{rel_dir}/x.md", writable=True, machine=True)
        d = self._locate(probe).parent
        disk_rel = os.path.relpath(d, self.root)
        base = ["git", f"--git-dir={self.git_dir}", f"--work-tree={self.root}", "-c", "core.quotepath=off",
                "-c", "user.name=obsidian-kb", "-c", "user.email=obsidian-kb@localhost"]
        with self.locked():
            try:
                subprocess.run([*base, "add", "-A", "--", disk_rel], check=True, capture_output=True, timeout=30)
                diff = subprocess.run([*base, "diff", "--cached", "--quiet", "--", disk_rel], capture_output=True,
                                      timeout=30)
                if diff.returncode:
                    subprocess.run([*base, "commit", "-q", "-m", message, "--", disk_rel], check=True,
                                   capture_output=True, timeout=30)
            except (subprocess.SubprocessError, OSError) as exc:
                log.warning("git commit thư mục máy quản lý thất bại (%s) — để timer chụp commit", type(exc).__name__)

    def _write_atomic(self, p: Path, data: bytes, *, create: bool) -> None:
        p.parent.mkdir(parents=True, exist_ok=True)
        if os.path.islink(p.parent):
            raise VaultError("đường dẫn không hợp lệ (symlink)")
        tmp = p.with_name(f".{p.name}.{secrets.token_hex(6)}.tmp")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            if create:
                try:
                    os.link(tmp, p)        # tạo mới nguyên tử, KHÔNG đè (không có lúc file rỗng cho WebDAV thấy)
                except FileExistsError:
                    raise Conflict("đã có ghi chú cùng tên") from None
            else:
                os.replace(tmp, p)
        finally:
            tmp.unlink(missing_ok=True)

    def _commit(self, rel: str, message: str, *, disk_rel: str | None = None) -> None:
        if not self.git_dir or not self.git_dir.is_dir():
            return
        base = ["git", f"--git-dir={self.git_dir}", f"--work-tree={self.root}", "-c", "core.quotepath=off",
                "-c", "user.name=obsidian-kb", "-c", "user.email=obsidian-kb@localhost"]
        disk_rel = disk_rel or os.path.relpath(self._locate(rel), self.root)
        try:
            subprocess.run([*base, "add", "--", disk_rel], check=True, capture_output=True, timeout=30)
            diff = subprocess.run([*base, "diff", "--cached", "--quiet", "--", disk_rel], capture_output=True, timeout=30)
            if diff.returncode:
                subprocess.run([*base, "commit", "-q", "-m", message, "--", disk_rel], check=True, capture_output=True,
                               timeout=30)
        except (subprocess.SubprocessError, OSError) as exc:
            # file ĐÃ ghi xong: báo lỗi thì agent thử lại → ghi đôi. Timer chụp 5 phút sẽ commit sau. Log không ghi tên file.
            log.warning("git commit sau khi ghi thất bại (%s) — để timer chụp commit", type(exc).__name__)
