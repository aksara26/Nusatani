"""Pengumpulan insiden dari data sumber dan sinkronisasi ke Riwayat Insiden.

Insiden aktif dihitung dari data yang sudah ada (pengiriman, QC, pembayaran,
pembiayaan, pendampingan). Saat pertama kali terdeteksi, insiden disalin ke
``IncidentCase`` agar tidak hilang sebelum pihak yang dirugikan mengonfirmasi.
"""

from datetime import timedelta
from decimal import Decimal

from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from accounts.roles import Role

from .models import IncidentCase, IncidentKind, IncidentSeverity, IncidentStatus

# Tenggang simulasi sebelum sebuah proses dianggap menggantung.
BUYER_DP_GRACE = timedelta(days=1)
QC_PENDING_GRACE = timedelta(hours=24)
BANK_PENDING_GRACE = timedelta(days=3)

# Status pesanan yang masih menjadi tanggung jawab petani.
FARMER_RESPONSIBLE_STATUSES = {
    "dikonfirmasi",
    "dalam_produksi",
    "menunggu_qc",
    "qc_lolos",
    "siap_dikirim",
    "dalam_pengiriman",
}

CONSEQUENCES = {
    IncidentKind.COURIER_LATE.value: "Garansi ganti baru dari 3PL (simulasi)",
    IncidentKind.FARMER_QC_REJECTED.value: "Ganti produk / produksi ulang",
    IncidentKind.FARMER_OVERDUE.value: "Tindakan perbaikan",
    IncidentKind.QC_PENDING.value: "Selesaikan pemeriksaan QC",
    IncidentKind.BANK_PENDING.value: "Selesaikan keputusan pembiayaan",
    IncidentKind.MENTOR_MISSED.value: "Jadwalkan ulang / selesaikan sesi",
}

SEVERITIES = {
    IncidentKind.COURIER_LATE.value: IncidentSeverity.DANGER.value,
    IncidentKind.FARMER_QC_REJECTED.value: IncidentSeverity.DANGER.value,
    IncidentKind.FARMER_OVERDUE.value: IncidentSeverity.DANGER.value,
    IncidentKind.BUYER_DP_UNPAID.value: IncidentSeverity.WARNING.value,
    IncidentKind.QC_PENDING.value: IncidentSeverity.WARNING.value,
    IncidentKind.BANK_PENDING.value: IncidentSeverity.WARNING.value,
    IncidentKind.MENTOR_MISSED.value: IncidentSeverity.DANGER.value,
}


def format_rupiah(value):
    """Format rupiah ringkas tanpa desimal, mis. Rp66.000."""
    try:
        number = int(Decimal(value))
    except (TypeError, ValueError):
        number = 0
    return "Rp" + f"{number:,}".replace(",", ".")


def _draft(
    *,
    source_key,
    kind,
    offender_user,
    offender_label,
    offender_role,
    victim_user,
    order,
    title,
    description,
    consequence,
    severity,
    amount=None,
    url="",
    victim_url="",
    initial_status=IncidentStatus.OPEN.value,
):
    return {
        "source_key": source_key,
        "kind": kind,
        "offender_user": offender_user,
        "offender_label": offender_label,
        "offender_role": offender_role,
        "victim_user": victim_user,
        "order": order,
        "title": title,
        "description": description,
        "consequence": consequence,
        "severity": severity,
        "amount": amount,
        "url": url,
        "victim_url": victim_url,
        "initial_status": initial_status,
    }


def _order_url(order):
    return reverse("orders:detail", args=[order.pk])


def _delivery_url(delivery):
    return reverse("deliveries:detail", args=[delivery.pk])


def _farmer_qc_rejected_draft(order):
    """Insiden petani ketika produknya ditolak QC."""
    if order.status != "qc_ditolak":
        return None
    return _draft(
        source_key=f"farmer-qc-rejected:{order.pk}",
        kind=IncidentKind.FARMER_QC_REJECTED.value,
        offender_user=order.farmer,
        offender_label=order.farmer.username,
        offender_role=Role.FARMER.value,
        victim_user=order.buyer,
        order=order,
        title="Produk ditolak QC",
        description=(
            f"Pesanan {order.order_number} ditolak QC dan perlu diganti "
            "atau diproduksi ulang."
        ),
        consequence=CONSEQUENCES[IncidentKind.FARMER_QC_REJECTED.value],
        severity=SEVERITIES[IncidentKind.FARMER_QC_REJECTED.value],
        url=_order_url(order),
        victim_url=_order_url(order),
    )


def _farmer_overdue_draft(order, *, today=None):
    """Insiden petani ketika pesanan melewati tanggal kebutuhan."""
    today = today or timezone.localdate()
    if not order.needed_by or order.needed_by >= today:
        return None
    if order.status not in FARMER_RESPONSIBLE_STATUSES:
        return None
    payment = getattr(order, "payment", None)
    if order.is_preorder and (
        payment is None or payment.status == "belum_dibayar"
    ):
        # Petani belum bisa memproduksi sebelum DP pembeli tercatat.
        return None
    return _draft(
        source_key=f"farmer-overdue:{order.pk}",
        kind=IncidentKind.FARMER_OVERDUE.value,
        offender_user=order.farmer,
        offender_label=order.farmer.username,
        offender_role=Role.FARMER.value,
        victim_user=order.buyer,
        order=order,
        title="Pesanan melewati tenggat",
        description=(
            f"Pesanan {order.order_number} melewati tanggal kebutuhan "
            f"{order.needed_by:%d %b %Y} dan belum selesai."
        ),
        consequence=CONSEQUENCES[IncidentKind.FARMER_OVERDUE.value],
        severity=SEVERITIES[IncidentKind.FARMER_OVERDUE.value],
        url=_order_url(order),
        victim_url=_order_url(order),
    )


def _buyer_dp_unpaid_draft(order, *, now=None):
    """Insiden pembeli ketika DP pre-order belum tercatat."""
    now = now or timezone.now()
    if not order.is_preorder or order.status in {"dibatalkan", "selesai"}:
        return None
    if order.created_at > now - BUYER_DP_GRACE:
        return None
    payment = getattr(order, "payment", None)
    if payment is not None and payment.status != "belum_dibayar":
        return None
    amount = order.dp_amount
    return _draft(
        source_key=f"buyer-dp-unpaid:{order.pk}",
        kind=IncidentKind.BUYER_DP_UNPAID.value,
        offender_user=order.buyer,
        offender_label=order.buyer.username,
        offender_role=order.buyer.role,
        victim_user=order.farmer,
        order=order,
        title="DP pre-order belum tercatat",
        description=(
            f"Pre-order {order.order_number} belum mencatat DP 50% "
            "sebagai jaminan produksi."
        ),
        consequence=f"DP 50% — {format_rupiah(amount)}",
        severity=SEVERITIES[IncidentKind.BUYER_DP_UNPAID.value],
        amount=amount,
        url=_order_url(order),
        victim_url=_order_url(order),
    )


def _farmer_drafts(user):
    from bankku.models import FinancingApplication, FinancingApplicationStatus
    from mentorship.models import Mentorship, MentorshipStatus
    from orders.models import Order
    from quality_control.models import QcStatus, QualityInspection

    now = timezone.now()
    today = timezone.localdate()
    drafts = []

    orders = list(
        Order.objects.filter(farmer=user)
        .select_related("buyer", "payment")
        .prefetch_related("items")
    )
    for order in orders:
        for helper in (_farmer_qc_rejected_draft,):
            draft = helper(order)
            if draft:
                drafts.append(draft)
        draft = _farmer_overdue_draft(order, today=today)
        if draft:
            drafts.append(draft)
        draft = _buyer_dp_unpaid_draft(order, now=now)
        if draft:
            drafts.append(draft)

    inspections = (
        QualityInspection.objects.filter(
            order_item__order__farmer=user,
            result__in=[QcStatus.MENUNGGU.value, QcStatus.DIPERIKSA.value],
            created_at__lt=now - QC_PENDING_GRACE,
        )
        .select_related("order_item__order", "inspector")
        .order_by("created_at")
    )
    for inspection in inspections:
        order = inspection.order_item.order
        offender = inspection.inspector
        drafts.append(
            _draft(
                source_key=f"qc-pending:{inspection.pk}",
                kind=IncidentKind.QC_PENDING.value,
                offender_user=offender,
                offender_label=(
                    offender.username if offender else "Petugas QC (simulasi)"
                ),
                offender_role=Role.QC.value,
                victim_user=user,
                order=order,
                title="Pemeriksaan QC menggantung",
                description=(
                    f"Pemeriksaan QC untuk pesanan {order.order_number} "
                    "belum selesai dan perlu ditindaklanjuti."
                ),
                consequence=CONSEQUENCES[IncidentKind.QC_PENDING.value],
                severity=SEVERITIES[IncidentKind.QC_PENDING.value],
                url=reverse("quality_control:inspect", args=[inspection.pk]),
                victim_url=_order_url(order),
            )
        )

    applications = (
        FinancingApplication.objects.filter(
            farmer=user,
            status=FinancingApplicationStatus.DIAJUKAN.value,
            created_at__lt=now - BANK_PENDING_GRACE,
        )
        .select_related("farmer", "asset")
        .order_by("created_at")
    )
    for application in applications:
        drafts.append(
            _draft(
                source_key=f"bank-pending:{application.pk}",
                kind=IncidentKind.BANK_PENDING.value,
                offender_user=None,
                offender_label="BANK / Mitra Pembiayaan (simulasi)",
                offender_role=Role.BANK.value,
                victim_user=user,
                order=None,
                title="Keputusan pembiayaan menggantung",
                description=(
                    f"Pengajuan pembiayaan {application.farmer.username} "
                    "belum diputuskan dan perlu ditindaklanjuti."
                ),
                consequence=CONSEQUENCES[IncidentKind.BANK_PENDING.value],
                severity=SEVERITIES[IncidentKind.BANK_PENDING.value],
                url=reverse("bankku:dashboard"),
                victim_url=reverse("bankku:my_performance"),
            )
        )

    mentorships = (
        Mentorship.objects.filter(
            farmer=user,
            status=MentorshipStatus.DIJADWALKAN.value,
            scheduled_at__lt=now,
        )
        .select_related("mentor")
        .order_by("scheduled_at")
    )
    for mentorship in mentorships:
        drafts.append(
            _draft(
                source_key=f"mentor-missed:{mentorship.pk}",
                kind=IncidentKind.MENTOR_MISSED.value,
                offender_user=mentorship.mentor,
                offender_label=mentorship.mentor.username,
                offender_role=Role.MENTOR.value,
                victim_user=user,
                order=None,
                title="Sesi pendampingan terlewat",
                description=(
                    f"Sesi “{mentorship.topic}” sudah lewat jadwal tetapi "
                    "masih berstatus dijadwalkan."
                ),
                consequence=CONSEQUENCES[IncidentKind.MENTOR_MISSED.value],
                severity=SEVERITIES[IncidentKind.MENTOR_MISSED.value],
                url=reverse("mentorship:detail", args=[mentorship.pk]),
                victim_url=reverse("mentorship:detail", args=[mentorship.pk]),
            )
        )

    return drafts


def _courier_late_draft(delivery):
    """Insiden keterlambatan yang menjadi tanggung jawab kurir."""
    order = delivery.order
    courier = delivery.courier
    if courier is not None:
        offender_label = f"Kurir ({delivery.courier_display})"
        initial_status = IncidentStatus.OPEN.value
    else:
        offender_label = f"Kurir simulasi ({delivery.courier_name})"
        # Tanpa akun kurir, pembeli dapat langsung mengonfirmasi penyelesaian.
        initial_status = IncidentStatus.WAITING.value
    return _draft(
        source_key=f"delivery-late:{delivery.pk}",
        kind=IncidentKind.COURIER_LATE.value,
        offender_user=courier,
        offender_label=offender_label,
        offender_role=Role.COURIER.value,
        victim_user=order.buyer,
        order=order,
        title="Pengiriman terlambat",
        description=(
            f"Paket untuk pesanan {order.order_number} melewati "
            "batas SLA pengiriman simulasi."
        ),
        consequence=CONSEQUENCES[IncidentKind.COURIER_LATE.value],
        severity=SEVERITIES[IncidentKind.COURIER_LATE.value],
        url=_delivery_url(delivery),
        victim_url=_delivery_url(delivery),
        initial_status=initial_status,
    )


def _buyer_drafts(user):
    from deliveries.models import Delivery
    from orders.models import Order

    now = timezone.now()
    today = timezone.localdate()
    drafts = []

    orders = list(
        Order.objects.filter(buyer=user)
        .select_related("farmer", "payment")
        .prefetch_related("items")
    )
    for order in orders:
        draft = _farmer_qc_rejected_draft(order)
        if draft:
            drafts.append(draft)
        draft = _farmer_overdue_draft(order, today=today)
        if draft:
            drafts.append(draft)
        draft = _buyer_dp_unpaid_draft(order, now=now)
        if draft:
            drafts.append(draft)

    deliveries = (
        Delivery.objects.filter(
            order__buyer=user,
            sla_started_at__isnull=False,
        )
        .select_related("order__farmer", "order__buyer", "courier")
        .order_by("sla_started_at")
    )
    for delivery in deliveries:
        if not delivery.sla_is_late:
            continue
        drafts.append(_courier_late_draft(delivery))

    return drafts


def _courier_drafts(user):
    """Insiden keterlambatan untuk pengiriman yang ditugaskan ke kurir ini."""
    from deliveries.models import Delivery

    drafts = []
    deliveries = (
        Delivery.objects.filter(
            courier=user,
            sla_started_at__isnull=False,
        )
        .select_related("order__buyer", "order__farmer", "courier")
        .order_by("sla_started_at")
    )
    for delivery in deliveries:
        if not delivery.sla_is_late:
            continue
        drafts.append(_courier_late_draft(delivery))
    return drafts


def _qc_drafts(user):
    from quality_control.models import QcStatus, QualityInspection

    now = timezone.now()
    drafts = []
    inspections = (
        QualityInspection.objects.filter(
            Q(inspector=user) | Q(inspector__isnull=True),
            result__in=[QcStatus.MENUNGGU.value, QcStatus.DIPERIKSA.value],
            created_at__lt=now - QC_PENDING_GRACE,
        )
        .select_related("order_item__order", "order_item__order__farmer", "inspector")
        .order_by("created_at")
    )
    for inspection in inspections:
        order = inspection.order_item.order
        offender = inspection.inspector
        if offender and offender.pk != user.pk:
            continue
        drafts.append(
            _draft(
                source_key=f"qc-pending:{inspection.pk}",
                kind=IncidentKind.QC_PENDING.value,
                offender_user=offender,
                offender_label=(
                    offender.username if offender else "Petugas QC (simulasi)"
                ),
                offender_role=Role.QC.value,
                victim_user=order.farmer,
                order=order,
                title="Pemeriksaan QC menggantung",
                description=(
                    f"Pemeriksaan QC untuk pesanan {order.order_number} "
                    "belum selesai dan perlu ditindaklanjuti."
                ),
                consequence=CONSEQUENCES[IncidentKind.QC_PENDING.value],
                severity=SEVERITIES[IncidentKind.QC_PENDING.value],
                url=reverse("quality_control:inspect", args=[inspection.pk]),
                victim_url=_order_url(order),
            )
        )
    return drafts


def _bank_drafts():
    from bankku.models import FinancingApplication, FinancingApplicationStatus

    now = timezone.now()
    drafts = []
    applications = (
        FinancingApplication.objects.filter(
            status=FinancingApplicationStatus.DIAJUKAN.value,
            created_at__lt=now - BANK_PENDING_GRACE,
        )
        .select_related("farmer", "asset")
        .order_by("created_at")
    )
    for application in applications:
        drafts.append(
            _draft(
                source_key=f"bank-pending:{application.pk}",
                kind=IncidentKind.BANK_PENDING.value,
                offender_user=None,
                offender_label="BANK / Mitra Pembiayaan (simulasi)",
                offender_role=Role.BANK.value,
                victim_user=application.farmer,
                order=None,
                title="Keputusan pembiayaan menggantung",
                description=(
                    f"Pengajuan pembiayaan {application.farmer.username} "
                    "belum diputuskan dan perlu ditindaklanjuti."
                ),
                consequence=CONSEQUENCES[IncidentKind.BANK_PENDING.value],
                severity=SEVERITIES[IncidentKind.BANK_PENDING.value],
                url=reverse("bankku:dashboard"),
                victim_url=reverse("bankku:my_performance"),
            )
        )
    return drafts


def _mentor_drafts(user):
    from mentorship.models import Mentorship, MentorshipStatus

    now = timezone.now()
    drafts = []
    mentorships = (
        Mentorship.objects.filter(
            mentor=user,
            status=MentorshipStatus.DIJADWALKAN.value,
            scheduled_at__lt=now,
        )
        .select_related("farmer")
        .order_by("scheduled_at")
    )
    for mentorship in mentorships:
        drafts.append(
            _draft(
                source_key=f"mentor-missed:{mentorship.pk}",
                kind=IncidentKind.MENTOR_MISSED.value,
                offender_user=user,
                offender_label=user.username,
                offender_role=Role.MENTOR.value,
                victim_user=mentorship.farmer,
                order=None,
                title="Sesi pendampingan terlewat",
                description=(
                    f"Sesi “{mentorship.topic}” sudah lewat jadwal tetapi "
                    "masih berstatus dijadwalkan."
                ),
                consequence=CONSEQUENCES[IncidentKind.MENTOR_MISSED.value],
                severity=SEVERITIES[IncidentKind.MENTOR_MISSED.value],
                url=reverse("mentorship:detail", args=[mentorship.pk]),
                victim_url=reverse("mentorship:detail", args=[mentorship.pk]),
            )
        )
    return drafts


def collect_for_user(user):
    """Kumpulkan insiden aktif yang melibatkan pengguna.

    Hasilnya berupa draft (belum tentu tersimpan) dan sudah dipecah per
    ``source_key`` agar tidak ada duplikat.
    """
    role = getattr(user, "role", "")
    if role == Role.ADMIN.value:
        return []

    if role == Role.FARMER.value:
        drafts = _farmer_drafts(user)
    elif role in {Role.HORECA.value, Role.CONSUMER.value}:
        drafts = _buyer_drafts(user)
    elif role == Role.COURIER.value:
        drafts = _courier_drafts(user)
    elif role == Role.QC.value:
        drafts = _qc_drafts(user)
    elif role == Role.BANK.value:
        drafts = _bank_drafts()
    elif role == Role.MENTOR.value:
        drafts = _mentor_drafts(user)
    else:
        drafts = []

    by_key = {}
    for draft in drafts:
        by_key[draft["source_key"]] = draft
    return list(by_key.values())


def sync_cases(user):
    """Simpan insiden baru yang terdeteksi untuk pengguna.

    Insiden yang sudah pernah tercatat tidak diubah. Dengan begitu status
    ``selesai`` tetap final dan insiden yang sedang menunggu konfirmasi tidak
    hilang hanya karena data sumbernya berubah.
    """
    drafts = collect_for_user(user)
    if not drafts:
        return 0

    keys = [draft["source_key"] for draft in drafts]
    existing = set(
        IncidentCase.objects.filter(source_key__in=keys).values_list(
            "source_key", flat=True
        )
    )

    now = timezone.now()
    new_cases = []
    for draft in drafts:
        if draft["source_key"] in existing:
            continue
        initial_status = draft.pop("initial_status", IncidentStatus.OPEN.value)
        new_cases.append(
            IncidentCase(
                status=initial_status,
                claimed_at=(
                    now if initial_status == IncidentStatus.WAITING.value else None
                ),
                **draft,
            )
        )

    if new_cases:
        IncidentCase.objects.bulk_create(new_cases, ignore_conflicts=True)
    return len(new_cases)


def visible_incidents(user):
    """Query insiden yang boleh dilihat pengguna.

    Pelanggar melihat insidennya, korban melihat insiden yang menimpanya, dan
    pelanggaran tanpa akun (bank/QC) terlihat oleh peran terkait.
    """
    role = getattr(user, "role", "")
    if role == Role.ADMIN.value:
        return IncidentCase.objects.none()

    return IncidentCase.objects.select_related(
        "offender_user", "victim_user", "order", "confirmed_by"
    ).filter(
        Q(offender_user=user)
        | Q(victim_user=user)
        | Q(offender_user__isnull=True, offender_role=role)
    )


def prepare_case(case, user):
    """Tempelkan hasil evaluasi hak akses agar mudah dipakai template."""
    case.ui_link = case.link_for(user)
    case.can_claim_now = case.can_claim(user)
    case.can_confirm_now = case.can_confirm(user)
    case.can_reject_now = case.can_reject(user)
    case.is_offender_view = case.offender_user_id == user.pk
    return case


def active_incidents(user):
    """Semua insiden yang masih membutuhkan perhatian."""
    sync_cases(user)
    cases = list(
        visible_incidents(user).filter(
            status__in=[
                IncidentStatus.OPEN.value,
                IncidentStatus.WAITING.value,
            ]
        )
    )
    cases.sort(
        key=lambda case: (
            case.severity != IncidentSeverity.DANGER.value,
            -case.created_at.timestamp(),
        )
    )
    return cases


def dashboard_summary(user, limit=5):
    """Ringkasan pengingat untuk kartu dashboard."""
    cases = active_incidents(user)
    for case in cases:
        prepare_case(case, user)
    return {
        "items": cases[:limit],
        "active_count": len(cases),
        "waiting_count": sum(1 for case in cases if case.is_waiting),
        "open_count": sum(1 for case in cases if case.is_open),
    }
