"""Simulasi kurir dan pelacakan pengiriman (Tahap 5)."""

from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from orders.models import Order

SLA_MINUTES_DEFAULT = 120


class DeliveryStatus(models.TextChoices):
    DISIAPKAN = "disiapkan", "Disiapkan"
    DIKIRIM = "dikirim", "Dikirim"
    DITERIMA = "diterima", "Diterima"


class Delivery(models.Model):
    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name="delivery")
    courier = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="deliveries_as_courier",
        verbose_name="Akun kurir",
        help_text="Kosong jika pengiriman memakai kurir simulasi tanpa akun.",
    )
    courier_name = models.CharField(max_length=100, default="Kurir Simulasi", verbose_name="Nama kurir")
    tracking_number = models.CharField(max_length=100, blank=True, verbose_name="Nomor pelacakan")
    status = models.CharField(
        max_length=16,
        choices=DeliveryStatus.choices,
        default=DeliveryStatus.DISIAPKAN.value,
        verbose_name="Status pengiriman",
    )
    sent_at = models.DateTimeField(null=True, blank=True, verbose_name="Dikirim pada")
    received_at = models.DateTimeField(null=True, blank=True, verbose_name="Diterima pada")
    sla_started_at = models.DateTimeField(
        null=True, blank=True, verbose_name="SLA dimulai"
    )
    sla_minutes = models.PositiveIntegerField(
        default=SLA_MINUTES_DEFAULT, verbose_name="Batas SLA (menit)"
    )
    notes = models.TextField(blank=True, verbose_name="Catatan")
    assigned_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Ditugaskan pada"
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Dibuat")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Diperbarui")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Pengiriman"
        verbose_name_plural = "Pengiriman"

    def __str__(self):
        return f"{self.order.order_number} — {self.get_status_display()}"

    @property
    def courier_display(self):
        """Nama kurir untuk tampilan; pakai akun jika ada."""
        if self.courier_id:
            return self.courier.get_full_name() or self.courier.get_username()
        return self.courier_name or "Kurir Simulasi"

    @property
    def status_badge_class(self):
        return {
            DeliveryStatus.DISIAPKAN.value: "text-bg-warning",
            DeliveryStatus.DIKIRIM.value: "text-bg-info",
            DeliveryStatus.DITERIMA.value: "text-bg-success",
        }.get(self.status, "text-bg-secondary")

    @property
    def sla_deadline(self):
        """Batas waktu pengiriman; SLA dihitung sejak pengiriman disiapkan."""
        if self.sla_started_at is None:
            return None
        return self.sla_started_at + timedelta(minutes=self.sla_minutes)

    @property
    def sla_deadline_iso(self):
        return self.sla_deadline.isoformat() if self.sla_deadline else ""

    @property
    def sla_is_late(self):
        """True jika paket diterima melewati batas atau waktu sudah habis."""
        if self.sla_deadline is None:
            return False
        if (
            self.status == DeliveryStatus.DITERIMA.value
            and self.received_at is not None
        ):
            return self.received_at > self.sla_deadline
        return timezone.now() > self.sla_deadline

    @property
    def sla_remaining_minutes(self):
        """Sisa menit terhadap batas SLA; negatif berarti terlampaui."""
        if self.sla_deadline is None:
            return None
        end = (
            self.received_at
            if self.status == DeliveryStatus.DITERIMA.value and self.received_at
            else timezone.now()
        )
        return int((self.sla_deadline - end).total_seconds() // 60)

    @property
    def sla_progress_percent(self):
        """Persentase sisa SLA (0-100) untuk progress bar."""
        if not self.sla_minutes or self.sla_deadline is None:
            return 0
        remaining = self.sla_remaining_minutes
        if remaining is None:
            return 0
        return max(0, min(100, round(remaining * 100 / self.sla_minutes)))

    @property
    def sla_status_label(self):
        if self.sla_deadline is None:
            return "Belum dimulai"
        if (
            self.status == DeliveryStatus.DITERIMA.value
            and self.received_at is not None
        ):
            return "Terlambat" if self.sla_is_late else "Tepat waktu"
        return "Terlambat" if self.sla_is_late else "Berjalan"
