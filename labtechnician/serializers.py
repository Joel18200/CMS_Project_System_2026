
from rest_framework import serializers

from .models import (
    LabTechnicianProfile,
    LabTest,
    LabOrder,
    LabResult,
)


class LabTechnicianProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = LabTechnicianProfile
        fields = "__all__"


class LabTestSerializer(serializers.ModelSerializer):
    class Meta:
        model = LabTest
        fields = "__all__"


class LabOrderSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(
        source="consultation.appointment.patient.full_name",
        read_only=True
    )

    doctor_name = serializers.CharField(
        source="consultation.appointment.doctor.user.get_full_name",
        read_only=True
    )

    lab_test_name = serializers.CharField(
        source="lab_test.name",
        read_only=True
    )

    class Meta:
        model = LabOrder
        fields = [
            "id",
            "consultation",
            "lab_test",
            "lab_test_name",
            "patient_name",
            "doctor_name",
            "status",
            "ordered_at",
        ]
        read_only_fields = fields


class LabResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = LabResult
        fields = [
            "id",
            "lab_order",
            "result_value",
            "units",
            "reference_range",
            "technician_notes",
            "result_status",
            "recorded_by",
            "recorded_at",
            "released_at",
            "doctor_review_status",
            "reviewed_by",
            "reviewed_at",
        ]

        read_only_fields = [
            "id",
            "lab_order",
            "recorded_by",
            "recorded_at",
            "released_at",
            "doctor_review_status",
            "reviewed_by",
            "reviewed_at",
        ]

    def validate(self, attrs):
        lab_order = self.context.get("lab_order")

        if lab_order:
            if lab_order.status == LabOrder.Status.CANCELLED:
                raise serializers.ValidationError(
                    "Cannot record results for a cancelled lab order."
                )

            if LabResult.objects.filter(lab_order=lab_order).exists():
                raise serializers.ValidationError(
                    "A result already exists for this lab order."
                )

        return attrs
