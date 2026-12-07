from django.contrib import admin

from .models import IncidentCase


@admin.register(IncidentCase)
class IncidentCaseAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "kind",
        "offender_label",
        "victim_user",
        "status",
        "severity",
        "created_at",
    )
    list_filter = ("status", "severity", "kind")
    search_fields = ("title", "offender_label", "source_key", "order__order_number")
    readonly_fields = ("source_key", "created_at", "updated_at")
