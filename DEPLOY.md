# Triển khai HueTaste lần đầu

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
