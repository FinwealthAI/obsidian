#!/usr/bin/env bash
# Kiểm deploy/auto-deploy.sh trên repo TẠM, systemctl / curl / uv giả:  deploy/autodeploy-test.sh
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
fail() { echo "✗ $*" >&2; exit 1; }
ok() { echo "✓ $*"; }
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@localhost GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@localhost

mkdir -p "$tmp/bin"
printf '#!/bin/sh\necho "$*" >> "%s/calls"\n' "$tmp" > "$tmp/bin/systemctl"
printf '#!/bin/sh\n[ ! -e "%s/unhealthy" ] || { rm "%s/unhealthy"; exit 22; }\n' "$tmp" "$tmp" > "$tmp/bin/curl"
printf '#!/bin/sh\nexit 0\n' > "$tmp/bin/uv"
chmod +x "$tmp/bin/"*

git init -q --bare -b main "$tmp/origin.git"
git clone -q "$tmp/origin.git" "$tmp/dev" 2>/dev/null
cd "$tmp/dev"
mkdir -p deploy mcp/obsidian_kb
cp "$here/auto-deploy.sh" "$here/_env.sh" deploy/
echo 'mcp/.venv/' > .gitignore
echo 1 > mcp/obsidian_kb/a.py
git add -A; git commit -qm c0; git push -q origin HEAD:main HEAD:ci-passed
git clone -q "$tmp/origin.git" "$tmp/live"
mkdir -p "$tmp/live/mcp/.venv/bin"
printf '#!/bin/sh\nexit 0\n' > "$tmp/live/mcp/.venv/bin/python"; chmod +x "$tmp/live/mcp/.venv/bin/python"

run() { KB_EXTRA_PATH="$tmp/bin" KB_ENV_FILE="$tmp/none.conf" KB_DEPLOY_STATE="$tmp/state" KB_STABLE_SECONDS=0 \
          "$tmp/live/deploy/auto-deploy.sh" "$@"; }
head_of() { git -C "$tmp/live" rev-parse HEAD; }
push() { git -C "$tmp/dev" add -A; git -C "$tmp/dev" commit -qm "$1"; git -C "$tmp/dev" push -q origin HEAD:main; }
green() { git -C "$tmp/dev" push -q origin HEAD:ci-passed; }
restarts() { grep -c ' restart ' "$tmp/calls" 2>/dev/null || true; }

c0="$(head_of)"
echo 2 > mcp/obsidian_kb/a.py; push code
run >/dev/null
[ "$(head_of)" = "$c0" ] || fail "deploy khi CI chưa xanh"
ok "chờ CI xanh"

green
[[ "$(run dry-run)" == *obsidian-kb-mcp* ]] && [ "$(head_of)" = "$c0" ] || fail "dry-run đổi mã"
run >/dev/null
c1="$(head_of)"
[ "$c1" = "$(git rev-parse HEAD)" ] && [ "$(restarts)" = 2 ] || fail "không deploy / không khởi động lại mcp + davguard"
ok "đổi mã: cập nhật, khởi động lại mcp và davguard"

: > "$tmp/calls"; echo x > README.md; push docs; green; run >/dev/null
[ "$(head_of)" = "$(git rev-parse HEAD)" ] && [ "$(restarts)" = 0 ] || fail "tài liệu mà khởi động lại"
ok "chỉ tài liệu: không khởi động lại"

good="$(head_of)"; echo 3 > mcp/obsidian_kb/a.py; push broken; green; touch "$tmp/unhealthy"
run >/dev/null && fail "healthz hỏng mà báo thành công"
[ "$(head_of)" = "$good" ] && grep -q healthz "$tmp/state/failed" || fail "không quay lại bản cũ"
run >/dev/null
[ "$(head_of)" = "$good" ] || fail "thử lại commit hỏng"
ok "healthz hỏng: quay lại bản cũ, không thử lại"

run retry >/dev/null
[ "$(head_of)" = "$(git rev-parse HEAD)" ] || fail "retry không deploy lại"
ok "retry"

echo sửa-tay > "$tmp/live/mcp/obsidian_kb/a.py"; echo 4 > mcp/obsidian_kb/a.py; push next; green
run >/dev/null && fail "đè lên sửa tay"
grep -q sửa-tay "$tmp/live/mcp/obsidian_kb/a.py" || fail "mất sửa tay"
ok "cây bẩn: từ chối, giữ nguyên"
echo "ĐẠT"
