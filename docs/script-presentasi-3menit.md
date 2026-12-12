# Script Presentasi 3 Menit — 3 Slide Inovasi + Demo Aplikasi

FESYAR 2026 · BizzBoss Team · NusaTani

Fokus: slide 4 (Inovasi 1), slide 5 (Inovasi 2), slide 6 (Inovasi 3), lalu demo aplikasi.
Total 3:00. Tanpa buffer berarti — latih sampai di bawah 2:50.

---

## 1. Pembagian waktu

| Waktu | Bagian | Durasi |
|---|---|---|
| 0:00–0:30 | Slide 4 — Inovasi 1: Cold-chain & 3PL otomatis | 30 dtk |
| 0:30–1:00 | Slide 5 — Inovasi 2: Pre-order & DP 50% | 30 dtk |
| 1:00–1:30 | Slide 6 — Inovasi 3: Ijarah & autodebet | 30 dtk |
| 1:30–1:40 | Transisi ke aplikasi | 10 dtk |
| 1:40–2:45 | Demo aplikasi (3 blok, 4 jendela) | 65 dtk |
| 2:45–3:00 | Penutup | 15 dtk |

---

## 2. Persiapan sebelum naik panggung

```bash
python manage.py reset_demo --yes
python manage.py runserver
```

Buka **jendela profil Chrome terpisah** (bukan tab — satu browser hanya bisa satu sesi).
Login semuanya sebelum tampil, lalu **jangan di-logout**.

| Jendela | Akun | URL dibiarkan terbuka | Kondisi awal |
|---|---|---|---|
| **A** | `qc1` | `/qc/` | `NT-DEMO-0004` menunggu, belum diklik |
| **B** | `kurir1` | `/deliveries/` | Belum ada `NT-DEMO-0004` |
| **C** | `horeca1` | `/orders/saya/` | Siap buka detail `NT-DEMO-0004` |
| **D** | `bank1` | `/bankku/` | Pengajuan ijarah berstatus "Diajukan" |

Urutan jendela di taskbar: **A → B → C → D**. Beri nama profil: `QC`, `KURIR`, `HOREKA`, `BANK`.
Sisakan satu tab `/accounts/login/` di jendela A sebagai jaring pengaman.

> Halaman login hanya menampilkan kartu Petani, HOREKA, Konsumen, dan Bank.
> Jendela **QC** dan **KURIR** harus login manual sekali (username + `password123`)
> saat persiapan, karena QC dan Kurir adalah peran internal.

Hal yang harus dicek:
- Zoom browser 110–125%, bookmark bar disembunyikan.
- Kartu **Pembayaran (simulasi)** di detail `NT-DEMO-0004` menampilkan DP 50% (status belum dibayar).
- `NT-DEMO-0005` ada di Pengiriman Saya `kurir1` dan sudah melewati batas SLA.
- Pengajuan ijarah di `/bankku/` masih "Diajukan" (kalau sudah disetujui saat latihan, reset ulang).

---

## 3. Slide 4 — Inovasi 1: Cold-chain (0:00–0:30)

**Cue:** tunjuk angka susut 20–40%, lalu alur QC → 3PL → kirim.

> Sayur terbaik pun mati di jalan. Rantai konvensional berpindah empat sampai enam tangan, dan susut pascapanen 20 sampai 40 persen. Inovasi pertama kami: logistik rantai dingin. Panen lewat QC digital — begitu lolos, sistem memanggil armada 3PL otomatis, tanpa admin. Dikemas dengan gel pendingin, dikirim hyper-local. Targetnya tiba di bawah 120 menit. Dan kalau SLA dilanggar, 3PL menanggung garansi ganti baru — bukan petani.

---

## 4. Slide 5 — Inovasi 2: Pre-order (0:30–1:00)

**Cue:** tunjuk 7–14 hari dan DP 50%.

> Masalah kedua bukan kecepatan, tapi kepastian. Petani menanam dulu, berharap laku. Inovasi kedua: pre-order 7 sampai 14 hari sebelum panen, dengan DP 50 persen. Volume sudah pasti sebelum bibit ditanam — petani menanam untuk pesanan, bukan untuk harapan. Kalau ada pembatalan atau kelebihan panen, Sisaku melemparnya real-time ke konsumen rumah tangga. Tidak ada panen yang berakhir di TPA.

---

## 5. Slide 6 — Inovasi 3: Ijarah (1:00–1:30)

**Cue:** tunjuk Asetku → Bankku → autodebet.

> Masalah ketiga adalah modal. Starter-kit mahal, dan bank ragu karena tidak ada agunan. Inovasi ketiga: pembiayaan ijarah. Petani mengajukan di Asetku. Bank menilai bukan dari agunan, tapi rekam jejak digital — pesanan selesai, ketepatan kirim, persentase lolos QC — semuanya lewat Bankku. Setelah disetujui, alat disewakan tanpa riba, dan angsuran dipotong otomatis dari hasil panen.

---

## 6. Transisi (1:30–1:40)

> Tiga inovasi itu tidak berhenti di slide. Saya buktikan sekarang. Semua data di layar adalah simulasi, tapi alurnya sama dengan produksi.

---

## 7. Demo aplikasi (1:40–2:45)

Mulai dari hulu: pesanan dulu, baru pengiriman.

### 1:40–1:55 · Pre-order & DP 50% (Inovasi 2)

`Alt+Tab` → **Jendela C (HOREKA)** → buka `NT-DEMO-0004` → kartu **Pembayaran (simulasi)**.

> Ini pre-order HOREKA. Total, DP 50 persen, dan sisa setelah DP — semuanya terlihat.

Klik **Tandai DP 50% dibayar (simulasi)** → **Ya, tandai**.

> DP tercatat sebagai jaminan modal kerja petani.

### 1:55–2:25 · QC → kurir otomatis (Inovasi 1)

`Alt+Tab` → **Jendela A (QC)** → baris Selada `NT-DEMO-0004` → **Periksa** → pilih **Lolos QC** → simpan.

> Satu keputusan QC. Dan tidak ada admin yang mengetik penugasan.

`Alt+Tab` → **Jendela B (Kurir)** → `/deliveries/`.

> Tugasnya sudah ada di layar kurir. Dua tugas: satu baru, satu sudah melewati batas SLA — yang itu konsekuensinya garansi ganti baru dari 3PL.

Buka `NT-DEMO-0004` → **Tandai sedang dikirim** → **Ya, tandai dikirim**.

### 2:25–2:40 · Ijarah (Inovasi 3)

`Alt+Tab` → **Jendela D (Bank)** → `/bankku/`.

> Bank tidak melihat agunan. Dia melihat rekam jejak: jumlah pesanan dan persentase lolos QC tiap petani.

Klik **Setujui** pada pengajuan ijarah.

> Satu klik, pembiayaan alat produksi disetujui — berdasarkan data, bukan tebakan.

### 2:40–2:45 · Serah ke penutup

> Empat peran, satu data, tanpa intervensi admin.

---

## 8. Penutup (2:45–3:00)

> NusaTani yang mengingat, menagih, dan mencatat — supaya petani kembali ke kebun. Terima kasih.

---

## 9. Kontingensi

| Situasi | Tindakan |
|---|---|
| Waktu sudah 2:35 dan blok bank belum jalan | Lewati blok bank. Ucapkan: "Rekam jejak yang sama dipakai bank untuk menyetujui ijarah." |
| Salah klik (mis. tolak QC) | Jangan reset di panggung. Lompat ke blok berikutnya — tiap blok berdiri sendiri. |
| Satu jendela ter-logout | HOREKA/Bank: pilih kartu peran, **Masuk sebagai …** (±6 dtk). QC/Kurir: login manual username + `password123` (±10 dtk). |
| Server mati | Terminal sudah terbuka: `python manage.py runserver`, sambil menjelaskan arsitektur. |
| Pertanyaan "telat berapa hari?" | Jawab **"sudah melewati batas SLA"** — jangan sebut angka hari. |
| Latihan mengubah data | `python manage.py reset_demo --yes` sebelum naik panggung. |

---

## 10. Aturan bahasa

- Selalu bilang **"melewati batas SLA"**, bukan "telat 3 hari".
- Setiap kali menyebut pembayaran, 3PL, atau pembiayaan: sebut **"simulasi"**.
- Jangan mengklaim fitur yang belum ada di aplikasi (mis. eskalasi otomatis ke 3PL) — sebut sebagai rencana.
- Angka 98,2%, 4–6x vitamin C, 20–40%, <120 menit, DP 50%, IRR 40,8% boleh dipakai; itu milik deck, bukan aplikasi.
