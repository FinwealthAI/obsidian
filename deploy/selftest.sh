#!/usr/bin/env bash
# Tự kiểm script deploy trên thư mục TẠM (không đụng vault thật):  deploy/selftest.sh
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
export KB_ENV_FILE="$tmp/none.env" KB_DATA_DIR="$tmp/data"
fail() { echo "✗ $*" >&2; exit 1; }
ok() { echo "✓ $*"; }

"$here/init-vault.sh" >/dev/null
v="$KB_DATA_DIR/dav/obsidian-kb"; g="$KB_DATA_DIR/vault.git"
for d in 00-Inbox 01-People 02-Meetings 03-Policies 04-Me 99-Templates; do [ -d "$v/$d" ] || fail "thiếu $d"; done
[ -f "$v/99-Templates/Biên bản họp.md" ] || fail "thiếu mẫu biên bản"
[ ! -e "$v/.git" ] || fail ".git nằm trong vault"
[ "$(stat -c %a "$KB_DATA_DIR")" = 700 ] || fail "thư mục dữ liệu không phải 700"
ok "init: đủ thư mục, mẫu, git ngoài vault, quyền 700"

kg() { git --git-dir="$g" --work-tree="$v" "$@"; }
[ "$(kg rev-list --count HEAD)" = 1 ] || fail "init chưa chụp lần đầu"

echo "ghi chú của chủ" > "$v/99-Templates/Biên bản họp.md"
"$here/init-vault.sh" >/dev/null
grep -q "ghi chú của chủ" "$v/99-Templates/Biên bản họp.md" || fail "init chạy lại đè file của chủ"
ok "init chạy lại không đè file"

mkdir -p "$v/.obsidian/plugins/remotely-save" "$v/.trash"
echo '{"password":"x"}' > "$v/.obsidian/plugins/remotely-save/data.json"
echo '{}' > "$v/.obsidian/workspace-mobile.json"
echo "rác" > "$v/.trash/a.md"
echo "- 09:00 — thử" > "$v/00-Inbox/2026-12-21.md"
out="$("$here/snapshot.sh")"
[[ "$out" == *"lượt sau"* ]] || fail "file vừa đổi mà vẫn chụp: $out"
"$here/snapshot.sh" --force >/dev/null
files="$(kg ls-files)"
grep -q "00-Inbox/2026-12-21.md" <<<"$files" || fail "không chụp ghi chú mới"
! grep -qE "data.json|workspace-mobile|\.trash" <<<"$files" || fail "chụp cả file loại trừ: $files"
ok "snapshot: chờ khi đang đồng bộ, --force chụp, bỏ data.json/workspace/.trash"

[ -z "$("$here/snapshot.sh" --force)" ] || fail "không đổi gì mà vẫn commit"
ok "snapshot: không đổi thì không commit"

if command -v age >/dev/null; then
  age-keygen -o "$tmp/key.txt" 2>/dev/null
  BACKUP_DIR="$tmp/bk" BACKUP_AGE_RECIPIENT="$(age-keygen -y "$tmp/key.txt")" BACKUP_KEEP=1 "$here/backup.sh" >/dev/null
  sleep 1
  BACKUP_DIR="$tmp/bk" BACKUP_AGE_RECIPIENT="$(age-keygen -y "$tmp/key.txt")" BACKUP_KEEP=1 "$here/backup.sh" >/dev/null
  n="$(ls "$tmp/bk" | wc -l)"; [ "$n" = 1 ] || fail "BACKUP_KEEP=1 mà còn $n bản"
  listing="$(age -d -i "$tmp/key.txt" "$tmp/bk"/*.tar.age | tar -t)"
  grep -q "^obsidian-kb/00-Inbox/2026-12-21.md" <<<"$listing" || fail "bản sao lưu thiếu file"
  grep -q "vault.git/HEAD" <<<"$listing" || fail "bản sao lưu thiếu lịch sử git"
  [ -f "$tmp/bk/.obsidian-kb-status.json" ] || fail "thiếu file trạng thái sao lưu"
  ok "backup: mã hoá age, giải được, giữ đúng số bản"
  if BACKUP_DIR="$KB_DATA_DIR/bk" BACKUP_AGE_RECIPIENT="$(age-keygen -y "$tmp/key.txt")" "$here/backup.sh" >/dev/null 2>&1; then
    fail "cho đặt BACKUP_DIR trong thư mục dữ liệu"
  fi
  "$here/restore.sh" "$(ls "$tmp/bk"/*.tar.age)" "$tmp/key.txt" "$tmp/rs" >/dev/null
  cmp -s "$tmp/rs/obsidian-kb/00-Inbox/2026-12-21.md" "$v/00-Inbox/2026-12-21.md" || fail "khôi phục sai nội dung"
  if "$here/restore.sh" "$(ls "$tmp/bk"/*.tar.age)" "$tmp/key.txt" "$tmp/rs" >/dev/null 2>&1; then
    fail "restore ghi đè thư mục đã có dữ liệu"
  fi
  ok "backup: chặn BACKUP_DIR trong thư mục dữ liệu; restore ra thư mục mới, không ghi đè"
fi
# .env thật chỉ có vài biến: biến thiếu dùng mặc định, không làm chết script (grep + pipefail); ~/ được bung
printf 'BACKUP_KEEP=3\r\nWEBDAV_USER="chu"\n' > "$tmp/one.env"
out="$(KB_ENV_FILE="$tmp/one.env" bash -c '. "$1/_env.sh"; echo "$WEBDAV_USER|$WEBDAV_PORT|$(env_get BACKUP_KEEP)"' _ "$here")"
[ "$out" = "chu|8751|3" ] || fail ".env thiếu biến: $out"
printf 'KB_DATA_DIR=~/kb-x\n' > "$tmp/tilde.env"
out="$(env -u KB_DATA_DIR KB_ENV_FILE="$tmp/tilde.env" bash -c '. "$1/_env.sh"; echo "$KB_DATA_DIR"' _ "$here")"
[ "$out" = "$HOME/kb-x" ] || fail "không bung ~/: $out"
KB_ENV_FILE="$tmp/one.env" "$here/snapshot.sh" --force >/dev/null || fail "snapshot chết khi .env thiếu biến"
ok ".env thiếu biến / có \\r / có ~/ vẫn chạy"

# vault cũ ở $KB_DATA_DIR/vault được chuyển sang dav/obsidian-kb, git theo sang
old="$tmp/old"; mkdir -p "$old/vault/00-Inbox"; echo "cũ" > "$old/vault/00-Inbox/a.md"
KB_DATA_DIR="$old" "$here/init-vault.sh" >/dev/null
[ -f "$old/dav/obsidian-kb/00-Inbox/a.md" ] && [ ! -e "$old/vault" ] || fail "không chuyển vault cũ"
[ "$(git --git-dir="$old/vault.git" config core.worktree)" = "$old/dav/obsidian-kb" ] || fail "git chưa theo vault mới"
ok "chuyển vault cũ sang dav/obsidian-kb"
echo "ĐẠT"
