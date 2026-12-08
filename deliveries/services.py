"""Penugasan kurir otomatis setelah produk lolos QC.

Pengiriman tidak lagi dibuat manual oleh petani. Begitu item terakhir lolos
QC, pesanan bertransisi ke ``QC_LOLOS`` lalu modul ini membuat catatan
pengiriman, memilih kurir aktif dengan tugas paling sedikit, dan memindahkan
pesanan ke ``SIAP_DIKIRIM``.

Jika belum ada akun kurir aktif, pengiriman tetap dibuat dengan nama
"Kurir Simulasi" agar alur demo tidak terputus. Petani/administrator dapat
memakai fallback itu untuk menandai paket dikirim.
"""

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from accounts.roles import Role
from orders.models import OrderStatus

from .models import Delivery, DeliveryStatus, SLA_MINUTES_DEFAULT

ACTIVE_DELIVERY_STATUSES = (
    DeliveryStatus.DISIAPKAN.value,
    DeliveryStatus.DIKIRIM.value,
)

FALLBACK_COURIER_NAME = "Kurir Simulasi"


def courier_display_name(courier):
    """Nama kurir untuk disimpan pada ``Delivery.courier_name``."""
    if courier is None:
        return FALLBACK_COURIER_NAME
    return courier.get_full_name() or courier.get_username()


def pick_courier():
    """Pilih akun kurir aktif dengan pengiriman aktif paling sedikit.

    Pengurutan memakai username dan pk agar hasilnya deterministik saat ada
    beberapa kurir dengan beban yang sama. Mengembalikan ``None`` jika belum
    ada akun kurir aktif.
    """
    User = get_user_model()
    return (
        User.objects.filter(role=Role.COURIER.value, is_active=True)
        .annotate(
            active_delivery_count=Count(
                "deliveries_as_courier",
                filter=Q(
                    deliveries_as_courier__status__in=ACTIVE_DELIVERY_STATUSES
                ),
            )
        )
        .order_by("active_delivery_count", "username", "pk")
        .first()
    )


def assign_delivery_for_order(order, *, courier=None):
    """Buat pengiriman otomatis untuk pesanan yang sudah lolos QC.

    Idempoten: jika pengiriman sudah ada, catatan lama dikembalikan tanpa
    mengubah status atau SLA. Mengembalikan ``(delivery, created)`` atau
    ``(None, False)`` jika pesanan belum berada pada tahap yang tepat.
    """
    if order.status not in {
        OrderStatus.QC_LOLOS.value,
        OrderStatus.SIAP_DIKIRIM.value,
    }:
        return None, False
    if not order.qc_ready:
        return None, False

    with transaction.atomic():
        existing = Delivery.objects.filter(order=order).first()
        if existing is not None:
            return existing, False

        if courier is None:
            courier = pick_courier()
        now = timezone.now()
        delivery = Delivery.objects.create(
            order=order,
            courier=courier,
            courier_name=courier_display_name(courier),
            tracking_number=f"TRK-{order.order_number[-4:]}",
            status=DeliveryStatus.DISIAPKAN.value,
            sla_started_at=now,
            sla_minutes=SLA_MINUTES_DEFAULT,
            assigned_at=now if courier is not None else None,
            notes=(
                "Ditugaskan otomatis setelah produk lolos QC."
                if courier is not None
                else "Kurir simulasi tanpa akun aktif."
            ),
        )

        if order.status == OrderStatus.QC_LOLOS.value:
            order.transition_to(OrderStatus.SIAP_DIKIRIM.value)

    return delivery, True
