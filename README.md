# obsidian-kb — kho tri thức Markdown (dự án thứ 5)

Biên bản họp, quy trình / chính sách nội bộ, hồ sơ dài về người quan trọng. Chủ đọc và sửa bằng Obsidian trên iPhone;
central-brain tra cứu và đề xuất ghi qua MCP (Bước 2–3, chưa có).

| Thư mục vault | Nội dung |
|---|---|
| `00-Inbox/` | ghi chú nhanh, mỗi ngày một file `YYYY-MM-DD.md`, chỉ thêm cuối |
| `01-People/` | hồ sơ dài về người, neo bằng `person_key` (mã `ng-…` của comm-radar) trong frontmatter |
| `02-Meetings/` | `YYYY-MM-DD Tiêu đề.md`: bối cảnh, nội dung, quyết định, việc phát sinh (chỉ ghi lại) |
| `03-Policies/` | quy trình, chính sách: `status: active \| deprecated`, lịch sử thay đổi |
| `99-Templates/` | mẫu cho Obsidian (plugin lõi Templates) |

Hồ sơ NGẮN (sở thích, ngày kỷ niệm, khẩu vị) và bảng bí danh vẫn ở comm-radar. Việc có hạn vẫn vào Lời nhắc iPhone.

## Đồng bộ với iPhone

```
Obsidian iPhone (Remotely Save) ──HTTPS, Tailscale──► tailscale serve :8751 ──► rclone WebDAV 127.0.0.1:8751
                                                                                   │
                                                              ~/obsidian-kb-data/vault/*.md  (file thật trên đĩa)
                                                              ~/obsidian-kb-data/vault.git   (lịch sử, NGOÀI vault)
```

- File `.md` nằm thẳng trên đĩa: MCP đọc được ngay, không qua CouchDB.
- **Không bật mã hoá của Remotely Save**: bật thì file trên máy chủ thành bản mã, MCP không đọc được. Bảo vệ bằng
  Tailscale (chỉ trong tailnet) + mật khẩu WebDAV (băm bcrypt).
- Lịch sử: timer 5 phút chụp vào git (bỏ lượt khi có file vừa đổi trong 20 giây — iPhone đang đồng bộ dở). MCP ghi
  dùng chung khoá `vault.lock`.
- Sao lưu mã hoá `age` mỗi đêm 02:40 vào `BACKUP_DIR`.

## Cấu hình (`.env`, chmod 600, không commit)

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `KB_DATA_DIR` | `~/obsidian-kb-data` | chứa vault, lịch sử git, mật khẩu WebDAV |
| `VAULT_DIR` / `VAULT_GIT_DIR` | `$KB_DATA_DIR/vault` / `$KB_DATA_DIR/vault.git` | |
| `WEBDAV_PORT` / `WEBDAV_USER` | `8751` / `owner` | |
| `BACKUP_DIR` | (trống = tắt sao lưu) | nơi để `obsidian-kb-*.tar.age` |
| `BACKUP_AGE_RECIPIENT` | | khoá CÔNG KHAI `age1…` |
| `BACKUP_KEEP` | `14` | số bản giữ lại |

## Cài

```bash
sudo apt install -y rclone age           # một lần
touch .env && chmod 600 .env             # điền BACKUP_DIR, BACKUP_AGE_RECIPIENT (bảng trên)
deploy/init-vault.sh                     # tạo vault từ mẫu + lịch sử git
deploy/webdav-passwd.sh                  # đặt mật khẩu WebDAV (Enter = sinh ngẫu nhiên, hiện một lần)
deploy/install-units.sh                  # unit systemd của user: webdav, chụp git, sao lưu
tailscale serve --bg --https=8751 http://127.0.0.1:8751
```

Trên iPhone: Obsidian → tạo vault trống → Community plugins → Remotely Save → Remote: **WebDAV**,
Server `https://<máy>.<tailnet>.ts.net:8751`, user / mật khẩu vừa đặt, Auth **basic**, Depth **1**,
**Password (mã hoá) để trống**, Sync config dir: tắt. Bấm Check rồi Sync.

Kiểm script: `deploy/selftest.sh` (thư mục tạm, không đụng vault thật).
