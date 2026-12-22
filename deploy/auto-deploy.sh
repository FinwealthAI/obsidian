#!/usr/bin/env bash
# Tự deploy khi có commit mới đã qua CI trên main — crontab của user chạy dịch vụ, mỗi phút:
#   * * * * * $HOME/workspace/obsidian-kb/deploy/auto-deploy.sh >>"$HOME/.local/state/obsidian-kb-deploy.log" 2>&1
# Cùng cách làm với central-brain, comm-radar, health-finwealth. Trạng thái ở ~/.local/state/obsidian-kb-deploy.
#
# Mỗi commit mới:
#   1. Chỉ deploy tới nhánh ci-passed (workflow `test` đẩy lên khi mọi job xanh); chỉ fast-forward; cây làm việc phải sạch.
#   2. Chỉ tài liệu / test / mẫu vault / .github đổi → chỉ cập nhật mã.
#   3. Còn lại: đổi mcp/pyproject.toml thì cài lại thư viện → pytest trên mã mới → đổi unit thì install-units.sh, không thì
#      khởi động lại đúng dịch vụ đang chạy → dịch vụ phải đứng vững, MCP phải trả /healthz 200.
#      Hỏng bước nào → quay về commit cũ (và thư viện cũ), khởi động lại bản cũ. Commit hỏng không thử lại mỗi phút.
#   Báo lỗi qua Telegram nếu tệp cấu hình có DEPLOY_TELEGRAM_TOKEN + DEPLOY_TELEGRAM_CHAT_ID (tối đa 1 lần/giờ; chỉ mã
#   commit + lý do); không có thì chỉ ghi log.
#
# Lệnh tay:  auto-deploy.sh status | dry-run | retry | pause | resume
# Cả thân script nằm trong main(): bash đọc hết hàm trước khi chạy, nên `git merge` sửa chính tệp này vẫn an toàn.

main() {
  set -uo pipefail
  umask 077
  # KB_EXTRA_PATH: chỉ dùng khi kiểm thử (thay systemctl / curl / uv bằng bản giả)
  export PATH=${KB_EXTRA_PATH:+$KB_EXTRA_PATH:}$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin
  export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}   # cron không có: systemctl --user cần

  local REPO=${KB_REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}
  local STATE=${KB_DEPLOY_STATE:-${XDG_STATE_HOME:-$HOME/.local/state}/obsidian-kb-deploy}
  local MODE=${1:-run}
  local UNITS=(obsidian-kb-mcp obsidian-kb-davguard obsidian-kb-webdav)

  mkdir -p "$STATE"
  cd "$REPO" || return 1
  # shellcheck source=deploy/_env.sh
  . "$REPO/deploy/_env.sh"
  log() { echo "$(date '+%F %T') $*"; }

  case "$MODE" in
    status)
      echo "Mã trong thư mục: $(git log -1 --format='%h %s')"
      [[ -f $STATE/last-deploy ]] && echo "Deploy gần nhất: $(cat "$STATE/last-deploy")"
      [[ -f $STATE/failed ]] && echo "Commit bị từ chối: $(cat "$STATE/failed")"
      [[ -f $STATE/paused ]] && echo "ĐANG TẠM NGƯNG (auto-deploy.sh resume để bật lại)"
      return 0 ;;
    pause)  date '+%F %T' > "$STATE/paused"; echo "Đã tạm ngưng tự deploy"; return 0 ;;
    resume) rm -f "$STATE/paused"; echo "Đã bật lại tự deploy"; return 0 ;;
    retry)  rm -f "$STATE/failed"; MODE=run ;;
    run|dry-run) ;;
    *) echo "Dùng: $0 [run|dry-run|status|retry|pause|resume]" >&2; return 2 ;;
  esac
  [[ -f $STATE/paused && $MODE == run ]] && return 0

  exec 9>"$STATE/lock"
  flock -n 9 || return 0

  warn_hourly() {  # $1 = tệp đánh dấu, $2 = nội dung
    if [[ ! -f $STATE/$1 || -n $(find "$STATE/$1" -mmin +60) ]]; then log "CẢNH BÁO $2"; touch "$STATE/$1"; fi
  }
  if ! git fetch --quiet origin main 2>"$STATE/fetch.err"; then
    warn_hourly fetch-warned "git fetch lỗi: $(tr '\n' ' ' < "$STATE/fetch.err")"; return 0
  fi
  if ! git fetch --quiet origin '+refs/heads/ci-passed:refs/remotes/origin/ci-passed' 2>"$STATE/fetch.err"; then
    warn_hourly ci-warned "chưa có nhánh ci-passed (CI chưa xanh lần nào?)"; return 0
  fi

  local OLD="" NEW HEAD_SHA
  HEAD_SHA=$(git rev-parse HEAD)
  NEW=$(git rev-parse origin/ci-passed)
  git merge-base --is-ancestor "$NEW" origin/main || { warn_hourly ci-warned "ci-passed không nằm trên main — bỏ qua"; return 0; }
  [[ -s $STATE/last-deploy ]] && OLD=$(git rev-parse --verify --quiet "$(cut -d' ' -f1 "$STATE/last-deploy")^{commit}")
  [[ -n $OLD ]] || OLD=$HEAD_SHA
  if [[ $OLD == "$NEW" ]] || git merge-base --is-ancestor "$NEW" "$OLD"; then
    [[ $MODE == dry-run ]] && echo "Không có gì để deploy (đang chạy $(git rev-parse --short "$OLD"))."
    return 0
  fi
  [[ $MODE == run && -f $STATE/failed && $(cut -d' ' -f1 "$STATE/failed") == "$NEW" ]] && return 0

  local SUBJECT SHORT
  SUBJECT=$(git log -1 --format='%h %s' "$NEW"); SHORT=$(git rev-parse --short "$NEW")

  notify() {
    local token chat
    token=$(env_get DEPLOY_TELEGRAM_TOKEN); chat=$(env_get DEPLOY_TELEGRAM_CHAT_ID)
    [[ -n $token && -n $chat ]] || return 0
    [[ -f $STATE/alert-sent && -z $(find "$STATE/alert-sent" -mmin +60) ]] && return 0
    # token đi qua stdin (-K -), không hiện trong danh sách tiến trình
    printf 'url = "https://api.telegram.org/bot%s/sendMessage"\n' "$token" |
      curl -fsS -m 20 -K - --data-urlencode "chat_id=$chat" --data-urlencode "text=$1" >/dev/null 2>&1 &&
      touch "$STATE/alert-sent"
  }
  fail() {  # ghi commit bị từ chối để không thử lại mỗi phút
    if [[ $MODE == dry-run ]]; then echo "Sẽ từ chối: $1"; return 0; fi
    log "THẤT BẠI $SUBJECT — $1"
    echo "$NEW $(date '+%F %T') $1" > "$STATE/failed"
    notify "⚠️ obsidian-kb: tự deploy KHÔNG áp dụng $SHORT — ${1:0:300}" || true
  }

  git merge-base --is-ancestor "$HEAD_SHA" "$NEW" || { fail "HEAD lệch khỏi ci-passed, không fast-forward được — sửa tay"; return 1; }
  git merge-base --is-ancestor "$OLD" "$NEW" || { fail "không phải fast-forward từ bản đang chạy (force-push?)"; return 1; }
  [[ -z $(git status --porcelain --untracked-files=no) ]] || { fail "cây làm việc có sửa đổi chưa commit"; return 1; }

  local CHANGED DEPS=0 RUNTIME=0 INSTALL=0
  CHANGED=$(git diff --name-only "$OLD" "$NEW")
  grep -qvE '\.md$|^\.github/|^mcp/tests/|^vault-template/|^deploy/(selftest|autodeploy-test)\.sh$' <<<"$CHANGED" && RUNTIME=1
  grep -qx 'mcp/pyproject.toml' <<<"$CHANGED" && DEPS=1
  grep -qE '^deploy/systemd/|^deploy/install-units\.sh$' <<<"$CHANGED" && INSTALL=1
  local -a TARGETS=()
  grep -qE '^mcp/obsidian_kb/|^mcp/pyproject\.toml$|^deploy/_env\.sh$' <<<"$CHANGED" && TARGETS=(obsidian-kb-mcp obsidian-kb-davguard)
  grep -qE '^deploy/davguard\.sh$' <<<"$CHANGED" && TARGETS+=(obsidian-kb-davguard)
  grep -qE '^deploy/(webdav|_env)\.sh$' <<<"$CHANGED" && TARGETS+=(obsidian-kb-webdav)
  ((INSTALL)) && TARGETS=("${UNITS[@]}")

  local PLAN="chỉ cập nhật mã"
  ((RUNTIME)) && PLAN="pytest${TARGETS[*]:+ + khởi động lại ${TARGETS[*]}}"
  ((DEPS)) && PLAN="cài thư viện + $PLAN"
  ((INSTALL)) && PLAN="$PLAN + install-units.sh"
  if [[ $MODE == dry-run ]]; then
    echo "Commit mới: $(git log --format='%h %s' "$OLD..$NEW" | tr '\n' ';')"; echo "Sẽ: $PLAN"; return 0
  fi

  # dịch vụ đang chạy trước khi đổi mã: chỉ khởi động lại và kiểm những cái này
  local -a LIVE=()
  local u
  for u in $(printf '%s\n' "${TARGETS[@]}" | sort -u); do
    systemctl --user is-active --quiet "$u.service" && LIVE+=("$u")
  done

  log "BẮT ĐẦU $(git rev-parse --short "$OLD") → $SUBJECT: $PLAN"
  git merge --ff-only --quiet "$NEW" || { fail "git merge --ff-only lỗi"; return 1; }
  if ((!RUNTIME)); then
    echo "$NEW $(date '+%F %T') $SUBJECT (không cần khởi động lại)" > "$STATE/last-deploy"
    rm -f "$STATE/failed"; log "XONG $SUBJECT"; return 0
  fi

  install_deps() { (cd mcp && uv pip install -q -p .venv/bin/python -e '.[dev]') >"$STATE/pip.log" 2>&1; }
  restart_live() {
    local n
    if ((INSTALL)); then deploy/install-units.sh >"$STATE/install.log" 2>&1 || return 1; fi
    ((${#LIVE[@]})) || return 0
    for n in "${LIVE[@]}"; do systemctl --user restart "$n.service" || return 1; done
    sleep "${KB_STABLE_SECONDS:-10}"
    for n in "${LIVE[@]}"; do
      systemctl --user is-active --quiet "$n.service" || { WHY="$n không đứng vững"; return 1; }
    done
    if [[ " ${LIVE[*]} " == *" obsidian-kb-mcp "* ]]; then
      curl -fsS -m 10 -o /dev/null "http://127.0.0.1:$(env_get MCP_PORT 8750)/healthz" || { WHY="MCP không trả /healthz"; return 1; }
    fi
  }
  rollback() {
    git reset --hard --quiet "$OLD"
    ((DEPS)) && install_deps
    restart_live || log "CẢNH BÁO khởi động lại bản cũ cũng lỗi — kiểm tay"
    fail "$1 → đã quay lại $(git rev-parse --short HEAD)"
  }

  local WHY="khởi động lại lỗi"
  if ((DEPS)) && ! install_deps; then rollback "cài thư viện lỗi"; return 1; fi
  if ! (cd mcp && .venv/bin/python -m pytest -q) >"$STATE/test.log" 2>&1; then rollback "pytest hỏng"; return 1; fi
  if ! restart_live; then rollback "$WHY"; return 1; fi

  echo "$NEW $(date '+%F %T') $SUBJECT" > "$STATE/last-deploy"
  rm -f "$STATE/failed"
  log "XONG $SUBJECT${LIVE[*]:+ — đã khởi động lại ${LIVE[*]}}"
}

main "$@"
exit $?
