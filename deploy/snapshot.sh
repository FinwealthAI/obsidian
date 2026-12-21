#!/usr/bin/env bash
# Chụp lịch sử vault vào git (timer 5 phút). Dùng chung khoá với MCP ghi (flock trên vault.lock): không hai bên
# cùng commit. Có file vừa đổi trong 20 giây (iPhone đang đồng bộ dở) → để lượt sau, trừ khi --force.
set -euo pipefail
. "$(dirname "$0")/_env.sh"

[ -d "$GIT_DIR_KB" ] || die "chưa có lịch sử git — chạy deploy/init-vault.sh"
force=0; [ "${1-}" = "--force" ] && force=1

exec 9>"$LOCK_FILE"
flock -w 60 9 || die "khoá vault bận quá 60 giây"

# ctime: kernel luôn cập nhật khi ghi / đổi tên (WebDAV có thể giữ mtime cũ); tính cả thư mục (xoá / đổi tên file)
if [ "$force" = 0 ] && [ -n "$(find "$VAULT_DIR" -mindepth 1 -newerct '-20 seconds' -print -quit)" ]; then
  echo "có file vừa đổi — chụp ở lượt sau"
  exit 0
fi

# thư mục hệ thống luôn có (lỡ bị xoá thẳng trên máy chủ): iPhone đồng bộ lại về
for f in "${SYSTEM_FOLDERS[@]}"; do
  [ -d "$VAULT_DIR/$f" ] || { mkdir -p "$VAULT_DIR/$f" && echo "tạo lại thư mục hệ thống $f"; }
done

kgit add -A
if kgit diff --cached --quiet; then
  exit 0
fi
n="$(kgit diff --cached --name-only | wc -l)"
kgit commit -q -m "chụp: $n file"
echo "đã chụp $n file"
