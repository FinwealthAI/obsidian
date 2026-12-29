"""Lớp chặn trước WebDAV (rclone): KHÔNG cho xoá / đổi tên các thư mục hệ thống của vault qua đồng bộ.

iPhone (Remotely Save) → tailscale serve → davguard 127.0.0.1:WEBDAV_PORT (8751) → rclone 127.0.0.1:RCLONE_PORT (8752).

Trả 403, không chuyển cho rclone:
  - DELETE / MOVE nhắm vào gốc DAV, thư mục vault (VAULT_NAME) hoặc một thư mục hệ thống (00-Inbox, 01-People,
    02-Meetings, 03-Policies, 04-Me, 99-Templates) hoặc thư mục máy quản lý (01-People/_Danh bạ: xoá cả thư mục = máy
    hiểu là chủ bỏ từng người, không tạo lại; 01-People/_Chăm sóc: bản tổng hợp các tuần cũ không dựng lại được) — tức xoá / đổi tên cả thư mục trên giao diện Obsidian;
  - MOVE / COPY có đích (Destination) là một trong các thư mục đó (đè lên thư mục hệ thống).
File và thư mục con bên trong vẫn xoá / đổi tên bình thường (lịch sử git chụp 5 phút giữ bản cũ).
Mọi yêu cầu khác chuyển nguyên cho rclone (rclone tự kiểm mật khẩu). Log chỉ ghi phương thức + tên thư mục hệ thống.
"""

from __future__ import annotations

import http.client
import logging
import os
import posixpath
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

from .vault import FOLDERS

MACHINE_DIRS = ("01-People/_Danh bạ", "01-People/_Chăm sóc", "04-Me/_Bài học soạn tin", "04-Me/_Cách đọc thư", "04-Me/_Cách trích việc", "04-Me/_Cách chăm sóc khách")

log = logging.getLogger("obsidian_kb.davguard")

HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer", "trailers",
       "transfer-encoding", "upgrade"}
METHODS = ("GET", "HEAD", "PUT", "POST", "DELETE", "OPTIONS", "PROPFIND", "PROPPATCH", "MKCOL", "COPY", "MOVE",
           "LOCK", "UNLOCK")
CHUNK = 64 * 1024
MAX_CHUNKED = 200 * 1024 * 1024    # thân gửi kiểu chunked (không có Content-Length): tối đa 200 MB


def _segments(path: str) -> list[str]:
    raw = posixpath.normpath(unquote(urlsplit(path).path or "/"))      # ".." cũng được máy chủ WebDAV gộp lại như vậy
    return [unicodedata.normalize("NFC", p).strip() for p in raw.split("/") if p.strip() and p != "."]


def protected(path: str, vault_name: str) -> str | None:
    """Tên thư mục được bảo vệ mà `path` trỏ đúng vào (không phải file / thư mục con bên trong), hoặc None."""
    parts = _segments(path)
    vault = unicodedata.normalize("NFC", vault_name).casefold()
    if not parts:
        return "/"
    if parts[0].casefold() != vault:
        return None
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2 and parts[1].casefold() in {f.casefold() for f in FOLDERS}:
        return parts[1]
    if "/".join(parts[1:]).casefold() in {d.casefold() for d in MACHINE_DIRS}:
        return "/".join(parts[1:])
    return None


def blocked(method: str, path: str, destination: str | None, vault_name: str) -> str | None:
    """Lý do chặn (tên thư mục), hoặc None nếu cho qua."""
    method = method.upper()
    if method in ("DELETE", "MOVE"):
        hit = protected(path, vault_name)
        if hit:
            return hit
    if method in ("MOVE", "COPY") and destination:
        hit = protected(destination, vault_name)
        if hit:
            return hit
    return None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "obsidian-kb-davguard"
    upstream: tuple[str, int] = ("127.0.0.1", 8752)
    vault_name = "obsidian-kb"

    def log_message(self, fmt, *args):     # không ghi đường dẫn (có thể chứa tên người) vào log
        return

    def _deny(self, folder: str) -> None:
        log.warning("chặn %s thư mục hệ thống %s", self.command, folder if folder in (*FOLDERS, *MACHINE_DIRS, "/") else "(vault)")
        body = f"obsidian-kb: không được xoá / đổi tên thư mục hệ thống ({folder})\n".encode()
        self.send_response(403)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        """(iterable thân yêu cầu, có chunked không) — đọc theo Content-Length hoặc giải chunked."""
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            data, total = [], 0
            while True:
                size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    while self.rfile.readline() not in (b"\r\n", b"\n", b""):
                        pass
                    break
                total += size
                if total > MAX_CHUNKED:
                    raise ValueError("thân yêu cầu quá lớn")
                data.append(self.rfile.read(size))
                self.rfile.readline()
            return b"".join(data), True
        length = int(self.headers.get("Content-Length") or 0)

        def gen(left=length):
            while left > 0:
                piece = self.rfile.read(min(CHUNK, left))
                if not piece:
                    break
                left -= len(piece)
                yield piece
        return (gen() if length else None), False

    def proxy(self) -> None:
        hit = blocked(self.command, self.path, self.headers.get("Destination"), self.vault_name)
        if hit:
            # thân yêu cầu (nếu có) phải đọc bỏ để giữ kết nối dùng lại được
            body, _ = self._body()
            if body is not None and not isinstance(body, bytes):
                for _ in body:
                    pass
            self._deny(hit)
            return
        try:
            body, chunked = self._body()
        except ValueError:
            self.send_error(413)
            return
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
        if chunked:
            headers["Content-Length"] = str(len(body))
        conn = http.client.HTTPConnection(*self.upstream, timeout=300)
        try:
            conn.putrequest(self.command, self.path, skip_host=True, skip_accept_encoding=True)
            for k, v in headers.items():
                conn.putheader(k, v)
            conn.endheaders()
            if isinstance(body, bytes):
                conn.send(body)
            elif body is not None:
                for piece in body:
                    conn.send(piece)
            resp = conn.getresponse()
        except OSError:
            conn.close()
            self.send_error(502, "WebDAV upstream (rclone) unavailable")
            return
        try:
            self.send_response_only(resp.status, resp.reason)
            length = resp.getheader("Content-Length")
            no_body = self.command == "HEAD" or resp.status in (204, 304) or 100 <= resp.status < 200
            for k, v in resp.getheaders():
                if k.lower() not in HOP:
                    self.send_header(k, v)
            rechunk = not no_body and length is None
            if rechunk:
                self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            if not no_body:
                while True:
                    piece = resp.read(CHUNK) if length is not None else resp.read1(CHUNK)
                    if not piece:
                        break
                    if rechunk:
                        self.wfile.write(f"{len(piece):x}\r\n".encode() + piece + b"\r\n")
                    else:
                        self.wfile.write(piece)
                if rechunk:
                    self.wfile.write(b"0\r\n\r\n")
        finally:
            conn.close()


for _m in METHODS:
    setattr(Handler, f"do_{_m}", Handler.proxy)


def make_server(listen: tuple[str, int], upstream: tuple[str, int], vault_name: str) -> ThreadingHTTPServer:
    handler = type("GuardHandler", (Handler,), {"upstream": upstream, "vault_name": vault_name})
    server = ThreadingHTTPServer(listen, handler)
    server.daemon_threads = True
    return server


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    port = int(os.environ.get("WEBDAV_PORT") or 8751)
    upstream = int(os.environ.get("RCLONE_PORT") or 8752)
    vault = os.environ.get("VAULT_NAME") or "obsidian-kb"
    server = make_server(("127.0.0.1", port), ("127.0.0.1", upstream), vault)
    log.info("davguard nghe 127.0.0.1:%d → rclone 127.0.0.1:%d", port, upstream)
    server.serve_forever()


if __name__ == "__main__":
    main()
