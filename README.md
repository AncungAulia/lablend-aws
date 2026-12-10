# LabLend: Campus Lab Equipment Lending on AWS

Tugas akhir Cloud Computing (individu). Aplikasi peminjaman alat laboratorium kampus (proyektor, kamera, laptop) yang di-deploy ke AWS dengan load balancer, Auto Scaling, dan database terkelola, lalu diuji fungsionalitas, persistensi, keamanan, serta pemulihan dari kegagalan.

Lanjutan dari Week 12: [`cc-week12-equipment-loan-api`](https://github.com/AncungAulia/cc-week12-equipment-loan-api). Di sana `loan-service` berjalan sebagai satu container dengan SQLite di satu EC2. Di proyek ini service tersebut dipindah ke PostgreSQL, ditambah `equipment-service` dan UI web, lalu dijalankan di arsitektur yang tahan gagal.

| | |
|---|---|
| Region | `us-east-1` (AWS Academy Cloud Foundations Sandbox) |
| Infrastructure as Code | Satu template CloudFormation, [`infra/lablend.yaml`](infra/lablend.yaml) |
| Aplikasi | 3 container per instance: `web` (nginx), `loan-service` dan `equipment-service` (Python 3.12, Flask, gunicorn) |
| Database | Amazon RDS for PostgreSQL 16 |
| Video demo | [youtu.be/rmPlAvXlV9E](https://youtu.be/rmPlAvXlV9E) (4:27) |

## Arsitektur (as-built)

![Arsitektur LabLend](docs/architecture.png)

Alur request:
1. Pengguna membuka URL ALB. ALB menerima HTTP di port 80 dan membagi request berdasarkan path: `/loans*` ke `loan-service` (port 8080), `/equipment*` ke `equipment-service` (port 8081), sisanya ke `web` (port 8082).
2. ALB meneruskan ke salah satu dari dua instance EC2 di dua Availability Zone. Instance yang tidak sehat dikeluarkan otomatis oleh health check.
3. Saat membuat peminjaman, `loan-service` memanggil `equipment-service` lewat HTTP di jaringan Docker untuk mengecek ketersediaan alat dan mengubah statusnya.
4. Kedua service menyimpan data di RDS PostgreSQL di subnet privat. Karena data tidak disimpan di EC2, instance bisa mati atau diganti tanpa kehilangan data.

Alur deploy: `scripts/deploy.sh` (dari CloudShell) membuat password acak di SSM Parameter Store lalu menjalankan stack CloudFormation. Setiap instance yang dibuat Auto Scaling menjalankan user data: install Docker, ambil password dari SSM lewat IAM role, `git clone` repo ini, build tiga image, lalu menjalankan container.

## Layanan AWS dan alasan pemilihannya

| Layanan | Dipakai untuk | Alasan dan trade-off |
|---|---|---|
| **Amazon VPC** | Jaringan sendiri: 2 subnet publik, 2 subnet privat di 2 AZ, Internet Gateway | Memisahkan database dari internet. Tanpa NAT Gateway supaya hemat, sehingga EC2 diletakkan di subnet publik tetapi tidak bisa dihubungi dari internet (lihat Keamanan) |
| **Elastic Load Balancing (ALB)** | Satu pintu masuk HTTP, routing per path ke tiga target group, health check | Menyebarkan beban ke dua AZ dan memindahkan traffic otomatis saat instance gagal. Path routing membuat tiga service tampak sebagai satu situs tanpa CORS |
| **Amazon EC2 + Auto Scaling** | 2 instance `t3.micro` (maks 4), target tracking CPU 60%, health check ELB | Instance yang gagal diganti otomatis. Dipilih ketimbang ECS/Fargate karena ECS dan ECR tidak tersedia di sandbox; Docker tetap dipakai supaya lingkungan lokal dan cloud sama |
| **Docker** | Satu image per service, dibangun di setiap instance saat boot | Tanpa ECR, image dibangun dari GitHub. Kekurangannya boot lebih lama (sekitar 3–5 menit) dibanding menarik image jadi |
| **Amazon RDS for PostgreSQL** | Tabel `equipment` dan `loans`, `db.t3.micro`, terenkripsi, tidak publik, backup harian | Database terkelola: backup, patch, dan restart ditangani AWS. Single-AZ karena Multi-AZ tidak diizinkan sandbox. Dua service berbagi satu instance RDS (tabel terpisah) demi biaya; idealnya satu database per service |
| **AWS Systems Manager** | Parameter Store (password DB, SecureString), Session Manager dan Run Command | Password tidak pernah ada di kode, template, atau output. Admin tanpa SSH dan tanpa membuka port 22 |
| **AWS IAM** | `LabRole` lewat `LabInstanceProfile` | Instance mengakses SSM dan CloudWatch tanpa access key. Sandbox tidak mengizinkan membuat role baru, jadi role bawaan lab dipakai |
| **Amazon CloudWatch** | Log semua container (`/lablend/app`), alarm `UnHealthyHostCount` | Log tetap bisa dibaca setelah instance dihapus. Alarm memberi tahu saat ada host tidak sehat |
| **Amazon SNS** | Topik `lablend-alerts`, langganan e-mail opsional | Saluran notifikasi alarm |
| **AWS CloudFormation** | Seluruh infrastruktur dalam satu stack | Sandbox menghapus semua resource di akhir sesi, jadi infrastruktur harus bisa dibangun ulang dalam sekitar 15 menit dengan satu perintah, dan dibersihkan dengan satu perintah |

## Endpoint API

Base URL: `http://<AppUrl dari output stack>`. Semua respons berupa JSON dan membawa header `X-Served-By` berisi ID instance EC2 yang melayani.

### equipment-service

| Method dan path | Fungsi | Sukses | Error |
|---|---|---|---|
| `GET /equipment/health/live` | Liveness, tanpa DB. Dipakai health check ALB | 200 | |
| `GET /equipment/health` | Readiness, termasuk koneksi DB | 200 | 503 DB tidak terjangkau |
| `POST /equipment` | Tambah alat `{name, category}` | 201 | 400 |
| `GET /equipment[?status=AVAILABLE]` | Daftar alat | 200 | 400 status tidak valid |
| `GET /equipment/{equipmentId}` | Detail alat | 200 | 404 |
| `PUT /equipment/{equipmentId}` | Ubah `name`, `category`, `status` (`AVAILABLE`, `BORROWED`, `MAINTENANCE`) | 200 | 400, 404 |
| `DELETE /equipment/{equipmentId}` | Hapus alat | 200 | 404, 409 jika sedang dipinjam |

### loan-service

| Method dan path | Fungsi | Sukses | Error |
|---|---|---|---|
| `GET /loans/health/live` | Liveness, tanpa DB. Dipakai health check ALB | 200 | |
| `GET /loans/health` | Readiness: DB wajib, status equipment-service dilaporkan | 200 | 503 DB tidak terjangkau |
| `POST /loans` | Pinjam alat `{equipmentId, borrowerName, borrowerId, dueDate, notes?}` | 201, alat menjadi `BORROWED` | 400, 404 alat tidak ada, 409 alat tidak tersedia, 503 equipment-service mati |
| `GET /loans[?status=BORROWED]` | Daftar peminjaman | 200 | 400 |
| `GET /loans/{loanId}` | Detail peminjaman | 200 | 404 |
| `PUT /loans/{loanId}` | Ubah `dueDate`, `status`, `notes`, `borrowerName`. `RETURNED` mengembalikan alat menjadi `AVAILABLE` | 200 | 400, 404, 409 membuka kembali peminjaman yang sudah dikembalikan |
| `DELETE /loans/{loanId}` | Hapus peminjaman, alat dibebaskan jika masih dipinjam | 200 | 404 |

Contoh:

```bash
APP=http://<AppUrl>
curl -X POST $APP/equipment -H "Content-Type: application/json" \
  -d '{"name":"Proyektor Epson EB-X51","category":"Proyektor"}'
curl -X POST $APP/loans -H "Content-Type: application/json" \
  -d '{"equipmentId":"<equipmentId>","borrowerName":"Budi","borrowerId":"535054","dueDate":"2026-12-20"}'
```

## Struktur repo

```
lablend-aws/
├── services/
│   ├── equipment-service/   # Flask API + tests (pytest) + Dockerfile
│   ├── loan-service/        # Flask API, HTTP client ke equipment-service + tests + Dockerfile
│   └── web/                 # UI HTML/CSS/JS tanpa framework, nginx non-root dengan security headers
├── infra/lablend.yaml       # CloudFormation: VPC, SG, ALB, ASG, RDS, SSM, CloudWatch, SNS
├── scripts/
│   ├── deploy.sh            # deploy atau update stack, menunggu sampai sehat
│   ├── rolling-update.sh    # ganti instance satu per satu untuk memasang kode baru
│   ├── cleanup.sh           # hapus stack dan parameter SSM
│   └── run-on-instances.sh  # jalankan perintah di instance lewat SSM Run Command
├── tests/
│   ├── test_api.sh          # uji end-to-end API (PASS/FAIL)
│   ├── watch.sh             # 1 request/detik untuk uji failover
│   └── security_check.sh    # uji jaringan, konfigurasi keamanan, dan secret di repo
├── docker-compose.yml       # menjalankan semuanya di laptop (PostgreSQL lokal menggantikan RDS)
├── docs/architecture.svg|png
└── evidence/                # bukti pengujian (screenshot dan log)
```

## Menjalankan di laptop

Butuh Docker.

```bash
docker compose up -d --build
# UI   http://localhost:8082
# API  http://localhost:8080/loans   http://localhost:8081/equipment
bash tests/test_api.sh http://localhost:8082
```

Unit test service (butuh PostgreSQL, misalnya dari compose di atas; test mengosongkan tabel, jadi data lokal ikut terhapus):

```bash
python -m venv .venv && .venv/bin/pip install -r services/loan-service/requirements-dev.txt
TEST_DATABASE_URL=postgresql://lablend:lablend-local@localhost:55432/lablend \
  .venv/bin/pytest services/equipment-service      # lalu services/loan-service
```

## Deploy ke AWS

1. AWS Academy, Cloud Foundations, **Sandbox**, lalu **Start Lab** dan buka **AWS** (region `us-east-1`).
2. Buka **CloudShell**, lalu:
   ```bash
   git clone https://github.com/AncungAulia/lablend-aws.git && cd lablend-aws
   bash scripts/deploy.sh
   # opsional, e-mail untuk alarm:  ALERT_EMAIL=nama@mail.ugm.ac.id bash scripts/deploy.sh
   ```
3. Tunggu sekitar 15 menit. Skrip mencetak `AppUrl` setelah `/loans/health` menjawab 200.
4. Buka `AppUrl` di browser, lalu jalankan `bash tests/test_api.sh <AppUrl>`.

Jika sandbox menolak enkripsi KMS, deploy ulang dengan `ENCRYPT_STORAGE=false bash scripts/deploy.sh`.

Memasang kode baru setelah push ke GitHub: `bash scripts/rolling-update.sh`. Instance diganti satu per satu, dan instance berikutnya baru diganti setelah semua target sehat. Sandbox melarang `StartInstanceRefresh`, jadi skrip ini menggantikannya.

## Pengujian

Ringkasan dan bukti lengkap ada di [`evidence/README.md`](evidence/README.md).

| # | Uji | Cara | Hasil di AWS |
|---|---|---|---|
| T1 | Fungsional API | `bash tests/test_api.sh <AppUrl>` | 35/35 lulus |
| T2 | Fungsional UI | Tambah alat, pinjam, tandai kembali, hapus di browser | Berjalan, lihat video |
| T3 | Persistensi, restart container | `bash scripts/run-on-instances.sh 'docker restart equipment-service loan-service web'` | Data utuh |
| T4 | Persistensi, ganti instance | Semua instance awal diganti instance baru | Data utuh (5 alat, 2 peminjaman) |
| T5 | Keamanan jaringan | `bash tests/security_check.sh` (EC2 dan RDS tidak bisa dihubungi langsung dari internet) | Lulus |
| T6 | Keamanan konfigurasi | `bash tests/security_check.sh` (SG, enkripsi, IMDSv2, SecureString, tanpa key SSH, scan secret) | 21/21 lulus (T5 + T6) |
| T7 | Keamanan input | Bagian "Input safety" di `test_api.sh` (SQL injection, body 20 KB) | Lulus, 413 untuk body besar |
| T8 | Gagal, container crash | Proses utama `loan-service` di-`kill -9` lewat Run Command, Docker menghidupkannya lagi (`--restart always`) | Hidup lagi, `RestartCount` 0 → 1 |
| T9 | Gagal, instance mati | `bash tests/watch.sh <AppUrl>` sambil terminate satu instance | 1 request gagal, lalu 200; pengganti sehat sekitar 4 menit |
| T10 | Gagal, database reboot | Reboot RDS sambil `watch.sh` berjalan | 503 sekitar 10 detik, lalu pulih tanpa kehilangan data |
| T11 | Gagal, dependency mati | `docker stop equipment-service`: `POST /loans` 503, `GET /loans` tetap 200 | Sesuai harapan, pulih sendiri |
| T12 | Update tanpa downtime | `bash scripts/rolling-update.sh` sambil `watch.sh` berjalan | 0 request gagal |

Unit test: 21 test `equipment-service`, 34 test `loan-service`, dijalankan terhadap PostgreSQL 16. Di AWS dipakai RDS PostgreSQL 16.13.

## Keamanan

| Kontrol | Implementasi |
|---|---|
| Segmentasi jaringan | SG berantai: `lablend-alb-sg` (80 dari internet), `lablend-app-sg` (8080–8082 hanya dari ALB), `lablend-db-sg` (5432 hanya dari app) |
| Database privat | RDS di subnet privat tanpa route ke internet, `PubliclyAccessible: false` |
| Tanpa SSH | Port 22 tertutup, tanpa key pair; admin lewat Session Manager dan Run Command |
| Tanpa kredensial statis | Instance memakai `LabRole`; tidak ada access key di kode, repo, atau server |
| Secret | Password DB acak di SSM SecureString, diambil saat boot tanpa tercetak di log |
| Enkripsi at rest | RDS dan volume EBS terenkripsi (KMS managed key) |
| Hardening instance | IMDSv2 wajib, container berjalan sebagai user non-root |
| Aplikasi | Parameterized SQL, validasi input, batas body 16 KB, error tanpa detail internal, header CSP/X-Frame-Options/nosniff di UI |

Keterbatasan yang diakui: belum ada HTTPS karena sandbox tidak mengizinkan mendaftarkan domain dan sertifikat, sehingga browser menandai halaman sebagai "Not secure" (Chrome dapat menampilkan peringatan sebelum membuka alamat HTTP), dan belum ada login pengguna. Keduanya pekerjaan lanjutan (ACM + Route 53, Amazon Cognito).

## Trade-off dan keterbatasan

- **EC2 + Docker, bukan ECS/Fargate**: ECS dan ECR tidak tersedia di sandbox. Konsekuensinya image dibangun saat boot dan instance butuh beberapa menit sebelum sehat.
- **EC2 di subnet publik tanpa NAT Gateway**: menghemat biaya NAT, tetapi bergantung pada security group untuk menolak traffic masuk. Di produksi EC2 sebaiknya di subnet privat dengan NAT Gateway atau VPC endpoint.
- **RDS Single-AZ**: Multi-AZ tidak diizinkan sandbox. Reboot atau gangguan RDS menyebabkan 503 sementara (diuji di T10).
- **Satu database untuk dua service**: lebih murah, tetapi tidak sepenuhnya mandiri. Setiap service hanya mengakses tabelnya sendiri.
- **Health check ALB memakai liveness, bukan readiness**: Auto Scaling ikut memakai health check ALB untuk ketiga target group. Saat uji coba, health check yang ikut mengecek database membuat instance yang sehat diganti ketika sebuah dependency mati lebih dari 20 detik. Karena itu ALB sekarang hanya mengecek apakah proses hidup (`/health/live`); gangguan database ditangani aplikasi dengan respons 503, bukan dengan mengganti instance.
- **Kegagalan instance mendadak**: ALB baru mengeluarkan instance setelah dua health check gagal (interval 5 detik), sehingga beberapa request bisa gagal dalam jeda itu (T9: 1 request). Penggantian terencana lewat `rolling-update.sh` tidak menimbulkan error karena ALB menguras koneksi dulu (T12).
- **Konsistensi antar-service**: pinjam alat mengubah status alat lalu menyimpan peminjaman; jika penyimpanan gagal, status alat dikembalikan (kompensasi). Tidak ada transaksi terdistribusi.

## Membersihkan resource

Setelah pengujian dan rekaman video selesai:

```bash
bash scripts/cleanup.sh
```

Skrip menghapus stack CloudFormation (ALB, EC2, RDS, VPC, log, alarm) dan parameter SSM, lalu memeriksa sisa resource bertag `Project=lablend`. Setelah itu klik **End Lab** di AWS Academy. Sandbox juga menghapus semua resource saat sesi berakhir.
