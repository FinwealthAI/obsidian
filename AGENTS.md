# Quy tắc bắt buộc cho AI agent (Claude Code, Antigravity…)

Repo chỉ chứa MÃ và MẪU. Ghi chú thật (biên bản họp, quy trình nội bộ, hồ sơ người) nằm trong vault trên máy chủ.

## Không đọc dữ liệu thật

KHÔNG đọc, ghi, sao chép hay truy vấn:

- vault và lịch sử git của nó (`KB_DATA_DIR`, mặc định `~/obsidian-kb-data/`: `vault/`, `vault.git/`, `webdav.htpasswd`)
- `.env`, bản sao lưu (`*.tar.age`, thư mục `BACKUP_DIR`)

Không dùng đường vòng (script, gọi hàm của app trên dữ liệu thật, đổi đường dẫn, wildcard, WebDAV). Bị chặn thì dừng và
báo người dùng. Xem dữ liệu thật: qua MCP của dự án (đã ẩn danh). Chạy / kiểm thử: dùng thư mục tạm
(`deploy/selftest.sh`, test Python).

## Không đưa dữ liệu cá nhân vào git hay log

- Không commit tên người thật, số điện thoại, email hay nội dung ghi chú. Ví dụ dùng tên giả.
- Log chỉ ghi đường dẫn tương đối, số đếm, trạng thái; không ghi nội dung ghi chú hay tên người.

## Chỉ nói chuyện với dự án khác qua API / MCP

obsidian-kb là dự án thứ 5, ngang hàng comm-radar, home-wallet, health_finwealth, central-brain. Bảng bí danh chung lấy
từ comm-radar qua `GET /internal/aliases` (token `ALIASES_READ_TOKEN`), giữ bản sao; không mở DB hay file của dự án khác.
central-brain đọc / ghi vault CHỈ qua MCP của dự án này, không mở thư mục vault.
