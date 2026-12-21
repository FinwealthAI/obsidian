#!/usr/bin/env bash
# Lớp chặn trước rclone: 403 cho xoá / đổi tên thư mục hệ thống và thư mục vault (mcp/obsidian_kb/davguard.py).
set -euo pipefail
. "$(dirname "$0")/_env.sh"

[ -x "$ROOT/mcp/.venv/bin/python" ] || die "chưa có mcp/.venv — xem README (cài MCP)"
export WEBDAV_PORT RCLONE_PORT VAULT_NAME
cd "$ROOT/mcp"
exec "$ROOT/mcp/.venv/bin/python" -I -m obsidian_kb.davguard
