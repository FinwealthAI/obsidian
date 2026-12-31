"""Cấu hình từ biến môi trường và `.env` của repo (phân tích KEY=VALUE, không chạy lệnh). Biến môi trường thắng `.env`."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]  # obsidian-kb/
MIN_TOKEN = 24


class ConfigError(ValueError):
    pass


def read_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        out[key.strip()] = value
    return out


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    vault_dir: Path
    git_dir: Path
    lock_file: Path
    index_db: Path
    aliases_cache: Path
    host: str
    port: int
    allowed_hosts: tuple[str, ...]
    read_token: str
    write_token: str
    aliases_url: str
    aliases_token: str
    aliases_ttl_s: float
    tz: ZoneInfo
    backup_dir: Path | None = None
    internal_token: str = ""              # comm-radar đẩy gợi ý hồ sơ (trống = tắt API nội bộ)
    meeting_token: str = ""               # dịch vụ ghi âm, chỉ gọi được /internal/meeting-note (trống = dùng internal_token)
    autolink_interval_s: float = 300.0   # 0 = tắt tự gắn mã người
    autolink_quiet_s: float = 1800.0


def _interval(value: float) -> float:
    """0 (hoặc âm) = tắt; bật thì không dưới 30 giây."""
    return 0.0 if value <= 0 else max(value, 30.0)


def load(environ: dict[str, str] | None = None, env_file: Path | None = None) -> Settings:
    file_env = read_env_file(env_file or Path(os.environ.get("KB_ENV_FILE") or ROOT / ".env"))
    live = os.environ if environ is None else environ

    def get(key: str, default: str = "") -> str:
        v = live.get(key)
        return (v if v not in (None, "") else file_env.get(key, default)) or default

    data = Path(get("KB_DATA_DIR", str(Path.home() / "obsidian-kb-data"))).expanduser()
    port = int(get("MCP_PORT", "8750"))
    host = get("MCP_HOST", "127.0.0.1")
    hosts = tuple(h.strip() for h in get("MCP_ALLOWED_HOSTS", f"127.0.0.1:{port},localhost:{port}").split(",")
                  if h.strip())
    read_token, write_token = get("MCP_READ_TOKEN"), get("MCP_AUTH_TOKEN")
    if len(read_token) < MIN_TOKEN:
        raise ConfigError(f"MCP_READ_TOKEN phải ≥ {MIN_TOKEN} ký tự")
    if write_token and (len(write_token) < MIN_TOKEN or write_token == read_token):
        raise ConfigError(f"MCP_AUTH_TOKEN phải ≥ {MIN_TOKEN} ký tự và khác MCP_READ_TOKEN (trống = tắt ghi)")
    url = get("COMM_RADAR_ALIASES_URL", "http://127.0.0.1:8710/internal/aliases")
    if not url.startswith(("http://", "https://")):
        raise ConfigError("COMM_RADAR_ALIASES_URL phải là http:// hoặc https://")
    internal_token = get("KB_INTERNAL_TOKEN")
    if internal_token and (len(internal_token) < MIN_TOKEN or internal_token in (read_token, write_token)):
        raise ConfigError(f"KB_INTERNAL_TOKEN phải ≥ {MIN_TOKEN} ký tự và khác hai token MCP (trống = tắt)")
    meeting_token = get("KB_MEETING_TOKEN")
    if meeting_token and (len(meeting_token) < MIN_TOKEN or meeting_token in (read_token, write_token, internal_token)):
        raise ConfigError(f"KB_MEETING_TOKEN phải ≥ {MIN_TOKEN} ký tự và khác các token khác (trống = dùng KB_INTERNAL_TOKEN)")
    aliases_token = get("COMM_RADAR_ALIASES_TOKEN")
    if len(aliases_token) < MIN_TOKEN:
        raise ConfigError("COMM_RADAR_ALIASES_TOKEN (= ALIASES_READ_TOKEN của comm-radar) phải ≥ 24 ký tự")
    return Settings(
        data_dir=data,
        vault_dir=Path(get("VAULT_DIR", str(Path(get("DAV_ROOT", str(data / "dav"))).expanduser()
                                              / get("VAULT_NAME", "obsidian-kb")))).expanduser(),
        git_dir=Path(get("VAULT_GIT_DIR", str(data / "vault.git"))).expanduser(),
        lock_file=data / "vault.lock",
        index_db=data / "index.sqlite",
        aliases_cache=data / "shared-aliases.json",
        host=host,
        port=port,
        allowed_hosts=hosts,
        read_token=read_token,
        write_token=write_token,
        aliases_url=url,
        aliases_token=aliases_token,
        aliases_ttl_s=max(float(get("COMM_RADAR_ALIASES_TTL_S", "60")), 5.0),
        tz=ZoneInfo(get("TZ_NAME", "Asia/Ho_Chi_Minh")),
        backup_dir=Path(get("BACKUP_DIR")).expanduser() if get("BACKUP_DIR") else None,
        internal_token=internal_token,
        meeting_token=meeting_token,
        autolink_interval_s=_interval(float(get("AUTOLINK_INTERVAL_S", "300"))),
        autolink_quiet_s=max(float(get("AUTOLINK_QUIET_S", "1800")), 60.0),
    )
