# Screenshot NusaTani

Kumpulan tangkapan layar fitur NusaTani, dipisah per fitur/peran.
Semua gambar diambil dari aplikasi yang berjalan dengan **database demo sementara**
(`/tmp/opencode/nusatani-shots.db`), sehingga `db.sqlite3` proyek tidak tersentuh.

> Catatan: transaksi, kurir, dan pembiayaan di NusaTani masih berupa simulasi.

## Isi folder

| Folder | Fitur | Jumlah |
|---|---|---|
| `publik/` | Panduan, login, Tentang Nusatani, kredit gambar | 5 |
| `qualityku/` | Dashboard QC, antrean QC, form periksa | 3 |
| `status-pengiriman-3pl/` | Daftar, detail, dan lacak pengiriman per peran | 8 |
| `pesananku/` | Pesanan masuk/saya, detail pesanan, dan chat per pesanan | 11 |
| `sisaku/` | Katalog produk surplus (HOREKA & konsumen) | 2 |
| `asetku/` | Daftar, detail, dan tambah aset petani | 3 |
| `banku/` | Dashboard bank, daftar petani mitra, Performaku petani | 3 |
| `dashboard-per-peran/` | Dashboard petani, HOREKA, konsumen, admin | 4 |
| `produk-petani/` | Produk saya dan tambah produk | 2 |
| `mentorship/` | Dashboard, daftar, detail, tambah pendampingan | 4 |

Total: **45 screenshot**.

## Daftar file

### publik/
- `panduan-peran.png`
- `login.png`
- `tentang-nusatani.png`
- `tentang-nusatani-setelah-login.png`
- `kredit-gambar.png`

### qualityku/
- `dashboard-quality-control.png`
- `antrean-qc.png`
- `form-periksa-produk.png`

### status-pengiriman-3pl/
- `daftar-pengiriman-petani.png`
- `detail-pengiriman-petani.png`
- `lacak-pengiriman-petani.png`
- `detail-pengiriman-horeka.png`
- `lacak-pengiriman-selesai.png`
- `daftar-pengiriman-konsumen.png`
- `lacak-pengiriman-konsumen.png`
- `semua-pengiriman-admin.png`

### pesananku/
- `petani-pesanan-masuk.png`
- `petani-detail-pesanan.png`
- `horeka-pesanan-saya.png`
- `horeka-detail-pesanan.png`
- `horeka-form-preorder.png`
- `horeka-form-pesan-surplus.png`
- `konsumen-pesanan-saya.png`
- `konsumen-detail-pesanan.png`
- `chat-pesanan-horeka.png`
- `chat-pesanan-konsumen.png`
- `chat-pesanan-petani.png`

### sisaku/
- `horeka-katalog-surplus.png`
- `konsumen-katalog-surplus.png`

### asetku/
- `daftar-aset.png`
- `detail-aset.png`
- `tambah-aset.png`

### banku/
- `dashboard-bank.png`
- `daftar-petani-mitra.png`
- `performaku-petani.png`

### dashboard-per-peran/
- `petani.png`
- `horeka.png`
- `konsumen.png`
- `admin.png`

### produk-petani/
- `daftar-produk-saya.png`
- `tambah-produk.png`

### mentorship/
- `dashboard-mentor.png`
- `daftar-pendampingan.png`
- `detail-pendampingan.png`
- `tambah-pendampingan.png`

## Akun demo yang dipakai

| Peran | Username | Password |
|---|---|---|
| Petani | `petani1` | `password123` |
| HOREKA | `horeka1` | `password123` |
| Konsumen | `konsumen1` | `password123` |
| QC | `qc1` | `password123` |
| Mentor | `mentor1` | `password123` |
| Bank | `bank1` | `password123` |
| Admin | `admin` | `password123` |

## Cara membuat ulang

```bash
export DATABASE_URL=sqlite:////tmp/opencode/nusatani-shots.db
python manage.py migrate
python manage.py seed_demo_users
python manage.py seed_demo_data
python manage.py runserver 127.0.0.1:8765
# lalu jalankan skrip screenshot Playwright
```
