#!/usr/bin/env bash
# Tạo kho (vault) lần đầu từ vault-template/ và git lịch sử ở NGOÀI vault. Chạy lại an toàn: không đè file đã có.
#   deploy/init-vault.sh
set -euo pipefail
. "$(dirname "$0")/_env.sh"

umask 077
# bản đầu để vault ở $KB_DATA_DIR/vault: chuyển sang chỗ WebDAV phục vụ (Remotely Save cần thư mục con mang tên vault)
if [ -d "$KB_DATA_DIR/vault" ] && [ ! -e "$VAULT_DIR" ] && [ "$KB_DATA_DIR/vault" != "$VAULT_DIR" ]; then
  mkdir -p "$(dirname "$VAULT_DIR")"
  mv "$KB_DATA_DIR/vault" "$VAULT_DIR"
  echo "đã chuyển vault sang $VAULT_DIR"
fi
mkdir -p "$KB_DATA_DIR" "$VAULT_DIR"
chmod 700 "$KB_DATA_DIR"
[ "$(dirname "$VAULT_DIR")" = "$DAV_ROOT" ] || echo "lưu ý: VAULT_DIR không nằm ngay trong DAV_ROOT — WebDAV phục vụ $DAV_ROOT"

# chép mẫu: chỉ file chưa có (--update=none), giữ nguyên ghi chú của chủ
cp -r --update=none "$ROOT/vault-template/." "$VAULT_DIR/"

if [ ! -d "$GIT_DIR_KB" ]; then
  git init -q --bare "$GIT_DIR_KB"
  git --git-dir="$GIT_DIR_KB" config core.bare false
  echo "đã tạo lịch sử git: $GIT_DIR_KB"
fi
git --git-dir="$GIT_DIR_KB" config core.worktree "$VAULT_DIR"

# không đưa vào lịch sử: trạng thái giao diện, cấu hình plugin (Remotely Save giữ mật khẩu WebDAV ở data.json),
# thùng rác, bản xung đột
cat > "$GIT_DIR_KB/info/exclude" <<'EOF'
.obsidian/workspace*.json
.obsidian/plugins/*/data.json
.obsidian/cache
.trash/
.DS_Store
*.sync-conflict-*
EOF

"$(dirname "$0")/snapshot.sh" --force
echo "vault: $VAULT_DIR"
