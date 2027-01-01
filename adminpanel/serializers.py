
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Max

from rest_framework import serializers

from doctor.models import DoctorProfile, DoctorSchedule
from receptionist.models import ReceptionistProfile
from pharmacist.models import PharmacistProfile
from labtechnician.models import LabTechnicianProfile

from .models import AuditLog


ROLE_PROFILES = {
    "doctor": "doctor_profile",
    "receptionist": "receptionist_profile",
    "pharmacist": "pharmacist_profile",
    "lab_technician": "labtechnician_profile",
}


def get_user_role(user):
    if user.is_staff:
        return "admin"

    matched_roles = [
        role
        for role, profile_name in ROLE_PROFILES.items()
        if hasattr(user, profile_name)
    ]

    if len(matched_roles) == 1:
        return matched_roles[0]

    return "unassigned"


class DoctorScheduleSerializer(serializers.ModelSerializer):

    class Meta:
        model = DoctorSchedule
        fields = [
            "day_of_week",
            "start_time",
            "end_time",
            "effective_from",
        ]

    def validate(self, attrs):
        start_time = attrs.get(
            "start_time",
            getattr(self.instance, "start_time", None)
        )
        end_time = attrs.get(
            "end_time",
            getattr(self.instance, "end_time", None)
        )

        if start_time and end_time and end_time <= start_time:
            raise serializers.ValidationError({
                "end_time": "End time must be later than start time."
            })

        return attrs


class StaffSerializer(serializers.ModelSerializer):

    role = serializers.SerializerMethodField()
    full_name = serializers.SerializerMethodField()
    schedules = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "first_name",
            "last_name",
            "full_name",
            "email",
            "role",
            "is_active",
            "date_joined",
            "schedules",
        ]
        read_only_fields = fields

    def get_full_name(self, obj):
        return obj.get_full_name()

    def get_role(self, obj):
        return get_user_role(obj)

    def get_schedules(self, obj):
        if not hasattr(obj, "doctor_profile"):
            return []

        schedules = obj.doctor_profile.schedules.all()

        return DoctorScheduleSerializer(
            schedules,
            many=True
        ).data


class CreateStaffSerializer(serializers.Serializer):

    username = serializers.CharField(max_length=150)

    password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
    )

    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150)
    email = serializers.EmailField()

    role = serializers.ChoiceField(
        choices=[
            ("admin", "Admin"),
            ("doctor", "Doctor"),
            ("receptionist", "Receptionist"),
            ("pharmacist", "Pharmacist"),
            ("lab_technician", "Lab Technician"),
        ]
    )

    specialization = serializers.CharField(
        max_length=100,
        required=False,
    )

    qualification = serializers.CharField(
        max_length=150,
        required=False,
    )

    registration_number = serializers.CharField(
        max_length=50,
        required=False,
    )

    consultation_fee = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=False,
        min_value=0,
    )

    consultation_duration_minutes = serializers.IntegerField(
        required=False,
        min_value=1,
        default=15,
    )

    schedules = DoctorScheduleSerializer(
        many=True,
        required=False,
        allow_empty=False,
    )

    def validate_username(self, value):
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError(
                "This username already exists."
            )

        return value

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(
                "This email already exists."
            )

        return value

    def validate_password(self, value):
        try:
            validate_password(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages)

        return value

    def validate(self, attrs):

        if attrs["role"] == "doctor":

            required_fields = [
                "specialization",
                "qualification",
                "registration_number",
                "consultation_fee",
            ]

            missing_fields = [
                field
                for field in required_fields
                if attrs.get(field) in (None, "")
            ]

            if missing_fields:
                raise serializers.ValidationError({
                    field: "This field is required for doctors."
                    for field in missing_fields
                })

            if DoctorProfile.objects.filter(
                registration_number=attrs["registration_number"]
            ).exists():

                raise serializers.ValidationError({
                    "registration_number":
                    "This registration number already exists."
                })

            schedules = attrs.get("schedules", [])

            if not schedules:
                raise serializers.ValidationError({
                    "schedules":
                    "At least one working-day schedule is required for a doctor."
                })

            days = [
                schedule["day_of_week"]
                for schedule in schedules
            ]

            if len(days) != len(set(days)):
                raise serializers.ValidationError({
                    "schedules":
                    "Only one schedule per weekday is allowed."
                })

        return attrs

    @transaction.atomic
    def create(self, validated_data):

        role = validated_data.pop("role")
        password = validated_data.pop("password")

        schedules_data = validated_data.pop("schedules", [])

        doctor_fields = [
            "specialization",
            "qualification",
            "registration_number",
            "consultation_fee",
            "consultation_duration_minutes",
        ]

        doctor_data = {
            field: validated_data.pop(field)
            for field in doctor_fields
            if field in validated_data
        }
        user = User.objects.create_user(
            password=password,
            is_staff=(role == "admin"),
            is_superuser=False,
            **validated_data,
        )

        if role == "doctor":

            doctor = DoctorProfile.objects.create(
                user=user,
                **doctor_data,
            )

            DoctorSchedule.objects.bulk_create([
                DoctorSchedule(
                    doctor=doctor,
                    **schedule_data,
                )
                for schedule_data in schedules_data
            ])

        elif role == "receptionist":

            ReceptionistProfile.objects.create(
                user=user,
            )

        elif role == "pharmacist":

            next_id = (
                PharmacistProfile.objects.aggregate(
                    max_id=Max("id")
                )["max_id"] or 0
            ) + 1

            PharmacistProfile.objects.create(
                user=user,
                employee_id=f"P{next_id:03d}",
            )

        elif role == "lab_technician":

            LabTechnicianProfile.objects.create(
                user=user,
                employee_id="",
            )

        return user


class UpdateStaffSerializer(serializers.ModelSerializer):

    schedules = DoctorScheduleSerializer(
        many=True,
        required=False,
        allow_empty=False,
    )

    class Meta:
        model = User
        fields = [
            "first_name",
            "last_name",
            "email",
            "is_active",
            "schedules",
        ]

    def validate_email(self, value):
        user = self.instance

        if User.objects.filter(
            email__iexact=value
        ).exclude(pk=user.pk).exists():

            raise serializers.ValidationError(
                "This email is already being used."
            )

        return value

    def validate(self, attrs):
        if self.instance.is_staff:
            # Admin accounts can only have their active status changed here.
            if set(attrs.keys()) != {"is_active"}:
                raise serializers.ValidationError(
                    "Admin accounts can only be activated or deactivated here."
                )

            return attrs

        if "schedules" in attrs:
            if not hasattr(self.instance, "doctor_profile"):
                raise serializers.ValidationError({
                    "schedules": "Only doctors can have working schedules."
                })

            schedules = attrs["schedules"]

            days = [
                schedule["day_of_week"]
                for schedule in schedules
            ]

            if len(days) != len(set(days)):
                raise serializers.ValidationError({
                    "schedules": "Only one schedule per weekday is allowed."
                })

        return attrs

    @transaction.atomic
    def update(self, instance, validated_data):

        schedules_data = validated_data.pop(
            "schedules",
            None
        )

        # Update normal staff information.
        instance = super().update(
            instance,
            validated_data
        )

        # Update doctor schedules only when supplied.
        if schedules_data is not None:

            doctor = instance.doctor_profile

            # Replace the existing weekly schedule.
            doctor.schedules.all().delete()

            DoctorSchedule.objects.bulk_create([
                DoctorSchedule(
                    doctor=doctor,
                    **schedule_data,
                )
                for schedule_data in schedules_data
            ])

        return instance


class ResetStaffPasswordSerializer(serializers.Serializer):

    new_password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
    )
    def validate(self, attrs):
        user = self.instance
        request = self.context.get("request")

        # An Admin cannot reset their own password here.
        if user.pk == request.user.pk:
            raise serializers.ValidationError(
                "You cannot reset your own password through staff management."
            )

        try:
            validate_password(
                attrs["new_password"],
                user=user,
            )
        except DjangoValidationError as exc:
            raise serializers.ValidationError({
                "new_password": exc.messages
            })

        return attrs

    def update(self, instance, validated_data):

        instance.set_password(
            validated_data["new_password"]
        )

        instance.save(update_fields=["password"])

        return instance


class AuditLogSerializer(serializers.ModelSerializer):

    performed_by_username = serializers.CharField(
        source="performed_by.username",
        read_only=True,
        allow_null=True,
        default=None,
    )

    target_username = serializers.CharField(
        source="target_user.username",
        read_only=True,
        allow_null=True,
        default=None,
    )

    action_display = serializers.CharField(
        source="get_action_display",
        read_only=True,
    )

    class Meta:
        model = AuditLog
        fields = [
            "id",
            "performed_by_username",
            "target_username",
            "action",
            "action_display",
            "description",
            "timestamp",
        ]
        read_only_fields = fields


class AdminDashboardSerializer(serializers.Serializer):

    total_staff = serializers.IntegerField()
    total_doctors = serializers.IntegerField()
    total_receptionists = serializers.IntegerField()
    total_pharmacists = serializers.IntegerField()
    total_lab_technicians = serializers.IntegerField()
    active_staff = serializers.IntegerField()
    inactive_staff = serializers.IntegerField()

    recent_activities = AuditLogSerializer(many=True)
