
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Q

from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.filters import SearchFilter
from rest_framework.exceptions import ValidationError

from .models import AuditLog
from .permissions import IsAdminUser

from .serializers import (
    StaffSerializer,
    CreateStaffSerializer,
    UpdateStaffSerializer,
    ResetStaffPasswordSerializer,
    AuditLogSerializer,
    AdminDashboardSerializer,
)


def cms_staff_queryset():
    """Return users who have at least one CMS staff profile."""

    return User.objects.filter(
        is_staff=False
    ).filter(
        Q(doctor_profile__isnull=False)
        | Q(receptionist_profile__isnull=False)
        | Q(pharmacist_profile__isnull=False)
        | Q(labtechnician_profile__isnull=False)
    ).distinct()


def staff_management_queryset():
    """Return CMS staff accounts and Admin accounts."""

    return User.objects.filter(
        Q(is_staff=True) |
        (
            Q(is_staff=False) &
            (
                Q(doctor_profile__isnull=False)
                | Q(receptionist_profile__isnull=False)
                | Q(pharmacist_profile__isnull=False)
                | Q(labtechnician_profile__isnull=False)
            )
        )
    ).distinct()


def create_audit_log(
    performed_by,
    target_user,
    action,
    description,
):
    return AuditLog.objects.create(
        performed_by=performed_by,
        target_user=target_user,
        action=action,
        description=description,
    )


class StaffListCreateAPIView(generics.ListCreateAPIView):

    permission_classes = [IsAdminUser]
    filter_backends = [SearchFilter]

    search_fields = [
        "username",
        "first_name",
        "last_name",
        "email",
    ]

    def get_queryset(self):
        return staff_management_queryset().order_by("-date_joined")

    def get_serializer_class(self):
        if self.request.method == "POST":
            return CreateStaffSerializer

        return StaffSerializer

    @transaction.atomic
    def create(self, request, *args, **kwargs):

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = serializer.save()

        create_audit_log(
            performed_by=request.user,
            target_user=user,
            action="STAFF_CREATED",
            description=f"Created staff account: {user.username}",
        )

        response_data = StaffSerializer(
            user,
            context=self.get_serializer_context(),
        ).data

        return Response(
            response_data,
            status=status.HTTP_201_CREATED,
        )


class StaffUpdateAPIView(generics.UpdateAPIView):

    permission_classes = [IsAdminUser]
    serializer_class = UpdateStaffSerializer

    http_method_names = [
        "patch",
        "put",
        "head",
        "options",
    ]

    def get_queryset(self):
        return staff_management_queryset()

    @transaction.atomic
    def perform_update(self, serializer):

        target_user = serializer.instance
        old_is_active = target_user.is_active
        new_is_active = serializer.validated_data.get(
            "is_active",
            old_is_active,
        )

        # Admin-specific protections.
        if target_user.is_staff and old_is_active and not new_is_active:

            # An Admin cannot deactivate their own account.
            if target_user.pk == self.request.user.pk:
                raise ValidationError(
                    "You cannot deactivate your own Admin account."
                )

            # Lock active Admin records before checking the count.
            active_admins = User.objects.select_for_update().filter(
                is_staff=True,
                is_active=True,
            )

            if active_admins.count() <= 1:
                raise ValidationError(
                    "Cannot deactivate this account. "
                    "At least one active Admin must remain."
                )

        user = serializer.save()

        if old_is_active != user.is_active:

            if user.is_active:
                action = "STAFF_ACTIVATED"
                description = (
                    f"Activated staff account: {user.username}"
                )
            else:
                action = "STAFF_DEACTIVATED"
                description = (
                    f"Deactivated staff account: {user.username}"
                )

        else:
            action = "STAFF_UPDATED"
            description = (
                f"Updated staff details: {user.username}"
            )

        create_audit_log(
            performed_by=self.request.user,
            target_user=user,
            action=action,
            description=description,
        )


class StaffPasswordResetAPIView(generics.UpdateAPIView):

    permission_classes = [IsAdminUser]
    serializer_class = ResetStaffPasswordSerializer

    http_method_names = [
        "patch",
        "head",
        "options",
    ]

    def get_queryset(self):
        return staff_management_queryset().filter(
            is_superuser=False
        )

    @transaction.atomic
    def perform_update(self, serializer):

        user = serializer.save()

        create_audit_log(
            performed_by=self.request.user,
            target_user=user,
            action="PASSWORD_RESET",
            description=(
                f"Password reset for staff account: {user.username}"
            ),
        )


class AuditLogListAPIView(generics.ListAPIView):

    serializer_class = AuditLogSerializer
    permission_classes = [IsAdminUser]

    def get_queryset(self):

        return AuditLog.objects.select_related(
            "performed_by",
            "target_user",
        ).order_by("-timestamp")


class AdminDashboardAPIView(generics.GenericAPIView):

    permission_classes = [IsAdminUser]
    serializer_class = AdminDashboardSerializer

    def get(self, request, *args, **kwargs):

        doctors = User.objects.filter(
            is_staff=False,
            doctor_profile__isnull=False,
        )

        receptionists = User.objects.filter(
            is_staff=False,
            receptionist_profile__isnull=False,
        )

        pharmacists = User.objects.filter(
            is_staff=False,
            pharmacist_profile__isnull=False,
        )

        lab_technicians = User.objects.filter(
            is_staff=False,
            labtechnician_profile__isnull=False,
        )

        staff = cms_staff_queryset()

        dashboard_data = {
            "total_staff": staff.count(),

            "total_doctors": doctors.distinct().count(),

            "total_receptionists": receptionists.distinct().count(),

            "total_pharmacists": pharmacists.distinct().count(),

            "total_lab_technicians": lab_technicians.distinct().count(),

            "active_staff": staff.filter(is_active=True).count(),

            "inactive_staff": staff.filter(is_active=False).count(),

            "recent_activities": AuditLog.objects.select_related(
                "performed_by",
                "target_user",
            ).order_by("-timestamp")[:5],
        }

        serializer = self.get_serializer(dashboard_data)

        return Response(serializer.data)
