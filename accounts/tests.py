"""Verifikasi alur login dan dashboard untuk seluruh akun demo NusaTani."""

from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from assets.models import Asset
from bankku.models import (
    FarmerPerformance,
    FinancingApplication,
    FinancingAssessment,
)
from incidents.models import IncidentCase
from mentorship.models import Mentorship, MentorshipActivity
from orders.models import (
    Order,
    OrderItem,
    OrderType,
    PaymentRecord,
    SurplusListing,
)
from products.models import Product, Variety

from .roles import ROLE_DASHBOARDS

User = get_user_model()

DEMO_ACCOUNTS = [
    ("admin", "admin", True),
    ("petani1", "farmer", False),
    ("horeca1", "horeca", False),
    ("konsumen1", "consumer", False),
    ("qc1", "qc", False),
    ("mentor1", "mentor", False),
    ("bank1", "bank", False),
    ("kurir1", "courier", False),
]

# Penanda bahwa dashboard benar-benar berbeda per peran, bukan template generik.
DASHBOARD_MARKERS = {
    "admin": "Pengguna",
    "farmer": "Produk aktif",
    "horeca": "Buat pre-order",
    "consumer": "Total pesanan",
    "qc": "Antrean QC",
    "mentor": "Petani dibimbing",
    "bank": "Rata-rata skor",
    "courier": "Pengiriman aktif",
}


class DemoLoginTests(TestCase):
    def test_all_demo_accounts_can_login_and_open_own_dashboard(self):
        call_command("seed_demo_users", verbosity=0)

        for username, role, _is_admin in DEMO_ACCOUNTS:
            with self.subTest(username=username):
                self.client.logout()
                response = self.client.post(
                    reverse("accounts:login"),
                    {"username": username, "password": "password123"},
                )
                self.assertEqual(response.status_code, 302, msg=f"login gagal untuk {username}")
                self.assertEqual(response.url, reverse("accounts:dashboard"))

                dashboard = self.client.get(reverse("accounts:dashboard"))
                self.assertEqual(dashboard.status_code, 200)
                self.assertContains(dashboard, ROLE_DASHBOARDS[role]["label"])
                self.assertContains(dashboard, DASHBOARD_MARKERS[role])

    def test_seed_command_repairs_existing_account_with_bad_password(self):
        broken, _ = User.objects.update_or_create(
            username="petani1", defaults={"role": "farmer"}
        )
        broken.password = "plaintext-tanpa-hash"
        broken.save(update_fields=["password"])
        self.assertFalse(broken.check_password("password123"))

        call_command("seed_demo_users", verbosity=0)
        broken.refresh_from_db()
        self.assertTrue(broken.check_password("password123"))

        self.client.logout()
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "petani1", "password": "password123"},
        )
        self.assertRedirects(response, reverse("accounts:dashboard"))

    def test_seed_demo_data_is_idempotent_and_fills_each_area(self):
        call_command("seed_demo_users", verbosity=0)
        call_command("seed_demo_data", verbosity=0)
        call_command("seed_demo_data", verbosity=0)

        self.assertEqual(
            Product.objects.filter(farmer__username="petani1").count(), 4
        )
        self.assertEqual(
            Order.objects.filter(order_number__startswith="NT-DEMO").count(), 7
        )
        self.assertEqual(Asset.objects.filter(owner__username="petani1").count(), 4)
        self.assertEqual(
            Mentorship.objects.filter(mentor__username="mentor1").count(), 4
        )
        self.assertTrue(
            Mentorship.objects.filter(
                mentor__username="mentor1", farmer__username="petani1", status="diajukan"
            ).exists()
        )
        self.assertTrue(
            FarmerPerformance.objects.filter(farmer__username="petani1").exists()
        )
        self.assertTrue(
            FinancingAssessment.objects.filter(
                performance__farmer__username="petani1"
            ).exists()
        )
        self.assertEqual(
            FinancingApplication.objects.filter(
                farmer__username="petani1", status="diajukan"
            ).count(),
            1,
        )

    def test_guide_links_to_real_registration_not_demo_credentials(self):
        guide = self.client.get(reverse("accounts:guide"))
        self.assertEqual(guide.status_code, 200)
        self.assertContains(guide, 'data-role="farmer"')
        self.assertContains(guide, 'data-register-url="/accounts/daftar/?role=farmer"')
        self.assertContains(guide, "Lanjut ke pendaftaran")
        self.assertNotContains(guide, "password123")
        self.assertNotContains(guide, "Akun demo")

    def test_registration_creates_account_then_login_works(self):
        response = self.client.post(
            reverse("accounts:register"),
            {
                "username": "petanibaru",
                "email": "petanibaru@example.com",
                "first_name": "Sari",
                "last_name": "Utami",
                "role": "farmer",
                "password1": "password123",
                "password2": "password123",
            },
        )
        self.assertRedirects(response, reverse("accounts:login"))

        user = User.objects.get(username="petanibaru")
        self.assertEqual(user.role, "farmer")
        self.assertTrue(user.check_password("password123"))

        login = self.client.post(
            reverse("accounts:login"),
            {"username": "petanibaru", "password": "password123"},
        )
        self.assertRedirects(login, reverse("accounts:dashboard"))

    def test_registration_rejects_internal_roles_and_weak_password(self):
        response = self.client.post(
            reverse("accounts:register"),
            {
                "username": "qcbaru",
                "email": "qcbaru@example.com",
                "role": "qc",
                "password1": "pendek",
                "password2": "pendek",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="qcbaru").exists())
        self.assertContains(response, "Password minimal 8 karakter")

    def test_registration_form_prefills_role_from_guide(self):
        response = self.client.get(reverse("accounts:register"), {"role": "horeca"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="horeca" selected')
        self.assertContains(response, "Nama usaha HOREKA")
        self.assertContains(response, "Email usaha")
        self.assertContains(response, 'href="/accounts/login/?role=horeca"')

    def test_registration_fields_and_guidance_match_selected_role(self):
        farmer = self.client.get(reverse("accounts:register"), {"role": "farmer"})
        self.assertContains(farmer, "Nama usaha / kelompok tani")
        self.assertContains(farmer, "Alamat atau daerah lahan belum diminta")

        consumer = self.client.get(reverse("accounts:register"), {"role": "consumer"})
        self.assertContains(consumer, "Email pembeli")
        self.assertContains(consumer, "alamat rumah tidak diminta")

    def test_wrong_password_is_rejected(self):
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "petani1", "password": "salah"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Username atau password salah")
        self.assertContains(response, "password harus sama persis")

    def test_login_tolerates_spaces_and_capitalization(self):
        for typed_username in ("petani 1", " Petani1 ", "PETANI1"):
            with self.subTest(typed_username=typed_username):
                self.client.logout()
                response = self.client.post(
                    reverse("accounts:login"),
                    {"username": typed_username, "password": "password123"},
                )
                self.assertRedirects(response, reverse("accounts:dashboard"))


class PurgeDemoDataTests(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username="petaniuji", password="password123", role="farmer"
        )
        self.mentor = User.objects.create_user(
            username="mentoruji", password="password123", role="mentor"
        )
        variety, _ = Variety.objects.get_or_create(
            slug="sawi-putih", defaults={"name": "Sawi Putih"}
        )
        self.product = Product.objects.create(
            farmer=self.farmer, variety=variety, name="Sawi Demo", price=Decimal("25000")
        )
        self.order = Order.objects.create(buyer=self.farmer, farmer=self.farmer)
        OrderItem.objects.create(
            order=self.order,
            product=self.product,
            quantity=1,
            unit_price=self.product.price,
        )
        PaymentRecord.objects.create(order=self.order)
        self.asset = Asset.objects.create(name="Rak demo", owner=self.farmer)
        self.mentorship = Mentorship.objects.create(
            farmer=self.farmer,
            mentor=self.mentor,
            topic="Materi demo",
            scheduled_at=timezone.now(),
        )
        MentorshipActivity.objects.create(
            mentorship=self.mentorship, description="Kegiatan demo", author=self.mentor
        )
        self.performance, _ = FarmerPerformance.objects.get_or_create(farmer=self.farmer)
        FinancingAssessment.objects.get_or_create(performance=self.performance)

    def test_purge_requires_confirmation(self):
        with self.assertRaises(CommandError):
            call_command("purge_demo_data")
        self.assertTrue(Order.objects.exists())
        self.assertTrue(Asset.objects.exists())

    def test_purge_removes_demo_data_but_keeps_users_and_varieties(self):
        call_command("purge_demo_data", "--yes")
        self.assertFalse(Order.objects.exists())
        self.assertFalse(Asset.objects.exists())
        self.assertFalse(Mentorship.objects.exists())
        self.assertFalse(MentorshipActivity.objects.exists())
        self.assertFalse(FarmerPerformance.objects.exists())
        self.assertFalse(FinancingAssessment.objects.exists())
        self.assertFalse(Product.objects.exists())
        self.assertTrue(User.objects.filter(username="petaniuji").exists())
        self.assertTrue(Variety.objects.exists())

    def test_purge_removes_sisaku_listings_with_purchase_history(self):
        call_command("reset_demo", "--yes", verbosity=0)
        source = Order.objects.get(order_number="NT-DEMO-0007")
        source_item = source.items.get()
        listing = SurplusListing.objects.create(
            source_item=source_item,
            product=source_item.product,
            farmer=source.farmer,
            quantity=2,
            unit_price=source_item.unit_price,
        )
        purchase = Order.objects.create(
            buyer=User.objects.get(username="konsumen1"),
            farmer=source.farmer,
            order_type=OrderType.SURPLUS.value,
        )
        OrderItem.objects.create(
            order=purchase,
            product=source_item.product,
            quantity=1,
            unit_price=source_item.unit_price,
            surplus_listing=listing,
        )
        PaymentRecord.objects.create(order=purchase)

        call_command("purge_demo_data", "--yes", verbosity=0)

        self.assertFalse(SurplusListing.objects.exists())
        self.assertFalse(Order.objects.exists())


class ResetDemoCommandTests(TestCase):
    def test_reset_requires_confirmation(self):
        with self.assertRaises(CommandError):
            call_command("reset_demo")

    def test_reset_recreates_consistent_demo_data(self):
        call_command("reset_demo", "--yes", verbosity=0)

        self.assertEqual(
            Order.objects.filter(order_number__startswith="NT-DEMO").count(), 7
        )
        self.assertEqual(Asset.objects.filter(owner__username="petani1").count(), 4)
        self.assertEqual(
            FinancingApplication.objects.filter(
                farmer__username="petani1", status="diajukan"
            ).count(),
            1,
        )
        dp_order = Order.objects.get(order_number="NT-DEMO-0003")
        self.assertEqual(dp_order.payment.paid_amount, Decimal("66000"))
        self.assertEqual(dp_order.dp_amount, Decimal("66000"))

        delivery = Order.objects.get(order_number="NT-DEMO-0005").delivery
        self.assertIsNotNone(delivery.sla_started_at)
        self.assertEqual(delivery.sla_minutes, 120)
        self.assertTrue(delivery.sla_is_late)
        self.assertIsNotNone(delivery.courier)
        self.assertEqual(delivery.courier.username, "kurir1")

        incident_roles = set(
            IncidentCase.objects.values_list("offender_role", flat=True)
        )
        self.assertTrue(
            {"farmer", "horeca", "courier", "qc", "bank", "mentor"}
            <= incident_roles,
            incident_roles,
        )
        self.assertTrue(
            IncidentCase.objects.filter(victim_user__username="petani1").exists()
        )


class CheckDemoCommandTests(TestCase):
    def test_check_demo_reports_ready_after_reset(self):
        call_command("reset_demo", "--yes", verbosity=0)

        output = StringIO()
        call_command("check_demo", stdout=output)
        text = output.getvalue()

        self.assertIn("Siap demo", text)
        self.assertNotIn("[GAGAL]", text)
        self.assertIn("detail pesanan DP (petani)", text)
        self.assertIn("keputusan pembiayaan bank", text)


class GuideAndProfileTests(TestCase):
    def test_new_visitor_is_guided_before_login(self):
        response = self.client.get(reverse("home"))
        self.assertRedirects(response, reverse("accounts:guide"))

        guide = self.client.get(reverse("accounts:guide"))
        self.assertEqual(guide.status_code, 200)
        self.assertContains(guide, "Sebelum masuk, pilih peran Anda")
        self.assertContains(guide, "Cara daftar")
        self.assertContains(guide, "Lewati panduan")
        self.assertNotContains(guide, "password123")

    def test_skip_guide_remembers_choice(self):
        response = self.client.get(reverse("accounts:guide"), {"skip": "1"})
        self.assertRedirects(response, reverse("accounts:login"))
        self.assertTrue(self.client.session.get("nt_guide_seen"))

        response = self.client.get(reverse("home"))
        self.assertRedirects(response, reverse("accounts:login"))

    def test_guide_is_a_three_step_wizard_separate_from_login(self):
        guide = self.client.get(reverse("accounts:guide"))
        self.assertContains(guide, 'data-step="1"')
        self.assertContains(guide, 'data-step="2"')
        self.assertContains(guide, 'data-step="3"')
        self.assertContains(guide, 'data-role-select')
        self.assertContains(guide, 'data-role-steps="farmer"')
        self.assertNotContains(guide, 'name="password"')

        login = self.client.get(reverse("accounts:login"))
        self.assertContains(login, 'name="password"')
        self.assertNotContains(login, "Sebelum masuk, pilih peran Anda")
        self.assertContains(login, "Buka panduan")
        self.assertContains(login, 'data-auth-tab="register"')
        self.assertNotContains(login, "password123")

    def test_auth_switch_is_at_top_of_form_and_not_in_main_nav(self):
        for route_name, active_tab in (
            ("login", "login"),
            ("register", "register"),
        ):
            response = self.client.get(reverse(f"accounts:{route_name}"))
            content = response.content.decode()
            nav_start = content.index('<nav class="navbar')
            nav_end = content.index("</nav>", nav_start)
            main_nav = content[nav_start:nav_end]

            with self.subTest(page=route_name):
                self.assertLess(
                    content.index('class="auth-switch"'),
                    content.index('class="auth-header"'),
                )
                self.assertIn(f'data-auth-tab="{active_tab}"', content)
                self.assertNotIn("/accounts/login/", main_nav)
                self.assertNotIn("/accounts/daftar/", main_nav)

    def test_guide_steps_link_to_the_relevant_navigation_destinations(self):
        guide = self.client.get(reverse("accounts:guide"))
        for route, label in (
            ("products:my_products", "Produk Saya"),
            ("orders:incoming", "Pesanan Masuk"),
            ("products:catalog", "Katalog"),
            ("orders:preorder_create", "pre-order"),
            ("orders:my_orders", "Pesanan Saya"),
        ):
            with self.subTest(route=route):
                self.assertContains(
                    guide, f'href="{reverse(route)}">{label}</a>'
                )

    def test_buyer_navigation_does_not_offer_surplus_order(self):
        for role in ("horeca", "consumer"):
            with self.subTest(role=role):
                user = User.objects.create_user(
                    username=f"navigasi-{role}", password="password123", role=role
                )
                self.client.force_login(user)
                dashboard = self.client.get(reverse("accounts:dashboard"))
                my_orders = self.client.get(reverse("orders:my_orders"))
                for page in (dashboard, my_orders):
                    content = page.content.decode()
                    self.assertNotIn("/orders/surplus/", content)
                    self.assertNotIn("/products/surplus/", content)
                    self.assertNotIn("Pesan Surplus", content)
                    self.assertNotIn("Beli surplus", content)
                    if role == "consumer":
                        self.assertIn(reverse("orders:sisaku_list"), content)
                    else:
                        self.assertNotIn("Sisaku", content)

    def test_authenticated_navigation_marks_current_page(self):
        user = User.objects.create_user(
            username="navigasi", password="password123", role="consumer"
        )
        self.client.force_login(user)

        catalog = self.client.get(reverse("products:catalog"))
        self.assertRegex(
            catalog.content.decode(),
            rf'href="{reverse("products:catalog")}"\s+aria-current="page"',
        )

        dashboard = self.client.get(reverse("accounts:dashboard"))
        self.assertRegex(
            dashboard.content.decode(),
            rf'href="{reverse("accounts:dashboard")}"\s+aria-current="page"',
        )

    def test_authenticated_user_can_open_guide(self):
        user = User.objects.create_user(
            username="pengguna", password="password123", role="consumer"
        )
        self.client.force_login(user)

        guide = self.client.get(reverse("accounts:guide"))
        self.assertEqual(guide.status_code, 200)
        self.assertContains(guide, "Sebelum masuk, pilih peran Anda")
        self.assertContains(guide, "Kembali ke dashboard")

    def test_login_is_always_discoverable_on_public_pages(self):
        for url in (
            reverse("accounts:guide"),
            reverse("accounts:login"),
            reverse("accounts:register"),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                # Guide page uses onboarding, auth pages use auth-page
                if url == reverse("accounts:guide"):
                    self.assertContains(response, 'class="onboarding"')
                else:
                    self.assertContains(response, 'class="auth-page"')
                self.assertContains(response, 'href="/accounts/login/"')
                self.assertContains(response, "Foto sawah:")

        guide = self.client.get(reverse("accounts:guide"))
        self.assertContains(guide, "Lewati panduan, langsung masuk")

        login = self.client.get(reverse("accounts:login"))
        self.assertContains(login, 'autocapitalize="none"')
        self.assertContains(login, "Spasi diabaikan")

    def test_login_prefills_username_from_guide(self):
        response = self.client.get(reverse("accounts:login"), {"username": "petani1"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="petani1"')

    def test_authenticated_user_can_open_login_and_switch_account(self):
        call_command("seed_demo_users", verbosity=0)
        self.client.login(username="petani1", password="password123")

        login_page = self.client.get(reverse("accounts:login"))
        self.assertEqual(login_page.status_code, 200)
        self.assertContains(login_page, "Anda sudah masuk sebagai")
        self.assertContains(login_page, "Ganti akun")

        switched = self.client.post(
            reverse("accounts:login"),
            {"username": "admin", "password": "password123"},
        )
        self.assertRedirects(switched, reverse("accounts:dashboard"))
        self.assertContains(
            self.client.get(reverse("accounts:dashboard")),
            "Dashboard Administrator",
        )

    def test_favicon_and_theme_color_are_declared(self):
        response = self.client.get(reverse("accounts:guide"))
        self.assertContains(response, "favicon")
        self.assertContains(response, "apple-touch-icon")
        self.assertContains(response, 'name="theme-color" content="#2f6b3a"')

    def test_actions_show_toast_and_confirmation_modal(self):
        call_command("seed_demo_users", verbosity=0)

        login = self.client.post(
            reverse("accounts:login"),
            {"username": "petani1", "password": "password123"},
            follow=True,
        )
        self.assertContains(login, "Selamat datang")
        self.assertContains(login, 'id="toastContainer"')
        self.assertContains(login, 'class="toast nt-toast')
        self.assertContains(login, 'id="confirmActionModal"')
        self.assertContains(login, 'data-confirm="Keluar dari akun ini?')
        self.assertContains(login, 'data-confirm-title="Keluar dari akun"')

        logout = self.client.post(reverse("accounts:logout"), follow=True)
        self.assertContains(logout, "Anda telah keluar dari akun")
        self.assertContains(logout, 'id="toastContainer"')

    def test_glassmorphism_and_rice_field_background_are_applied(self):
        css = (Path(settings.BASE_DIR) / "static/css/app.css").read_text(
            encoding="utf-8"
        )
        # Background pattern is in background.css
        bg_css = (Path(settings.BASE_DIR) / "static/css/background.css").read_text(
            encoding="utf-8"
        )
        self.assertIn("pattern.svg", bg_css)
        self.assertIn("backdrop-filter", css)
        self.assertIn(".nt-toast", css)
        self.assertIn(".modal-content", css)
        self.assertIn(".glass-card", css)

    def test_critical_forms_ask_for_confirmation(self):
        templates = (
            "accounts/profile.html",
            "accounts/register.html",
            "products/product_form.html",
            "products/inventory_form.html",
            "orders/order_form.html",
            "orders/order_detail.html",
            "orders/status_form.html",
            "orders/payment_form.html",
            "quality_control/inspection_form.html",
            "deliveries/delivery_form.html",
            "deliveries/delivery_detail.html",
            "assets/asset_form.html",
            "assets/asset_detail.html",
            "mentorship/mentorship_form.html",
            "mentorship/activity_form.html",
        )
        for name in templates:
            with self.subTest(template=name):
                content = (
                    Path(settings.BASE_DIR) / "templates" / name
                ).read_text(encoding="utf-8")
                self.assertIn("data-confirm", content)

    def test_authenticated_user_can_update_profile(self):
        user = User.objects.create_user(
            username="petaniuji", password="password123", role="farmer"
        )
        self.client.login(username="petaniuji", password="password123")
        response = self.client.post(
            reverse("accounts:profile"),
            {
                "first_name": "Sari",
                "last_name": "Utami",
                "email": "sari@example.com",
            },
        )
        self.assertRedirects(response, reverse("accounts:profile"))
        user.refresh_from_db()
        self.assertEqual(user.first_name, "Sari")
        self.assertEqual(user.email, "sari@example.com")


class ProductionHardeningTests(TestCase):
    """Memastikan pengamanan produksi dan halaman pendukung tetap bekerja."""

    @override_settings(DEMO_LOGIN_ENABLED=False)
    def test_demo_login_endpoint_is_blocked_when_disabled(self):
        call_command("seed_demo_users", verbosity=0)
        response = self.client.post(
            reverse("accounts:demo_login"), {"role": "farmer"}
        )
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("_auth_user_id", self.client.session)

        # Blok demo harus hilang dari HTML, bukan hanya tombolnya.
        login_page = self.client.get(reverse("accounts:login"))
        self.assertNotContains(login_page, "atau masuk cepat")
        self.assertNotContains(login_page, 'id="demoRoleInput"')

    def test_demo_login_section_is_shown_when_enabled(self):
        response = self.client.get(reverse("accounts:login"))
        self.assertContains(response, "atau masuk cepat")
        self.assertContains(response, 'id="demoRoleInput"')

    def test_login_page_only_offers_public_roles(self):
        response = self.client.get(reverse("accounts:login"))
        roles = [config["role"] for config in response.context["demo_roles"]]
        self.assertEqual(roles, ["farmer", "horeca", "consumer", "bank"])
        self.assertNotContains(response, 'name="role" value="qc"')
        self.assertNotContains(response, 'name="role" value="mentor"')
        self.assertNotContains(response, 'name="role" value="courier"')

    def test_demo_login_rejects_internal_role(self):
        call_command("seed_demo_users", verbosity=0)
        response = self.client.post(
            reverse("accounts:demo_login"), {"role": "qc"}
        )
        self.assertRedirects(response, reverse("accounts:login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    @override_settings(DEMO_SEED_ALLOWED=False)
    def test_seed_commands_blocked_when_not_allowed(self):
        with self.assertRaises(CommandError):
            call_command("seed_demo_users", verbosity=0)
        with self.assertRaises(CommandError):
            call_command("seed_demo_data", verbosity=0)

    def test_status_page_and_health_endpoint(self):
        response = self.client.get(reverse("status"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Status layanan")
        self.assertContains(response, "Database")

        health = self.client.get(reverse("health"))
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "ok")

    @override_settings(DEBUG=False)
    def test_custom_404_page_is_used(self):
        response = self.client.get("/halaman-tidak-ada/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "Halaman tidak ditemukan", status_code=404)
        self.assertContains(response, "Kembali ke beranda", status_code=404)

    def test_bootstrap_is_served_locally(self):
        response = self.client.get(reverse("accounts:guide"))
        self.assertContains(response, "vendor/bootstrap/bootstrap.min.css")
        self.assertContains(response, "vendor/bootstrap/bootstrap.bundle.min.js")
        self.assertNotContains(response, "cdn.jsdelivr.net")

    def test_get_logout_shows_confirmation_without_ending_session(self):
        call_command("seed_demo_users", verbosity=0)
        self.client.login(username="petani1", password="password123")

        response = self.client.get(reverse("accounts:logout"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Keluar dari akun?")
        self.assertContains(response, 'action="/accounts/logout/"')
        self.assertContains(response, "csrfmiddlewaretoken")
        self.assertIn("_auth_user_id", self.client.session)

        logged_out = self.client.post(reverse("accounts:logout"))
        self.assertRedirects(logged_out, reverse("accounts:login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_anonymous_get_logout_redirects_to_login(self):
        response = self.client.get(reverse("accounts:logout"))
        self.assertRedirects(response, reverse("accounts:login"))

    def test_favicon_routes_redirect_to_static_assets(self):
        ico = self.client.get("/favicon.ico")
        png = self.client.get("/favicon.png")
        self.assertEqual(ico.status_code, 302)
        self.assertEqual(png.status_code, 302)
        self.assertIn("favicon", ico.url)
        self.assertIn("favicon-32", png.url)

    def test_csrf_failure_page_asks_user_to_reload(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(
            reverse("accounts:demo_login"), {"role": "farmer"}
        )
        self.assertContains(
            response, "Sesi formulir kedaluwarsa", status_code=403
        )
        self.assertContains(response, "Muat ulang halaman login", status_code=403)

    def test_csrf_origins_fallback_from_allowed_hosts(self):
        from config.settings import _default_csrf_origins

        origins = _default_csrf_origins(
            [
                "contoh.pythonanywhere.com",
                "localhost",
                "127.0.0.1",
                "*.example.com",
                ".example.org",
            ]
        )
        self.assertIn("https://contoh.pythonanywhere.com", origins)
        self.assertIn("https://localhost", origins)
        self.assertIn("http://localhost", origins)
        self.assertIn("https://127.0.0.1", origins)
        self.assertNotIn("https://*.example.com", origins)
        self.assertNotIn("https://.example.org", origins)
