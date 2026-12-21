"""Mọi tên, số, nội dung trong test là GIẢ."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from obsidian_kb.aliases import AliasTable, AliasUnavailable
from obsidian_kb.config import Settings
from obsidian_kb.index import Index
from obsidian_kb.server import Ctx, build_read, build_write
from obsidian_kb.vault import Vault

REPO = Path(__file__).resolve().parents[2]
KEY_HUNG = "ng-a1b2c3d4e5f6"
KEY_LAN = "ng-0f0e0d0c0b0a"
KEY_OLD = "ng-999999999999"   # mã cũ đã gộp vào KEY_HUNG
TABLE = {
    "entries": [
        {"key": KEY_HUNG, "alias": "NG-HUNGA", "names": ["Trần Văn Hùng", "Anh Hùng Mẫu"], "display": "anh Hùng Mẫu",
         "phones": ["0912 345 678"], "emails": ["hung.mau@example.com"], "previous_aliases": ["KH-H"]},
        {"key": KEY_LAN, "alias": "NG-LANBB", "names": ["Nguyễn Thị Lan"], "display": "chị Lan"},
    ],
    "moved": {KEY_OLD: KEY_HUNG},
    "version": 3,
}


class FakeAliases:
    def __init__(self, body=TABLE):
        self.body = body

    def table(self):
        if self.body is None:
            raise AliasUnavailable("chưa có")
        return AliasTable.parse(self.body)

    cached_table = table


@pytest.fixture
def vault_dir(tmp_path):
    v = tmp_path / "vault"
    shutil.copytree(REPO / "vault-template", v)
    g = tmp_path / "vault.git"
    subprocess.run(["git", "init", "-q", "--bare", str(g)], check=True)
    subprocess.run(["git", "--git-dir", str(g), "config", "core.bare", "false"], check=True)
    return v


@pytest.fixture
def ctx(tmp_path, vault_dir):
    s = Settings(data_dir=tmp_path, vault_dir=vault_dir, git_dir=tmp_path / "vault.git", lock_file=tmp_path / "v.lock",
                 index_db=tmp_path / "index.sqlite", aliases_cache=tmp_path / "a.json", host="127.0.0.1", port=8750,
                 allowed_hosts=("127.0.0.1:8750",), read_token="r" * 32, write_token="w" * 32,
                 aliases_url="http://127.0.0.1:9/x", aliases_token="t" * 32, aliases_ttl_s=60, tz=ZoneInfo("Asia/Ho_Chi_Minh"))
    vault = Vault(vault_dir, tmp_path / "vault.git", tmp_path / "v.lock")
    return Ctx(s, vault, Index(vault, ":memory:", min_interval_s=0), FakeAliases())


def call(server, tool: str, args: dict | None = None) -> dict:
    result = asyncio.run(server.call_tool(tool, args or {}))
    return json.loads(result.content[0].text) if hasattr(result, "content") else result[1]


@pytest.fixture
def read(ctx):
    srv = build_read(ctx)
    return lambda tool, **kw: call(srv, tool, kw)


@pytest.fixture
def write(ctx):
    srv = build_write(ctx)
    return lambda tool, **kw: call(srv, tool, kw)
