#!/usr/bin/env bash
# Sao lưu MÃ HOÁ vault + lịch sử git vào BACKUP_DIR: obsidian-kb-<thời điểm>.tar.age (age, khoá công khai trong .env).
# Bản trần không bao giờ chạm đĩa: tar | age. Giữ BACKUP_KEEP bản mới nhất (mặc định 14).
# BACKUP_DIR phải NGOÀI KB_DATA_DIR (xoá thư mục dữ liệu là mất cả bản sao lưu); nên ở ổ đĩa khác (vd /mnt/nvme/…).
# BACKUP_RCLONE_REMOTE (tuỳ chọn, vd "gdrive:obsidian-kb-backup"): chép thêm bản đã mã hoá ra ngoài máy, giữ
# BACKUP_REMOTE_KEEP_DAYS ngày (mặc định 30). Trạng thái: BACKUP_DIR/.obsidian-kb-status.json (MCP healthz đọc).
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
remote="$(env_get BACKUP_RCLONE_REMOTE)"
remote_days="$(env_get BACKUP_REMOTE_KEEP_DAYS 30)"
[[ "$remote_days" =~ ^[0-9]+$ ]] && [ "$remote_days" -ge 1 ] || die "BACKUP_REMOTE_KEEP_DAYS phải là số ≥ 1"
[ -z "$remote" ] || command -v rclone >/dev/null || die "đặt BACKUP_RCLONE_REMOTE nhưng chưa cài rclone"

real_bk="$(realpath -m "$backup_dir")"; real_data="$(realpath -m "$KB_DATA_DIR")"
case "$real_bk/" in "$real_data"/*) die "BACKUP_DIR nằm trong KB_DATA_DIR ($real_data): xoá thư mục dữ liệu là mất luôn bản sao lưu";; esac

umask 077
mkdir -p "$backup_dir"
if [ "$(stat -c %d "$backup_dir")" = "$(stat -c %d "$KB_DATA_DIR")" ]; then
  echo "cảnh báo: BACKUP_DIR cùng ổ đĩa với dữ liệu — hỏng ổ là mất cả hai; nên đặt ở ổ khác hoặc bật BACKUP_RCLONE_REMOTE"
fi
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

remote_ok=""
if [ -n "$remote" ]; then
  if rclone copyto "$out" "$remote/$(basename "$out")" --quiet \
     && rclone delete "$remote" --min-age "${remote_days}d" --include "obsidian-kb-*.tar.age" --quiet; then
    remote_ok="$(date -Is)"
    echo "đã chép ra ngoài máy ($remote)"
  else
    echo "LỖI: không chép được ra ngoài máy ($remote) — bản trong BACKUP_DIR vẫn còn" >&2
  fi
fi
status="$backup_dir/.obsidian-kb-status.json"
prev_remote="$(sed -n 's/.*"remote_ok_at": *"\([^"]*\)".*/\1/p' "$status" 2>/dev/null || true)"
printf '{"local_ok_at": "%s", "remote": %s, "remote_ok_at": "%s"}\n' "$(date -Is)" \
  "$([ -n "$remote" ] && echo true || echo false)" "${remote_ok:-$prev_remote}" > "$status.tmp"
mv "$status.tmp" "$status"
[ -z "$remote" ] || [ -n "$remote_ok" ] || exit 3

# giữ N bản mới nhất
mapfile -t old < <(ls -1t "$backup_dir"/obsidian-kb-*.tar.age 2>/dev/null | tail -n +"$((keep + 1))")
for f in "${old[@]}"; do rm -f -- "$f"; done
