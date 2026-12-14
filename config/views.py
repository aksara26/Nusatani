"""View kecil untuk favicon dan halaman galat CSRF."""

from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.templatetags.static import static
from django.views.decorators.csrf import requires_csrf_token


@requires_csrf_token
def csrf_failure(request, reason=""):
    """Tampilkan panduan muat ulang saat token CSRF tidak cocok."""
    return render(
        request,
        "errors/csrf_failure.html",
        {"reason": reason},
        status=403,
    )


def favicon_ico(request):
    """Arahkan /favicon.ico ke aset statis yang sudah ber-hash di produksi."""
    return HttpResponseRedirect(static("images/favicon.ico"))


def favicon_png(request):
    """Arahkan /favicon.png ke ikon PNG yang dipakai browser lama."""
    return HttpResponseRedirect(static("images/favicon-32.png"))
