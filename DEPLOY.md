# Triển khai HueTaste lần đầu

**Đã có VPS chạy ổn định?** Xem [CI/CD](#cicd) ở cuối trang. Chỉ dùng
các bước 1–5 khi dựng máy mới. Không import lại database đang sử dụng.

VPS Ubuntu có Docker Compose, tài khoản deploy dùng sudo. Hai repo ở
`/srv/huetaste/app/be` và `/srv/huetaste/app/fe`. Dữ liệu MySQL, ảnh upload
và chứng chỉ Caddy nằm trong Docker volumes. Máy chủ chỉ chạy API, web,
MySQL và Caddy. Worker thu thập theo lịch chưa chạy.

## 1. Chuyển cấu hình từ Windows

Nếu hai repo đã có các file mới trên GitHub, dùng `git pull --ff-only`
trong từng repo trên VPS. Nếu chưa push, chạy PowerShell từ laptop như sau.

```powershell
Set-Location 'E:\Đồ án tốt nghiệp\Project\be'
scp Dockerfile .dockerignore Caddyfile compose.production.yml deploy.sh huetaste:/srv/huetaste/app/be/
scp ../fe/Dockerfile ../fe/.dockerignore ../fe/nginx.conf huetaste:/srv/huetaste/app/fe/
```

Nếu sau này đưa các file lên GitHub, so sánh và lưu bản dự phòng các file
đã chép bằng SCP trước khi pull nếu Git báo trùng file chưa theo dõi.

## 2. Build tuần tự trên VPS

```bash
cd /srv/huetaste/app/be
bash deploy.sh prepare
```

Lệnh tạo khóa ngẫu nhiên lần đầu, kiểm tra Compose, build từng image rồi
chờ MySQL healthy. Nếu có lỗi, dừng và xem `bash deploy.sh dc logs --tail=80 db`.
Giữ bản sao an toàn của `/srv/huetaste/shared/compose.env`. Thay mật khẩu
trong file này sau khi khởi tạo volume sẽ không đổi mật khẩu trong MySQL.
Không gửi nội dung hai file env hoặc kết quả `docker compose config` cho người khác.

## 3. Chuyển dữ liệu demo (tùy chọn, trước lần start đầu)

Chỉ dùng dữ liệu được phép đưa lên VPS. Nếu muốn database mới, bỏ qua mục này.
Trên Windows chạy từ thư mục be, tạm ngừng ghi dữ liệu trong lúc sao chép.
Nhập mật khẩu MySQL **trên laptop** khi được hỏi. Dùng --result-file để
tránh PowerShell 5.1 thay đổi encoding. Không dùng --databases vì đích đã tồn tại.

```powershell
$dump = Join-Path $env:TEMP ("huetaste-" + [guid]::NewGuid() + ".sql")
& 'C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqldump.exe' -u root -p --single-transaction --no-tablespaces --set-gtid-purged=OFF --default-character-set=utf8mb4 --skip-add-drop-table --result-file="$dump" huetaste
if ($LASTEXITCODE -ne 0) { throw 'Export failed' }
scp "$dump" huetaste:/srv/huetaste/shared/huetaste.sql
if ($LASTEXITCODE -ne 0) { throw 'Upload failed' }
scp -r ./uploads huetaste:/srv/huetaste/shared/
```

Trên VPS, chỉ chạy import một lần với MySQL trống. Script từ chối import
nếu đã có bảng. Nếu import lỗi giữa chừng, kiểm tra nguyên nhân trước khi
tiếp tục, tránh ghi đè hoặc xóa volume. Với bản laptop đã kiểm tra, kết quả
mong đợi là `0016`.

```bash
cd /srv/huetaste/app/be
bash deploy.sh import
```

Chép ảnh vào volume bằng user của API nếu đã chuyển thư mục uploads.

```bash
tar -C /srv/huetaste/shared/uploads -cf - . | bash deploy.sh dc run --rm -T --no-deps api tar --no-same-owner -xf - -C /app/uploads
```

Sau khi xác minh dữ liệu, cất bản sao lưu ở nơi an toàn và dọn các bản tạm chứa dữ liệu cá nhân.

## 4. Khởi chạy và kiểm tra

Điền các giá trị cần dùng cho AI, Google và email trong api.env. Không
chuyển DATABASE_URL của laptop sang VPS. Compose đã cấu hình kết nối đến db.

```bash
nano /srv/huetaste/shared/api.env
bash deploy.sh start
curl -fsS http://127.0.0.1:8080/health
curl -fsS http://127.0.0.1:8080/api/v1/danh-muc
curl -fsSI http://127.0.0.1:8080/
```

Kỳ vọng health trả JSON ok, danh mục trả mảng và trang chủ trả 200.
Nếu dùng DB mới, tạo admin bằng lệnh dưới đây, thay email trước khi chạy.

```bash
bash deploy.sh dc exec api python -c 'import getpass,sys; from scripts.create_admin import main; sys.argv=["create_admin","--email","admin@example.com","--password",getpass.getpass("Admin password: ")]; main()'
```

Trên Windows, giữ tab PowerShell này mở và vào http://localhost:8080

```powershell
ssh -N -L 8080:127.0.0.1:8080 huetaste
```

## 5. Bật HTTPS cho điện thoại

Trỏ bản ghi A của tên miền về IPv4 VPS. Chỉ giữ AAAA nếu IPv6 cũng trỏ đúng.
Đảm bảo 80 và 443 TCP đến được VPS. Đổi ba dòng sau trong
`/srv/huetaste/shared/compose.env`, dùng tên miền thật và giữ nguyên các bí mật.

```dotenv
SITE_ADDRESS=demo.example.org
HTTP_BIND=0.0.0.0:80
HTTPS_BIND=0.0.0.0:443
```

Đặt `CORS_ORIGINS=https://demo.example.org` trong api.env. Chạy trên VPS

```bash
bash deploy.sh dc up -d --wait
bash deploy.sh dc logs --tail=50 caddy
curl -fsS https://demo.example.org/health
curl -fsS https://demo.example.org/api/v1/danh-muc
```

Kiểm tra hai URL qua 4G. API có tiền tố `/api/v1`, tránh lặp tiền tố khi
cấu hình Android. Sau khi chuyển sang HTTPS, cổng thử nghiệm 8080 sẽ đóng.

## Vận hành

Theo dõi bằng `bash deploy.sh dc ps` và `bash deploy.sh dc logs --tail=80 api`.
Sao lưu DB và uploads trước khi cập nhật. Sau khi đồng bộ hai repo, chạy
`bash deploy.sh prepare` rồi `bash deploy.sh start`. Kiểm tra migration
trước khi chạy start vì lệnh áp dụng toàn bộ migration còn thiếu.
Không chạy `down -v` vì sẽ xóa cả dữ liệu và chứng chỉ.

## CI/CD

### Kích hoạt một lần trên VPS hiện tại

Trên laptop Windows đã có GitHub CLI đăng nhập, SSH alias `huetaste` và
quyền sudo của deploy, mở PowerShell tại thư mục backend.

```powershell
.\deploy\activate.ps1
```

Script dùng hai public key trong `.ci-bootstrap` để cài quyền truy cập vào
VPS. Nếu thiếu khóa, script gọi Python trong .venv và GitHub CLI để tạo cặp
khóa mới cho repo tương ứng. Giữ thư mục này ngoài Git. Khóa riêng của CI
được gửi đến GitHub Actions Secrets qua stdin. Mỗi repo dùng VPS_HOST,
VPS_KNOWN_HOSTS và VPS_SSH_KEY riêng. Tài khoản huetaste-ci chỉ được gọi
lệnh cố định của repo qua SSH. Không dùng khóa đăng nhập cá nhân cho CI.

Trong lúc kích hoạt, VPS cập nhật mã hạ tầng bằng git pull --ff-only, chụp
lại hai image đang chạy dưới tag bootstrap, kiểm tra HTTPS, sao lưu MySQL
và uploads, rồi cài cron. Sau đó PowerShell đặt biến Actions VPS_READY=true
và kích hoạt workflow từng repo. Kiểm tra job production trong cả hai trang
[backend](https://github.com/dothanhbao1805/HueTaste_be/actions) và
[frontend](https://github.com/dothanhbao1805/HueTaste_fe/actions).
Nếu production bị skipped, kiểm tra biến VPS_READY và nhánh master.

### Phát hành

- Pull request vào master chạy kiểm thử và build thử. Push lên master chạy
  test, xuất bản image GHCR theo SHA rồi chuyển digest sang VPS qua SSH.
  Thay đổi chỉ gồm Markdown hoặc DOCX không kích hoạt workflow.
- Runner dùng GITHUB_TOKEN tạm thời để pull image. VPS dùng chung một khóa
  đồng bộ cho hai repo. Mỗi lần chỉ tạo lại container api hoặc web liên quan.
  Có thể gián đoạn vài giây. Duy trì API tương thích với các client cũ khi
  cập nhật cả hai repo. Đưa backend tương thích lên trước frontend.
- File shared/versions.env lưu image đang chạy. Không sửa tay hoặc xóa.
  Xem trạng thái bằng `bash deploy.sh dc ps` và
  `sudo tail -n 30 /srv/huetaste/logs/deploy.log`.
- CD chỉ cập nhật image. Thay đổi Caddyfile, Compose, script vận hành hoặc
  cấu hình máy chủ cần được rà soát và áp dụng riêng. Không chạy prepare
  sau khi đã kích hoạt CI/CD. Các bản checkout trên VPS không tự pull
  mỗi lần deploy. Secret ứng dụng vẫn đặt ở shared/api.env và compose.env.
- Để tạm dừng phát hành, đổi biến Actions VPS_READY thành false trong cả
  hai repo và đợi các lượt đang chạy hoàn tất. Đặt lại true rồi dùng Run
  workflow với deploy để phát hành master. Nếu bị báo stale, tạo lượt mới.

### Khôi phục

Trong repo cần khôi phục, chọn **Actions → HueTaste api CI-CD** hoặc
**HueTaste web CI-CD → Run workflow**. Chọn master và operation rollback.
Để trống rollback_sha để quay về bản ngay trước hoặc điền SHA đủ 40 ký tự
của bản đã deploy thành công. Có thể chọn bootstrap cho bản trước CI/CD.

Nếu kiểm tra HTTPS thất bại, VPS thử chạy lại image cũ khi schema còn
tương thích. Nếu migration thất bại hoặc schema đã đổi, hệ thống dừng
để tránh ghi đè dữ liệu. MySQL có thể đã áp dụng một phần DDL. Kiểm tra
schema thực tế, log và backup trước khi sửa. Ưu tiên migration bổ sung,
tránh xóa cột mà phiên bản đang chạy còn sử dụng.

Lịch 02:00 theo giờ VPS tạo bản sao nén trong /srv/huetaste/backups/mysql
và /srv/huetaste/backups/uploads. MySQL cũng được sao lưu ngay trước khi
áp dụng migration mới. Giữ 7 ngày trên cùng VPS. Kiểm tra log cron trong
/srv/huetaste/logs/backup.log và lưu thêm bản ngoài máy trước buổi demo.
