"""Form pengajuan pesanan, perubahan status, dan pembayaran simulasi."""

from django import forms
from django.utils import timezone

from products.models import Product

from .models import (
    ALLOWED_TRANSITIONS,
    FARMER_MANAGEABLE_STATUSES,
    OrderStatus,
    PaymentRecord,
)


def _apply_bootstrap_styles(form):
    for field in form.fields.values():
        css_class = "form-check-input" if isinstance(field.widget, forms.CheckboxInput) else "form-control"
        field.widget.attrs.setdefault("class", css_class)


class OrderForm(forms.Form):
    """Form pre-order HOREKA dengan jendela 7–14 hari sebelum kebutuhan."""

    product = forms.ModelChoiceField(
        queryset=Product.objects.none(), label="Produk", empty_label="— Pilih produk —"
    )
    quantity = forms.IntegerField(min_value=1, label="Jumlah")
    needed_by = forms.DateField(
        label="Dibutuhkan pada",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    notes = forms.CharField(
        required=False,
        label="Catatan untuk petani",
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.select_related(
            "variety", "farmer"
        ).filter(is_active=True)
        self.fields["needed_by"].help_text = "Isi 7–14 hari sebelum produk dibutuhkan."
        _apply_bootstrap_styles(self)

    def clean_needed_by(self):
        needed = self.cleaned_data["needed_by"]
        delta = (needed - timezone.localdate()).days
        if delta < 0:
            raise forms.ValidationError("Tanggal kebutuhan tidak boleh di masa lalu.")
        if not 7 <= delta <= 14:
            raise forms.ValidationError("Pre-order harus dibuat 7–14 hari sebelum kebutuhan.")
        return needed


class OrderStatusForm(forms.Form):
    """Form perubahan status dengan pilihan yang hanya boleh dipilih petani.

    Form ini sengaja bukan ModelForm agar status lama tidak tertimpa nilai POST
    sebelum `Order.transition_to` memeriksa urutan transisi.
    """

    status = forms.ChoiceField(label="Status berikutnya", choices=())

    def __init__(self, *args, order=None, is_admin=False, **kwargs):
        super().__init__(*args, **kwargs)
        allowed = set(ALLOWED_TRANSITIONS.get(order.status, set())) if order else set()
        if not is_admin:
            allowed &= FARMER_MANAGEABLE_STATUSES
        self.fields["status"].choices = [
            (value, label) for value, label in OrderStatus.choices if value in allowed
        ]
        _apply_bootstrap_styles(self)


class OrderMessageForm(forms.Form):
    """Form kirim pesan chat pada satu pesanan."""

    body = forms.CharField(
        label="Pesan",
        max_length=1000,
        required=False,
        widget=forms.Textarea(
            attrs={
                "rows": 3,
                "placeholder": "Tulis pertanyaan atau informasi untuk pihak lain di pesanan ini…",
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap_styles(self)

    def clean_body(self):
        body = self.cleaned_data["body"].strip()
        if not body:
            raise forms.ValidationError("Pesan tidak boleh kosong.")
        return body


class PaymentForm(forms.ModelForm):
    class Meta:
        model = PaymentRecord
        fields = ("status", "paid_amount", "note")
        labels = {
            "status": "Status pembayaran",
            "paid_amount": "Jumlah yang dicatat",
            "note": "Catatan simulasi",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap_styles(self)
