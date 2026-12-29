"""Lớp chặn WebDAV: chặn xoá / đổi tên thư mục hệ thống, mọi thứ khác chuyển nguyên cho upstream."""

from __future__ import annotations

import http.client
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from obsidian_kb.davguard import METHODS, blocked, make_server

V = "obsidian-kb"


@pytest.mark.parametrize("method,path,dest,hit", [
    ("DELETE", "/obsidian-kb/00-Inbox", None, "00-Inbox"),
    ("DELETE", "/obsidian-kb/00-Inbox/", None, "00-Inbox"),
    ("DELETE", "/obsidian-kb/02-meetings/", None, "02-meetings"),            # không phân biệt hoa thường
    ("DELETE", "/obsidian-kb/%30%31-People", None, "01-People"),             # mã hoá URL
    ("DELETE", "/obsidian-kb/04-Me/x/../_Cách trích việc", None, "04-Me/_Cách trích việc"),
    ("DELETE", "/obsidian-kb/04-Me/_Cách chăm sóc khách", None, "04-Me/_Cách chăm sóc khách"),
    ("DELETE", "/obsidian-kb/00-Inbox/x/%2e%2e", None, "00-Inbox"),
    ("DELETE", "/obsidian-kb/", None, "obsidian-kb"),
    ("DELETE", "/", None, "/"),
    ("MOVE", "/obsidian-kb/03-Policies", "https://h:8751/obsidian-kb/Cũ", "03-Policies"),
    ("MOVE", "/obsidian-kb/00-Inbox/a.md", "https://h:8751/obsidian-kb/99-Templates", "99-Templates"),
    ("COPY", "/obsidian-kb/x", "https://h:8751/obsidian-kb/01-People/", "01-People"),
    ("DELETE", "/obsidian-kb/00-Inbox/2026-12-21.md", None, None),            # file bên trong: cho
    ("DELETE", "/obsidian-kb/02-Meetings/2026/", None, None),                 # thư mục con: cho
    ("MOVE", "/obsidian-kb/00-Inbox/a.md", "https://h:8751/obsidian-kb/02-Meetings/a.md", None),
    ("DELETE", "/obsidian-kb/Khác", None, None),                               # thư mục chủ tự tạo: cho
    ("PROPFIND", "/obsidian-kb/00-Inbox", None, None),
    ("MKCOL", "/obsidian-kb/00-Inbox", None, None),
    ("DELETE", "/vault-khac/00-Inbox", None, None),
])
def test_blocked_rules(method, path, dest, hit):
    assert blocked(method, path, dest, V) == hit


class Upstream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    seen: list = []

    def log_message(self, *a):
        pass

    def handle_any(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        Upstream.seen.append((self.command, self.path, body, self.headers.get("Authorization"),
                              self.headers.get("Host")))
        if self.command == "PROPFIND":            # trả chunked để thử chép lại
            self.send_response(207)
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for part in (b"<multistatus>", b"</multistatus>"):
                self.wfile.write(f"{len(part):x}\r\n".encode() + part + b"\r\n")
            self.wfile.write(b"0\r\n\r\n")
            return
        out = b"ok:" + body
        self.send_response(201 if self.command == "PUT" else 200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(out)


for _m in METHODS:
    setattr(Upstream, f"do_{_m}", Upstream.handle_any)


@pytest.fixture
def guard():
    Upstream.seen = []
    up = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    g = make_server(("127.0.0.1", 0), up.server_address, V)
    for s in (up, g):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    yield g.server_address
    g.shutdown()
    up.shutdown()


def _req(addr, method, path, body=None, headers=None, chunked=False):
    c = http.client.HTTPConnection(*addr, timeout=5)
    h = {"Authorization": "Basic eDp5", "Host": "sonic.example:8751", **(headers or {})}
    if chunked:
        c.putrequest(method, path, skip_host=True)
        for k, v in {**h, "Transfer-Encoding": "chunked"}.items():
            c.putheader(k, v)
        c.endheaders()
        c.send(b"5\r\nhello\r\n6\r\n world\r\n0\r\n\r\n")
    else:
        c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, data


def test_proxy_blocks_and_passes(guard):
    assert _req(guard, "DELETE", "/obsidian-kb/00-Inbox/")[0] == 403
    assert _req(guard, "MOVE", "/obsidian-kb/03-Policies",
                headers={"Destination": "https://sonic.example:8751/obsidian-kb/X"})[0] == 403
    assert Upstream.seen == []                                       # không tới rclone
    st, data = _req(guard, "PUT", "/obsidian-kb/00-Inbox/Ghi%20ch%C3%BA.md", body=b"noi dung")
    assert (st, data) == (201, b"ok:noi dung")
    st, data = _req(guard, "PUT", "/obsidian-kb/00-Inbox/b.md", chunked=True)
    assert (st, data) == (201, b"ok:hello world")
    st, data = _req(guard, "PROPFIND", "/obsidian-kb/", headers={"Depth": "1"})
    assert (st, data) == (207, b"<multistatus></multistatus>")
    assert _req(guard, "DELETE", "/obsidian-kb/00-Inbox/b.md")[0] == 200
    methods = [s[0] for s in Upstream.seen]
    assert methods == ["PUT", "PUT", "PROPFIND", "DELETE"]
    assert all(s[3] == "Basic eDp5" and s[4] == "sonic.example:8751" for s in Upstream.seen)   # giữ auth + Host
    assert Upstream.seen[0][1] == "/obsidian-kb/00-Inbox/Ghi%20ch%C3%BA.md"                 # giữ nguyên đường dẫn


def test_keepalive_after_block(guard):
    c = http.client.HTTPConnection(*guard, timeout=5)
    c.request("DELETE", "/obsidian-kb/01-People", body=b"x" * 10)
    assert c.getresponse().read() and True
    c.request("GET", "/obsidian-kb/00-Inbox/a.md")                 # cùng kết nối
    r = c.getresponse()
    assert r.status == 200 and r.read() == b"ok:"
    c.close()


def test_upstream_down_is_502():
    g = make_server(("127.0.0.1", 0), ("127.0.0.1", 9), V)
    threading.Thread(target=g.serve_forever, daemon=True).start()
    try:
        assert _req(g.server_address, "GET", "/obsidian-kb/")[0] == 502
    finally:
        g.shutdown()


def test_directory_folder_protected_files_inside_free():
    from obsidian_kb.davguard import blocked
    from urllib.parse import quote
    d = "/obsidian-kb/01-People/" + quote("_Danh bạ")
    assert blocked("DELETE", d, None, "obsidian-kb") == "01-People/_Danh bạ"
    assert blocked("DELETE", d + "/", None, "obsidian-kb") == "01-People/_Danh bạ"
    assert blocked("MOVE", d, "/obsidian-kb/x", "obsidian-kb") == "01-People/_Danh bạ"
    assert blocked("DELETE", d + "/" + quote("anh Hùng.md"), None, "obsidian-kb") is None
