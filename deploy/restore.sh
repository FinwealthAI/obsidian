#!/usr/bin/env bash
# Khôi phục từ bản sao lưu age RA THƯ MỤC MỚI (không bao giờ ghi đè vault / lịch sử đang chạy).
#   deploy/restore.sh <bản.tar.age> <file khoá bí mật age> [thư mục đích]
# Đích mặc định: ~/obsidian-kb-restore-<thời điểm>/ gồm obsidian-kb/ (vault) và vault.git/ (lịch sử).
# Xong: xem lại, rồi tự đổi chỗ khi các dịch vụ đã dừng (script in các lệnh gợi ý, không tự chạy).
set -euo pipefail
. "$(dirname "$0")/_env.sh"

[ $# -ge 2 ] || die "cách dùng: deploy/restore.sh <bản.tar.age> <khoá bí mật age> [thư mục đích]"
src="$1"; key="$2"; dest="${3:-$HOME/obsidian-kb-restore-$(date +%Y%m%d-%H%M%S)}"
[ -s "$src" ] || die "không có bản sao lưu: $src"
[ -r "$key" ] || die "không đọc được khoá: $key"
command -v age >/dev/null || die "chưa cài age (sudo apt install age)"
if [ -e "$dest" ] && [ -n "$(ls -A "$dest" 2>/dev/null)" ]; then die "thư mục đích đã có dữ liệu: $dest"; fi

umask 077
mkdir -p "$dest"
age -d -i "$key" "$src" | tar -C "$dest" -xf -
[ -d "$dest/$VAULT_NAME" ] && [ -d "$dest/vault.git" ] || die "bản sao lưu thiếu vault hoặc lịch sử git"
git --git-dir="$dest/vault.git" --work-tree="$dest/$VAULT_NAME" log -1 --format='lần chụp cuối: %ci' || true
echo "đã khôi phục vào $dest"
cat <<EOF2
Đổi chỗ (khi đã xem lại):
  systemctl --user stop obsidian-kb-davguard obsidian-kb-webdav obsidian-kb-mcp obsidian-kb-snapshot.timer
  mv "$VAULT_DIR" "$VAULT_DIR.cu-\$(date +%s)"; mv "$GIT_DIR_KB" "$GIT_DIR_KB.cu-\$(date +%s)"
  mkdir -p "$(dirname "$VAULT_DIR")"; mv "$dest/$VAULT_NAME" "$VAULT_DIR"; mv "$dest/vault.git" "$GIT_DIR_KB"
  git --git-dir="$GIT_DIR_KB" config core.worktree "$VAULT_DIR"
  systemctl --user start obsidian-kb-webdav obsidian-kb-davguard obsidian-kb-mcp obsidian-kb-snapshot.timer
EOF2
