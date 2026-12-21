#!/usr/bin/env bash
# Đặt (hoặc đổi) mật khẩu WebDAV cho Remotely Save. Lưu BĂM bcrypt vào $KB_DATA_DIR/webdav.htpasswd (600, ghi nguyên tử);
# mật khẩu không nằm trên dòng lệnh, trong biến môi trường hay trong unit. Enter = sinh ngẫu nhiên (hiện MỘT lần).
#   deploy/webdav-passwd.sh
set -euo pipefail
umask 077
. "$(dirname "$0")/_env.sh"

mkdir -p "$KB_DATA_DIR"
chmod 700 "$KB_DATA_DIR"
read -rsp "Mật khẩu WebDAV cho '$WEBDAV_USER' (Enter = sinh ngẫu nhiên): " pw; echo
generated=0
if [ -z "$pw" ]; then
  pw="$(/usr/bin/python3 -I -c 'import secrets; print(secrets.token_urlsafe(24))')"
  generated=1
fi
if command -v htpasswd >/dev/null; then
  hash="$(printf '%s' "$pw" | htpasswd -niB "$WEBDAV_USER" | cut -d: -f2-)"
else
  # Python ≤ 3.12 có mô-đun crypt (bcrypt của libc); 3.13 bỏ crypt → cài apache2-utils (htpasswd)
  hash="$(printf '%s' "$pw" | /usr/bin/python3 -W ignore -I -c '
import crypt, sys
h = crypt.crypt(sys.stdin.read(), crypt.mksalt(crypt.METHOD_BLOWFISH))
assert h.startswith("$2"), "libc không có bcrypt"
print("$2y$" + h[4:])')"
fi
tmp="$HTPASSWD_FILE.tmp.$$"
printf '%s:%s\n' "$WEBDAV_USER" "$hash" > "$tmp"
mv -f "$tmp" "$HTPASSWD_FILE"
echo "đã lưu $HTPASSWD_FILE"
if [ "$generated" = 1 ]; then
  echo "Mật khẩu (chỉ hiện MỘT lần, dán vào Remotely Save trên iPhone): $pw"
fi
echo "Khởi động lại WebDAV: systemctl --user restart obsidian-kb-webdav"
