"""Isi data demo lintas peran agar dashboard dan alur bisa dicek langsung."""

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from accounts.models import CustomUser
from assets.models import Asset, AssetCategory, AssetCondition, FinancingScheme
from bankku.models import (
    FarmerPerformance,
    FinancingApplication,
    FinancingApplicationStatus,
    FinancingAssessment,
)
from deliveries.models import Delivery, DeliveryStatus
from mentorship.models import Mentorship, MentorshipActivity, MentorshipStatus
from orders.models import (
    Order,
    OrderItem,
    OrderMessage,
    OrderStatus,
    OrderType,
    PaymentRecord,
    PaymentStatus,
    QcResult,
)
from products.models import Inventory, Product, Variety
from quality_control.models import QcStatus, QualityInspection

DEMO_ORDERS = (
    "NT-DEMO-0001",
    "NT-DEMO-0002",
    "NT-DEMO-0003",
    "NT-DEMO-0004",
    "NT-DEMO-0005",
    "NT-DEMO-0006",
    "NT-DEMO-0007",
)


class Command(BaseCommand):
    help = (
        "Buat produk, pesanan, QC, pengiriman, aset, dan pendampingan contoh. "
        "Aman dijalankan berulang kali karena data demo memakai penanda tetap."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--force",
            action="store_true",
            help="Izinkan seed saat DEBUG=False (khusus staging/uji).",
        )

    def handle(self, *args, **options):
        if not getattr(settings, "DEMO_SEED_ALLOWED", False) and not options["force"]:
            raise CommandError(
                "Seed data demo diblokir karena DEBUG=False. Jalankan di lingkungan "
                "pengembangan, set DEMO_SEED_ALLOWED=True, atau tambahkan --force "
                "hanya untuk staging/uji."
            )
        try:
            petani = CustomUser.objects.get(username="petani1")
            horeca = CustomUser.objects.get(username="horeca1")
            konsumen = CustomUser.objects.get(username="konsumen1")
            qc = CustomUser.objects.get(username="qc1")
            mentor = CustomUser.objects.get(username="mentor1")
            bank = CustomUser.objects.get(username="bank1")
            kurir = CustomUser.objects.get(username="kurir1")
        except CustomUser.DoesNotExist as exc:
            raise CommandError(
                "Akun demo belum lengkap. Jalankan `python manage.py seed_demo_users` dulu."
            ) from exc

        with transaction.atomic():
            products = self._seed_products(petani)
            self._seed_orders(petani, horeca, konsumen, kurir, products)
            assets = self._seed_assets(petani)
            self._seed_financing_application(petani, assets)
            self._seed_mentorship(petani, mentor)
            self._seed_performance(petani)
            self._seed_incidents(petani, horeca, konsumen, qc, mentor, bank, kurir)

        self.stdout.write(
            self.style.SUCCESS(
                "Data demo siap: 4 produk, 7 pesanan, QC, pengiriman, 4 aset, "
                "1 pengajuan pembiayaan, 3 pendampingan, indikator performa petani1, "
                "dan pengingat insiden untuk semua peran."
            )
        )

    def _variety(self, name):
        variety, _ = Variety.objects.get_or_create(
            name=name, defaults={"slug": slugify(name)}
        )
        return variety

    def _seed_products(self, petani):
        specs = [
            ("Selada Microgreen Premium", "Selada", 18000, 40, False),
            ("Sawi Putih Segar", "Sawi Putih", 15000, 25, False),
            ("Brokoli Microgreen", "Brokoli", 22000, 12, False),
            ("Daun Katuk Surplus", "Daun Katuk", 12000, 8, True),
        ]
        products = {}
        for name, variety_name, price, stock, is_surplus in specs:
            product, _ = Product.objects.update_or_create(
                farmer=petani,
                name=name,
                defaults={
                    "variety": self._variety(variety_name),
                    "price": price,
                    "description": (
                        "Microgreens segar dari kebun dataran tinggi Nusantara."
                        if not is_surplus
                        else "Produk surplus hari ini sesuai stok panen terbaru."
                    ),
                    "is_surplus": is_surplus,
                    "is_active": True,
                },
            )
            Inventory.objects.update_or_create(
                product=product, defaults={"quantity": stock}
            )
            products[name] = product
        return products

    def _make_order(
        self,
        number,
        buyer,
        farmer,
        status,
        order_type,
        items,
        payment_status,
        paid_amount,
        delivery_status=None,
        days_ago=0,
        needed_by=None,
        notes="",
        courier=None,
    ):
        now = timezone.now()
        Order.objects.filter(order_number=number).delete()
        order = Order.objects.create(
            order_number=number,
            buyer=buyer,
            farmer=farmer,
            status=status,
            order_type=order_type,
            needed_by=needed_by,
            notes=notes,
        )
        for product, quantity, qc_result in items:
            item = OrderItem.objects.create(
                order=order,
                product=product,
                quantity=quantity,
                unit_price=product.price,
                qc_result=qc_result,
            )
            qc_user = CustomUser.objects.get(username="qc1")
            if qc_result == QcResult.LOLOS.value:
                QualityInspection.objects.create(
                    order_item=item,
                    inspector=qc_user,
                    visual_ok=True,
                    cleanliness_ok=True,
                    freshness_ok=True,
                    weight_ok=True,
                    notes="Sesuai standar pengiriman.",
                    result=QcStatus.LOLOS.value,
                    inspected_at=now,
                )
            elif qc_result == QcResult.DITOLAK.value:
                QualityInspection.objects.create(
                    order_item=item,
                    inspector=qc_user,
                    visual_ok=False,
                    cleanliness_ok=False,
                    freshness_ok=True,
                    weight_ok=True,
                    notes="Warna daun tidak konsisten; perlu produksi ulang.",
                    result=QcStatus.DITOLAK.value,
                    inspected_at=now,
                )
            elif status == OrderStatus.MENUNGGU_QC.value:
                inspection = QualityInspection.objects.create(
                    order_item=item,
                    inspector=qc_user,
                    notes="Menunggu pemeriksaan petugas QC.",
                )
                if days_ago:
                    QualityInspection.objects.filter(pk=inspection.pk).update(
                        created_at=now - timedelta(days=days_ago, hours=2)
                    )

        PaymentRecord.objects.create(
            order=order, status=payment_status, paid_amount=paid_amount
        )

        if delivery_status:
            if delivery_status == DeliveryStatus.DITERIMA.value:
                sent_at = now - timedelta(hours=3)
                received_at = now - timedelta(hours=1)
                sla_started_at = sent_at
            elif delivery_status == DeliveryStatus.DIKIRIM.value:
                sent_at = now - timedelta(minutes=45)
                received_at = None
                sla_started_at = sent_at - timedelta(minutes=10)
            else:
                sent_at = None
                received_at = None
                # Sengaja melewati SLA agar skenario keterlambatan terlihat.
                sla_started_at = now - timedelta(hours=3)
            Delivery.objects.create(
                order=order,
                courier=courier,
                courier_name=(
                    (courier.get_full_name() or courier.get_username())
                    if courier is not None
                    else "Kurir Simulasi"
                ),
                status=delivery_status,
                tracking_number=f"TRK-{number[-4:]}",
                sent_at=sent_at,
                received_at=received_at,
                sla_started_at=sla_started_at,
                sla_minutes=120,
                assigned_at=now if courier is not None else None,
                notes="Pengiriman simulasi NusaTani.",
            )

        Order.objects.filter(pk=order.pk).update(
            created_at=timezone.now() - timedelta(days=days_ago)
        )
        return order

    def _seed_orders(self, petani, horeca, konsumen, kurir, products):
        selada = products["Selada Microgreen Premium"]
        sawi = products["Sawi Putih Segar"]
        brokoli = products["Brokoli Microgreen"]
        surplus = products["Daun Katuk Surplus"]
        today = timezone.localdate()

        self._make_order(
            "NT-DEMO-0001",
            horeca,
            petani,
            OrderStatus.SELESAI.value,
            OrderType.PREORDER.value,
            [(selada, 10, QcResult.LOLOS.value), (sawi, 5, QcResult.LOLOS.value)],
            PaymentStatus.LUNAS.value,
            255000,
            delivery_status=DeliveryStatus.DITERIMA.value,
            days_ago=12,
            needed_by=today - timedelta(days=9),
            notes="Pesanan rutin mingguan HOREKA.",
            courier=kurir,
        )
        order_0002 = self._make_order(
            "NT-DEMO-0002",
            konsumen,
            petani,
            OrderStatus.MENUNGGU_KONFIRMASI.value,
            OrderType.SURPLUS.value,
            [(surplus, 2, QcResult.MENUNGGU.value)],
            PaymentStatus.BELUM_DIBAYAR.value,
            0,
            days_ago=1,
            notes="Ambil produk surplus sore ini.",
        )
        OrderMessage.objects.create(
            order=order_0002,
            sender=konsumen,
            body="Halo, apakah produk surplus masih bisa diambil sore ini?",
        )
        OrderMessage.objects.create(
            order=order_0002,
            sender=petani,
            body="Bisa. Stok masih tersedia dan akan disiapkan setelah pesanan dikonfirmasi.",
        )
        order_0003 = self._make_order(
            "NT-DEMO-0003",
            horeca,
            petani,
            OrderStatus.DALAM_PRODUKSI.value,
            OrderType.PREORDER.value,
            [(brokoli, 6, QcResult.MENUNGGU.value)],
            PaymentStatus.DP_TERCATAT.value,
            66000,
            days_ago=5,
            needed_by=today + timedelta(days=4),
            notes="Pre-order untuk menu akhir pekan.",
        )
        OrderMessage.objects.create(
            order=order_0003,
            sender=horeca,
            body="Apakah pre-order ini bisa dikirim lebih awal dari jadwal?",
        )
        OrderMessage.objects.create(
            order=order_0003,
            sender=petani,
            body="Bisa, saya kabari lagi setelah produk lolos QC.",
        )
        self._make_order(
            "NT-DEMO-0004",
            horeca,
            petani,
            OrderStatus.MENUNGGU_QC.value,
            OrderType.PREORDER.value,
            [(selada, 4, QcResult.MENUNGGU.value)],
            PaymentStatus.BELUM_DIBAYAR.value,
            0,
            days_ago=2,
            needed_by=today + timedelta(days=2),
            notes="Menunggu pemeriksaan kualitas.",
        )
        self._make_order(
            "NT-DEMO-0005",
            konsumen,
            petani,
            OrderStatus.SIAP_DIKIRIM.value,
            OrderType.SURPLUS.value,
            [(sawi, 3, QcResult.LOLOS.value)],
            PaymentStatus.LUNAS.value,
            45000,
            delivery_status=DeliveryStatus.DISIAPKAN.value,
            days_ago=3,
            notes="Sudah lolos QC, menunggu kurir simulasi.",
            courier=kurir,
        )
        self._make_order(
            "NT-DEMO-0006",
            horeca,
            petani,
            OrderStatus.QC_DITOLAK.value,
            OrderType.PREORDER.value,
            [(sawi, 2, QcResult.DITOLAK.value)],
            PaymentStatus.DP_TERCATAT.value,
            15000,
            days_ago=4,
            needed_by=today - timedelta(days=1),
            notes="Ditolak QC; petani perlu mengganti produk.",
        )
        self._make_order(
            "NT-DEMO-0007",
            horeca,
            petani,
            OrderStatus.MENUNGGU_KONFIRMASI.value,
            OrderType.PREORDER.value,
            [(selada, 3, QcResult.MENUNGGU.value)],
            PaymentStatus.BELUM_DIBAYAR.value,
            0,
            days_ago=0,
            needed_by=today + timedelta(days=10),
            notes="Contoh pre-order yang bisa dibatalkan untuk mengisi Sisaku konsumen.",
        )

    def _seed_assets(self, petani):
        specs = [
            ("Rak budidaya 3 tingkat", AssetCategory.RAK.value, 3, "unit", AssetCondition.BAIK.value, FinancingScheme.MILIK_SENDIRI.value, None),
            ("Tray tanam 40x30", AssetCategory.TRAY.value, 24, "tray", AssetCondition.BAIK.value, FinancingScheme.STARTER_KIT.value, 750000),
            ("Lampu LED grow light", AssetCategory.LAMPU.value, 4, "unit", AssetCondition.CUKUP.value, FinancingScheme.IJARAH.value, 510000),
            ("Gunting panen", AssetCategory.PANEN.value, 2, "unit", AssetCondition.BAIK.value, FinancingScheme.MILIK_SENDIRI.value, None),
        ]
        assets = {}
        for name, category, quantity, unit, condition, scheme, estimated_cost in specs:
            asset, _ = Asset.objects.update_or_create(
                owner=petani,
                name=name,
                defaults={
                    "category": category,
                    "quantity": quantity,
                    "unit": unit,
                    "condition": condition,
                    "financing_scheme": scheme,
                    "estimated_cost": estimated_cost,
                    "ijarah_duration_months": 6 if scheme == FinancingScheme.IJARAH.value else None,
                    "ijarah_monthly_payment": 85000 if scheme == FinancingScheme.IJARAH.value else None,
                },
            )
            assets[name] = asset
        return assets

    def _seed_financing_application(self, petani, assets):
        starter = assets["Tray tanam 40x30"]
        application, _ = FinancingApplication.objects.update_or_create(
            asset=starter,
            defaults={
                "farmer": petani,
                "requested_amount": starter.estimated_cost or 0,
                "purpose": "Pengajuan starter kit indoor farming (simulasi).",
                "status": FinancingApplicationStatus.DIAJUKAN.value,
                "decision_note": "",
                "decided_by": None,
                "decided_at": None,
            },
        )
        # Backdate agar pengingat "keputusan menggantung" muncul saat demo.
        FinancingApplication.objects.filter(pk=application.pk).update(
            created_at=timezone.now() - timedelta(days=5)
        )

    def _seed_mentorship(self, petani, mentor):
        active, _ = Mentorship.objects.update_or_create(
            farmer=petani,
            mentor=mentor,
            topic="Pengaturan cahaya dan kelembapan",
            defaults={
                "description": "Evaluasi kondisi rak dan jadwal penyiraman.",
                "scheduled_at": timezone.now() + timedelta(days=2, hours=9),
                "status": MentorshipStatus.DIJADWALKAN.value,
            },
        )
        MentorshipActivity.objects.update_or_create(
            mentorship=active,
            description="Pengecekan awal media tanam dan intensitas lampu.",
            defaults={
                "author": mentor,
                "evaluation": "Media tanam perlu ditambah perlite.",
                "activity_date": timezone.now() - timedelta(days=1, hours=3),
            },
        )
        MentorshipActivity.objects.update_or_create(
            mentorship=active,
            description="Baik Mentor, saya tambahkan perlite minggu ini. Setelah itu saya ukur kelembapan lagi.",
            defaults={
                "author": petani,
                "evaluation": "",
                "activity_date": timezone.now() - timedelta(hours=20),
            },
        )
        MentorshipActivity.objects.update_or_create(
            mentorship=active,
            description="Bagus. Kirim foto rak setelah perlite ditambahkan, saya cek jarak lampunya.",
            defaults={
                "author": mentor,
                "evaluation": "",
                "activity_date": timezone.now() - timedelta(hours=18),
            },
        )
        MentorshipActivity.objects.update_or_create(
            mentorship=active,
            description="Siap Mentor, sore ini saya kirim. Terima kasih.",
            defaults={
                "author": petani,
                "evaluation": "",
                "activity_date": timezone.now() - timedelta(hours=16),
            },
        )

        completed, _ = Mentorship.objects.update_or_create(
            farmer=petani,
            mentor=mentor,
            topic="Panen dan pengemasan",
            defaults={
                "description": "Standar panen, sortir, dan pengemasan produk.",
                "scheduled_at": timezone.now() - timedelta(days=3),
                "status": MentorshipStatus.SELESAI.value,
                "evaluation": "Pemilik usaha siap melakukan panen mandiri.",
            },
        )
        MentorshipActivity.objects.update_or_create(
            mentorship=completed,
            description="Praktik panen dan penimbangan produk.",
            defaults={
                "author": mentor,
                "evaluation": "Hasil panen konsisten, pengemasan rapi.",
            },
        )

        missed, _ = Mentorship.objects.update_or_create(
            farmer=petani,
            mentor=mentor,
            topic="Evaluasi serapan hara",
            defaults={
                "description": "Sesi tindak lanjut hasil panen pekan lalu.",
                "scheduled_at": timezone.now() - timedelta(days=2),
                "status": MentorshipStatus.DIJADWALKAN.value,
            },
        )
        MentorshipActivity.objects.update_or_create(
            mentorship=missed,
            description="Sesi belum terlaksana; mentor perlu menjadwalkan ulang.",
            defaults={"author": mentor, "evaluation": ""},
        )

        requested, _ = Mentorship.objects.update_or_create(
            farmer=petani,
            mentor=mentor,
            topic="Konsultasi bercak putih pada microgreens",
            defaults={
                "description": (
                    "Sejak dua hari terakhir muncul bercak putih di daun sawi. "
                    "Saya ingin konsultasi penanganan dan pengaturan kelembapan."
                ),
                "scheduled_at": timezone.now() + timedelta(days=3, hours=10),
                "status": MentorshipStatus.DIAJUKAN.value,
                "evaluation": "",
            },
        )
        MentorshipActivity.objects.update_or_create(
            mentorship=requested,
            description=(
                "Halo Mentor, saya ingin mengajukan konsultasi soal bercak putih "
                "pada sawi. Apakah bisa minggu ini?"
            ),
            defaults={
                "author": petani,
                "evaluation": "",
                "activity_date": timezone.now() - timedelta(hours=6),
            },
        )
        MentorshipActivity.objects.update_or_create(
            mentorship=requested,
            description="Halo, pengajuanmu sudah saya terima. Saya cek jadwal dulu, ya.",
            defaults={
                "author": mentor,
                "evaluation": "",
                "activity_date": timezone.now() - timedelta(hours=4),
            },
        )

    def _seed_performance(self, petani):
        performance, _ = FarmerPerformance.objects.get_or_create(farmer=petani)
        performance.recalculate()
        assessment, _ = FinancingAssessment.objects.get_or_create(performance=performance)
        assessment.recalculate()

    def _seed_incidents(self, petani, horeca, konsumen, qc, mentor, bank, kurir):
        """Simpan pengingat insiden untuk semua peran demo."""
        from incidents.services import sync_cases

        for account in (petani, horeca, konsumen, qc, mentor, bank, kurir):
            sync_cases(account)
