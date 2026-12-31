# obsidian-kb — kho tri thức Markdown (dự án thứ 5)

Biên bản họp, quy trình / chính sách nội bộ, hồ sơ dài về người quan trọng. Chủ đọc và sửa bằng Obsidian trên iPhone;
central-brain tra cứu và đề xuất ghi qua MCP `127.0.0.1:8750/mcp` (thư mục `mcp/`).

| Thư mục vault | Nội dung |
|---|---|
| `00-Inbox/` | ghi chú nhanh, mỗi ngày một file `YYYY-MM-DD.md`, chỉ thêm cuối |
| `01-People/` | hồ sơ dài về người, neo bằng `person_key` (mã `ng-…` của comm-radar) trong frontmatter — máy tự điền, chủ không gõ |
| `02-Meetings/` | `YYYY-MM-DD Tiêu đề.md`: bối cảnh, nội dung, quyết định, việc phát sinh (chỉ ghi lại) |
| `03-Policies/` | quy trình, chính sách: `status: active \| deprecated`, lịch sử thay đổi |
| `04-Me/` | thông tin của CHÍNH CHỦ theo lĩnh vực (`Chung`, `Tài chính`, `Sức khoẻ`, `Công việc`, `Nguyên tắc`): trợ lý đọc `get_owner_profile` trước khi tư vấn; chỉ thêm điều chủ nói rõ qua `append_owner_note` (thẻ duyệt) |
| `99-Templates/` | mẫu cho Obsidian (plugin lõi Templates) |

Thông tin cá nhân người (ngày sinh, sở thích, khẩu vị…) CHỈ lưu ở đây; bảng bí danh vẫn ở comm-radar. Việc có hạn vẫn vào Lời nhắc iPhone.

## Đồng bộ với iPhone

```
Obsidian iPhone (Remotely Save) ──HTTPS, Tailscale──► tailscale serve :8751 ──► davguard 127.0.0.1:8751 ──► rclone WebDAV 127.0.0.1:8752
                                                                                   │
                                                              ~/obsidian-kb-data/dav/obsidian-kb/*.md  (file thật trên đĩa)
                                                              ~/obsidian-kb-data/vault.git   (lịch sử, NGOÀI vault)
```

- File `.md` nằm thẳng trên đĩa: MCP đọc được ngay, không qua CouchDB.
- **Không bật mã hoá của Remotely Save**: bật thì file trên máy chủ thành bản mã, MCP không đọc được. Bảo vệ bằng
  Tailscale (chỉ trong tailnet) + mật khẩu WebDAV (băm bcrypt).
- Lịch sử: timer 5 phút chụp vào git (bỏ lượt khi có file vừa đổi trong 20 giây — iPhone đang đồng bộ dở). MCP ghi
  dùng chung khoá `vault.lock`.
- Sao lưu mã hoá `age` mỗi tối 23:15 vào `BACKUP_DIR`.

## Cấu hình (`.env`, chmod 600, không commit)

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `KB_DATA_DIR` | `~/obsidian-kb-data` | chứa vault, lịch sử git, mật khẩu WebDAV |
| `DAV_ROOT` / `VAULT_NAME` | `$KB_DATA_DIR/dav` / `obsidian-kb` | WebDAV phục vụ `DAV_ROOT`; vault = `DAV_ROOT/VAULT_NAME` |
| `VAULT_DIR` / `VAULT_GIT_DIR` | `$DAV_ROOT/$VAULT_NAME` / `$KB_DATA_DIR/vault.git` | |
| `WEBDAV_PORT` / `WEBDAV_USER` | `8751` / `owner` | cổng davguard (tailscale serve trỏ vào) |
| `RCLONE_PORT` | `8752` | rclone WebDAV, chỉ davguard gọi |
| `BACKUP_DIR` | (trống = tắt sao lưu) | nơi để `obsidian-kb-*.tar.age`: phải NGOÀI `KB_DATA_DIR`, nên ở ổ khác (vd `/mnt/nvme/backups/obsidian-kb`) |
| `BACKUP_AGE_RECIPIENT` | | khoá CÔNG KHAI `age1…` |
| `BACKUP_KEEP` | `14` | số bản giữ lại |
| `BACKUP_RCLONE_REMOTE` | (trống) | chép thêm bản ĐÃ MÃ HOÁ ra ngoài máy, vd `gdrive:obsidian-kb-backup` (`rclone config` trước) |
| `BACKUP_REMOTE_KEEP_DAYS` | `30` | số ngày giữ trên remote |
| `MCP_READ_TOKEN` | (bắt buộc) | token đọc, ≥ 24 ký tự → central-brain `KB_MCP_TOKEN` |
| `MCP_AUTH_TOKEN` | (trống = tắt ghi) | token ghi, khác token đọc → central-brain `KB_WRITE_MCP_TOKEN` |
| `COMM_RADAR_ALIASES_TOKEN` | (bắt buộc) | = `ALIASES_READ_TOKEN` trong `.env` của comm-radar |
| `COMM_RADAR_ALIASES_URL` | `http://127.0.0.1:8710/internal/aliases` | |
| `MCP_PORT` / `MCP_ALLOWED_HOSTS` | `8750` / `127.0.0.1:8750,localhost:8750` | |
| `KB_INTERNAL_TOKEN` | (trống = tắt) | API nội bộ cho comm-radar đẩy gợi ý hồ sơ (≥ 24 ký tự, khác hai token MCP) → comm-radar `KB_SUGGEST_TOKEN` |
| `KB_MEETING_TOKEN` | (trống = tạm dùng `KB_INTERNAL_TOKEN`) | token riêng của dịch vụ ghi âm (tinyasr-stt), chỉ gọi được `/internal/meeting-note`; ≥ 24 ký tự, khác các token khác. Đã đặt thì API đó không nhận `KB_INTERNAL_TOKEN` nữa |
| `AUTOLINK_INTERVAL_S` / `AUTOLINK_QUIET_S` | `300` / `1800` | tự gắn mã người: mỗi 5 phút, chỉ hồ sơ chủ đã ngừng sửa 30 phút (`0` = tắt) |

Sinh token: `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` (mỗi token một giá trị).

## Cài

```bash
sudo apt install -y rclone age           # một lần
touch .env && chmod 600 .env             # điền BACKUP_DIR, BACKUP_AGE_RECIPIENT (bảng trên)
deploy/init-vault.sh                     # tạo vault từ mẫu + lịch sử git
deploy/webdav-passwd.sh                  # đặt mật khẩu WebDAV (Enter = sinh ngẫu nhiên, hiện một lần)
deploy/install-units.sh                  # unit systemd của user: webdav, chụp git, sao lưu
tailscale serve --bg --https=8751 http://127.0.0.1:8751
```

Trên iPhone: Obsidian → tạo vault trống TÊN **`obsidian-kb`** (Remotely Save đồng bộ vào thư mục con mang tên vault;
tên khác thì đặt Remote Base Directory = `obsidian-kb`) → Community plugins → Remotely Save → Remote: **WebDAV**,
Server `https://<máy>.<tailnet>.ts.net:8751`, user / mật khẩu vừa đặt, Auth **basic**, Depth **1**,
**Password (mã hoá) để trống**, Sync config dir: tắt, **Sync _ files or folders: BẬT** (mặc định Remotely Save bỏ qua
file / thư mục bắt đầu bằng `_`: không bật thì danh bạ `01-People/_Danh bạ/` và `_Gợi ý hồ sơ.md` không về máy, gõ `[[`
chỉ ra người đã có hồ sơ). Bấm Check rồi Sync.
Vì không đồng bộ cấu hình, đặt tay MỘT lần trên iPhone: Settings → Core plugins → bật Templates, thư mục mẫu
`99-Templates`; Files & links → thư mục ghi chú mới `00-Inbox`.

Kiểm script: `deploy/selftest.sh` (thư mục tạm, không đụng vault thật).

## Tự deploy

Sửa ở `~/dev/obsidian-kb` rồi push `main`; CI (`.github/workflows/test.yml`) xanh thì đẩy nhánh `ci-passed`, máy chạy tự
kéo về (`deploy/auto-deploy.sh`), chạy pytest, khởi động lại đúng dịch vụ, hỏng thì quay lại bản cũ. Cài một lần bằng
crontab của user chạy dịch vụ:

```
* * * * * $HOME/workspace/obsidian-kb/deploy/auto-deploy.sh >>"$HOME/.local/state/obsidian-kb-deploy.log" 2>&1
```

Lệnh tay: `deploy/auto-deploy.sh status | dry-run | retry | pause | resume`. Kiểm script: `deploy/autodeploy-test.sh`.

## MCP (`mcp/`)

| Token | Tool |
|---|---|
| `MCP_READ_TOKEN` | `search_notes` (FTS5, gõ không dấu được, bí danh → mọi cách gọi), `read_note` (ghi chú trên 8.000 ký tự: mục lục + phần đầu, đọc tiếp theo `section`; `full` = toàn văn; `version` chỉ có khi đã trả đủ), `list_notes`, `get_person_dossier`, `get_upcoming_dates` (sinh nhật / kỷ niệm sắp tới, không năm / tuổi) |
| `MCP_AUTH_TOKEN` | `append_inbox` (chỉ thêm cuối), `create_meeting_note` (không đè), `upsert_policy` / `update_person_note` (sửa phải gửi đúng `version`) |

- **Che tên khi đọc**: mã người `ng-…` → mã bí danh `NG-…` (central-brain không bao giờ thấy `ng-…`); tên, SĐT, email
  trong bảng → bí danh; SĐT/email khác, số giấy tờ 12 số, số tài khoản và ngày sinh sau từ khoá → nhãn. Tên KHÔNG có
  trong bảng đi nguyên văn. Chữ thường trùng tên ("tài liệu", "ngoài") không bị che; luật tên ở `mcp/obsidian_kb/name_rule.py`,
  bản chép y hệt của comm-radar (đổi thì đổi cả hai, kèm `alias_cases.json`). Chưa từng tải được bảng bí danh (không có bản sao) → không trả nội dung.
- **Ghi**: bí danh (cả bí danh cũ) → tên thường gọi; người có hồ sơ 01-People → `[[tên-file|Tên]]`. Gộp người ở
  comm-radar (`moved`): mã cũ vẫn tìm ra hồ sơ. Mỗi lần ghi giữ `vault.lock`, ghi nguyên tử, commit đúng file đó.
- **Đường dẫn**: chỉ `.md` trong 5 thư mục, không file/thư mục ẩn, không symlink; tên file NFD từ iPhone khớp NFC.

```bash
cd mcp && uv venv -p 3.12 .venv && uv pip install -p .venv/bin/python -e '.[dev]'
.venv/bin/python -m pytest -q          # test trên thư mục tạm
deploy/install-units.sh                # bật obsidian-kb-mcp khi .env có token
curl -s 127.0.0.1:8750/healthz         # {"ok": true, "aliases": true, "vault": true, "backup": …, "people": …}
```

## Hồ sơ người — nơi DUY NHẤT lưu thông tin cá nhân

comm-radar không lưu thông tin cá nhân người (ngày sinh, sở thích, gia đình…); mọi thứ ở hồ sơ `01-People/<tên>.md`
(mẫu `99-Templates/Người.md`): frontmatter `birthday: 12/05/1990` hoặc `12/05` (ngày/tháng), `anniversaries:` (mỗi dòng
`"20/10: ngày cưới"`); các mục Thông tin cá nhân, Phong cách làm việc, Điểm mạnh / điểm yếu, Lịch sử hợp tác, Hoạt động,
Chiến lược quan hệ, Ghi chú. `get_upcoming_dates` đọc các ngày này cho bản tin sáng (che tên, không năm, không tuổi).
Hồ sơ do agent tạo (`update_person_note`) đặt tên theo tên thường gọi; trùng tên hồ sơ người khác → thêm bí danh.

### Tư liệu để comm-radar soạn nháp trả lời

`POST /internal/draft-context` `{"person_key": "ng-…"}` → `{"method", "history", "meetings": [{title, text}]}`, Bearer
`KB_INTERNAL_TOKEN`. comm-radar đưa cho model trên máy soạn nháp trả lời người đó (chủ tự đọc, tự gửi). Chỉ trả:

- `style`: ghi chú `04-Me/Phong cách chat.md` (cách nói chuyện, xưng hô, từ hay dùng). Không đọc ghi chú khác
  trong `04-Me`.
- `history`: mục Lịch sử hợp tác, Hoạt động trong hồ sơ người đó.
- `about`: nhận xét riêng về người đó (Chân dung, Phong cách làm việc, Điểm mạnh / điểm yếu, Chiến lược quan hệ, Thông tin cá nhân, Ghi chú;
  chủ cho dùng 29/12/2026), tối đa 4.000 ký tự. Để riêng một ô vì comm-radar chỉ được dùng để chọn cách viết, không được để người nhận biết.
- `meetings`: Nội dung chính, Quyết định, Việc phát sinh của tối đa 4 biên bản mà người đó có trong `attendees`.

Người được trả lời ghi là "người này"; người khác vẫn là bí danh, nháp có bí danh thì comm-radar bỏ. Tổng lịch sử + biên bản
tối đa 8.000 ký tự, mới nhất trước.

### Biên bản từ dịch vụ ghi âm

`POST /internal/meeting-note` (Bearer `KB_MEETING_TOKEN`) `{"title", "day", "kind": họp | gọi | gặp, "attendees": [], "context", "content",
"decisions", "followups", "auto_rename": true, "source_id"}` → `{"ok", "path", "version", "duplicate"}`. Chỉ `title` bắt buộc; tổng ≤ 100.000 ký
tự (quá → 422), cả gói ≤ 256 KB (quá → 413). Không bao giờ ghi đè.

- `source_id` (≤ 200 ký tự): mã cố định của một bản ghi âm. Gửi lại cùng mã → trả ghi chú đã có, `duplicate: true`, kể cả khi chủ đã sửa hay
  đổi tên; chủ đã xoá thì ghi mới. Không gửi mã thì so nguyên nội dung, nên bản chép lại lời khác đi vẫn thành ghi chú mới. Ghi chú chỉ
  giữ mã băm (`source` trong frontmatter).
- Mã `NG-…` trong tiêu đề, nội dung → tên thường gọi (nội dung kèm liên kết); một người gửi cả tên lẫn bí danh chỉ ghi một lần.

### Chân dung khách

LLM trên máy của comm-radar đọc chat của khách đang chăm sóc rồi mô tả họ là người thế nào. Máy (`mcp/obsidian_kb/portraits.py`) ghi thẳng vào mục
"Chân dung" đầu hồ sơ 01-People, không chờ duyệt; chưa có hồ sơ thì lập. Cùng token:

- `POST /internal/portrait/read` `{"person_key"}` → `{"result": {"machine": [{head, text, days}], "owner": [dòng của chủ], "dropped": [dòng chủ đã xoá], "day"}}`.
- `POST /internal/portrait` `{"person_key", "day", "lines": [{head, text, days}]}` (≤ 16) → `saved` | `same`; hồ sơ sửa chưa quá 30 phút → 503, gửi lại sau.
  `days` = số ngày thấy điều đó, dưới 3 thì dòng ghi thêm "chưa chắc"; 0 = số do máy đếm.

Máy chỉ thay dòng còn y nguyên như nó đã viết. Chủ sửa hay viết thêm dòng nào thì dòng đó thành của chủ; dòng chủ xoá thì không viết lại. Các dòng máy từng viết được nhớ trong
`KB_DATA_DIR/suggestions.sqlite` (bảng `portraits`).

### Bản tổng hợp chăm sóc khách mỗi tuần

`POST /internal/procedures` (cùng token) `{"question", "keywords": […]}` → `{"notes": [{"title", "updated", "text"}]}`: các quy trình trong
`03-Policies` sát câu hỏi nhất (`procedures.py`: chấm theo từ và cụm từ chung, không cần đủ mọi từ, bỏ `status: deprecated`), tổng ≤ 5.000 ký
tự, đã che tên và số. comm-radar dùng để soạn tin trả lời khách; đoạn này được đưa cho AI ngoài (chủ mở `03-Policies` cho mọi LLM 25/12/2026,
các thư mục khác thì không). `search_notes(folder="03-Policies")` không có quy trình đủ từ thì cũng trả các quy trình gần nhất theo cách này.

`POST /internal/care-summary` (cùng token): mỗi tuần, khi có đủ điều mới, comm-radar gửi bản tóm tắt của MỘT khách `{"person_key",
"from", "to", "points", "holding", "watching", "sold", "risk", "horizon", "satisfaction", "messages_in", "messages_out"}` →
`{"result": "saved" | "same"}`. Máy (`mcp/obsidian_kb/care.py`) ghi `01-People/_Chăm sóc/<tên> (chăm sóc).md`: mục "Hiện tại" viết lại
mỗi lần, mỗi tuần thêm một mục, giữ 104 tuần; mục chủ tự thêm được giữ nguyên. Đây là vùng máy quản lý nên trợ lý / MCP không đọc.
Nơi gốc của mã đang nắm và khẩu vị là comm-radar.

### Bài học soạn tin

`POST /internal/lessons` (cùng token) `{"person_key" | "subject", "day", "add": [≤ 5 câu], "remove": [câu máy đã ghi]}` → `{"result": "saved" | "same"}`.
Máy (`mcp/obsidian_kb/lessons.py`) ghi điều rút ra khi chủ sửa hay bỏ nháp: của một người vào mục "Lưu ý khi soạn" trong
`01-People/_Chăm sóc/<tên> (chăm sóc).md`, của một chủ đề vào `04-Me/_Bài học soạn tin/<chủ đề>.md`. Trợ lý / MCP không đọc.
Đây là nơi gốc: chủ sửa, xoá, viết thêm dòng tuỳ ý. `POST /internal/draft-context` nhận thêm `subject` và trả `lessons` (của người),
`subject_lessons` (của chủ đề) để LLM trên máy soạn theo.

### Cách đọc thư

`POST /internal/mail-guides` (cùng token) `{"org": "<tên miền hoặc tên SMS>", "day", "add": [{"title", "lines": {"Nhận ra", "Đây là", "Loại", "Ghi vào ví", "Lấy số liệu", "Lưu ý"}}]}`
→ `{"result": "saved" | "same"}`; `POST /internal/mail-guides/read` `{"org"}` → `{"result": "<chữ của ghi chú>"}`. Máy (`mcp/obsidian_kb/guides.py`) giữ mỗi nơi gửi một
ghi chú `04-Me/_Cách đọc thư/<nơi gửi>.md`, mỗi mẫu thư một mục. agy viết từ thư comm-radar đã che, LLM trên máy đọc trước mỗi thư của nơi đó.
Đây là nơi gốc: chủ sửa, xoá, thêm mục tuỳ ý, máy chỉ thêm mục chưa có. Trợ lý / MCP không đọc.
Chủ đổi loại cùng một mẫu thư từ hai lần trên Ví: `POST /internal/mail-guides/fix` `{"org", "title", "text", "day"}` nối dòng "Bạn đã sửa" vào cuối mục đó
→ `saved` | `same` | `gone` (mục đã bị chủ xoá hay đổi tên thì không viết lại).

### Cách trích việc

`04-Me/_Cách trích việc/<tên luồng>.md` (`mcp/obsidian_kb/rules.py`): mỗi luồng trích việc của comm-radar một ghi chú, mỗi ý một dòng. LLM trên máy đọc lại mỗi lần trích.
Đây là nơi gốc: chủ sửa, xoá, thêm dòng tuỳ ý; xoá cả ghi chú thì máy viết lại bản gốc. Trợ lý / MCP không đọc. Cùng token:

- `POST /internal/flow-rules/seed` `{"title", "about", "lines": [...]}` → `saved` | `same` (đã có thì không đụng vào).
- `POST /internal/flow-rules/edit` `{"title", "old", "text", "after", "why", "day"}` → `saved` | `same` | `gone`. Thay, bỏ, hoặc thêm một dòng; dòng cũ phải còn
  y nguyên từng chữ, chủ đã sửa hay xoá thì `gone`. Có `why` thì thêm một mục vào `_Nhật ký sửa.md`.
- `POST /internal/flow-rules/read` `{}` → `{"result": {"<tên luồng>": "<chữ>"}}`.

Thêm `"area": "care"` vào cả ba lời gọi thì là quy trình chăm sóc khách ở `04-Me/_Cách chăm sóc khách/`, cùng cách làm, nhật ký riêng.

### Gợi ý hồ sơ từ comm-radar (duyệt trong Obsidian)

LLM trên máy của comm-radar rút thông tin người từ tin nhắn nhưng KHÔNG lưu: đẩy sang đây (`mcp/obsidian_kb/suggest.py`).

- `GET /internal/people` → `{"people": [mã người có hồ sơ], "pending": {mã người: số gợi ý chờ chủ}}` (không tên) — comm-radar chỉ hỏi LLM về người có hồ sơ và khách đang chăm sóc.
- `GET /internal/birthdays` → `{"today": [mã người có sinh nhật hôm nay], "known": [mã người đã ghi ngày sinh]}`: comm-radar soạn nháp chúc
  mừng và liệt kê khách còn thiếu ngày sinh. Không trả ngày, năm, tuổi hay tên.
- `POST /internal/person-profile` `{"person_key"}` → `{"result": {note, facts, pending: [{id, text}], waiting}}`: hồ sơ một người để chủ xem ở trang
  của khách bên comm-radar. `POST /internal/person-profile/save` `{"person_key", "add": [{kind, value, date}], "accept": [id], "drop": [id]}` →
  `{"result": {applied, waiting}}`: điều chủ tự nhập hay vừa bấm nhận, ghi ngay không đợi 30 phút, chưa có hồ sơ thì lập luôn; một mục sai thì không ghi gì (422).
- `POST /internal/person-suggestions` `{"items": [{person_key, kind, value, date}]}` (≤ 50) → `{"results": [new | seen |
  rejected | not_followed | invalid | full]}`. kind: birthday, anniversary, interest, family, work, preference, note,
  style; value một dòng ≤ 200 ký tự, không chuỗi phá Markdown (`[[`, `---`, `- [`…); date `YYYY-MM-DD` / `MM-DD`.
  Không gửi nguyên tin hay trích dẫn. Bearer `KB_INTERNAL_TOKEN`, Host trong `MCP_ALLOWED_HOSTS`. Chỉ ghi SQLite
  `KB_DATA_DIR/suggestions.sqlite` (không giữ khoá vault); tối đa 20 gợi ý chờ / người, 300 tổng; gợi ý chủ đã bỏ không
  hiện lại.
- Mục `birthday` có `"auto": true, "source": "zalo"` (ngày sinh người đó tự để trên Zalo) được ghi luôn, không cần tick: chỉ khi
  hồ sơ chưa có ngày sinh; chưa có hồ sơ thì điền vào file danh bạ, máy chuyển thành hồ sơ thật. Ngày chủ đã bỏ thì không ghi lại.
- Mục có `"followed": true` (comm-radar đang theo dõi người này) được nhận cả khi chưa có hồ sơ, miễn là người đó có trong bảng bí
  danh. Vẫn chờ chủ tick; tick rồi thì ghi vào file danh bạ của người đó, không có thì máy lập hồ sơ mới. Không có cờ này → `not_followed`.
- Chủ duyệt ở `01-People/_Gợi ý hồ sơ.md`: `[x]` nhận, `[-]` bỏ; xoá dòng không tính là bỏ. Đã nhận → ghi vào hồ sơ
  (Thông tin cá nhân / Phong cách làm việc / `birthday` / `anniversaries`) khi hồ sơ đứng yên 30 phút. File duyệt chỉ
  viết lại khi đứng yên 5 phút và không đổi kể từ lúc máy đọc tick. `/healthz` → `people.suggestions` (số đếm).

### Chuyển hồ sơ cũ từ comm-radar (một lần)

1. `comm-radar/.env`: `PROFILE_EXPORT_TOKEN=<≥ 32 ký tự>` → khởi động lại comm-radar.
2. `deploy/import-profiles.sh --dry-run` (hỏi token ẩn) → xem số người, hồ sơ sẽ tạo / ghi thêm, người chưa có mã.
3. `deploy/import-profiles.sh` → ghi thật (mỗi hồ sơ một commit "nhập hồ sơ từ comm-radar"; chạy lại không nhân đôi;
   hồ sơ đang bị sửa thì bỏ qua, chạy lại sau). Gợi ý chưa duyệt / đã bỏ chỉ chuyển khi đã bật `KB_INTERNAL_TOKEN`.
4. Kiểm trên Obsidian, rồi xoá `PROFILE_EXPORT_TOKEN` khỏi comm-radar.

## Tự gắn mã người (không phải gõ `ng-…`)

Chủ tạo `01-People/<tên người>.md` (tên như trong comm-radar; thêm `aliases:` nếu hay gọi cách khác). Luồng nền của MCP
(`mcp/obsidian_kb/autolink.py`, 5 phút/lần) gửi tên file + tiêu đề + `aliases` của hồ sơ CHƯA có `person_key` và đã
ngừng sửa ≥ 30 phút tới comm-radar `POST /internal/aliases/match` (cùng token bảng bí danh). Mọi tên chỉ về đúng một
người, chưa hồ sơ nào khác giữ mã đó → ghi đúng dòng `person_key:` (khớp nhờ LLM thêm `person_key_by: llm` để chủ soát),
commit "auto: gắn mã người". File đổi trong lúc chờ → huỷ, lượt sau làm lại.

Không nhận ra / nhiều người / trùng hồ sơ / mã sai dạng → KHÔNG đụng file của chủ; liệt kê ở `01-People/_Chưa nhận ra.md`.
Sửa ở bảng bí danh comm-radar (thêm tên đó vào người đúng), hoặc ghi `person_key: none` cho người ngoài comm-radar.
`/healthz` báo `people.unlinked` (chỉ số đếm).

**Vùng máy quản lý**: mọi đường dẫn có thành phần bắt đầu bằng `_` (vd `01-People/_Chưa nhận ra.md`) do máy chủ tự viết
lại; MCP không đọc / không ghi, không vào chỉ mục tìm kiếm. Chủ không sửa ở đó (sẽ bị ghi đè) — trừ `_Chăm sóc/`, `_Bài học soạn tin/`, `_Cách đọc thư/`, `_Cách trích việc/`, tick
duyệt ở `_Gợi ý hồ sơ.md` và viết vào file `_Danh bạ/` để lập hồ sơ.

## Gõ tên là ra người (danh bạ gợi ý tên)

Trong mọi ghi chú, gõ `[[` rồi vài chữ của tên: Obsidian gợi ý theo tên file và `aliases`. Để người CHƯA có hồ sơ cũng
hiện ra, luồng nền (`mcp/obsidian_kb/directory.py`, cùng nhịp 5 phút với gắn mã) dựng `01-People/_Danh bạ/<tên thường
gọi>.md` cho người có tin nhắn trong 90 ngày (comm-radar `GET /internal/people/recent`, cùng token bảng bí danh, chỉ trả
mã người + ngày; tên / cách gọi lấy từ bảng bí danh đã có). File danh bạ đã có `person_key`, `aliases` trống (tên file là
tên hiển thị: mỗi người MỘT dòng gợi ý, không liệt kê mọi tên các liên hệ đã gộp; chủ tự thêm cách gọi nếu muốn) và các
mục của mẫu hồ sơ.

- `attendees` của biên bản: gõ `[[` trong ô thuộc tính để chọn người; `get_person_dossier` nhận ra biên bản qua liên kết
  (cả `[[Tên|hiện khác]]`), mã người hay tên trong thân. `create_meeting_note` của trợ lý cũng ghi `attendees` dạng
  `[[Tên]]`.
- Muốn lập hồ sơ cho người đó: viết thẳng vào file danh bạ (một ý dưới mục bất kỳ, hoặc điền ngày sinh). Ngừng sửa
  30 phút → máy chuyển nguyên văn thành `01-People/<tên>.md` (đã có mã người). Liên kết `[[Tên]]` cũ vẫn đúng.
- Người đã có hồ sơ hoặc quá 90 ngày không liên lạc: máy xoá file danh bạ chưa ai viết vào. Xoá một file danh bạ = bỏ
  người đó, không tạo lại (danh sách bỏ ở `KB_DATA_DIR/directory.json`). Không xoá được cả thư mục `_Danh bạ`.
- Trùng tên với ghi chú khác → file mang thêm bí danh (`<tên> NG-…`). `/healthz` báo `people.directory` (số đếm).

## Thư mục hệ thống không xoá / đổi tên được

`00-Inbox`, `01-People`, `02-Meetings`, `03-Policies`, `04-Me`, `99-Templates`, `01-People/_Danh bạ`, `01-People/_Chăm sóc`, `04-Me/_Bài học soạn tin`, `04-Me/_Cách đọc thư`, `04-Me/_Cách trích việc`, `04-Me/_Cách chăm sóc khách` và chính thư mục vault: davguard
(`mcp/obsidian_kb/davguard.py`) trả 403 khi Remotely Save gửi lệnh xoá / đổi tên đúng các thư mục này (hoặc chép / chuyển
đè lên chúng). File và thư mục con bên trong vẫn xoá / đổi tên bình thường; bản cũ nằm trong lịch sử git (chụp 5 phút).
Lỡ xoá thư mục trên iPhone: lần đồng bộ đó báo lỗi 403 cho thư mục ấy — tạo lại thư mục cùng tên trên iPhone (hoặc
xoá rồi cài lại vault từ máy chủ) để đồng bộ trơn lại. Thư mục bị xoá thẳng trên máy chủ: timer chụp tạo lại sau ≤ 5 phút.

## Sao lưu và khôi phục

Ba lớp, từ gần đến xa:

1. **Lịch sử git** (`vault.git`, chụp 5 phút + mỗi lần MCP ghi): lấy lại bản cũ của một ghi chú bị sửa / xoá nhầm.
2. **Bản mã hoá age mỗi tối 23:15** vào `BACKUP_DIR` (ổ khác): mất cả `~/obsidian-kb-data` vẫn còn.
3. **Bản mã hoá ngoài máy** (`BACKUP_RCLONE_REMOTE`): hỏng / mất máy vẫn còn. File đã mã hoá trước khi rời máy.

Khoá bí mật age (`age-keygen -o …`) KHÔNG để trên máy này: cất vào trình quản lý mật khẩu / giấy; `.env` chỉ giữ khoá
công khai. Mất khoá bí mật = không mở được bản sao lưu nào.

Báo cáo 21:00 của central-brain nhắc khi sao lưu chưa bật, bản gần nhất cũ hơn 30 giờ, hoặc chép ra ngoài máy lỗi
(hỏi `GET /healthz` của MCP, chỉ có thời điểm).

Khôi phục (ra thư mục mới, không ghi đè; script in lệnh đổi chỗ để tự chạy sau khi xem lại):

```bash
deploy/restore.sh /mnt/nvme/backups/obsidian-kb/obsidian-kb-<thời điểm>.tar.age /đường/dẫn/khoá-bí-mật.txt
```

Bản trên iPhone: trong Remotely Save giữ "Abort sync if modification above percentage" ở mức ≤ 50 — máy chủ lỡ mất
dữ liệu thì lần đồng bộ đó dừng lại thay vì xoá theo trên iPhone.

