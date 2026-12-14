"""Periksa kesiapan demo: konfigurasi, data, dan halaman utama.

Jalankan sebelum presentasi, terutama di server:

    python manage.py check_demo

Perintah ini memeriksa tanpa mengubah data demo. Halaman yang dibuka dapat
mencatat pengingat insiden baru dari data yang sudah ada. Perintah berhenti
dengan kode keluar 1 jika ada masalah yang harus diperbaiki.
"""

import sys
from decimal import Decimal

import django
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.test import Client, override_settings

from assets.models import Asset, FinancingScheme
from bankku.models import FinancingApplication, FinancingApplicationStatus
from orders.models import Order, OrderStatus, PaymentStatus, SurplusListing

User = get_user_model()

DEMO_USERNAMES = (
    "petani1",
    "horeca1",
    "konsumen1",
    "qc1",
    "mentor1",
    "bank1",
    "kurir1",
)
DP_ORDER_NUMBER = "NT-DEMO-0003"
READY_DP_ORDER_NUMBER = "NT-DEMO-0004"
DELIVERY_ORDER_NUMBER = "NT-DEMO-0005"
SISAKU_ORDER_NUMBER = "NT-DEMO-0007"
SLA_MINUTES = 120

PUBLIC_PAGES = (
    ("/health/", "health check", (200,)),
    ("/status/", "halaman status", (200,)),
    # Beranda mengarahkan pengunjung anonim ke panduan/login.
    ("/", "beranda", (200, 302)),
    ("/accounts/login/", "halaman masuk", (200,)),
)


class Command(BaseCommand):
    help = (
        "Periksa konfigurasi, data demo, dan halaman utama sebelum presentasi. "
        "Tidak mengubah data."
    )

    def handle(self, *args, **options):
        self.passed = 0
        self.warnings = 0
        self.failed = 0

        self.stdout.write(self.style.MIGRATE_HEADING("Pemeriksaan kesiapan demo NusaTani"))
        self._check_settings()
        data = self._check_data()

        with override_settings(
            ALLOWED_HOSTS=[*settings.ALLOWED_HOSTS, "testserver"]
        ):
            self._check_pages(data)

        self.stdout.write("")
        if self.failed:
            self.stdout.write(
                self.style.ERROR(
                    f"GAGAL: {self.failed} masalah, {self.warnings} peringatan, "
                    f"{self.passed} pemeriksaan lolos."
                )
            )
            raise CommandError("Demo belum siap. Perbaiki masalah di atas.")
        self.stdout.write(
            self.style.SUCCESS(
                f"Siap demo: {self.passed} pemeriksaan lolos, "
                f"{self.warnings} peringatan."
            )
        )

    # ------------------------------------------------------------------ util
    def _section(self, title):
        self.stdout.write("")
        self.stdout.write(self.style.HTTP_INFO(f"== {title} =="))

    def _ok(self, message):
        self.passed += 1
        self.stdout.write(self.style.SUCCESS(f"  [OK] {message}"))

    def _warn(self, message):
        self.warnings += 1
        self.stdout.write(self.style.WARNING(f"  [PERINGATAN] {message}"))

    def _fail(self, message, detail=None):
        self.failed += 1
        self.stdout.write(self.style.ERROR(f"  [GAGAL] {message}"))
        if detail:
            self.stdout.write(f"         {detail}")

    def _assert(self, condition, message, detail=None):
        if condition:
            self._ok(message)
        else:
            self._fail(message, detail)

    def _on_pythonanywhere(self):
        return any("pythonanywhere.com" in host for host in settings.ALLOWED_HOSTS)

    # -------------------------------------------------------------- settings
    def _check_settings(self):
        self._section("Konfigurasi")
        self.stdout.write(f"  Python   : {sys.executable}")
        self.stdout.write(f"  Django   : {django.get_version()}")
        self.stdout.write(f"  Database : {settings.DATABASES['default'].get('ENGINE', '?')}")

        if settings.DEBUG:
            self._warn("DEBUG=True. Gunakan DEBUG=False untuk alamat publik.")
        else:
            self._ok("DEBUG=False")

        if settings.SECRET_KEY.startswith("django-insecure-"):
            if not settings.DEBUG and self._on_pythonanywhere():
                self._fail(
                    "SECRET_KEY masih nilai bawaan di PythonAnywhere.",
                    "Isi SECRET_KEY yang kuat di file .env lalu reload web app.",
                )
            else:
                self._warn("SECRET_KEY masih nilai bawaan pengembangan.")
        else:
            self._ok("SECRET_KEY sudah diisi")

        if settings.ALLOWED_HOSTS:
            self._ok(f"ALLOWED_HOSTS: {', '.join(settings.ALLOWED_HOSTS)}")
        else:
            self._fail("ALLOWED_HOSTS kosong.", "Isi ALLOWED_HOSTS di file .env.")

        if getattr(settings, "DEMO_LOGIN_ENABLED", False):
            self._ok("DEMO_LOGIN_ENABLED=True (tombol login demo aktif)")
        else:
            self._warn(
                "DEMO_LOGIN_ENABLED=False. Set True saat presentasi agar tombol "
                "login demo muncul."
            )

        if getattr(settings, "DEMO_SEED_ALLOWED", False) and not settings.DEBUG:
            self._warn(
                "DEMO_SEED_ALLOWED=True di lingkungan non-debug. Seed demo bisa "
                "dijalankan siapa pun yang punya akses perintah."
            )

    # ------------------------------------------------------------------ data
    def _check_data(self):
        self._section("Data demo")
        data = {}

        users = {
            user.username
            for user in User.objects.filter(username__in=DEMO_USERNAMES)
        }
        missing_users = [name for name in DEMO_USERNAMES if name not in users]
        if missing_users:
            self._fail(
                "Akun demo belum lengkap: " + ", ".join(missing_users),
                "Jalankan `python manage.py reset_demo --yes`.",
            )
        else:
            self._ok(f"{len(DEMO_USERNAMES)} akun demo tersedia: {', '.join(DEMO_USERNAMES)}")

        numbers = (
            DP_ORDER_NUMBER,
            READY_DP_ORDER_NUMBER,
            DELIVERY_ORDER_NUMBER,
            SISAKU_ORDER_NUMBER,
        )
        orders = {
            order.order_number: order
            for order in Order.objects.filter(order_number__in=numbers).prefetch_related(
                "items"
            )
        }

        dp_order = orders.get(DP_ORDER_NUMBER)
        if dp_order is None:
            self._fail(
                f"Pesanan {DP_ORDER_NUMBER} tidak ditemukan.",
                "Jalankan `python manage.py reset_demo --yes`.",
            )
        else:
            data["dp_order"] = dp_order
            expected_dp = (dp_order.total * Decimal("0.5")).quantize(Decimal("0.01"))
            self._assert(
                dp_order.is_preorder,
                f"{DP_ORDER_NUMBER} bertipe pre-order",
            )
            self._assert(
                dp_order.dp_amount == expected_dp,
                f"{DP_ORDER_NUMBER} DP 50% = {dp_order.dp_amount}",
                "Nominal DP tidak sama dengan 50% total pesanan.",
            )
            payment = getattr(dp_order, "payment", None)
            self._assert(
                payment is not None
                and payment.paid_amount == dp_order.dp_amount
                and payment.status == PaymentStatus.DP_TERCATAT.value,
                f"{DP_ORDER_NUMBER} pembayaran DP tercatat",
            )

        ready_order = orders.get(READY_DP_ORDER_NUMBER)
        if ready_order is None:
            self._fail(f"Pesanan {READY_DP_ORDER_NUMBER} tidak ditemukan.")
        else:
            data["ready_order"] = ready_order
            ready_payment = getattr(ready_order, "payment", None)
            self._assert(
                ready_order.is_preorder
                and ready_payment is not None
                and ready_payment.status == PaymentStatus.BELUM_DIBAYAR.value,
                f"{READY_DP_ORDER_NUMBER} siap didemokan DP 50%",
            )

        delivery_order = orders.get(DELIVERY_ORDER_NUMBER)
        delivery = getattr(delivery_order, "delivery", None) if delivery_order else None
        if delivery is None:
            self._fail(f"Pengiriman untuk {DELIVERY_ORDER_NUMBER} tidak ditemukan.")
        else:
            data["delivery"] = delivery
            self._assert(
                delivery.sla_minutes == SLA_MINUTES,
                f"Pengiriman {DELIVERY_ORDER_NUMBER} memakai SLA {SLA_MINUTES} menit",
            )
            self._assert(
                delivery.sla_started_at is not None
                and delivery.sla_deadline is not None,
                f"SLA {DELIVERY_ORDER_NUMBER} sudah berjalan",
            )
            self._assert(
                delivery.courier is not None
                and delivery.courier.username == "kurir1",
                f"Pengiriman {DELIVERY_ORDER_NUMBER} ditugaskan ke akun kurir1",
                "Jalankan `python manage.py reset_demo --yes`.",
            )

        pending = FinancingApplication.objects.filter(
            status=FinancingApplicationStatus.DIAJUKAN.value
        )
        self._assert(
            pending.exists(),
            f"Ada {pending.count()} pengajuan pembiayaan menunggu keputusan bank",
            "Bankku tidak akan menampilkan tombol Setujui/Tolak.",
        )

        ijarah_asset = (
            Asset.objects.filter(financing_scheme=FinancingScheme.IJARAH.value)
            .order_by("pk")
            .first()
        )
        if ijarah_asset is None:
            self._fail("Aset ijarah tidak ditemukan.")
        else:
            data["ijarah_asset"] = ijarah_asset
            schedule = ijarah_asset.ijarah_installments
            self._assert(
                bool(schedule)
                and len(schedule) == ijarah_asset.ijarah_duration_months,
                f"Jadwal ijarah {ijarah_asset.name} berisi "
                f"{len(schedule)} angsuran",
            )

        starter_asset = (
            Asset.objects.filter(
                financing_scheme=FinancingScheme.STARTER_KIT.value
            )
            .order_by("pk")
            .first()
        )
        if starter_asset is None:
            self._fail("Aset starter kit tidak ditemukan.")
        else:
            data["starter_asset"] = starter_asset
            self._assert(
                FinancingApplication.objects.filter(asset=starter_asset).exists(),
                f"Pengajuan pembiayaan untuk {starter_asset.name} tersedia",
            )

        sisaku_order = orders.get(SISAKU_ORDER_NUMBER)
        if sisaku_order is None:
            self._fail(
                f"Pesanan {SISAKU_ORDER_NUMBER} tidak ditemukan.",
                "Jalankan `python manage.py reset_demo --yes`.",
            )
        else:
            data["sisaku_order"] = sisaku_order
            self._assert(
                sisaku_order.is_preorder
                and sisaku_order.status == OrderStatus.MENUNGGU_KONFIRMASI.value,
                f"{SISAKU_ORDER_NUMBER} pre-order siap dibatalkan untuk demo Sisaku",
            )
            self._assert(
                not SurplusListing.objects.filter(
                    source_item__order=sisaku_order
                ).exists(),
                f"{SISAKU_ORDER_NUMBER} belum memiliki listing Sisaku",
                "Listing baru dibuat setelah HOREKA membatalkan pesanan.",
            )

        return data

    # ---------------------------------------------------------------- pages
    def _check_pages(self, data):
        public = Client()

        self._section("Halaman publik")
        for path, label, expected in PUBLIC_PAGES:
            self._get(public, path, label, expected=expected)

        self._section("Halaman per peran")

        checks = [
            ("petani1", "/accounts/dashboard/", "dashboard petani", ("Produk aktif", "Pengingat")),
            ("petani1", "/orders/masuk/", "pesanan masuk petani", ("NT-DEMO",)),
            ("petani1", "/deliveries/", "daftar pengiriman", ("NT-DEMO",)),
            (
                "petani1",
                "/insiden/",
                "riwayat insiden petani",
                ("Riwayat Insiden", "Produk ditolak QC"),
            ),
        ]
        if "dp_order" in data:
            checks.append(
                (
                    "petani1",
                    f"/orders/{data['dp_order'].pk}/",
                    "detail pesanan DP (petani)",
                    (DP_ORDER_NUMBER, "DP 50%"),
                )
            )
        if "delivery" in data:
            checks.append(
                (
                    "petani1",
                    f"/deliveries/{data['delivery'].pk}/",
                    "detail SLA pengiriman",
                    ("SLA pengiriman", f"{SLA_MINUTES} menit"),
                )
            )
            checks.append(
                (
                    "konsumen1",
                    f"/deliveries/{data['delivery'].pk}/",
                    "banner keterlambatan pengiriman",
                    ("Paket ini terlambat", "Riwayat Insiden"),
                )
            )
            checks.append(
                (
                    "kurir1",
                    f"/deliveries/{data['delivery'].pk}/",
                    "aksi kurir pada detail pengiriman",
                    ("Tandai sedang dikirim", "Kurir"),
                )
            )
        if "starter_asset" in data:
            checks.append(
                (
                    "petani1",
                    f"/assets/{data['starter_asset'].pk}/",
                    "detail pengajuan starter kit",
                    ("Pengajuan pembiayaan",),
                )
            )
        if "ijarah_asset" in data:
            checks.append(
                (
                    "petani1",
                    f"/assets/{data['ijarah_asset'].pk}/",
                    "jadwal dan autodebet ijarah",
                    ("Jadwal angsuran ijarah", "Simulasikan autodebet"),
                )
            )

        checks.extend(
            [
                (
                    "horeca1",
                    "/accounts/dashboard/",
                    "dashboard HOREKA",
                    ("Buat pre-order", "Pengingat"),
                ),
                ("horeca1", "/orders/saya/", "pesanan HOREKA", ("NT-DEMO",)),
                (
                    "konsumen1",
                    "/accounts/dashboard/",
                    "dashboard konsumen",
                    ("Total pesanan", "Pengingat", "Sisaku"),
                ),
                ("konsumen1", "/orders/saya/", "pesanan konsumen", ("NT-DEMO",)),
                (
                    "konsumen1",
                    "/orders/sisaku/",
                    "halaman Sisaku konsumen",
                    ("Sisaku", "Belum ada Sisaku"),
                ),
                (
                    "konsumen1",
                    "/insiden/",
                    "riwayat insiden konsumen",
                    ("Pengiriman terlambat",),
                ),
                (
                    "qc1",
                    "/accounts/dashboard/",
                    "dashboard QC",
                    ("Antrean QC", "Pengingat"),
                ),
                (
                    "qc1",
                    "/insiden/",
                    "riwayat insiden QC",
                    ("Pemeriksaan QC menggantung",),
                ),
                (
                    "mentor1",
                    "/accounts/dashboard/",
                    "dashboard mentor",
                    ("Petani dibimbing", "Pengingat"),
                ),
                (
                    "mentor1",
                    "/insiden/",
                    "riwayat insiden mentor",
                    ("Sesi pendampingan terlewat",),
                ),
                (
                    "bank1",
                    "/accounts/dashboard/",
                    "dashboard bank",
                    ("Rata-rata skor", "Pengingat"),
                ),
                (
                    "bank1",
                    "/insiden/",
                    "riwayat insiden bank",
                    ("Keputusan pembiayaan menggantung",),
                ),
                (
                    "bank1",
                    "/bankku/",
                    "keputusan pembiayaan bank",
                    ("Setujui", "Tolak", "petani1"),
                ),
                (
                    "kurir1",
                    "/accounts/dashboard/",
                    "dashboard kurir",
                    ("Pengiriman aktif", "Pengingat"),
                ),
                (
                    "kurir1",
                    "/deliveries/",
                    "pengiriman milik kurir",
                    (DELIVERY_ORDER_NUMBER, "Pengiriman Saya"),
                ),
                (
                    "kurir1",
                    "/insiden/",
                    "riwayat insiden kurir",
                    ("Pengiriman terlambat",),
                ),
                (
                    "petani1",
                    "/bankku/performaku/",
                    "performa petani",
                    ("Performaku",),
                ),
            ]
        )

        if "ready_order" in data:
            checks.append(
                (
                    "horeca1",
                    f"/orders/{data['ready_order'].pk}/",
                    "tombol DP pesanan siap demo",
                    (READY_DP_ORDER_NUMBER, "Tandai DP 50%"),
                )
            )
        if "dp_order" in data:
            checks.append(
                (
                    "qc1",
                    f"/orders/{data['dp_order'].pk}/",
                    "detail pesanan oleh QC",
                    (DP_ORDER_NUMBER,),
                )
            )

        for username, path, label, must_contain in checks:
            client = self._client_for(username)
            if client is None:
                self._fail(f"{label}: akun {username} tidak bisa login")
                continue
            self._get(client, path, label, must_contain)

    def _client_for(self, username):
        user = User.objects.filter(username=username, is_active=True).first()
        if user is None:
            return None
        client = Client()
        client.force_login(user)
        return client

    def _get(self, client, path, label, must_contain=(), expected=(200,)):
        try:
            # secure=True meniru akses HTTPS di PythonAnywhere.
            response = client.get(path, secure=True)
        except Exception as exc:  # noqa: BLE001 - tampilkan penyebab apa pun
            self._fail(f"{label} ({path})", f"{type(exc).__name__}: {exc}")
            return

        if response.status_code not in expected:
            self._fail(f"{label} ({path})", f"HTTP {response.status_code}")
            return

        body = response.content.decode("utf-8", "replace")
        missing = [text for text in must_contain if text not in body]
        if missing:
            self._fail(
                f"{label} ({path})",
                "teks tidak ditemukan: " + ", ".join(repr(text) for text in missing),
            )
            return

        self._ok(f"{label} ({path})")
