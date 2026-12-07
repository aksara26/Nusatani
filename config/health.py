"""Pemeriksaan kesehatan untuk monitoring dan halaman status publik."""

from django.db import connection
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone


def _database_ok():
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:
        return False
    return True


def health(request):
    """Mengembalikan 200 bila aplikasi dan database dapat diakses (JSON)."""
    if not _database_ok():
        return JsonResponse({"status": "error", "database": "unavailable"}, status=503)
    return JsonResponse({"status": "ok", "database": "ok"})


def status_page(request):
    """Halaman status ramah pengguna; endpoint JSON tetap di /health/."""
    database_ok = _database_ok()
    return render(
        request,
        "status.html",
        {
            "database_ok": database_ok,
            "checked_at": timezone.now(),
        },
        status=200 if database_ok else 503,
    )
