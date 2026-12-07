"""Halaman Riwayat Insiden dan aksi penyelesaian lintas peran."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from orders.models import PaymentRecord, PaymentStatus

from .models import IncidentCase, IncidentKind, IncidentStatus
from .services import prepare_case, sync_cases, visible_incidents

STATUS_FILTERS = {
    "semua": ("Semua", None),
    "aktif": ("Aktif", (IncidentStatus.OPEN.value, IncidentStatus.WAITING.value)),
    "menunggu": ("Menunggu konfirmasi", (IncidentStatus.WAITING.value,)),
    "selesai": ("Selesai", (IncidentStatus.RESOLVED.value,)),
}


def _case_for_update(user, pk):
    return get_object_or_404(visible_incidents(user), pk=pk)


def _sync_buyer_payment(case, status, *, paid_amount=None, note=""):
    """Samakan status pembayaran dengan aksi insiden DP pre-order."""
    if case.kind != IncidentKind.BUYER_DP_UNPAID.value or case.order_id is None:
        return
    order = case.order
    payment, _created = PaymentRecord.objects.get_or_create(order=order)
    payment.status = status
    if paid_amount is not None:
        payment.paid_amount = paid_amount
    if note:
        payment.note = note
    payment.save(update_fields=["status", "paid_amount", "note", "updated_at"])


@login_required
def incident_list(request):
    """Riwayat insiden yang melibatkan pengguna, beserta aksinya."""
    sync_cases(request.user)

    status_filter = request.GET.get("status", "semua")
    if status_filter not in STATUS_FILTERS:
        status_filter = "semua"

    all_cases = list(visible_incidents(request.user))
    for case in all_cases:
        prepare_case(case, request.user)

    allowed = STATUS_FILTERS[status_filter][1]
    cases = [
        case for case in all_cases if allowed is None or case.status in allowed
    ]

    return render(
        request,
        "incidents/list.html",
        {
            "cases": cases,
            "status_filter": status_filter,
            "status_filters": [
                {
                    "key": key,
                    "label": label,
                    "active": key == status_filter,
                    "count": (
                        len(all_cases)
                        if allowed_values is None
                        else sum(
                            1
                            for case in all_cases
                            if case.status in allowed_values
                        )
                    ),
                }
                for key, (label, allowed_values) in STATUS_FILTERS.items()
            ],
            "active_count": sum(
                1
                for case in all_cases
                if case.status
                in {IncidentStatus.OPEN.value, IncidentStatus.WAITING.value}
            ),
            "waiting_count": sum(
                1 for case in all_cases if case.is_waiting
            ),
            "resolved_count": sum(
                1 for case in all_cases if case.is_resolved
            ),
        },
    )


@login_required
@require_POST
def claim(request, pk):
    """Pelanggar menyatakan kewajibannya sudah diselesaikan."""
    case = _case_for_update(request.user, pk)
    if not case.can_claim(request.user):
        raise PermissionDenied("Anda tidak dapat menyelesaikan insiden ini.")

    case.status = IncidentStatus.WAITING.value
    case.claimed_at = timezone.now()
    case.note = request.POST.get("note", "").strip()
    case.save(update_fields=["status", "claimed_at", "note", "updated_at"])

    if case.kind == IncidentKind.BUYER_DP_UNPAID.value and case.order_id:
        _sync_buyer_payment(
            case,
            PaymentStatus.MENUNGGU_KONFIRMASI.value,
            paid_amount=case.order.payment_amount,
            note=(
                "DP 50% ditandai melalui Riwayat Insiden (simulasi). "
                "Menunggu konfirmasi petani."
            ),
        )

    messages.success(
        request,
        "Kewajiban ditandai selesai. Menunggu konfirmasi pihak yang dirugikan.",
    )
    return redirect("incidents:list")


@login_required
@require_POST
def confirm(request, pk):
    """Pihak yang dirugikan menerima penyelesaian dan menutup insiden."""
    case = _case_for_update(request.user, pk)
    if not case.can_confirm(request.user):
        raise PermissionDenied("Anda tidak dapat mengonfirmasi insiden ini.")

    case.status = IncidentStatus.RESOLVED.value
    case.confirmed_at = timezone.now()
    case.confirmed_by = request.user
    case.save(
        update_fields=["status", "confirmed_at", "confirmed_by", "updated_at"]
    )

    if case.kind == IncidentKind.BUYER_DP_UNPAID.value and case.order_id:
        _sync_buyer_payment(
            case,
            PaymentStatus.DP_TERCATAT.value,
            paid_amount=case.order.dp_amount,
            note=(
                "DP 50% dikonfirmasi melalui Riwayat Insiden (simulasi). "
                "Sisa pembayaran diselesaikan setelah produk siap."
            ),
        )

    messages.success(request, "Insiden selesai dan pengingat sudah dihapus.")
    return redirect("incidents:list")


@login_required
@require_POST
def reject(request, pk):
    """Pihak yang dirugikan menolak penyelesaian dan membuka insiden lagi."""
    case = _case_for_update(request.user, pk)
    if not case.can_reject(request.user):
        raise PermissionDenied("Anda tidak dapat menolak insiden ini.")

    reason = request.POST.get("reason", "").strip()
    if not reason:
        messages.error(request, "Tuliskan alasan penolakan agar pelanggar tahu yang harus diperbaiki.")
        return redirect("incidents:list")

    case.status = IncidentStatus.OPEN.value
    case.claimed_at = None
    case.note = reason
    case.save(update_fields=["status", "claimed_at", "note", "updated_at"])

    if case.kind == IncidentKind.BUYER_DP_UNPAID.value:
        _sync_buyer_payment(
            case,
            PaymentStatus.BELUM_DIBAYAR.value,
            paid_amount=0,
            note=f"DP ditolak melalui Riwayat Insiden: {reason}",
        )

    messages.warning(request, "Penyelesaian ditolak. Insiden dibuka kembali.")
    return redirect("incidents:list")


@login_required
def incident_detail(request, pk):
    """Tampilkan satu insiden dan aksinya."""
    case = _case_for_update(request.user, pk)
    prepare_case(case, request.user)
    return render(request, "incidents/detail.html", {"case": case})
