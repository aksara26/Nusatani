"""Tes lifecycle insiden, hak akses, dan pengingat per peran."""

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import CustomUser
from accounts.roles import Role
from deliveries.models import Delivery, DeliveryStatus
from mentorship.models import Mentorship, MentorshipStatus
from orders.models import (
    Order,
    OrderItem,
    OrderStatus,
    OrderType,
    PaymentRecord,
    PaymentStatus,
    QcResult,
)
from products.models import Product, Variety
from quality_control.models import QcStatus, QualityInspection

from .models import IncidentCase, IncidentKind, IncidentStatus
from .services import active_incidents, sync_cases, visible_incidents


class IncidentTestCase(TestCase):
    def setUp(self):
        self.farmer = CustomUser.objects.create_user(
            username="petani", password="rahasia123", role=Role.FARMER.value
        )
        self.buyer = CustomUser.objects.create_user(
            username="horeka", password="rahasia123", role=Role.HORECA.value
        )
        self.other = CustomUser.objects.create_user(
            username="konsumen-lain", password="rahasia123", role=Role.CONSUMER.value
        )
        self.qc = CustomUser.objects.create_user(
            username="qc", password="rahasia123", role=Role.QC.value
        )
        self.mentor = CustomUser.objects.create_user(
            username="mentor", password="rahasia123", role=Role.MENTOR.value
        )
        self.bank = CustomUser.objects.create_user(
            username="bank", password="rahasia123", role=Role.BANK.value
        )
        variety, _ = Variety.objects.get_or_create(
            slug="selada", defaults={"name": "Selada"}
        )
        self.product = Product.objects.create(
            farmer=self.farmer,
            variety=variety,
            name="Selada Premium",
            price=Decimal("18000"),
        )
        self.counter = 0

    def make_order(
        self,
        *,
        status=OrderStatus.DALAM_PRODUKSI.value,
        order_type=OrderType.PREORDER.value,
        payment_status=PaymentStatus.BELUM_DIBAYAR.value,
        days_ago=2,
        needed_by=None,
    ):
        self.counter += 1
        order = Order.objects.create(
            order_number=f"NT-TEST-{self.counter:04d}",
            buyer=self.buyer,
            farmer=self.farmer,
            status=status,
            order_type=order_type,
            needed_by=needed_by,
        )
        OrderItem.objects.create(
            order=order,
            product=self.product,
            quantity=2,
            unit_price=self.product.price,
            qc_result=QcResult.MENUNGGU.value,
        )
        PaymentRecord.objects.create(
            order=order, status=payment_status, paid_amount=Decimal("0")
        )
        if days_ago:
            Order.objects.filter(pk=order.pk).update(
                created_at=timezone.now() - timedelta(days=days_ago)
            )
        order.refresh_from_db()
        return order

    SOURCE_PREFIX = {
        IncidentKind.BUYER_DP_UNPAID.value: "buyer-dp-unpaid",
        IncidentKind.FARMER_QC_REJECTED.value: "farmer-qc-rejected",
        IncidentKind.FARMER_OVERDUE.value: "farmer-overdue",
        IncidentKind.COURIER_LATE.value: "delivery-late",
        IncidentKind.QC_PENDING.value: "qc-pending",
        IncidentKind.BANK_PENDING.value: "bank-pending",
        IncidentKind.MENTOR_MISSED.value: "mentor-missed",
    }

    def case_for(self, order, kind):
        prefix = self.SOURCE_PREFIX[kind]
        identifier = order.delivery.pk if kind == IncidentKind.COURIER_LATE.value else order.pk
        return IncidentCase.objects.get(source_key=f"{prefix}:{identifier}")

    def test_buyer_dp_unpaid_flow_until_resolved(self):
        order = self.make_order()

        created = sync_cases(self.buyer)
        self.assertEqual(created, 1)
        case = self.case_for(order, IncidentKind.BUYER_DP_UNPAID.value)
        self.assertEqual(case.status, IncidentStatus.OPEN.value)
        self.assertEqual(case.offender_user, self.buyer)
        self.assertEqual(case.victim_user, self.farmer)
        self.assertEqual(case.amount, order.dp_amount)

        # Pengingat juga terlihat oleh petani sebagai pihak yang dirugikan.
        self.assertIn(case, active_incidents(self.farmer))

        self.client.force_login(self.buyer)
        response = self.client.post(reverse("incidents:claim", args=[case.pk]))
        self.assertRedirects(response, reverse("incidents:list"))
        case.refresh_from_db()
        order.payment.refresh_from_db()
        self.assertEqual(case.status, IncidentStatus.WAITING.value)
        self.assertEqual(
            order.payment.status, PaymentStatus.MENUNGGU_KONFIRMASI.value
        )
        self.assertEqual(order.payment.paid_amount, order.payment_amount)

        self.client.force_login(self.farmer)
        response = self.client.post(reverse("incidents:confirm", args=[case.pk]))
        self.assertRedirects(response, reverse("incidents:list"))
        case.refresh_from_db()
        order.payment.refresh_from_db()
        self.assertEqual(case.status, IncidentStatus.RESOLVED.value)
        self.assertEqual(case.confirmed_by, self.farmer)
        self.assertEqual(order.payment.status, PaymentStatus.DP_TERCATAT.value)
        self.assertEqual(order.payment.paid_amount, order.dp_amount)
        self.assertNotIn(case, active_incidents(self.farmer))

    def test_reject_reopens_incident_and_payment(self):
        order = self.make_order()
        sync_cases(self.buyer)
        case = self.case_for(order, IncidentKind.BUYER_DP_UNPAID.value)

        self.client.force_login(self.buyer)
        self.client.post(reverse("incidents:claim", args=[case.pk]))
        self.client.force_login(self.farmer)
        response = self.client.post(
            reverse("incidents:reject", args=[case.pk]),
            {"reason": "Bukti transfer belum sesuai."},
        )
        self.assertRedirects(response, reverse("incidents:list"))
        case.refresh_from_db()
        order.payment.refresh_from_db()
        self.assertEqual(case.status, IncidentStatus.OPEN.value)
        self.assertEqual(case.note, "Bukti transfer belum sesuai.")
        self.assertEqual(order.payment.status, PaymentStatus.BELUM_DIBAYAR.value)
        self.assertEqual(order.payment.paid_amount, Decimal("0"))

    def test_unrelated_user_cannot_act_and_victim_cannot_claim(self):
        order = self.make_order()
        sync_cases(self.buyer)
        case = self.case_for(order, IncidentKind.BUYER_DP_UNPAID.value)

        self.client.force_login(self.other)
        response = self.client.post(reverse("incidents:confirm", args=[case.pk]))
        self.assertEqual(response.status_code, 404)

        self.client.force_login(self.farmer)
        response = self.client.post(reverse("incidents:claim", args=[case.pk]))
        self.assertEqual(response.status_code, 403)

        self.client.force_login(self.buyer)
        response = self.client.post(reverse("incidents:confirm", args=[case.pk]))
        self.assertEqual(response.status_code, 403)

    def test_courier_late_waits_for_buyer_confirmation(self):
        order = self.make_order(
            status=OrderStatus.SIAP_DIKIRIM.value,
            order_type=OrderType.SURPLUS.value,
            payment_status=PaymentStatus.LUNAS.value,
        )
        Delivery.objects.create(
            order=order,
            courier_name="Kurir Andi",
            status=DeliveryStatus.DISIAPKAN.value,
            sla_started_at=timezone.now() - timedelta(hours=3),
            sla_minutes=60,
        )

        sync_cases(self.buyer)
        case = self.case_for(order, IncidentKind.COURIER_LATE.value)
        self.assertEqual(case.status, IncidentStatus.WAITING.value)
        self.assertIsNone(case.offender_user)
        self.assertEqual(case.offender_role, "courier")
        self.assertEqual(case.victim_user, self.buyer)
        self.assertIn("Garansi ganti baru", case.consequence)

        self.client.force_login(self.buyer)
        response = self.client.post(reverse("incidents:confirm", args=[case.pk]))
        self.assertRedirects(response, reverse("incidents:list"))
        case.refresh_from_db()
        self.assertEqual(case.status, IncidentStatus.RESOLVED.value)

    def test_courier_late_belongs_to_courier_account_then_buyer_confirms(self):
        courier = CustomUser.objects.create_user(
            username="kurir", password="rahasia123", role=Role.COURIER.value
        )
        order = self.make_order(
            status=OrderStatus.SIAP_DIKIRIM.value,
            order_type=OrderType.SURPLUS.value,
            payment_status=PaymentStatus.LUNAS.value,
        )
        Delivery.objects.create(
            order=order,
            courier=courier,
            courier_name="kurir",
            status=DeliveryStatus.DISIAPKAN.value,
            sla_started_at=timezone.now() - timedelta(hours=3),
            sla_minutes=60,
        )

        sync_cases(courier)
        case = self.case_for(order, IncidentKind.COURIER_LATE.value)
        self.assertEqual(case.status, IncidentStatus.OPEN.value)
        self.assertEqual(case.offender_user, courier)
        self.assertEqual(case.victim_user, self.buyer)
        self.assertIn(case, active_incidents(courier))
        self.assertIn(case, active_incidents(self.buyer))

        self.client.force_login(courier)
        response = self.client.post(reverse("incidents:claim", args=[case.pk]))
        self.assertRedirects(response, reverse("incidents:list"))
        case.refresh_from_db()
        self.assertEqual(case.status, IncidentStatus.WAITING.value)

        self.client.force_login(self.buyer)
        response = self.client.post(reverse("incidents:confirm", args=[case.pk]))
        self.assertRedirects(response, reverse("incidents:list"))
        case.refresh_from_db()
        self.assertEqual(case.status, IncidentStatus.RESOLVED.value)
        self.assertEqual(case.confirmed_by, self.buyer)

    def test_qc_rejected_visible_to_farmer_and_buyer(self):
        order = self.make_order(status=OrderStatus.QC_DITOLAK.value)

        sync_cases(self.farmer)
        case = self.case_for(order, IncidentKind.FARMER_QC_REJECTED.value)
        self.assertEqual(case.offender_user, self.farmer)
        self.assertEqual(case.victim_user, self.buyer)
        self.assertIn(case, visible_incidents(self.buyer))

    def test_qc_pending_and_bank_pending_belong_to_roles(self):
        order = self.make_order(status=OrderStatus.MENUNGGU_QC.value)
        inspection = QualityInspection.objects.create(
            order_item=order.items.first(),
            inspector=self.qc,
            result=QcStatus.MENUNGGU.value,
        )
        QualityInspection.objects.filter(pk=inspection.pk).update(
            created_at=timezone.now() - timedelta(days=2)
        )

        from bankku.models import FinancingApplication

        application = FinancingApplication.objects.create(
            farmer=self.farmer,
            requested_amount=Decimal("750000"),
            purpose="Starter kit",
        )
        FinancingApplication.objects.filter(pk=application.pk).update(
            created_at=timezone.now() - timedelta(days=5)
        )

        sync_cases(self.qc)
        qc_case = IncidentCase.objects.get(source_key=f"qc-pending:{inspection.pk}")
        self.assertEqual(qc_case.offender_user, self.qc)
        self.assertEqual(qc_case.victim_user, self.farmer)
        self.assertIn(qc_case, active_incidents(self.qc))

        sync_cases(self.bank)
        bank_case = IncidentCase.objects.get(
            source_key=f"bank-pending:{application.pk}"
        )
        self.assertEqual(bank_case.offender_role, Role.BANK.value)
        self.assertEqual(bank_case.victim_user, self.farmer)
        self.assertIn(bank_case, active_incidents(self.bank))

    def test_mentor_missed_incident(self):
        mentorship = Mentorship.objects.create(
            farmer=self.farmer,
            mentor=self.mentor,
            topic="Evaluasi hara",
            scheduled_at=timezone.now() - timedelta(days=1),
            status=MentorshipStatus.DIJADWALKAN.value,
        )
        sync_cases(self.mentor)
        case = IncidentCase.objects.get(source_key=f"mentor-missed:{mentorship.pk}")
        self.assertEqual(case.offender_user, self.mentor)
        self.assertEqual(case.victim_user, self.farmer)

        self.client.force_login(self.mentor)
        response = self.client.post(reverse("incidents:claim", args=[case.pk]))
        self.assertRedirects(response, reverse("incidents:list"))
        case.refresh_from_db()
        self.assertEqual(case.status, IncidentStatus.WAITING.value)

    def test_dashboard_and_history_page_show_reminders(self):
        order = self.make_order(status=OrderStatus.QC_DITOLAK.value)
        sync_cases(self.farmer)

        self.client.force_login(self.farmer)
        response = self.client.get(reverse("accounts:dashboard"))
        self.assertContains(response, "Pengingat")
        self.assertContains(response, "Produk ditolak QC")

        response = self.client.get(reverse("incidents:list"))
        self.assertContains(response, "Riwayat Insiden")
        self.assertContains(response, order.order_number)
        self.assertContains(response, "Konsekuensi")

        response = self.client.get(reverse("incidents:list"), {"status": "menunggu"})
        self.assertNotContains(response, "Produk ditolak QC")

    def test_admin_does_not_see_incident_reminders(self):
        admin = CustomUser.objects.create_user(
            username="admin-demo",
            password="rahasia123",
            role=Role.ADMIN.value,
            is_staff=True,
            is_superuser=True,
        )
        order = self.make_order(status=OrderStatus.QC_DITOLAK.value)
        sync_cases(self.farmer)

        case = self.case_for(order, IncidentKind.FARMER_QC_REJECTED.value)
        self.assertNotIn(case, visible_incidents(admin))
        self.client.force_login(admin)
        response = self.client.get(reverse("incidents:list"))
        self.assertNotContains(response, case.title)
