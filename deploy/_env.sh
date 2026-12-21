# Nạp cấu hình chung cho các script deploy/ (source, không chạy trực tiếp).
# Đọc .env bằng cách PHÂN TÍCH từng dòng KEY=VALUE (không `source`): .env không chạy được lệnh.
# shellcheck shell=bash

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${KB_ENV_FILE:-$ROOT/.env}"

env_get() {  # env_get KEY [mặc định] — biến môi trường thắng .env
  local key="$1" def="${2-}" val=""
  if [ -n "${!key-}" ]; then printf '%s' "${!key}"; return; fi
  if [ -f "$ENV_FILE" ]; then
    val="$(grep -E "^${key}=" "$ENV_FILE" | tail -n1 | cut -d= -f2- | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/")"
  fi
  printf '%s' "${val:-$def}"
}

die() { echo "obsidian-kb: $*" >&2; exit 1; }

KB_DATA_DIR="$(env_get KB_DATA_DIR "$HOME/obsidian-kb-data")"
VAULT_DIR="$(env_get VAULT_DIR "$KB_DATA_DIR/vault")"
GIT_DIR_KB="$(env_get VAULT_GIT_DIR "$KB_DATA_DIR/vault.git")"
LOCK_FILE="$KB_DATA_DIR/vault.lock"
HTPASSWD_FILE="$KB_DATA_DIR/webdav.htpasswd"
WEBDAV_PORT="$(env_get WEBDAV_PORT 8751)"
WEBDAV_USER="$(env_get WEBDAV_USER owner)"

# git của kho: lịch sử NGOÀI vault (WebDAV không thấy, không đồng bộ lên iPhone)
kgit() {
  git --git-dir="$GIT_DIR_KB" --work-tree="$VAULT_DIR" \
      -c core.quotepath=off -c user.name=obsidian-kb -c user.email=obsidian-kb@localhost "$@"
}
