#!/usr/bin/env bash
# Tạo kho (vault) lần đầu từ vault-template/ và git lịch sử ở NGOÀI vault. Chạy lại an toàn: không đè file đã có.
#   deploy/init-vault.sh
set -euo pipefail
. "$(dirname "$0")/_env.sh"

umask 077
mkdir -p "$KB_DATA_DIR" "$VAULT_DIR"
chmod 700 "$KB_DATA_DIR"

# chép mẫu: chỉ file chưa có (--update=none), giữ nguyên ghi chú của chủ
cp -r --update=none "$ROOT/vault-template/." "$VAULT_DIR/"

if [ ! -d "$GIT_DIR_KB" ]; then
  git init -q --bare "$GIT_DIR_KB"
  git --git-dir="$GIT_DIR_KB" config core.bare false
  git --git-dir="$GIT_DIR_KB" config core.worktree "$VAULT_DIR"
  echo "đã tạo lịch sử git: $GIT_DIR_KB"
fi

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
