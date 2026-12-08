"""Pengujian alur pengiriman simulasi, termasuk Skenario 10 dan 11."""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from orders.models import Order, OrderItem, OrderStatus, PaymentRecord, QcResult
from products.models import Inventory, Product, Variety

from .models import Delivery, DeliveryStatus

User = get_user_model()


class DeliveryFlowTests(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username="petaniuji", password="password123", role="farmer"
        )
        self.buyer = User.objects.create_user(
            username="konsumenuji", password="password123", role="consumer"
        )
        variety, _ = Variety.objects.get_or_create(
            slug="sawi-putih", defaults={"name": "Sawi Putih"}
        )
        self.product = Product.objects.create(
            farmer=self.farmer, variety=variety, name="Sawi Segar", price=Decimal("25000")
        )
        Inventory.objects.create(product=self.product, quantity=10)

    def make_order(self, status=OrderStatus.QC_LOLOS.value, qc_result=QcResult.LOLOS.value):
        order = Order.objects.create(
            buyer=self.buyer,
            farmer=self.farmer,
            order_type="surplus",
            status=status,
            needed_by=timezone.localdate() + timedelta(days=10),
        )
        OrderItem.objects.create(
            order=order, product=self.product, quantity=2, unit_price=self.product.price,
            qc_result=qc_result,
        )
        PaymentRecord.objects.create(order=order)
        return order

    def test_prepare_requires_qc_pass(self):
        order = self.make_order(status=OrderStatus.DALAM_PRODUKSI.value, qc_result=QcResult.MENUNGGU.value)
        self.client.login(username="petaniuji", password="password123")
        response = self.client.post(reverse("deliveries:prepare", args=[order.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Delivery.objects.exists())
        self.assertEqual(Order.objects.get(pk=order.pk).status, OrderStatus.DALAM_PRODUKSI.value)

    def test_full_delivery_flow(self):
        """Skenario 10 dan 11: dikirim lalu diterima, status pesanan ikut berjalan."""
        order = self.make_order()
        self.client.login(username="petaniuji", password="password123")
        response = self.client.post(
            reverse("deliveries:prepare", args=[order.pk]),
            {"courier_name": "Kurir ABC", "tracking_number": "TRACK-001", "notes": "Simulasi"},
        )
        self.assertEqual(response.status_code, 302)
        delivery = Delivery.objects.get(order=order)
        self.assertEqual(delivery.status, DeliveryStatus.DISIAPKAN.value)
        self.assertEqual(Order.objects.get(pk=order.pk).status, OrderStatus.SIAP_DIKIRIM.value)

        response = self.client.post(
            reverse("deliveries:update_status", args=[delivery.pk]), {"action": "dikirim"}
        )
        self.assertEqual(response.status_code, 302)
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, DeliveryStatus.DIKIRIM.value)
        self.assertIsNotNone(delivery.sent_at)
        self.assertEqual(Order.objects.get(pk=order.pk).status, OrderStatus.DALAM_PENGIRIMAN.value)

        self.client.logout()
        self.client.login(username="konsumenuji", password="password123")
        response = self.client.post(
            reverse("deliveries:update_status", args=[delivery.pk]), {"action": "diterima"}
        )
        self.assertEqual(response.status_code, 302)
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, DeliveryStatus.DITERIMA.value)
        self.assertIsNotNone(delivery.received_at)
        self.assertEqual(Order.objects.get(pk=order.pk).status, OrderStatus.SELESAI.value)

    def test_prepare_starts_120_minute_sla(self):
        order = self.make_order()
        self.client.login(username="petaniuji", password="password123")
        self.client.post(
            reverse("deliveries:prepare", args=[order.pk]),
            {"courier_name": "Kurir SLA", "tracking_number": "TRACK-SLA", "notes": ""},
        )
        delivery = Delivery.objects.get(order=order)
        self.assertIsNotNone(delivery.sla_started_at)
        self.assertEqual(delivery.sla_minutes, 120)
        self.assertEqual(
            delivery.sla_deadline,
            delivery.sla_started_at + timedelta(minutes=120),
        )
        self.assertIn(delivery.sla_status_label, {"Berjalan", "Terlambat"})

    def test_tracking_shows_sla_countdown(self):
        delivery = self.make_delivery()
        self.client.login(username="petaniuji", password="password123")
        response = self.client.get(reverse("deliveries:track", args=[delivery.pk]))
        self.assertContains(response, "SLA pengiriman")
        self.assertContains(response, "120 menit")
        self.assertContains(response, "data-sla-countdown")

    def test_late_delivery_is_flagged(self):
        delivery = self.make_delivery()
        delivery.sla_started_at = timezone.now() - timedelta(hours=3)
        delivery.save(update_fields=["sla_started_at"])
        self.assertTrue(delivery.sla_is_late)
        self.assertEqual(delivery.sla_status_label, "Terlambat")

        self.client.login(username="petaniuji", password="password123")
        response = self.client.get(reverse("deliveries:detail", args=[delivery.pk]))
        self.assertContains(response, "Terlambat")
        self.assertNotContains(response, "Terlampaui")

    def test_delivery_list_search_and_status_filter(self):
        order = self.make_order()
        self.client.login(username="petaniuji", password="password123")
        self.client.post(
            reverse("deliveries:prepare", args=[order.pk]),
            {"courier_name": "Kurir ABC", "tracking_number": "", "notes": ""},
        )

        response = self.client.get(
            reverse("deliveries:list"), {"q": order.order_number}
        )
        self.assertContains(response, order.order_number)

        response = self.client.get(reverse("deliveries:list"), {"q": "tidak-ada"})
        self.assertNotContains(response, order.order_number)

        response = self.client.get(
            reverse("deliveries:list"), {"status": DeliveryStatus.DITERIMA.value}
        )
        self.assertNotContains(response, order.order_number)

    def test_buyer_cannot_prepare_delivery(self):
        order = self.make_order()
        self.client.login(username="konsumenuji", password="password123")
        response = self.client.post(reverse("deliveries:prepare", args=[order.pk]))
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Delivery.objects.exists())

    def test_repeated_action_does_not_break(self):
        order = self.make_order()
        self.client.login(username="petaniuji", password="password123")
        self.client.post(
            reverse("deliveries:prepare", args=[order.pk]),
            {"courier_name": "Kurir ABC", "tracking_number": "", "notes": ""},
        )
        delivery = Delivery.objects.get(order=order)
        self.client.post(
            reverse("deliveries:update_status", args=[delivery.pk]), {"action": "dikirim"}
        )
        response = self.client.post(
            reverse("deliveries:update_status", args=[delivery.pk]), {"action": "dikirim"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Delivery.objects.get(pk=delivery.pk).status, DeliveryStatus.DIKIRIM.value)
        self.assertEqual(Order.objects.get(pk=order.pk).status, OrderStatus.DALAM_PENGIRIMAN.value)

    def make_delivery(self):
        order = self.make_order()
        self.client.login(username="petaniuji", password="password123")
        self.client.post(
            reverse("deliveries:prepare", args=[order.pk]),
            {"courier_name": "Kurir Lacak", "tracking_number": "TRACK-LACAK", "notes": ""},
        )
        self.client.logout()
        return Delivery.objects.get(order=order)

    def test_track_visible_to_farmer_and_buyer(self):
        delivery = self.make_delivery()
        url = reverse("deliveries:track", args=[delivery.pk])
        for username in ("petaniuji", "konsumenuji"):
            self.client.login(username=username, password="password123")
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, username)
            self.assertContains(response, "Lacak Pengiriman")
            self.assertContains(response, "TRACK-LACAK")
            self.client.logout()

    def test_track_visible_to_qc_and_superuser(self):
        delivery = self.make_delivery()
        User.objects.create_user(username="qcuji", password="password123", role="qc")
        User.objects.create_superuser(username="adminuji", password="password123", email="a@example.com")
        url = reverse("deliveries:track", args=[delivery.pk])
        for username in ("qcuji", "adminuji"):
            self.client.login(username=username, password="password123")
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, username)
            self.client.logout()

    def test_track_denied_to_unrelated_user(self):
        delivery = self.make_delivery()
        User.objects.create_user(username="lainnya", password="password123", role="consumer")
        self.client.login(username="lainnya", password="password123")
        response = self.client.get(reverse("deliveries:track", args=[delivery.pk]))
        self.assertEqual(response.status_code, 403)

    def test_track_requires_login(self):
        delivery = self.make_delivery()
        response = self.client.get(reverse("deliveries:track", args=[delivery.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)

    def test_track_shows_eta_and_timeline(self):
        delivery = self.make_delivery()
        self.client.login(username="petaniuji", password="password123")
        response = self.client.get(reverse("deliveries:track", args=[delivery.pk]))
        self.assertContains(response, "Estimasi tiba")
        self.assertContains(response, "Perjalanan paket")
        self.assertContains(response, "Disiapkan")
        self.assertContains(response, "Dikirim")
        self.assertContains(response, "Diterima")

    def test_buyer_can_confirm_receipt(self):
        delivery = self.make_delivery()
        self.client.login(username="petaniuji", password="password123")
        self.client.post(
            reverse("deliveries:update_status", args=[delivery.pk]),
            {"action": "dikirim"},
        )
        self.client.logout()

        self.client.login(username="konsumenuji", password="password123")
        response = self.client.post(
            reverse("deliveries:update_status", args=[delivery.pk]),
            {"action": "diterima"},
        )
        self.assertEqual(response.status_code, 302)
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, DeliveryStatus.DITERIMA.value)
        self.assertIsNotNone(delivery.received_at)
        self.assertEqual(Order.objects.get(pk=delivery.order_id).status, OrderStatus.SELESAI.value)

    def test_buyer_cannot_mark_package_as_shipped(self):
        delivery = self.make_delivery()
        self.client.login(username="konsumenuji", password="password123")
        response = self.client.post(
            reverse("deliveries:update_status", args=[delivery.pk]),
            {"action": "dikirim"},
        )
        self.assertEqual(response.status_code, 302)
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, DeliveryStatus.DISIAPKAN.value)

    def test_unrelated_user_cannot_update_delivery_status(self):
        delivery = self.make_delivery()
        User.objects.create_user(
            username="lainnya", password="password123", role="consumer"
        )
        self.client.login(username="lainnya", password="password123")
        response = self.client.post(
            reverse("deliveries:update_status", args=[delivery.pk]),
            {"action": "diterima"},
        )
        self.assertEqual(response.status_code, 403)

    def make_courier_delivery(self, courier):
        order = self.make_order(status=OrderStatus.SIAP_DIKIRIM.value)
        return Delivery.objects.create(
            order=order,
            courier=courier,
            courier_name=courier.get_username(),
            status=DeliveryStatus.DISIAPKAN.value,
            sla_started_at=timezone.now(),
            sla_minutes=120,
            assigned_at=timezone.now(),
        )

    def test_assigned_courier_marks_shipped_and_buyer_confirms(self):
        courier = User.objects.create_user(
            username="kuriruji", password="password123", role="courier"
        )
        delivery = self.make_courier_delivery(courier)

        self.client.login(username="petaniuji", password="password123")
        self.client.post(
            reverse("deliveries:update_status", args=[delivery.pk]),
            {"action": "dikirim"},
        )
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, DeliveryStatus.DISIAPKAN.value)

        self.client.logout()
        self.client.login(username="kuriruji", password="password123")
        response = self.client.get(reverse("deliveries:detail", args=[delivery.pk]))
        self.assertContains(response, "Tandai sedang dikirim")
        self.client.post(
            reverse("deliveries:update_status", args=[delivery.pk]),
            {"action": "dikirim"},
        )
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, DeliveryStatus.DIKIRIM.value)
        self.assertEqual(
            Order.objects.get(pk=delivery.order_id).status,
            OrderStatus.DALAM_PENGIRIMAN.value,
        )

        self.client.logout()
        self.client.login(username="konsumenuji", password="password123")
        self.client.post(
            reverse("deliveries:update_status", args=[delivery.pk]),
            {"action": "diterima"},
        )
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, DeliveryStatus.DITERIMA.value)
        self.assertEqual(
            Order.objects.get(pk=delivery.order_id).status, OrderStatus.SELESAI.value
        )

    def test_other_courier_cannot_act_on_delivery(self):
        courier = User.objects.create_user(
            username="kuriruji", password="password123", role="courier"
        )
        other_courier = User.objects.create_user(
            username="kurirlain", password="password123", role="courier"
        )
        delivery = self.make_courier_delivery(courier)
        self.client.login(username=other_courier.username, password="password123")
        response = self.client.post(
            reverse("deliveries:update_status", args=[delivery.pk]),
            {"action": "dikirim"},
        )
        self.assertEqual(response.status_code, 403)

    def test_courier_list_only_shows_own_deliveries(self):
        courier = User.objects.create_user(
            username="kuriruji", password="password123", role="courier"
        )
        other_courier = User.objects.create_user(
            username="kurirlain", password="password123", role="courier"
        )
        own_delivery = self.make_courier_delivery(courier)
        other_delivery = self.make_courier_delivery(other_courier)

        self.client.login(username=courier.username, password="password123")
        response = self.client.get(reverse("deliveries:list"))
        self.assertContains(response, own_delivery.order.order_number)
        self.assertNotContains(response, other_delivery.order.order_number)
        self.assertContains(response, "Pengiriman Saya")
