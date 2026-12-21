#!/usr/bin/env bash
# Đặt (hoặc đổi) mật khẩu WebDAV cho Remotely Save. Lưu BĂM bcrypt vào $KB_DATA_DIR/webdav.htpasswd (600);
# mật khẩu không nằm trên dòng lệnh hay trong unit. Gõ mật khẩu khi được hỏi, hoặc để trống để sinh ngẫu nhiên.
#   deploy/webdav-passwd.sh
set -euo pipefail
. "$(dirname "$0")/_env.sh"

mkdir -p "$KB_DATA_DIR"
read -rsp "Mật khẩu WebDAV cho '$WEBDAV_USER' (Enter = sinh ngẫu nhiên): " pw; echo
generated=0
if [ -z "$pw" ]; then
  pw="$(/usr/bin/python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
  generated=1
fi
hash="$(PW="$pw" /usr/bin/python3 -W ignore -I -c '
import crypt, os
h = crypt.crypt(os.environ["PW"], crypt.mksalt(crypt.METHOD_BLOWFISH))
assert h.startswith("$2"), "libc không có bcrypt"
print("$2y$" + h[4:])')"
umask 077
printf '%s:%s\n' "$WEBDAV_USER" "$hash" > "$HTPASSWD_FILE"
chmod 600 "$HTPASSWD_FILE"
echo "đã lưu $HTPASSWD_FILE"
if [ "$generated" = 1 ]; then
  echo "Mật khẩu (chỉ hiện MỘT lần, dán vào Remotely Save trên iPhone): $pw"
fi
echo "Khởi động lại WebDAV: systemctl --user restart obsidian-kb-webdav"
