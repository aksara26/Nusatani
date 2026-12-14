"""Routing utama NusaTani."""

from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView

from accounts.views import home
from config.health import health, status_page
from config.views import favicon_ico, favicon_png

urlpatterns = [
    path("", home, name="home"),
    path("health/", health, name="health"),
    path("status/", status_page, name="status"),
    path("favicon.ico", favicon_ico, name="favicon_ico"),
    path("favicon.png", favicon_png, name="favicon_png"),
    path(
        "kredit-gambar/",
        TemplateView.as_view(template_name="image_credits.html"),
        name="image_credits",
    ),
    path(
        "tentang/",
        TemplateView.as_view(template_name="about.html"),
        name="about",
    ),
    path("admin/", admin.site.urls),
    path("accounts/", include("accounts.urls")),
    path("products/", include("products.urls")),
    path("orders/", include("orders.urls")),
    path("qc/", include("quality_control.urls")),
    path("deliveries/", include("deliveries.urls")),
    path("assets/", include("assets.urls")),
    path("mentorship/", include("mentorship.urls")),
    path("bankku/", include("bankku.urls")),
    path("insiden/", include("incidents.urls")),
]
