# HueTaste — Bàn giao triển khai và vận hành

Tài liệu cho người tiếp quản website Admin, API và ứng dụng Android. Mốc đối chiếu là lần triển khai thành công ngày **22/12/2026** trên nhánh `master`. Tên file và đường dẫn tương đối trong tài liệu tính từ repo backend.

> **Cập nhật ứng dụng hằng ngày:** push vào `master` của repo đã sửa, theo dõi job `production`, rồi kiểm tra chức năng vừa thay đổi. Không cần SSH, chạy lại `activate.ps1` hay build trên VPS.

| Khi cần | Đọc mục |
|---|---|
| Kiểm tra dịch vụ, tìm đúng máy và thư mục | [1. Hệ thống](#he-thong) · [2. Truy cập](#truy-cap) |
| Phát hành code, kiểm tra CI/CD hoặc đổi cấu hình | [3. Phát hành](#phat-hanh) · [4. Vận hành](#van-hanh) |
| Bản mới gây lỗi | [5. Rollback](#rollback) |
| Xem MySQL, sao lưu, tải bản sao và phục hồi | [6. Dữ liệu](#du-lieu) · [7. Phục hồi](#phuc-hoi) |
| Dựng lại VPS hoặc chuyển máy chủ | [8. Dựng mới](#dung-moi) |
| Demo Android khi mất kết nối VPS | [9. Dự phòng](#du-phong) |
| Xử lý sự cố và bàn giao quyền | [10. Sự cố](#su-co) |

<a id="he-thong"></a>
## 1. Hệ thống production

| Thành phần | Địa chỉ hoặc vai trò |
|---|---|
| Trang quản trị | [huetaste.duckdns.org](https://huetaste.duckdns.org/) |
| FastAPI | [Health](https://huetaste.duckdns.org/health) trả `{"status":"ok"}` · [Danh mục](https://huetaste.duckdns.org/api/v1/danh-muc) trả mảng JSON từ MySQL |
| VPS AZVPS Cheap 3 | `huetaste-server` · IPv4 tại bàn giao `103.77.172.245` · Ubuntu 24.04 LTS · 2 vCPU · RAM 2 GB · swap 2 GB · SSD 30 GB |
| Backend | [HueTaste_be](https://github.com/dothanhbao1805/HueTaste_be) · Python 3.13, FastAPI, SQLAlchemy, Alembic · [Actions](https://github.com/dothanhbao1805/HueTaste_be/actions) |
| Frontend | [HueTaste_fe](https://github.com/dothanhbao1805/HueTaste_fe) · React, Vite, TypeScript, Nginx · [Actions](https://github.com/dothanhbao1805/HueTaste_fe/actions) |
| Android | [HueTaste_app](https://github.com/dothanhbao1805/HueTaste_app) · Kotlin, Retrofit · cài trên điện thoại, phát hành riêng |

```text
Điện thoại / trình duyệt
          │ HTTPS 443
          ▼
         Caddy ─── /, /assets/* và các trang Admin ──► web:80 (Nginx)
          │
          ├── /health, /api/*, /uploads/* ──────────► api:8000 (Uvicorn)
          │                                               ├── db:3306 (MySQL 8.4)
          │                                               └── /app/uploads
          └── HTTP 80 chuyển sang HTTPS
```

Compose dùng project `huetaste` với năm service `db`, `api`, `worker-dich`, `web`, `caddy`. API chạy một worker Uvicorn. Caddy quản lý chứng chỉ. VPS mở TCP 22, 80, 443. MySQL và FastAPI chỉ dùng mạng Docker nội bộ.

`worker-dich` chạy `python -u -m scripts.worker --chi-dich` ngay khi khởi động và mỗi 15 phút. Worker dùng Gemini để dịch tên và mô tả món active còn thiếu bản dịch. Khi crawler cập nhật mô tả tiếng Việt, bản dịch cũ được đánh dấu cần dịch lại. Worker này không thu thập món, quán hay tra dinh dưỡng. Kiểm tra `dc logs --tail=40 worker-dich` để xem số món đã dịch và còn chờ. Healthcheck chỉ kiểm tra tiến trình và kết nối MySQL. Khi còn món chờ qua nhiều lượt, kiểm tra hạn mức Gemini và lỗi dịch trong log.

**Điểm cần kiểm tra trước ngày bảo vệ:** xem hạn thuê và gia hạn trong AZVPS, quyền quản lý tên miền DuckDNS, dung lượng ổ đĩa, bản sao ngoài VPS và hạn mức API. Gói ban đầu chỉ thuê một tháng.

<a id="truy-cap"></a>
## 2. Truy cập và bản đồ thư mục

### 2.1. Đăng nhập từ Windows

Máy đã cấu hình chỉ cần mở PowerShell và chạy `ssh huetaste`. Mật khẩu mở khóa SSH thuộc laptop. Khi chạy `sudo` trên VPS, nhập mật khẩu của tài khoản Linux đang đăng nhập.

**Máy mới:** mỗi thành viên tạo cặp khóa riêng. Nếu file đã tồn tại, giữ nguyên và dùng tên khác khi cần.

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.ssh" | Out-Null
ssh-keygen -t ed25519 -f "$env:USERPROFILE\.ssh\huetaste_vps" -C "huetaste-operator"
Get-Content "$env:USERPROFILE\.ssh\huetaste_vps.pub"
notepad "$env:USERPROFILE\.ssh\config"
```

Gửi duy nhất dòng public key cho quản trị viên thêm vào `/home/deploy/.ssh/authorized_keys`. Thư mục `.ssh` cần quyền 700, file 600, chủ sở hữu `deploy`. Trong file config, thêm hoặc cập nhật đúng một khối sau.

```sshconfig
Host huetaste
    HostName 103.77.172.245
    User deploy
    Port 22
    IdentityFile ~/.ssh/huetaste_vps
    IdentitiesOnly yes
```

Đối chiếu fingerprint với console VNC của AZVPS trước lần kết nối đầu. Nếu khóa máy chủ thay đổi, xác minh nguyên nhân trước khi tin khóa mới. Giữ phiên cũ mở khi thử lại SSH trên tab khác.

### 2.2. Lệnh tắt trên VPS

**Mỗi phiên Bash mới** chạy khối sau để dùng lệnh `dc` trong các mục tiếp theo. Hàm này chỉ tồn tại trong phiên hiện tại.

```bash
cd /srv/huetaste/app/be
dc() { bash /srv/huetaste/app/be/deploy.sh dc "$@"; }
dc ps
```

| Đường dẫn trên VPS | Chức năng |
|---|---|
| `/srv/huetaste/app/be/` | Repo backend, `compose.production.yml`, `Caddyfile`, `deploy.sh` |
| `/srv/huetaste/app/fe/` | Repo Admin dùng khi build lần đầu |
| `/srv/huetaste/shared/compose.env` | Mật khẩu DB, JWT secret, tên miền và cổng |
| `/srv/huetaste/shared/api.env` | API key, cấu hình SMTP, Google và CORS |
| `/srv/huetaste/shared/versions.env` | Image hiện hành do script ghi sau khi kiểm tra thành công |
| `/srv/huetaste/releases/{api,web}.json` | Lịch sử SHA, image, mã lượt chạy và revision của API |
| `/srv/huetaste/releases/deploy.lock` | Khóa dùng chung giữa hai repo và tác vụ backup |
| `/srv/huetaste/backups/{mysql,uploads}/` | Bản sao dữ liệu nén, chỉ đọc bằng sudo |
| `/srv/huetaste/logs/{deploy,backup}.log` | Nhật ký phát hành và cron |
| `/usr/local/sbin/huetaste-release` | Bản cài của [deploy/release.py](deploy/release.py) |
| `/etc/cron.d/huetaste` | Lịch backup hằng ngày |

Các volume `huetaste_mysql_data`, `huetaste_uploads`, `huetaste_caddy_data`, `huetaste_caddy_config` tồn tại độc lập với container. Sau khi import, ảnh mới nằm trong volume uploads. Thư mục staging `shared/uploads` có thể đã cũ.

<a id="phat-hanh"></a>
## 3. Phát hành code và CI/CD

### 3.1. Luồng Git

Chạy trong đúng repo trên laptop. Nên tạo nhánh và mở PR khi sửa migration hoặc thay đổi hợp đồng API. Có thể push thẳng `master` nếu được giao quyền. Xem diff trước khi commit để tránh đưa nhầm file cá nhân lên hai repo public.

```powershell
git status -sb
git diff
git add -p
git diff --cached
git commit -m "Mô tả thay đổi"
git push origin master
```

Ví dụ trên áp dụng khi đang ở `master`. Dùng `git add <đường-dẫn>` riêng cho file mới. Khi sửa cả hai repo, phát hành API tương thích với app cũ trước rồi cập nhật Admin hoặc Android.

| Sự kiện | Hành vi |
|---|---|
| PR vào `master` | Test và build thử Docker, không cập nhật production |
| Push hoặc merge vào `master` | Test → publish image → production nếu biến `VPS_READY=true` |
| Chỉ sửa `.md` hoặc `.docx` | Workflow push và PR bỏ qua |
| Actions → Run workflow → `deploy` trên `master` | Phát hành lại đầu nhánh hiện tại |
| Actions → Run workflow → `rollback` trên `master` | Dùng lịch sử triển khai, bỏ qua test và build |

### 3.2. Điều gì xảy ra trên GitHub và VPS?

1. **Test.** Backend chạy Pytest và thử Alembic trên MySQL 8.4 trống. Frontend chạy `npm ci`, Vitest. Dockerfile web chạy kiểm tra TypeScript và Vite build. Khi sửa migration, thử thêm trên bản sao DB thật vì CI dùng DB trống.
2. **Publish.** Runner build image, gắn tag `sha-<SHA đầy đủ>` và đẩy vào `ghcr.io/dothanhbao1805/huetaste-be` hoặc `ghcr.io/dothanhbao1805/huetaste-fe`. VPS dùng digest và đối chiếu nhãn revision.
3. **Production.** SSH qua tài khoản `huetaste-ci` với hai khóa giới hạn lệnh riêng. Script lấy khóa đồng bộ, chặn mã lượt chạy cũ, tải image bằng token tạm. Nếu API có Alembic head mới, script backup MySQL trước khi chạy migration.
4. **Chuyển phiên bản.** Khi triển khai hoặc rollback backend, `api` và `worker-dich` cùng dùng một digest của `API_IMAGE`. Triển khai `web` chỉ thay container web. Có thể gián đoạn ngắn. API phải trả health hợp lệ và mảng danh mục. Web phải trả trang chính cùng nội dung file JS. Script thử tối đa 10 lần rồi ghi phiên bản đã qua kiểm tra.

**Cách xác nhận:** mở đúng repo → Actions → lượt chạy đúng SHA. Cả ba job `test`, `publish`, `production` phải thành công cho một lần deploy mới. Nếu `production` là `skipped`, bản mới chưa lên VPS. Lượt đầu đã đối chiếu gồm [backend](https://github.com/dothanhbao1805/HueTaste_be/actions/runs/50993606360) và [frontend](https://github.com/dothanhbao1805/HueTaste_fe/actions/runs/50993615472).

Kiểm tra của script đi qua Caddy tại loopback. Hãy thử thêm [trang Admin](https://huetaste.duckdns.org/), [API danh mục](https://huetaste.duckdns.org/api/v1/danh-muc) qua 4G/5G và chức năng vừa sửa. Health không xác nhận đăng nhập, SMTP hay chatbot.

<a id="van-hanh"></a>
## 4. Vận hành thường ngày

### 4.1. Kiểm tra nhanh trên VPS

```bash
dc ps
dc images
dc logs --tail=80 api
dc logs --tail=50 caddy
dc exec -T api alembic current
sudo tail -n 30 /srv/huetaste/logs/deploy.log
sudo docker stats --no-stream
free -h
df -h /
curl -fsS https://huetaste.duckdns.org/health
curl -fsS https://huetaste.duckdns.org/api/v1/danh-muc
curl -fsSI https://huetaste.duckdns.org/
```

Dùng `dc logs -f --tail=50 api` để xem trực tiếp, nhấn Ctrl+C để thoát. Kiểm tra cả log và lịch sử phát hành. `git log` trên VPS có thể khác bản đang chạy vì CD tải image.

### 4.2. Đổi secret hoặc cấu hình

Tạm dừng deploy theo mục 5 nếu thao tác có thể trùng với workflow. Bảo quản bản cấu hình cũ trong kho bí mật của nhóm. Không đăng ảnh chụp secret, OTP, token hoặc dữ liệu người dùng.

| Nơi chỉnh | Nội dung |
|---|---|
| `shared/api.env` | `GEMINI_API_KEY`, `GROQ_API_KEY`, `SERPER_API_KEY`, `LLM_THU_TU`, `GOOGLE_CLIENT_ID`, `SMTP_HOST/PORT/USER/PASSWORD/FROM`, `CORS_ORIGINS` |
| `shared/compose.env` | `DB_PASSWORD`, `DB_ROOT_PASSWORD`, `JWT_SECRET`, `SITE_ADDRESS`, `HTTP_BIND`, `HTTPS_BIND` |
| GitHub → Settings → Secrets and variables → Actions | Mỗi repo có secrets `VPS_HOST`, `VPS_KNOWN_HOSTS`, `VPS_SSH_KEY` và variable `VPS_READY` |
| Dockerfile frontend | `VITE_API_BASE_URL=/api/v1` được nhúng lúc build. Đổi giá trị cần phát hành lại web |

Ví dụ đổi API key trên VPS, sau đó kiểm tra lại chức năng có dùng key đó.

```bash
nano /srv/huetaste/shared/api.env
dc config -q && dc up -d --no-deps --no-build --pull never --force-recreate --wait api
dc logs --tail=30 api
```

Chỉ restart không nạp lại env. Compose cấp `DATABASE_URL`, `SECRET_KEY`, `DEBUG` và `UPLOAD_DIR` cho API. Đổi mật khẩu trong file không tự đổi tài khoản MySQL đã khởi tạo. Đổi JWT secret sẽ làm token cũ mất hiệu lực.

**Hạ tầng:** thay đổi Compose, Caddyfile và script trong Git cần được quản trị viên đồng bộ riêng. Xem `git status`, kiểm tra diff, dùng `git pull --ff-only origin master` tại repo liên quan và `dc config -q`. Nếu đổi Caddyfile, kiểm tra cấu hình và tạo lại riêng Caddy. Nếu đổi `release.py`, rà soát trước khi cài lại bản thực thi. Thay đổi quyền SSH, cron hoặc sudoers cần đối chiếu [install.sh](deploy/install.sh).

```bash
dc run --rm --no-deps caddy caddy validate --config /etc/caddy/Caddyfile && dc up -d --force-recreate --no-deps --wait caddy
```

<a id="rollback"></a>
## 5. Rollback khi bản mới lỗi

**Chọn đúng thao tác.** Nếu test hoặc publish thất bại, chưa có lần thay container từ lượt đó. Nếu lỗi ở production, xem log `restoring`, phiên bản thực tế và health trước khi rollback lần nữa.

1. Ngừng push trong lúc xử lý. Để chặn CD lâu hơn, đặt variable `VPS_READY=false` ở cả hai repo và đợi lượt đang chạy kết thúc. Cờ này cũng chặn rollback. Bật lại cho repo cần thao tác khi sẵn sàng.
2. Xác định dịch vụ và phiên bản đã từng chạy tốt. Trên VPS đọc lịch sử theo thứ tự cũ đến mới.

```bash
sudo python3 -m json.tool /srv/huetaste/releases/api.json
sudo python3 -m json.tool /srv/huetaste/releases/web.json
dc exec -T api alembic current
dc images
```

3. Vào **Actions → HueTaste api CI-CD** hoặc **HueTaste web CI-CD → Run workflow**. Chọn nhánh `master`, đặt `operation=rollback`.
4. Để trống `rollback_sha` để chọn lần triển khai trước, hoặc nhập SHA đủ 40 ký tự đã có trong lịch sử của chính dịch vụ đó. Dùng `bootstrap` nếu cần bản lúc kích hoạt và image đó vẫn còn trên VPS. Nếu deploy cùng SHA nhiều lần, nên chỉ rõ SHA muốn quay lại.
5. Theo dõi job `production`, kiểm tra mục 4.1 và thao tác gây lỗi. Sửa hoặc revert commit lỗi trong Git trước lần deploy tiếp theo. Rollback không di chuyển nhánh `master`.

| Trường hợp | Hệ thống xử lý |
|---|---|
| Thay container hoặc health check thất bại | Thử chạy image cũ với web hoặc API có revision DB không đổi. Job vẫn báo lỗi kể cả khi khôi phục được |
| Revision khác lịch sử hoặc rollback qua migration | Dừng. Kiểm tra `alembic_version`, bảng thực tế và log. Ưu tiên migration sửa tiếp, không tự downgrade |
| Migration lỗi giữa chừng | MySQL có thể đã áp dụng một phần DDL. Dừng ghi nếu dữ liệu có rủi ro, giữ backup trước migration, thử phục hồi ở mục 7 |
| `Stale or repeated workflow` | Tạo lượt mới qua Run workflow. Re-run có thể dùng lại mã lượt cũ |
| Image cũ đã bị xóa trên GHCR | Chọn bản còn tải được. Rà soát lịch sử trước khi xóa package vì việc còn SHA trong JSON không bảo đảm còn image |

<a id="du-lieu"></a>
## 6. MySQL và backup

### 6.1. Truy vấn kiểm tra

Trên VPS dùng tài khoản ứng dụng để kiểm tra dữ liệu, không cần công khai mật khẩu hoặc cổng database.

```bash
dc exec db sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" exec mysql -u huetaste huetaste'
```

```sql
SELECT version_num FROM alembic_version;
SELECT COUNT(*) AS so_mon FROM MonAn;
SHOW TABLES;
exit
```

**DBeaver qua SSH nếu cần:** lấy IP mạng Docker của DB trên VPS. IP này có thể thay đổi khi tạo lại container.

```bash
sudo docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$(dc ps -q db)"
```

Trên Windows, nhập IP vừa lấy và giữ PowerShell mở. Kết nối DBeaver tới `127.0.0.1:13306`, database và user `huetaste`, mật khẩu lấy từ kho bí mật được cấp quyền. Nhấn Ctrl+C để đóng tunnel.

```powershell
$dbIP = Read-Host "IP Docker cua db"
ssh -N -o ExitOnForwardFailure=yes -L "127.0.0.1:13306:${dbIP}:3306" huetaste
```

### 6.2. Lịch và phạm vi backup

- **02:00 hằng ngày theo giờ VPS** (lúc bàn giao là Asia/Ho_Chi_Minh). Tên file dùng UTC với hậu tố `Z`. DB là `*.sql.gz`, ảnh là `*.tar.gz`.
- [Script backup](deploy/release.py) chạy tuần tự, kiểm tra gzip và dọn file quá 7 ngày trong từng thư mục sau khi tạo bản mới. Trước migration tự động chỉ sao lưu DB. Chọn cặp DB và ảnh cùng đợt, không mặc định hai file mới nhất là một cặp.
- Hai bản sao có thể lệch thời điểm khi người dùng đang ghi dữ liệu. Trước khi chuyển máy, bố trí khoảng ngừng ghi. Cả `db` và `api` cần đang chạy khi backup đầy đủ.
- Cron không chép dữ liệu ra ngoài VPS. File env, khóa, lịch sử phát hành, cấu hình Caddy và chứng chỉ không nằm trong hai bản backup này. Bảo quản cấu hình bí mật và thông tin truy cập ở nơi riêng có mã hóa.

**Kiểm tra lịch và tạo backup thủ công trên VPS:**

```bash
timedatectl
systemctl is-active cron
sudo cat /etc/cron.d/huetaste
sudo /usr/local/sbin/huetaste-release backup
sudo ls -lht /srv/huetaste/backups/mysql /srv/huetaste/backups/uploads
sudo tail -n 30 /srv/huetaste/logs/backup.log
```

Lệnh thủ công ghi kết quả ra terminal và `deploy.log`. File `backup.log` có thể chưa tồn tại trước lần cron đầu tiên. Xác nhận có **hai file mới** và không có lỗi. Cron active chưa đủ để kết luận backup đêm qua thành công.

### 6.3. Tải bản sao về laptop

File gốc thuộc root. Tạo thư mục tạm riêng cho `deploy` trên VPS. Nhập đúng **tên file** của cặp đã chọn, không nhập đường dẫn.

```bash
(
  set -e
  umask 077
  read -rp 'File MySQL: ' sql
  read -rp 'File uploads: ' imgs
  [[ "$sql" =~ ^[0-9]{8}T[0-9]+Z\.sql\.gz$ && "$imgs" =~ ^[0-9]{8}T[0-9]+Z\.tar\.gz$ ]]
  out=$(mktemp -d /srv/huetaste/shared/export.XXXXXXXX)
  sudo install -m 600 -o deploy "/srv/huetaste/backups/mysql/$sql" "$out/db.sql.gz"
  sudo install -m 600 -o deploy "/srv/huetaste/backups/uploads/$imgs" "$out/uploads.tar.gz"
  cd "$out"
  sha256sum db.sql.gz uploads.tar.gz > SHA256SUMS
  pwd
)
```

Trên Windows, dán đường dẫn `.../export.XXXXXXXX` thực tế mà lệnh trên in ra. Chọn ổ đĩa được bảo vệ, ngoài repo Git và thư mục chia sẻ công khai.

```powershell
$remote = Read-Host 'Duong dan thu muc export tren VPS'
$dest = Join-Path $env:USERPROFILE ("HueTaste-backup-" + (Get-Date -Format yyyyMMdd-HHmmss))
New-Item -ItemType Directory -Path $dest -ErrorAction Stop | Out-Null
scp "huetaste:$remote/db.sql.gz" "huetaste:$remote/uploads.tar.gz" "huetaste:$remote/SHA256SUMS" $dest
if ($LASTEXITCODE -ne 0) { throw 'SCP failed' }
foreach ($file in 'db.sql.gz','uploads.tar.gz') {
    $hash = (Get-FileHash (Join-Path $dest $file) -Algorithm SHA256).Hash.ToLowerInvariant()
    if ("$hash  $file" -notin (Get-Content (Join-Path $dest 'SHA256SUMS'))) { throw "Hash mismatch $file" }
}
Write-Output $dest
```

Sau khi xác nhận cả hai checksum, dọn đúng ba file trong thư mục export tạm trên VPS. Các bản tạm này không được cron dọn.

<a id="phuc-hoi"></a>
## 7. Phục hồi dữ liệu an toàn

**Chỉ làm trên máy khôi phục cô lập, database và volume uploads trống.** Dùng mục 8.1–8.2 để chuẩn bị máy trước. Không chạy import lên VPS đang phục vụ. Khôi phục dữ liệu có thể làm mất mọi thay đổi sau mốc backup nếu chuyển sang bản cũ.

1. Ghi nhận mốc cần phục hồi, SHA của API/web và revision. Nếu máy cũ còn chạy, tạm dừng ghi, tạo thêm một bản sao hiện trạng. Không thay đổi DNS trong lúc thử.
2. Chép ba file trong `$dest` đến `/srv/huetaste/shared/restore/` trên **máy mới**. Tạo thư mục quyền 700 trước. Dùng một SSH alias riêng để tránh nhầm với `huetaste`.
3. Trên máy mới, sau `prepare`, chạy các lệnh sau. Dừng ngay nếu checksum sai, có bảng sẵn, thiếu `alembic_version` hoặc revision không phù hợp.

```bash
(
  set -euo pipefail
  umask 077
  cd /srv/huetaste/shared/restore
  sha256sum -c SHA256SUMS
  gzip -t db.sql.gz uploads.tar.gz
  tar -tzf uploads.tar.gz | sed -n '1,10p'
  test ! -e ../huetaste.sql
  gzip -dc db.sql.gz > ../huetaste.sql
  cd /srv/huetaste/app/be
  bash deploy.sh import
)
```

4. Chỉ giải nén archive tin cậy. Lệnh sau chạy dưới tài khoản ứng dụng, giữ nguyên đường dẫn tương đối và từ chối ghi đè file trùng.

```bash
cd /srv/huetaste/app/be
bash deploy.sh dc run --rm -T --no-deps api tar --no-same-owner --keep-old-files -xzf - -C /app/uploads < /srv/huetaste/shared/restore/uploads.tar.gz
bash deploy.sh dc run --rm -T --no-deps api sh -c 'find /app/uploads -type f | wc -l'
```

5. Xem lại migration trước khi chạy `bash deploy.sh start`. Kiểm tra revision, số món, đăng nhập Admin và mở ảnh thật qua tunnel ở mục 8.3. Dọn file SQL giải nén sau khi xác minh. Với dữ liệu thật, hạn chế quyền truy cập máy thử và tránh gửi mail hoặc gọi API ngoài không cần thiết.
6. Nếu phục hồi production, chỉ chuyển DNS sau khi chủ hệ thống chấp nhận mốc dữ liệu, đã thử trên máy mới và có đường quay về máy cũ. Kiểm tra HTTPS từ mạng khác, sau đó kích hoạt lại CD trên đúng VPS.

<a id="dung-moi"></a>
## 8. Dựng mới VPS từ đầu

### 8.1. Chuẩn bị máy

Dùng Ubuntu 24.04 LTS, Python 3, Git, curl, cron, OpenSSH, sudo, Docker Engine và Docker Compose plugin. Kiểm tra SSH qua tài khoản `deploy` có sudo trước khi bật firewall. Trên VPS mới, tạo user nếu chưa có, cài public key ở mục 2 rồi mở phiên `deploy` thứ hai. Giữ console VNC dự phòng.

```bash
sudo apt update
sudo apt install -y git curl ca-certificates cron ufw
sudo systemctl enable --now cron
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
sudo ufw status verbose
```

Các lệnh trên giả định SSH ở cổng 22. Cài [Docker Engine cho Ubuntu](https://docs.docker.com/engine/install/ubuntu/) từ kho chính thức với Compose plugin. Trên máy 2 GB RAM, bố trí swap 2 GB và kiểm tra sau reboot. Không mở thêm 3306 hoặc 8000.

```bash
sudo docker version
sudo docker compose version
free -h
sudo swapon --show
df -h /
```

### 8.2. Clone và khởi tạo

Chạy với user `deploy` trên máy trống. Nếu phục hồi một phiên bản cụ thể, đối chiếu commit tương thích trước khi build.

```bash
sudo install -d -o deploy -g deploy /srv/huetaste /srv/huetaste/app
install -d -m 700 /srv/huetaste/shared /srv/huetaste/backups
cd /srv/huetaste/app
git clone --branch master https://github.com/dothanhbao1805/HueTaste_be.git be
git clone --branch master https://github.com/dothanhbao1805/HueTaste_fe.git fe
cd be
bash deploy.sh prepare
nano /srv/huetaste/shared/api.env
```

`prepare` tạo secret lần đầu, build web rồi API và chờ MySQL healthy. Chọn **một** nguồn dữ liệu trước khi chạy `start`.

- **DB mới:** bỏ qua import. Sau khi khởi chạy, tạo admin bằng ví dụ bên dưới.
- **Backup production:** thực hiện mục 7. Không chạy import lần hai.
- **Dữ liệu laptop:** xuất DB `huetaste` bằng mysqldump với `--single-transaction --no-tablespaces --set-gtid-purged=OFF --default-character-set=utf8mb4 --result-file=...`. Chép SQL vào `shared/huetaste.sql`, chạy `bash deploy.sh import` khi DB trống rồi chép ảnh vào volume. Có lệnh PowerShell và tar chi tiết trong [DEPLOY.md](DEPLOY.md).

### 8.3. Kiểm tra trước khi mở Internet

```bash
cd /srv/huetaste/app/be
bash deploy.sh start
curl -fsS http://127.0.0.1:8080/health
curl -fsS http://127.0.0.1:8080/api/v1/danh-muc
curl -fsSI http://127.0.0.1:8080/
```

Nếu cần tạo admin đầu tiên, dùng prompt để tránh ghi mật khẩu vào lịch sử shell.

```bash
bash deploy.sh dc exec api python -c 'import getpass,sys; from scripts.create_admin import main; sys.argv=["create_admin","--email",input("Email: ").strip(),"--password",getpass.getpass("Password: ")]; main()'
```

Từ Windows, mở `ssh -N -L 8080:127.0.0.1:8080 huetaste` và vào `http://localhost:8080`. Thay alias khi dùng máy thử. Tunnel này áp dụng cho giai đoạn chạy thử trước khi chuyển cổng.

### 8.4. DuckDNS, Caddy và HTTPS

Trỏ bản ghi A của `huetaste.duckdns.org` về địa chỉ VPS, kiểm tra bằng `nslookup huetaste.duckdns.org`. Chỉ dùng AAAA nếu máy có IPv6 hoạt động và đã cấu hình listener. Giữ các secret hiện có, sửa ba dòng trong `shared/compose.env`.

```dotenv
SITE_ADDRESS=huetaste.duckdns.org
HTTP_BIND=0.0.0.0:80
HTTPS_BIND=0.0.0.0:443
```

Đặt `CORS_ORIGINS=https://huetaste.duckdns.org` trong `shared/api.env`. Chạy với hàm `dc` ở mục 2.2.

```bash
dc config -q && dc up -d --wait
dc logs --tail=60 caddy
curl -fsS https://huetaste.duckdns.org/health
```

Caddy cần cấp được chứng chỉ trước khi kích hoạt CD. Khi thay tên miền, cập nhật cả hằng `SITE` và tham số curl `--resolve` trong release.py, CORS và URL của Android. Khi chuyển IP, cập nhật SSH alias, xác minh host key mới rồi cập nhật `VPS_HOST` và `VPS_KNOWN_HOSTS` trong cả hai repo.

### 8.5. Kích hoạt CI/CD một lần

Cần GitHub CLI có quyền quản lý Actions, secrets và variables trên cả hai repo. Trên Windows, từ thư mục backend có môi trường `.venv` đã cài requirements và alias SSH đã xác minh, chạy các lệnh sau.

```powershell
gh auth status
.\deploy\activate.ps1
```

[activate.ps1](deploy/activate.ps1) dùng public key ở `.ci-bootstrap`, chuyển khóa lên máy, cập nhật repo backend, chạy trình cài đặt, đặt `VPS_READY=true` và gửi yêu cầu deploy cho từng repo. Theo dõi cả hai lượt đến khi production thành công.

> **Khi đổi laptop:** nếu thiếu public key, [keys.py](deploy/keys.py) có thể tạo cặp khóa mới và thay secrets trên GitHub. Không chạy lại để thử kết nối. Nếu chỉ thay host và giữ hai public key cũ, script bỏ qua tạo secret, vì vậy phải cập nhật host và known_hosts riêng. Không dùng tài khoản `huetaste-ci` để quản trị cá nhân.

<a id="du-phong"></a>
## 9. Android và phương án dự phòng buổi bảo vệ

| Ứng dụng | Variant | API |
|---|---|---|
| HueTaste | `vpsDebug` hoặc `vpsRelease` | `https://huetaste.duckdns.org/api/v1/` |
| HueTaste Local | `localDebug`, hậu tố package `.local` | `http://127.0.0.1:8000/api/v1/` qua USB |

Trong Android Studio, chọn **Build Variants**, lần lượt chạy `vpsDebug` và `localDebug` để cài song song. Hai app có phiên đăng nhập riêng. Chuyển môi trường bằng cách mở đúng app. Không cần sửa IP Wi-Fi.

**Windows, tab 1.** Xác nhận MySQL local có dữ liệu demo và `be/.env` trỏ về localhost. Trên laptop bàn giao, script sau chạy Backend ở cổng 8000 và Admin ở cổng 5173.

```powershell
Set-Location 'E:\Đồ án tốt nghiệp\Project'
.\dev.ps1
```

Máy khác có thể không có `dev.ps1` vì file nằm ngoài hai repo. Chạy `.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload` trong `be` và `npm run dev` trong `fe` ở hai tab riêng sau khi cài dependencies. Đặt `VITE_API_BASE_URL=http://localhost:8000/api/v1` trong `fe/.env`, cho phép origin `http://localhost:5173` trên backend local.

**Windows, tab khác.** Bật USB debugging, xác nhận laptop trên điện thoại và nối cáp dữ liệu.

```powershell
adb devices
adb reverse tcp:8000 tcp:8000
adb reverse --list
```

Kiểm tra trên điện thoại tại `http://127.0.0.1:8000/health`, sau đó mở HueTaste Local. Admin laptop ở `http://localhost:5173`. Nếu có nhiều thiết bị, thêm `-s SERIAL` sau `adb`. Thiết lập lại reverse sau khi rút cáp. Dùng `adb reverse --remove tcp:8000` khi kết thúc.

**Trước buổi demo:** thử đăng nhập cả hai bản, mở dữ liệu và ảnh. Local và VPS không tự đồng bộ. Gemini, Groq, Serper, Google và SMTP vẫn cần kết nối tới dịch vụ ngoài. Chuẩn bị sẵn luồng demo danh mục, tìm kiếm và yêu thích nếu Internet gián đoạn.

<a id="su-co"></a>
## 10. Xử lý sự cố và bàn giao quyền

| Triệu chứng | Kiểm tra trước |
|---|---|
| SSH bị từ chối | Kiểm tra alias, user, key và cổng. Dùng VNC xem `sudo sshd -t`, `systemctl status ssh.socket`, `sudo ufw status` |
| Website 502 | `dc ps`, `dc logs --tail=80 api web caddy`. Phân biệt lỗi trang chính và lỗi `/api/` |
| Health OK nhưng danh mục lỗi | Kiểm tra `dc logs --tail=50 db api`, revision DB, quyền user và migration |
| Website còn phiên bản cũ | Đối chiếu SHA trong Actions, `dc images`, lịch sử web và cache trình duyệt |
| HTTPS lỗi ngoài mạng | Kiểm tra DNS, cổng 80/443, log Caddy và hạn thuê VPS. Health nội bộ có thể vẫn qua |
| GHCR denied hoặc SSH host mismatch | Kiểm tra quyền package, digest còn tồn tại, secret đúng repo và fingerprint qua VNC. Không bỏ qua xác thực host |
| OTP, scan, chatbot lỗi | Kiểm tra cấu hình, quota và dịch vụ ngoài. Tạo lại riêng API sau khi đổi env |
| Hết RAM hoặc exit 137 | `free -h`, `sudo swapon --show`, `sudo docker stats --no-stream`. Để GitHub build image |
| Đầy disk hoặc thiếu backup | `df -h /`, `sudo docker system df`, log cron, dung lượng uploads. Kiểm tra bản ngoài VPS trước khi dọn |

### Năm thao tác cần tránh

1. Chạy `docker compose down -v` hoặc dọn Docker kèm `--volumes` trên production.
2. Import SQL vào DB đang có dữ liệu, tự stamp hoặc downgrade Alembic để vượt kiểm tra.
3. Chạy Compose trần, xóa `versions.env`, sửa lịch sử JSON hoặc xóa khóa đồng bộ để ép deploy.
4. Mở cổng MySQL/API ra Internet hoặc đưa file env, dump, khóa riêng, OTP và log chứa thông tin cá nhân lên GitHub.
5. Dùng `activate.ps1`, `prepare` hoặc `start` thay quy trình phát hành thông thường sau khi đã bật CD.

### Checklist chuyển giao

- [ ] Người nhận có quyền phù hợp trên GitHub, GHCR, AZVPS, DuckDNS, SMTP và các dịch vụ AI.
- [ ] SSH bằng khóa cá nhân đã thử trong phiên riêng. Thu hồi quyền cũ sau khi xác nhận người mới truy cập được.
- [ ] Ghi nhận SHA, digest, revision DB hiện tại, thời điểm backup gần nhất và nơi giữ bản sao ngoài VPS.
- [ ] Kiểm tra trang Admin, API qua mạng ngoài và Android Local qua USB.
- [ ] Diễn tập phục hồi trên máy cô lập trước khi coi backup là có thể dùng để khôi phục.
