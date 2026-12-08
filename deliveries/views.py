"""Penyiapan dan pembaruan status pengiriman simulasi."""

from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.roles import Role
from accounts.views import role_required
from orders.models import Order, OrderStatus

from .forms import DeliveryForm
from .models import Delivery, DeliveryStatus, SLA_MINUTES_DEFAULT


def _owned_order(request, pk):
    order = get_object_or_404(Order, pk=pk)
    if order.farmer_id != request.user.pk and not request.user.is_superuser:
        raise PermissionDenied("Anda hanya dapat mengelola pengiriman pesanan Anda sendiri.")
    return order


@role_required(Role.FARMER.value)
def prepare(request, pk):
    """Siapkan pengiriman manual sebagai fallback.

    Alur utama kini otomatis setelah QC lolos. Halaman ini dipertahankan
    untuk data lama atau bila pengiriman belum terbentuk.
    """
    order = _owned_order(request, pk)
    if order.status != OrderStatus.QC_LOLOS.value or not order.qc_ready:
        messages.error(request, "Produk belum lolos QC sehingga belum boleh disiapkan untuk dikirim.")
        return redirect("orders:detail", pk=order.pk)

    existing = getattr(order, "delivery", None)
    if existing is not None:
        messages.info(request, "Pengiriman untuk pesanan ini sudah dibuat otomatis.")
        return redirect("deliveries:detail", pk=existing.pk)

    if request.method == "POST":
        form = DeliveryForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                order.transition_to(OrderStatus.SIAP_DIKIRIM.value)
                delivery = form.save(commit=False)
                delivery.order = order
                delivery.sla_started_at = timezone.now()
                delivery.sla_minutes = SLA_MINUTES_DEFAULT
                delivery.save()
            messages.success(request, "Pengiriman disiapkan. Pesanan siap diserahkan ke kurir.")
            return redirect("deliveries:detail", pk=delivery.pk)
    else:
        form = DeliveryForm()
    return render(
        request,
        "deliveries/delivery_form.html",
        {"form": form, "order": order},
    )


def _permitted_delivery(request, pk):
    """Ambil pengiriman dan pastikan pengguna berhak melihatnya."""
    delivery = get_object_or_404(
        Delivery.objects.select_related(
            "order__buyer", "order__farmer", "courier"
        ),
        pk=pk,
    )
    order = delivery.order
    permitted = (
        request.user.is_superuser
        or request.user.pk in {order.buyer_id, order.farmer_id}
        or delivery.courier_id == request.user.pk
        or request.user.role == Role.QC.value
    )
    if not permitted:
        raise PermissionDenied("Anda tidak memiliki akses ke pengiriman ini.")
    return delivery


@login_required
def detail(request, pk):
    delivery = _permitted_delivery(request, pk)
    order = delivery.order
    is_farmer = order.farmer_id == request.user.pk or request.user.is_superuser
    is_buyer = order.buyer_id == request.user.pk
    is_courier = delivery.courier_id == request.user.pk
    can_mark_shipped = (
        delivery.status == DeliveryStatus.DISIAPKAN.value
        and order.status == OrderStatus.SIAP_DIKIRIM.value
        and (
            is_courier
            or request.user.is_superuser
            or (delivery.courier_id is None and is_farmer)
        )
    )
    can_confirm_receipt = (
        is_buyer or request.user.is_superuser
    ) and (
        delivery.status == DeliveryStatus.DIKIRIM.value
        and order.status == OrderStatus.DALAM_PENGIRIMAN.value
    )
    return render(
        request,
        "deliveries/delivery_detail.html",
        {
            "delivery": delivery,
            "order": order,
            "is_farmer": is_farmer,
            "is_buyer": is_buyer,
            "is_courier": is_courier,
            "can_mark_shipped": can_mark_shipped,
            "can_confirm_receipt": can_confirm_receipt,
        },
    )


@login_required
def track(request, pk):
    """Halaman pelacakan pengiriman simulasi bergaya 3PL.

    Tidak ada integrasi 3PL nyata: status dan estimasi tiba dihitung dari data
    pengiriman yang sudah ada di database.
    """
    delivery = _permitted_delivery(request, pk)
    order = delivery.order

    if delivery.status == DeliveryStatus.DITERIMA.value and delivery.received_at:
        eta = delivery.received_at
    elif delivery.status == DeliveryStatus.DIKIRIM.value:
        base = delivery.sent_at or delivery.updated_at
        eta = base + timedelta(days=1)
    else:
        eta = delivery.created_at + timedelta(days=2)

    steps = [
        {
            "label": "Disiapkan",
            "description": "Paket lolos QC dan diserahkan ke kurir.",
            "at": delivery.created_at,
            "done": True,
        },
        {
            "label": "Dikirim",
            "description": "Kurir membawa paket menuju alamat pembeli.",
            "at": delivery.sent_at,
            "done": delivery.status in {DeliveryStatus.DIKIRIM.value, DeliveryStatus.DITERIMA.value},
        },
        {
            "label": "Diterima",
            "description": "Paket diterima dan pesanan selesai.",
            "at": delivery.received_at,
            "done": delivery.status == DeliveryStatus.DITERIMA.value,
        },
    ]
    return render(
        request,
        "deliveries/tracking.html",
        {
            "delivery": delivery,
            "order": order,
            "steps": steps,
            "eta": eta,
            "is_farmer": order.farmer_id == request.user.pk or request.user.is_superuser,
        },
    )


@login_required
def update_status(request, pk):
    """Kurir menandai kirim; pembeli atau administrator menandai diterima.

    Jika pengiriman tidak memiliki akun kurir (fallback "Kurir Simulasi"),
    petani tetap dapat menandai paket dikirim agar alur demo tidak terputus.
    """
    delivery = get_object_or_404(
        Delivery.objects.select_related("order", "courier"), pk=pk
    )
    order = delivery.order
    is_farmer = order.farmer_id == request.user.pk or request.user.is_superuser
    is_buyer = order.buyer_id == request.user.pk
    is_courier = delivery.courier_id == request.user.pk
    if not (is_farmer or is_buyer or is_courier):
        raise PermissionDenied("Anda tidak memiliki akses ke pengiriman ini.")

    action = request.POST.get("action")
    can_mark_shipped = (
        is_courier
        or request.user.is_superuser
        or (delivery.courier_id is None and is_farmer)
    )

    with transaction.atomic():
        if (
            action == "dikirim"
            and can_mark_shipped
            and delivery.status == DeliveryStatus.DISIAPKAN.value
            and order.status == OrderStatus.SIAP_DIKIRIM.value
        ):
            delivery.status = DeliveryStatus.DIKIRIM.value
            delivery.sent_at = timezone.now()
            delivery.save(update_fields=["status", "sent_at", "updated_at"])
            order.transition_to(OrderStatus.DALAM_PENGIRIMAN.value)
            messages.success(request, "Pesanan ditandai sedang dikirim.")
        elif (
            action == "diterima"
            and (is_buyer or request.user.is_superuser)
            and delivery.status == DeliveryStatus.DIKIRIM.value
            and order.status == OrderStatus.DALAM_PENGIRIMAN.value
        ):
            delivery.status = DeliveryStatus.DITERIMA.value
            delivery.received_at = timezone.now()
            delivery.save(update_fields=["status", "received_at", "updated_at"])
            order.transition_to(OrderStatus.SELESAI.value)
            messages.success(request, "Pesanan ditandai selesai diterima.")
        else:
            messages.error(request, "Perubahan status pengiriman tidak valid.")

    return redirect("deliveries:detail", pk=delivery.pk)


@role_required(
    Role.FARMER.value,
    Role.HORECA.value,
    Role.CONSUMER.value,
    Role.COURIER.value,
)
def delivery_list(request):
    deliveries = Delivery.objects.select_related(
        "order__buyer", "order__farmer", "courier"
    )
    is_courier = request.user.role == Role.COURIER.value
    if is_courier and not request.user.is_superuser:
        deliveries = deliveries.filter(courier=request.user)
    elif request.user.role == Role.FARMER.value and not request.user.is_superuser:
        deliveries = deliveries.filter(order__farmer=request.user)
    elif not request.user.is_superuser:
        deliveries = deliveries.filter(order__buyer=request.user)

    query = request.GET.get("q", "").strip()
    if query:
        deliveries = deliveries.filter(
            Q(order__order_number__icontains=query)
            | Q(courier_name__icontains=query)
            | Q(courier__username__icontains=query)
            | Q(courier__first_name__icontains=query)
            | Q(courier__last_name__icontains=query)
            | Q(order__buyer__username__icontains=query)
            | Q(order__farmer__username__icontains=query)
        )

    status_filter = request.GET.get("status", "").strip()
    if status_filter in DeliveryStatus.values:
        deliveries = deliveries.filter(status=status_filter)
    else:
        status_filter = ""

    return render(
        request,
        "deliveries/delivery_list.html",
        {
            "deliveries": deliveries,
            "query": query,
            "status_filter": status_filter,
            "status_choices": DeliveryStatus.choices,
            "is_courier": is_courier,
        },
    )
