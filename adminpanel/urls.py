
from django.urls import path

from .views import (
    StaffListCreateAPIView,
    StaffUpdateAPIView,
    StaffPasswordResetAPIView,
    AuditLogListAPIView,
    AdminDashboardAPIView,
)


urlpatterns = [
    path(
        "staff/",
        StaffListCreateAPIView.as_view(),
        name="admin-staff-list-create",
    ),

    path(
        "staff/<int:pk>/",
        StaffUpdateAPIView.as_view(),
        name="admin-staff-update",
    ),

    path(
        "staff/<int:pk>/reset-password/",
        StaffPasswordResetAPIView.as_view(),
        name="admin-staff-reset-password",
    ),

    path(
        "audit-logs/",
        AuditLogListAPIView.as_view(),
        name="admin-audit-logs",
    ),

    path(
        "dashboard/",
        AdminDashboardAPIView.as_view(),
        name="admin-dashboard",
    ),
]
