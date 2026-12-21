#!/usr/bin/env bash
# WebDAV cho Remotely Save (Obsidian iPhone): chỉ nghe 127.0.0.1; iPhone vào qua `tailscale serve --https=8751`.
# File .md nằm thẳng trên đĩa → MCP đọc được ngay. KHÔNG bật mã hoá của Remotely Save (MCP sẽ không đọc được file).
set -euo pipefail
. "$(dirname "$0")/_env.sh"

command -v rclone >/dev/null || die "chưa cài rclone (sudo apt install rclone)"
[ -d "$VAULT_DIR" ] || die "chưa có vault — chạy deploy/init-vault.sh"
[ -s "$HTPASSWD_FILE" ] || die "chưa đặt mật khẩu — chạy deploy/webdav-passwd.sh"

exec rclone serve webdav "$VAULT_DIR" \
  --addr "127.0.0.1:$WEBDAV_PORT" \
  --htpasswd "$HTPASSWD_FILE" \
  --realm obsidian-kb \
  --exclude "/.trash/**" \
  --dir-cache-time 5s \
  --log-level NOTICE
