#!/usr/bin/env bash
# Sao lưu MÃ HOÁ vault + lịch sử git vào BACKUP_DIR: obsidian-kb-<thời điểm>.tar.age (age, khoá công khai trong .env).
# Bản trần không bao giờ chạm đĩa: tar | age. Giữ BACKUP_KEEP bản mới nhất (mặc định 14).
#   deploy/backup.sh
set -euo pipefail
. "$(dirname "$0")/_env.sh"

backup_dir="$(env_get BACKUP_DIR)"
recipient="$(env_get BACKUP_AGE_RECIPIENT)"
keep="$(env_get BACKUP_KEEP 14)"
[ -n "$backup_dir" ] || die "chưa đặt BACKUP_DIR trong .env"
[[ "$recipient" == age1* ]] || die "BACKUP_AGE_RECIPIENT phải là khoá CÔNG KHAI age1…"
command -v age >/dev/null || die "chưa cài age (sudo apt install age)"
[[ "$keep" =~ ^[0-9]+$ ]] && [ "$keep" -ge 1 ] || die "BACKUP_KEEP phải là số ≥ 1"

umask 077
mkdir -p "$backup_dir"
out="$backup_dir/obsidian-kb-$(date +%Y%m%d-%H%M%S).tar.age"
tmp="$out.part"
trap 'rm -f "$tmp"' EXIT

exec 9>"$LOCK_FILE"
flock -w 120 9 || die "khoá vault bận quá 120 giây"
# tar mã 1 = có file đổi khi đang đọc (iPhone đồng bộ lúc sao lưu): bản vẫn dùng được, chỉ cảnh báo; ≥ 2 mới là lỗi
set +o pipefail
tar -C "$(dirname "$VAULT_DIR")" -cf - "$(basename "$VAULT_DIR")" -C "$(dirname "$GIT_DIR_KB")" "$(basename "$GIT_DIR_KB")" \
  | age -r "$recipient" > "$tmp"
codes=("${PIPESTATUS[@]}")
set -o pipefail
[ "${codes[1]}" = 0 ] || die "age lỗi (mã ${codes[1]})"
[ "${codes[0]}" -le 1 ] || die "tar lỗi (mã ${codes[0]})"
[ "${codes[0]}" = 0 ] || echo "cảnh báo: có file đổi trong lúc sao lưu (iPhone đang đồng bộ?)"
flock -u 9
mv "$tmp" "$out"
trap - EXIT
echo "đã sao lưu: $(basename "$out")"

# giữ N bản mới nhất
mapfile -t old < <(ls -1t "$backup_dir"/obsidian-kb-*.tar.age 2>/dev/null | tail -n +"$((keep + 1))")
for f in "${old[@]}"; do rm -f -- "$f"; done
