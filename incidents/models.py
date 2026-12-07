"""Insiden lintas peran dan alur penyelesaiannya.

Insiden dibuat dari data sumber (pengiriman, QC, pembayaran, pembiayaan,
pendampingan). Setelah tercatat, insiden tidak hilang sampai pelanggar
menyelesaikan kewajibannya dan pihak yang dirugikan mengonfirmasi.
"""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class IncidentKind(models.TextChoices):
    COURIER_LATE = "courier_late", "Pengiriman terlambat"
    FARMER_QC_REJECTED = "farmer_qc_rejected", "Produk ditolak QC"
    FARMER_OVERDUE = "farmer_overdue", "Pesanan melewati tenggat"
    BUYER_DP_UNPAID = "buyer_dp_unpaid", "DP pre-order belum tercatat"
    QC_PENDING = "qc_pending", "Pemeriksaan QC menggantung"
    BANK_PENDING = "bank_pending", "Keputusan pembiayaan menggantung"
    MENTOR_MISSED = "mentor_missed", "Sesi pendampingan terlewat"


class IncidentStatus(models.TextChoices):
    OPEN = "terbuka", "Terbuka"
    WAITING = "menunggu_konfirmasi", "Menunggu konfirmasi"
    RESOLVED = "selesai", "Selesai"


class IncidentSeverity(models.TextChoices):
    DANGER = "danger", "Perlu tindakan"
    WARNING = "warning", "Pengingat"


class IncidentCase(models.Model):
    """Satu insiden yang melibatkan pelanggar dan pihak yang dirugikan."""

    source_key = models.CharField(
        max_length=80,
        unique=True,
        verbose_name="Kunci sumber",
        help_text="Mencegah satu kejadian tercatat dua kali.",
    )
    kind = models.CharField(max_length=32, choices=IncidentKind.choices, verbose_name="Jenis insiden")
    offender_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="incidents_as_offender",
        verbose_name="Pelanggar",
        help_text="Kosong untuk pelanggar tanpa akun, mis. kurir simulasi atau bank.",
    )
    offender_label = models.CharField(max_length=150, verbose_name="Nama pelanggar")
    offender_role = models.CharField(max_length=32, blank=True, verbose_name="Peran pelanggar")
    victim_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="incidents_as_victim",
        verbose_name="Pihak yang dirugikan",
    )
    order = models.ForeignKey(
        "orders.Order",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="incidents",
        verbose_name="Pesanan terkait",
    )
    title = models.CharField(max_length=150, verbose_name="Judul")
    description = models.TextField(blank=True, verbose_name="Keterangan")
    consequence = models.CharField(max_length=200, verbose_name="Konsekuensi")
    severity = models.CharField(
        max_length=16,
        choices=IncidentSeverity.choices,
        default=IncidentSeverity.DANGER.value,
        verbose_name="Tingkat",
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
        verbose_name="Nominal konsekuensi",
    )
    url = models.CharField(max_length=200, blank=True, verbose_name="Tautan pelanggar")
    victim_url = models.CharField(max_length=200, blank=True, verbose_name="Tautan korban")
    status = models.CharField(
        max_length=32,
        choices=IncidentStatus.choices,
        default=IncidentStatus.OPEN.value,
        verbose_name="Status",
    )
    note = models.TextField(blank=True, verbose_name="Catatan")
    claimed_at = models.DateTimeField(null=True, blank=True, verbose_name="Diselesaikan pelanggar pada")
    confirmed_at = models.DateTimeField(null=True, blank=True, verbose_name="Dikonfirmasi pada")
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="incidents_confirmed",
        verbose_name="Dikonfirmasi oleh",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Dicatat pada")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Diperbarui")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Insiden"
        verbose_name_plural = "Insiden"

    def __str__(self):
        return f"{self.title} — {self.offender_label}"

    @property
    def is_open(self):
        return self.status == IncidentStatus.OPEN.value

    @property
    def is_waiting(self):
        return self.status == IncidentStatus.WAITING.value

    @property
    def is_resolved(self):
        return self.status == IncidentStatus.RESOLVED.value

    @property
    def status_chip_class(self):
        return {
            IncidentStatus.OPEN.value: "chip--dibatalkan",
            IncidentStatus.WAITING.value: "chip--menunggu",
            IncidentStatus.RESOLVED.value: "chip--selesai",
        }.get(self.status, "chip--netral")

    @property
    def can_be_claimed_by_role(self):
        """Pelanggaran tanpa akun (mis. bank) dapat diklaim peran terkait."""
        return self.offender_user_id is None and bool(self.offender_role)

    def can_claim(self, user):
        if self.status != IncidentStatus.OPEN.value:
            return False
        if self.offender_user_id:
            return self.offender_user_id == user.pk
        return bool(self.offender_role) and self.offender_role == getattr(user, "role", "")

    def can_confirm(self, user):
        return self.status == IncidentStatus.WAITING.value and self.victim_user_id == user.pk

    def can_reject(self, user):
        return self.can_confirm(user)

    def link_for(self, user):
        if self.victim_user_id == user.pk and self.victim_url:
            return self.victim_url
        return self.url
