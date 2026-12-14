"""Pengujian alur Tahap 3, termasuk Skenario 4."""

from datetime import date

from django.contrib.auth import get_user_model
from django.templatetags.static import static
from django.test import TestCase
from django.urls import reverse

from .models import Product, Variety

User = get_user_model()


class CatalogAndStockTests(TestCase):
    def setUp(self):
        self.farmer = User.objects.create_user(
            username="petaniuji", password="TestPass123!", role="farmer"
        )
        self.other_farmer = User.objects.create_user(
            username="petaniuji2", password="TestPass123!", role="farmer"
        )
        self.buyer = User.objects.create_user(
            username="pembeliuji", password="TestPass123!", role="consumer"
        )
        self.variety, _created = Variety.objects.get_or_create(
            slug="sawi-putih", defaults={"name": "Sawi Putih"}
        )
        self.client.login(username="petaniuji", password="TestPass123!")

    def payload(self, **overrides):
        data = {
            "variety": self.variety.pk,
            "name": "Micro Sawi Segar",
            "description": "Panen hari ini",
            "price": "25000",
            "photo_url": "",
            "available_from": date.today().isoformat(),
            "is_active": "on",
            "initial_stock": "12",
        }
        data.update(overrides)
        return data

    def test_farmer_adds_product_and_it_appears_in_catalog(self):
        """Skenario 4: petani menambah produk, pembeli melihatnya di katalog."""
        response = self.client.post(reverse("products:create"), self.payload())
        self.assertEqual(response.status_code, 302)

        product = Product.objects.get(name="Micro Sawi Segar")
        self.assertEqual(product.farmer, self.farmer)
        self.assertEqual(product.stock, 12)
        self.assertEqual(product.availability_status, "Tersedia")

        self.client.logout()
        self.client.login(username="pembeliuji", password="TestPass123!")
        catalog = self.client.get(reverse("products:catalog"))
        self.assertEqual(catalog.status_code, 200)
        self.assertContains(catalog, "Micro Sawi Segar")

    def test_product_form_has_no_surplus_marking(self):
        response = self.client.get(reverse("products:create"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="is_surplus"')

    def test_legacy_surplus_catalog_redirects_consumer_to_sisaku(self):
        self.client.logout()
        self.client.login(username="pembeliuji", password="TestPass123!")
        response = self.client.get(reverse("products:surplus"))
        self.assertRedirects(response, reverse("orders:sisaku_list"))

    def test_legacy_surplus_catalog_is_consumer_only(self):
        User.objects.create_user(
            username="horekauji", password="TestPass123!", role="horeca"
        )

        # Petani yang sedang login di setUp tidak boleh membuka Sisaku.
        self.assertEqual(
            self.client.get(reverse("products:surplus")).status_code, 403
        )

        self.client.logout()
        self.client.login(username="horekauji", password="TestPass123!")
        self.assertEqual(
            self.client.get(reverse("products:surplus")).status_code, 403
        )

        self.client.logout()
        self.assertRedirects(
            self.client.get(reverse("products:surplus")),
            f"{reverse('accounts:login')}?next={reverse('products:surplus')}",
        )

    def test_consumer_cannot_add_product(self):
        self.client.logout()
        self.client.login(username="pembeliuji", password="TestPass123!")
        response = self.client.post(reverse("products:create"), self.payload())
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Product.objects.exists())

    def test_farmer_cannot_edit_other_farmers_product(self):
        product = Product.objects.create(
            farmer=self.other_farmer,
            variety=self.variety,
            name="Produk Petani Lain",
            price="15000",
        )
        response = self.client.get(reverse("products:update", args=[product.pk]))
        self.assertEqual(response.status_code, 403)

    def test_inventory_update_changes_stock_and_status(self):
        self.client.post(reverse("products:create"), self.payload(initial_stock="0"))
        product = Product.objects.get(name="Micro Sawi Segar")
        self.assertEqual(product.availability_status, "Stok habis")

        response = self.client.post(
            reverse("products:inventory_update", args=[product.pk]), {"quantity": 7}
        )
        self.assertEqual(response.status_code, 302)

        updated = Product.objects.get(pk=product.pk)
        self.assertEqual(updated.stock, 7)
        self.assertEqual(updated.availability_status, "Tersedia")

    def test_anonymous_user_is_redirected_to_login(self):
        self.client.logout()
        response = self.client.get(reverse("products:catalog"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)

    def test_catalog_search_and_variety_filter(self):
        other_variety, _created = Variety.objects.get_or_create(
            slug="kale", defaults={"name": "Kale"}
        )
        Product.objects.create(
            farmer=self.farmer,
            variety=self.variety,
            name="Sawi Hijau",
            price="20000",
        )
        Product.objects.create(
            farmer=self.farmer,
            variety=other_variety,
            name="Kale Curly",
            price="30000",
        )

        response = self.client.get(reverse("products:catalog"), {"q": "kale"})
        self.assertContains(response, "Kale Curly")
        self.assertNotContains(response, "Sawi Hijau")

        response = self.client.get(
            reverse("products:catalog"), {"variety": other_variety.name}
        )
        self.assertContains(response, "Kale Curly")
        self.assertNotContains(response, "Sawi Hijau")

        response = self.client.get(reverse("products:catalog"), {"q": "tidak-ada"})
        self.assertContains(response, "Tidak ada produk yang cocok")


class ProductPhotoFallbackTests(TestCase):
    """Gambar contoh varietas dipakai saat produk belum punya URL foto."""

    def setUp(self):
        self.farmer = User.objects.create_user(
            username="petanifoto", password="TestPass123!", role="farmer"
        )
        self.client.login(username="petanifoto", password="TestPass123!")

    def make_product(self, slug, name, photo_url=""):
        variety, _created = Variety.objects.get_or_create(
            slug=slug, defaults={"name": name}
        )
        return Product.objects.create(
            farmer=self.farmer,
            variety=variety,
            name=f"Produk {name}",
            price="12000",
            photo_url=photo_url,
        )

    def test_custom_photo_url_is_used_when_present(self):
        product = self.make_product(
            "selada", "Selada", photo_url="https://example.com/foto.jpg"
        )
        self.assertEqual(product.display_photo_url, "https://example.com/foto.jpg")

    def test_variety_sample_photo_is_used_when_photo_empty(self):
        product = self.make_product("selada", "Selada")
        self.assertEqual(
            product.display_photo_url, static("images/products/selada.jpg")
        )

    def test_unknown_variety_falls_back_to_generic_photo(self):
        product = self.make_product("kemangi", "Kemangi")
        self.assertEqual(
            product.display_photo_url, static("images/products/microgreens.jpg")
        )

    def test_catalog_renders_sample_photo(self):
        self.make_product("brokoli", "Brokoli")
        response = self.client.get(reverse("products:catalog"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, static("images/products/brokoli.jpg"))
