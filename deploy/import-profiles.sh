#!/usr/bin/env bash
# Chuyển hồ sơ người cũ từ comm-radar sang Obsidian (MỘT LẦN; chạy lại không nhân đôi).
#   1. comm-radar/.env: PROFILE_EXPORT_TOKEN=<chuỗi ngẫu nhiên ≥ 32 ký tự>, khởi động lại comm-radar
#   2. deploy/import-profiles.sh --dry-run   (hỏi token ẩn; chỉ báo sẽ làm gì)
#   3. deploy/import-profiles.sh             (ghi thật; mỗi hồ sơ một commit "nhập hồ sơ từ comm-radar")
#   4. Kiểm trên Obsidian, rồi XOÁ PROFILE_EXPORT_TOKEN khỏi comm-radar/.env và khởi động lại comm-radar.
# Gợi ý chưa duyệt chỉ chuyển được khi obsidian-kb đã bật KB_INTERNAL_TOKEN.
set -euo pipefail
. "$(dirname "$0")/_env.sh"

py="$ROOT/mcp/.venv/bin/python"
[ -x "$py" ] || die "chưa có $py — xem README mục MCP"
if [ -z "${COMM_RADAR_EXPORT_TOKEN-}" ]; then
  read -rsp "PROFILE_EXPORT_TOKEN của comm-radar: " COMM_RADAR_EXPORT_TOKEN; echo
fi
export COMM_RADAR_EXPORT_TOKEN
cd "$ROOT/mcp"
exec "$py" -m obsidian_kb.migrate "$@"
