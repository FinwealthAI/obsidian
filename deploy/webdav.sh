#!/usr/bin/env bash
# WebDAV cho Remotely Save (Obsidian iPhone): chỉ nghe 127.0.0.1; iPhone vào qua `tailscale serve --https=8751`.
# File .md nằm thẳng trên đĩa → MCP đọc được ngay. KHÔNG bật mã hoá của Remotely Save (MCP sẽ không đọc được file).
set -euo pipefail
. "$(dirname "$0")/_env.sh"

command -v rclone >/dev/null || die "chưa cài rclone (sudo apt install rclone)"
[ -d "$VAULT_DIR" ] || die "chưa có vault — chạy deploy/init-vault.sh"
[ -s "$HTPASSWD_FILE" ] || die "chưa đặt mật khẩu — chạy deploy/webdav-passwd.sh"

# Phục vụ thư mục CHA: Remotely Save ghi vào <gốc>/<tên vault trên iPhone> = $VAULT_DIR khi vault iPhone tên "$VAULT_NAME".
# --local-unicode-normalization: tên file NFD từ iOS → NFC trên đĩa (không thành hai file trông giống nhau).
# data.json của Remotely Save chứa mật khẩu WebDAV dạng trần: không nhận lên máy chủ dù lỡ bật "Sync config dir".
# Log NOTICE chỉ vào journal của user trên máy này; lỗi file có thể in tên file.
exec rclone serve webdav "$DAV_ROOT" \
  --local-unicode-normalization \
  --addr "127.0.0.1:$WEBDAV_PORT" \
  --htpasswd "$HTPASSWD_FILE" \
  --realm obsidian-kb \
  --exclude "/*/.trash/**" \
  --exclude "/*/.obsidian/plugins/remotely-save/data.json" \
  --dir-cache-time 2s \
  --log-level NOTICE
