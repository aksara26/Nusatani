"""Alur inti transaksi: buat pesanan, pantau status, dan catat pembayaran simulasi."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.roles import Role
from accounts.views import role_required
from products.models import Inventory
from quality_control.models import QcStatus, QualityInspection

from .forms import (
    OrderForm,
    OrderMessageForm,
    OrderStatusForm,
    PaymentForm,
    SurplusOrderForm,
)
from .models import (
    ALLOWED_TRANSITIONS,
    FARMER_MANAGEABLE_STATUSES,
    Order,
    OrderItem,
    OrderMessage,
    OrderStatus,
    OrderType,
    PaymentRecord,
    PaymentStatus,
    SurplusListing,
)


def _order_queryset():
    return Order.objects.select_related("buyer", "farmer", "payment").prefetch_related(
        "items__product",
        "items__surplus_listing__source_item__order",
    )


def _get_order(request, pk):
    order = get_object_or_404(_order_queryset(), pk=pk)
    permitted = (
        request.user.is_superuser
        or request.user.pk in {order.buyer_id, order.farmer_id}
        or request.user.role == Role.QC.value
    )
    if not permitted:
        raise PermissionDenied("Anda tidak memiliki akses ke pesanan ini.")
    return order


def _get_farmer_order(request, pk):
    order = get_object_or_404(Order, pk=pk)
    if order.farmer_id != request.user.pk and not request.user.is_superuser:
        raise PermissionDenied("Anda hanya dapat mengelola pesanan yang ditujukan kepada Anda.")
    return order


STATUS_ACTION_META = {
    OrderStatus.DIKONFIRMASI.value: ("Konfirmasi pesanan", "primary"),
    OrderStatus.DALAM_PRODUKSI.value: ("Mulai produksi", "primary"),
    OrderStatus.MENUNGGU_QC.value: ("Ajukan ke QC", "primary"),
    OrderStatus.QC_LOLOS.value: ("Tandai lolos QC", "primary"),
    OrderStatus.QC_DITOLAK.value: ("Tandai QC ditolak", "danger"),
    OrderStatus.SIAP_DIKIRIM.value: ("Tandai siap dikirim", "primary"),
    OrderStatus.DALAM_PENGIRIMAN.value: ("Tandai dalam pengiriman", "primary"),
    OrderStatus.SELESAI.value: ("Tandai selesai", "success"),
    OrderStatus.DIBATALKAN.value: ("Batalkan pesanan", "outline-danger"),
}

BUYER_STATUS_HINTS = {
    OrderStatus.MENUNGGU_KONFIRMASI.value: (
        "Pesanan sudah dikirim ke petani dan sedang menunggu konfirmasi. "
        "Anda masih dapat membatalkan pesanan pada tahap ini."
    ),
    OrderStatus.DIKONFIRMASI.value: (
        "Petani sudah mengonfirmasi pesanan. Produk akan segera masuk tahap produksi."
    ),
    OrderStatus.DALAM_PRODUKSI.value: "Produk sedang diproduksi oleh petani.",
    OrderStatus.MENUNGGU_QC.value: (
        "Produk sedang menunggu pemeriksaan Quality Control sebelum boleh dikirim."
    ),
    OrderStatus.QC_LOLOS.value: "Produk sudah lolos QC dan akan disiapkan untuk pengiriman.",
    OrderStatus.QC_DITOLAK.value: (
        "Produk belum lolos QC. Petani perlu memperbaiki produk lalu mengajukannya kembali."
    ),
    OrderStatus.SIAP_DIKIRIM.value: (
        "Pesanan sudah siap dikirim. Petani akan menyerahkan paket ke kurir simulasi."
    ),
    OrderStatus.DALAM_PENGIRIMAN.value: (
        "Paket sedang dalam pengiriman. Setelah diterima, Anda dapat menandai pesanan selesai."
    ),
    OrderStatus.SELESAI.value: "Pesanan sudah selesai dan diterima.",
    OrderStatus.DIBATALKAN.value: "Pesanan dibatalkan.",
}


def _status_actions(order, is_admin=False):
    """Aksi status eksplisit yang boleh dilakukan petani atau administrator.

    Tombol dibuat per status tujuan agar petani tidak perlu menebak arti satu
    tombol "Simpan status" generik. Pengajuan ke QC untuk petani dilewati di
    sini karena sudah punya alur khusus yang membuat antrean pemeriksaan.
    """
    allowed = set(ALLOWED_TRANSITIONS.get(order.status, set()))
    if not is_admin:
        allowed &= FARMER_MANAGEABLE_STATUSES
        allowed.discard(OrderStatus.MENUNGGU_QC.value)

    actions = []
    for status in OrderStatus:
        if status.value not in allowed:
            continue
        label, css = STATUS_ACTION_META.get(status.value, (status.label, "primary"))
        if (
            order.status == OrderStatus.QC_DITOLAK.value
            and status.value == OrderStatus.DALAM_PRODUKSI.value
        ):
            label = "Perbaiki & mulai produksi lagi"
        actions.append({"value": status.value, "label": label, "css": css})
    return actions


def _create_surplus_listings(order):
    """Buat listing Sisaku dari item pre-order HOREKA yang dibatalkan."""
    listings = []
    for item in order.items.select_related("product"):
        listing, created = SurplusListing.objects.get_or_create(
            source_item=item,
            defaults={
                "product": item.product,
                "farmer": order.farmer,
                "quantity": item.quantity,
                "unit_price": item.unit_price,
            },
        )
        if created:
            listings.append(listing)
    return listings


def _restore_surplus_stock(order):
    """Kembalikan jumlah Sisaku saat pembelian konsumen dibatalkan.

    Pesanan surplus lama yang belum memiliki listing tetap memakai jalur stok
    inventaris agar data demo sebelumnya tidak rusak.
    """
    if order.order_type != OrderType.SURPLUS.value:
        return
    for item in order.items.select_related("surplus_listing", "product"):
        if item.surplus_listing_id:
            listing = SurplusListing.objects.select_for_update().get(
                pk=item.surplus_listing_id
            )
            listing.quantity += item.quantity
            listing.save(update_fields=["quantity", "updated_at"])
            continue

        inventory = (
            Inventory.objects.select_for_update().filter(product=item.product).first()
        )
        if inventory is not None:
            inventory.quantity += item.quantity
            inventory.save(update_fields=["quantity"])


@role_required(Role.HORECA.value)
def preorder_create(request):
    """HOREKA membuat pre-order 7–14 hari sebelum tanggal kebutuhan.

    Pemesanan surplus untuk HOREKA dan konsumen sudah dihapus. Penandaan produk
    surplus juga tidak lagi tersedia di form petani; data pesanan surplus lama
    tetap dipertahankan untuk riwayat.
    """
    if request.method == "POST":
        form = OrderForm(request.POST)
        if form.is_valid():
            product = form.cleaned_data["product"]
            quantity = form.cleaned_data["quantity"]
            with transaction.atomic():
                order = Order.objects.create(
                    buyer=request.user,
                    farmer=product.farmer,
                    order_type=OrderType.PREORDER.value,
                    needed_by=form.cleaned_data["needed_by"],
                    notes=form.cleaned_data["notes"],
                )
                OrderItem.objects.create(
                    order=order,
                    product=product,
                    quantity=quantity,
                    unit_price=product.price,
                )
                PaymentRecord.objects.create(order=order)
            messages.success(request, "Pesanan berhasil dicatat.")
            return redirect("orders:detail", pk=order.pk)
    else:
        form = OrderForm()

    return render(
        request,
        "orders/order_form.html",
        {
            "form": form,
            "title": "Buat Pre-order",
            "order_type": OrderType.PREORDER.value,
        },
    )


@role_required(Role.CONSUMER.value)
def sisaku_list(request):
    """Katalog Sisaku khusus konsumen dari pre-order HOREKA yang dibatalkan."""
    listings = (
        SurplusListing.objects.select_related(
            "product__variety",
            "farmer",
            "source_item__order",
        )
        .filter(quantity__gt=0, product__is_active=True)
        .order_by("-created_at")
    )

    query = request.GET.get("q", "").strip()
    if query:
        listings = listings.filter(
            Q(product__name__icontains=query)
            | Q(product__variety__name__icontains=query)
            | Q(farmer__username__icontains=query)
        )

    return render(
        request,
        "orders/sisaku_list.html",
        {"listings": listings, "query": query},
    )


@role_required(Role.CONSUMER.value)
def sisaku_detail(request, pk):
    """Detail listing Sisaku dan pembuatan pesanan konsumen."""
    listing = get_object_or_404(
        SurplusListing.objects.select_related(
            "product__variety",
            "farmer",
            "source_item__order",
        ).filter(product__is_active=True),
        pk=pk,
    )

    if request.method == "POST":
        form = SurplusOrderForm(request.POST, listing=listing)
        if form.is_valid():
            quantity = form.cleaned_data["quantity"]
            with transaction.atomic():
                locked = (
                    SurplusListing.objects.select_for_update()
                    .select_related("farmer", "product", "source_item__order")
                    .get(pk=listing.pk)
                )
                if locked.quantity < quantity:
                    form.add_error(
                        "quantity",
                        f"Jumlah melebihi sisa Sisaku ({locked.quantity} pack).",
                    )
                else:
                    order = Order.objects.create(
                        buyer=request.user,
                        farmer=locked.farmer,
                        order_type=OrderType.SURPLUS.value,
                        notes=form.cleaned_data["notes"]
                        or (
                            "Pembelian Sisaku dari pesanan "
                            f"{locked.source_item.order.order_number}."
                        ),
                    )
                    OrderItem.objects.create(
                        order=order,
                        product=locked.product,
                        quantity=quantity,
                        unit_price=locked.unit_price,
                        surplus_listing=locked,
                    )
                    PaymentRecord.objects.create(order=order)
                    locked.quantity -= quantity
                    locked.save(update_fields=["quantity", "updated_at"])
                    messages.success(
                        request,
                        "Pesanan Sisaku berhasil dibuat. Lanjutkan pembayaran simulasi.",
                    )
                    return redirect("orders:detail", pk=order.pk)

            listing = SurplusListing.objects.select_related(
                "product__variety",
                "farmer",
                "source_item__order",
            ).get(pk=listing.pk)
    else:
        form = SurplusOrderForm(listing=listing)

    return render(
        request,
        "orders/sisaku_detail.html",
        {
            "listing": listing,
            "form": form,
            "can_buy": listing.quantity > 0 and listing.product.is_active,
        },
    )


def _filter_orders(request, orders):
    """Terapkan pencarian dan filter status pada daftar pesanan."""
    query = request.GET.get("q", "").strip()
    if query:
        orders = orders.filter(
            Q(order_number__icontains=query)
            | Q(buyer__username__icontains=query)
            | Q(farmer__username__icontains=query)
            | Q(items__product__name__icontains=query)
        ).distinct()
    status_filter = request.GET.get("status", "").strip()
    if status_filter in OrderStatus.values:
        orders = orders.filter(status=status_filter)
    else:
        status_filter = ""
    return orders, query, status_filter


@role_required(Role.HORECA.value, Role.CONSUMER.value)
def my_orders(request):
    orders = _order_queryset()
    if not request.user.is_superuser:
        orders = orders.filter(buyer=request.user)
    orders, query, status_filter = _filter_orders(request, orders)
    return render(
        request,
        "orders/my_orders.html",
        {
            "orders": orders,
            "query": query,
            "status_filter": status_filter,
            "status_choices": OrderStatus.choices,
        },
    )


@role_required(Role.FARMER.value)
def incoming_orders(request):
    orders = _order_queryset()
    if not request.user.is_superuser:
        orders = orders.filter(farmer=request.user)
    orders, query, status_filter = _filter_orders(request, orders)
    return render(
        request,
        "orders/incoming_orders.html",
        {
            "orders": orders,
            "query": query,
            "status_filter": status_filter,
            "status_choices": OrderStatus.choices,
        },
    )


@login_required
def order_detail(request, pk):
    order = _get_order(request, pk)
    is_farmer = order.farmer_id == request.user.pk or request.user.is_superuser
    is_buyer = order.buyer_id == request.user.pk
    pending_inspection = None
    if request.user.role == Role.QC.value:
        pending_inspection = QualityInspection.objects.filter(
            order_item__order=order,
            result__in=[QcStatus.MENUNGGU.value, QcStatus.DIPERIKSA.value],
        ).select_related("order_item__product").first()

    unread_chat = 0
    if is_buyer:
        unread_chat = order.chat_messages.filter(
            sender=order.farmer, read_at__isnull=True
        ).count()
    elif is_farmer and not request.user.is_superuser:
        unread_chat = order.chat_messages.filter(
            sender=order.buyer, read_at__isnull=True
        ).count()

    delivery = getattr(order, "delivery", None)
    return render(
        request,
        "orders/order_detail.html",
        {
            "order": order,
            "is_farmer": is_farmer,
            "is_buyer": is_buyer,
            "status_actions": (
                _status_actions(order, is_admin=request.user.is_superuser)
                if is_farmer
                else []
            ),
            "buyer_status_hint": (
                BUYER_STATUS_HINTS.get(order.status) if is_buyer else None
            ),
            "unread_chat": unread_chat,
            "can_buyer_cancel": (
                is_buyer
                and order.status
                in {
                    OrderStatus.MENUNGGU_KONFIRMASI.value,
                    OrderStatus.DIKONFIRMASI.value,
                }
            ),
            "can_buyer_receive": (
                is_buyer
                and delivery is not None
                and delivery.status == "dikirim"
                and order.status == OrderStatus.DALAM_PENGIRIMAN.value
            ),
            "can_buyer_mark_paid": (
                is_buyer
                and getattr(order, "payment", None) is not None
                and order.payment.status == PaymentStatus.BELUM_DIBAYAR.value
                and order.status != OrderStatus.DIBATALKAN.value
            ),
            "can_confirm_dp": (
                is_farmer
                and order.is_preorder
                and getattr(order, "payment", None) is not None
                and order.payment.status == PaymentStatus.MENUNGGU_KONFIRMASI.value
                and order.status != OrderStatus.DIBATALKAN.value
            ),
            "can_submit_qc": is_farmer and order.status == OrderStatus.DALAM_PRODUKSI.value,
            "can_prepare_delivery": (
                is_farmer
                and delivery is None
                and order.status == OrderStatus.QC_LOLOS.value
                and order.qc_ready
            ),
            "pending_inspection": pending_inspection,
        },
    )


@role_required(Role.FARMER.value)
def update_status(request, pk):
    order = _get_farmer_order(request, pk)
    if request.method == "POST":
        form = OrderStatusForm(
            request.POST, order=order, is_admin=request.user.is_superuser
        )
        if form.is_valid():
            new_status = form.cleaned_data["status"]
            try:
                order.transition_to(new_status)
            except ValueError as exc:
                form.add_error("status", str(exc))
            else:
                messages.success(request, "Status pesanan diperbarui.")
                return redirect("orders:detail", pk=order.pk)
    else:
        form = OrderStatusForm(order=order, is_admin=request.user.is_superuser)
    return render(
        request,
        "orders/status_form.html",
        {"form": form, "order": order, "status_label": order.get_status_display()},
    )


@role_required(Role.FARMER.value)
def update_payment(request, pk):
    order = _get_farmer_order(request, pk)
    payment, _created = PaymentRecord.objects.get_or_create(order=order)
    if request.method == "POST":
        form = PaymentForm(request.POST, instance=payment)
        if form.is_valid():
            form.save()
            messages.success(request, "Catatan pembayaran simulasi diperbarui.")
            return redirect("orders:detail", pk=order.pk)
    else:
        form = PaymentForm(instance=payment)
    return render(
        request,
        "orders/payment_form.html",
        {"form": form, "order": order},
    )


@login_required
def order_chat(request, pk):
    """Chat internal per pesanan antara pembeli dan petani."""
    order = _get_order(request, pk)
    is_buyer = order.buyer_id == request.user.pk
    is_farmer = order.farmer_id == request.user.pk
    if not (is_buyer or is_farmer or request.user.is_superuser):
        raise PermissionDenied("Chat hanya dapat diakses pembeli dan petani pesanan ini.")

    chat_messages = order.chat_messages.select_related("sender")

    if request.method == "POST":
        form = OrderMessageForm(request.POST)
        if form.is_valid():
            OrderMessage.objects.create(
                order=order,
                sender=request.user,
                body=form.cleaned_data["body"],
            )
            messages.success(request, "Pesan terkirim.")
            return redirect("orders:chat", pk=order.pk)
    else:
        form = OrderMessageForm()
        now = timezone.now()
        if is_buyer:
            chat_messages.filter(sender=order.farmer, read_at__isnull=True).update(
                read_at=now
            )
        elif is_farmer:
            chat_messages.filter(sender=order.buyer, read_at__isnull=True).update(
                read_at=now
            )

    return render(
        request,
        "orders/chat.html",
        {
            "order": order,
            "chat_messages": chat_messages,
            "form": form,
            "is_buyer": is_buyer,
            "is_farmer": is_farmer,
        },
    )


@role_required(Role.HORECA.value, Role.CONSUMER.value)
@require_POST
def buyer_cancel(request, pk):
    """Pembeli membatalkan pesanan pada tahap sebelum produksi dimulai."""
    order = get_object_or_404(Order, pk=pk, buyer=request.user)
    if order.status not in {
        OrderStatus.MENUNGGU_KONFIRMASI.value,
        OrderStatus.DIKONFIRMASI.value,
    }:
        messages.error(
            request,
            "Pesanan sudah masuk tahap produksi. Gunakan chat untuk mengajukan pembatalan ke petani.",
        )
        return redirect("orders:detail", pk=order.pk)

    with transaction.atomic():
        try:
            order.transition_to(OrderStatus.DIBATALKAN.value)
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            if order.is_preorder and request.user.role == Role.HORECA.value:
                listings = _create_surplus_listings(order)
                if listings:
                    messages.success(
                        request,
                        "Pesanan berhasil dibatalkan. Barang sudah tersedia di "
                        "Sisaku untuk konsumen.",
                    )
                else:
                    messages.success(request, "Pesanan berhasil dibatalkan.")
            else:
                _restore_surplus_stock(order)
                messages.success(request, "Pesanan berhasil dibatalkan.")
    return redirect("orders:detail", pk=order.pk)


@role_required(Role.HORECA.value, Role.CONSUMER.value)
@require_POST
def mark_payment(request, pk):
    """Pembeli menandai pembayaran simulasi agar dikonfirmasi petani."""
    order = get_object_or_404(Order, pk=pk, buyer=request.user)
    payment, _created = PaymentRecord.objects.get_or_create(order=order)

    if order.status == OrderStatus.DIBATALKAN.value:
        messages.error(request, "Pesanan sudah dibatalkan.")
    elif payment.status != PaymentStatus.BELUM_DIBAYAR.value:
        messages.info(request, "Status pembayaran sudah tercatat sebelumnya.")
    else:
        payment.status = PaymentStatus.MENUNGGU_KONFIRMASI.value
        payment.paid_amount = order.payment_amount
        if order.is_preorder:
            payment.note = (
                "Pembeli menandai DP 50% (simulasi). "
                "Menunggu konfirmasi petani sebelum produksi."
            )
        else:
            payment.note = (
                "Pembeli menandai pembayaran penuh (simulasi). "
                "Menunggu konfirmasi petani."
            )
        payment.save(update_fields=["status", "paid_amount", "note", "updated_at"])
        messages.success(
            request,
            "Pembayaran simulasi ditandai. Petani akan memeriksa catatan ini.",
        )
    return redirect("orders:detail", pk=order.pk)


@role_required(Role.FARMER.value)
@require_POST
def confirm_dp(request, pk):
    """Petani mengonfirmasi DP 50% yang sudah ditandai pembeli."""
    order = _get_farmer_order(request, pk)
    payment, _created = PaymentRecord.objects.get_or_create(order=order)

    if not order.is_preorder:
        messages.error(request, "Konfirmasi DP hanya berlaku untuk pesanan pre-order.")
    elif order.status == OrderStatus.DIBATALKAN.value:
        messages.error(request, "Pesanan sudah dibatalkan.")
    elif payment.status != PaymentStatus.MENUNGGU_KONFIRMASI.value:
        messages.info(request, "Tidak ada DP yang menunggu konfirmasi.")
    else:
        payment.status = PaymentStatus.DP_TERCATAT.value
        payment.paid_amount = order.dp_amount
        payment.note = (
            "DP 50% dikonfirmasi petani (simulasi). "
            "Sisa pembayaran diselesaikan setelah produk siap."
        )
        payment.save(update_fields=["status", "paid_amount", "note", "updated_at"])
        messages.success(request, "DP 50% berhasil dikonfirmasi (simulasi).")
    return redirect("orders:detail", pk=order.pk)
