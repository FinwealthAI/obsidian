#!/usr/bin/env bash
# Cài unit systemd CỦA USER (không sudo; cần `loginctl enable-linger` để chạy khi chưa đăng nhập).
#   deploy/install-units.sh            # cài + bật webdav, timer chụp git; timer sao lưu chỉ bật khi .env có BACKUP_*
#   deploy/install-units.sh --no-start # chỉ chép unit
set -euo pipefail
. "$(dirname "$0")/_env.sh"

dest="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$dest"
for f in "$ROOT"/deploy/systemd/*.in; do
  name="$(basename "${f%.in}")"
  sed "s|@ROOT@|$ROOT|g" "$f" > "$dest/$name"
done
chmod +x "$ROOT"/deploy/*.sh
systemctl --user daemon-reload
echo "đã chép unit vào $dest"

if [ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null || true)" != "yes" ]; then
  echo "CẢNH BÁO: chưa bật linger — dịch vụ sẽ dừng khi đăng xuất. Chạy: sudo loginctl enable-linger $USER"
fi
# .env giữ token: chỉ chủ đọc được (kiểm quyền, không đọc nội dung)
if [ -f "$ENV_FILE" ] && [ "$(stat -c %a "$ENV_FILE")" != "600" ]; then
  chmod 600 "$ENV_FILE" && echo "đã đặt quyền 600 cho $ENV_FILE"
fi

[ "${1-}" = "--no-start" ] && exit 0

systemctl --user enable --now obsidian-kb-snapshot.timer
if command -v rclone >/dev/null && [ -s "$HTPASSWD_FILE" ]; then
  systemctl --user enable --now obsidian-kb-webdav.service obsidian-kb-davguard.service
  systemctl --user restart obsidian-kb-webdav.service obsidian-kb-davguard.service
else
  systemctl --user enable obsidian-kb-webdav.service obsidian-kb-davguard.service
  echo "chưa chạy WebDAV: cần rclone (sudo apt install rclone) và mật khẩu (deploy/webdav-passwd.sh), rồi chạy lại"
fi
if [ -n "$(env_get MCP_READ_TOKEN)" ] && [ -n "$(env_get COMM_RADAR_ALIASES_TOKEN)" ]; then
  systemctl --user enable --now obsidian-kb-mcp.service
  systemctl --user restart obsidian-kb-mcp.service
else
  echo "chưa bật MCP: đặt MCP_READ_TOKEN, MCP_AUTH_TOKEN, COMM_RADAR_ALIASES_TOKEN trong .env rồi chạy lại"
fi
if [ -n "$(env_get BACKUP_DIR)" ] && [ -n "$(env_get BACKUP_AGE_RECIPIENT)" ]; then
  systemctl --user enable --now obsidian-kb-backup.timer
else
  echo "chưa bật sao lưu: đặt BACKUP_DIR và BACKUP_AGE_RECIPIENT trong .env rồi chạy lại"
fi
systemctl --user --no-pager status obsidian-kb-davguard.service obsidian-kb-webdav.service obsidian-kb-mcp.service 2>/dev/null | grep -E "●|Active:" || true
