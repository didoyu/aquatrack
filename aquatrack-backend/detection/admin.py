from django.contrib import admin

from .models import AlertNotification, LeakDetection, MLModelEvaluation, Phase2Prediction

admin.site.register(LeakDetection)
admin.site.register(AlertNotification)
admin.site.register(MLModelEvaluation)


@admin.register(Phase2Prediction)
class Phase2PredictionAdmin(admin.ModelAdmin):
    list_display = (
        "household", "window_start", "window_end", "status", "mode",
        "anomaly_score", "threshold", "is_anomalous",
    )
    list_filter = ("status", "mode", "is_anomalous")
    search_fields = ("household__name", "model_version")
    readonly_fields = (
        "household", "model_version", "window_start", "window_end", "status",
        "mode", "anomaly_score", "threshold", "is_anomalous",
        "insufficiency_reason", "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
