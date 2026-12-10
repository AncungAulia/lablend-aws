# Bukti pengujian LabLend di AWS

Semua uji dijalankan pada 10 Desember 2026 terhadap stack `lablend` di AWS Academy Cloud Foundations Sandbox (us-east-1). Alamat aplikasi saat itu `http://lablend-alb-1530551600.us-east-1.elb.amazonaws.com`. Stack sudah dihapus setelah pengujian, jadi alamat ini tidak aktif lagi.

Log mencatat waktu UTC. Baris dari `tests/watch.sh` memakai waktu lokal WIB (UTC+7). Data acuan yang dipakai untuk mengecek persistensi: 5 alat dan 2 peminjaman (`loanId` diawali `6a461c17` dan `7dc4e6a7`), ditulis pukul 11:23 UTC.

| Uji | File | Hasil |
|---|---|---|
| T1 Fungsional API | [`T01-api-test.log`](T01-api-test.log) | 35 lulus, 0 gagal: CRUD, validasi, 404, 409, alur pinjam dan kembali antar-service |
| T2 Fungsional UI | Video demo | Tambah alat, pinjam, tandai kembali, label "Dilayani" berganti instance |
| T3 Persistensi, restart container | [`T03-restart-containers.log`](T03-restart-containers.log) | Ketiga container di kedua instance di-restart, data sama persis sebelum dan sesudah |
| T4 Persistensi, ganti instance | [`T04-persistence-new-instances.log`](T04-persistence-new-instances.log) | Kedua instance awal sudah tidak ada, data tetap lengkap karena disimpan di RDS |
| T5, T6 Keamanan | [`T05-T06-security-check.log`](T05-T06-security-check.log) | 21 lulus, 0 gagal: port 22 dan 8080–8082 EC2 serta 5432 RDS tertutup dari internet, SG berantai, RDS privat dan terenkripsi, SecureString, IMDSv2, tanpa key pair, tanpa secret di riwayat git |
| T7 Keamanan input | [`T01-api-test.log`](T01-api-test.log), bagian 4 | Teks SQL injection tersimpan sebagai teks biasa, body 20 KB ditolak 413 |
| T8 Container crash | [`T08-kill-container.log`](T08-kill-container.log) | Proses `loan-service` di-`kill -9`, Docker menghidupkannya lagi (`RestartCount` 0 → 1), ALB tetap menjawab 200 |
| T9 Instance mati mendadak | [`T09-terminate-instance.log`](T09-terminate-instance.log), [`T09-T04-watch.log`](T09-T04-watch.log) | 3 request gagal dalam sekitar 20 detik (1× 502, 2× timeout), lalu semua 200. Auto Scaling meluncurkan pengganti, sehat sekitar 4 menit kemudian |
| T9b Ulang setelah perbaikan | [`T09b-terminate-faster-checks.log`](T09b-terminate-faster-checks.log), [`T12-rolling-update-watch.log`](T12-rolling-update-watch.log) | Health check ALB dipindah ke `/health/live` setiap 5 detik. Kegagalan yang sama kini hanya 1 request timeout |
| T10 Database reboot | [`T10-rds-reboot.log`](T10-rds-reboot.log) | 503 dengan pesan JSON selama sekitar 10 detik, lalu aplikasi tersambung lagi sendiri. Tidak ada 500, tidak ada data hilang, tidak ada instance diganti |
| T11 Dependency mati | [`T11-dependency-down.log`](T11-dependency-down.log) | `equipment-service` dimatikan: peminjaman baru ditolak 503, daftar peminjaman tetap 200, pulih sendiri setelah dinyalakan |
| T12 Update tanpa downtime | [`T12-rolling-update-watch.log`](T12-rolling-update-watch.log) | Kode baru dipasang dengan mengganti instance satu per satu (11:38–11:46 UTC, 18:38–18:46 WIB). 0 request gagal. Satu-satunya baris gagal di file ini pukul 18:48:38 WIB berasal dari uji T9b |

## Temuan selama pengujian

1. **Health check ALB yang ikut mengecek database membuat Auto Scaling mengganti instance sehat.** Saat T11, `equipment-service` dimatikan lebih dari 20 detik. Target group-nya menandai instance tidak sehat, dan karena Auto Scaling memakai health check ELB, instance `i-0ea1ce56a1adaf98f` diganti (11:26 UTC). Data tetap aman, tetapi penggantian itu tidak perlu. Perbaikannya: endpoint `/equipment/health/live` dan `/loans/health/live` yang tidak menyentuh database, dipakai sebagai health check ALB. Endpoint `/health` lama tetap ada sebagai readiness check.
2. **Jeda saat instance mati mendadak.** ALB baru mengeluarkan instance setelah dua health check gagal. Dengan interval 10 detik ada 3 request gagal. Dengan interval 5 detik tinggal 1.
3. **`docker kill` dan `docker stop` tidak memicu restart otomatis.** Docker menganggapnya perintah manual. Crash yang sebenarnya disimulasikan dengan `kill -9` pada PID proses dari host.
4. **Sandbox melarang `autoscaling:StartInstanceRefresh`.** Penggantinya `scripts/rolling-update.sh`, yang mengganti instance satu per satu lewat `terminate-instance-in-auto-scaling-group` dan menunggu semua target sehat sebelum lanjut.

Screenshot console AWS dan UI ada di video demo: https://youtu.be/rmPlAvXlV9E
