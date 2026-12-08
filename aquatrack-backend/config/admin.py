from django.contrib.admin import AdminSite
from django.contrib.admin.apps import AdminConfig


class SuperuserAdminSite(AdminSite):
    site_header = "AquaTrack Administration"
    site_title = "AquaTrack Admin"
    index_title = "System Administration"

    def has_permission(self, request):
        return bool(request.user.is_active and request.user.is_superuser)

    def get_app_list(self, request, app_label=None):
        app_list = super().get_app_list(request, app_label)
        for app in app_list:
            if app["app_label"] == "monitoring":
                app["models"].sort(
                    key=lambda model: (model["object_name"] != "WaterReading", model["name"].lower())
                )
        return app_list


class SuperuserAdminConfig(AdminConfig):
    default_site = "config.admin.SuperuserAdminSite"