
from rest_framework import serializers
from labtechnician.models import LabOrder, LabResult
from receptionist.models import Appointment, Patient
from .models import (
    DoctorProfile,
    DoctorSchedule,
    Consultation,
    ClinicalNote,
    Prescription,
    PrescriptionItem,
    SurgeryAdvice,
)
from pharmacist.models import Medicine
from labtechnician.models import LabOrder, LabResult, LabTest
# 1. Doctor's daily appointment list

class DoctorDailyAppointmentSerializer(serializers.ModelSerializer):
    patient_number = serializers.CharField(
        source="patient.patient_number",
        read_only=True,
    )

    patient_name = serializers.SerializerMethodField()

    doctor_employee_id = serializers.CharField(
        source="doctor.employee_id",
        read_only=True,
    )

    status_display = serializers.CharField(
        source="get_status_display",
        read_only=True,
    )

    booking_type_display = serializers.CharField(
        source="get_booking_type_display",
        read_only=True,
    )

    token = serializers.SerializerMethodField()
    token_number = serializers.SerializerMethodField()
    token_status = serializers.SerializerMethodField()

    class Meta:
        model = Appointment
        fields = [
            "id",
            "patient_number",
            "patient_name",
            "doctor_employee_id",
            "appointment_date",
            "appointment_time",
            "status",
            "status_display",
            "booking_type",
            "booking_type_display",
            "token",
            "token_number",
            "token_status",
        ]
        read_only_fields = fields

    def get_patient_name(self, obj):
        return f"{obj.patient.first_name} {obj.patient.last_name}".strip()

    def get_token(self, obj):
        try:
            return obj.queue_token.display_token
        except Appointment.queue_token.RelatedObjectDoesNotExist:
            return None

    def get_token_number(self, obj):
        try:
            return obj.queue_token.token_number
        except Appointment.queue_token.RelatedObjectDoesNotExist:
            return None

    def get_token_status(self, obj):
        try:
            return obj.queue_token.status
        except Appointment.queue_token.RelatedObjectDoesNotExist:
            return None


# 2. Doctor profile
class DoctorProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = DoctorProfile
        fields = "__all__"
        read_only_fields = ("id", "employee_id")


# 3. Doctor's working schedule
class DoctorScheduleSerializer(serializers.ModelSerializer):
    day_name = serializers.CharField(
        source="get_day_of_week_display",
        read_only=True,
    )

    class Meta:
        model = DoctorSchedule
        fields = [
            "id",
            "doctor",
            "day_of_week",
            "day_name",
            "start_time",
            "end_time",
            "effective_from",
        ]
        read_only_fields = ("id",)


# 4. Consultation
class ConsultationSerializer(serializers.ModelSerializer):
    appointment_id = serializers.IntegerField(
        source="appointment.id",
        read_only=True,
    )

    class Meta:
        model = Consultation
        fields = [
            "id",
            "appointment",
            "appointment_id",
            "diagnosis",
            "started_at",
            "completed_at",
            "status",
        ]

        read_only_fields = [
            "id",
            "appointment_id",
            "started_at",
            "completed_at",
        ]

    def validate(self, attrs):
        if self.instance:
            if self.instance.status == Consultation.Status.COMPLETED:
                raise serializers.ValidationError(
                    "A completed consultation cannot be modified."
                )

            if "appointment" in attrs:
                raise serializers.ValidationError({
                    "appointment": "The appointment cannot be changed after consultation creation."
                })

        return attrs


# 5. Clinical notes
class ClinicalNoteSerializer(serializers.ModelSerializer):
    created_by_name = serializers.CharField(
        source="created_by.username",
        read_only=True,
    )

    class Meta:
        model = ClinicalNote
        fields = [
            "id",
            "consultation",
            "note",
            "created_by",
            "created_by_name",
            "created_at",
        ]
        read_only_fields = (
            "id",
            "created_by",
            "created_at",
        )


# 6. Prescription item summary
# Used when displaying prescription items inside a prescription.
# This avoids recursive/nested serializer references.
class PrescriptionItemSummarySerializer(serializers.ModelSerializer):
    medicine_name = serializers.CharField(
        source="medicine.name",
        read_only=True,
    )

    class Meta:
        model = PrescriptionItem
        fields = [
            "id",
            "medicine",
            "medicine_name",
            "dosage",
            "frequency",
            "duration_days",
            "quantity",
            "instructions",
        ]
        read_only_fields = fields


# 7. Prescription item create/update representation
class PrescriptionItemSerializer(serializers.ModelSerializer):
    medicine_name = serializers.CharField(
        source="medicine.name",
        read_only=True,
    )

    class Meta:
        model = PrescriptionItem
        fields = [
            "id",
            "prescription",
            "medicine",
            "medicine_name",
            "dosage",
            "frequency",
            "duration_days",
            "quantity",
            "instructions",
        ]
        read_only_fields = ("id", "medicine_name")


# 8. Prescription
class PrescriptionSerializer(serializers.ModelSerializer):
    items = PrescriptionItemSummarySerializer(
        many=True,
        read_only=True,
    )

    class Meta:
        model = Prescription
        fields = [
            "id",
            "consultation",
            "prescribed_at",
            "instructions",
            "status",
            "items",
        ]
        read_only_fields = ("id", "prescribed_at", "items")


# 9. Surgery advice
class SurgeryAdviceSerializer(serializers.ModelSerializer):
    urgency_display = serializers.CharField(
        source="get_urgency_display",
        read_only=True,
    )

    class Meta:
        model = SurgeryAdvice
        fields = [
            "id",
            "consultation",
            "procedure_name",
            "urgency",
            "urgency_display",
            "suggested_date",
        ]
        read_only_fields = ("id",)

class DoctorLabResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = LabResult
        fields = [
            "id",
            "result_value",
            "units",
            "reference_range",
            "technician_notes",
            "result_status",
            "recorded_at",
            "released_at",
            "doctor_review_status",
            "reviewed_at",
        ]
        read_only_fields = fields


# 10. Doctor Lab Order Serializer

class DoctorLabOrderSerializer(serializers.ModelSerializer):
    lab_test_name = serializers.CharField(
        source="lab_test.name",
        read_only=True,
    )

    result = serializers.SerializerMethodField()

    class Meta:
        model = LabOrder
        fields = [
            "id",
            "consultation",
            "lab_test",
            "lab_test_name",
            "status",
            "ordered_at",
            "result",
        ]
        read_only_fields = fields

    def get_result(self, obj):
        try:
            result = obj.result
        except LabResult.DoesNotExist:
            return None

        # Only released results are visible to doctors.
        if result.result_status != LabResult.ResultStatus.RELEASED:
            return None

        return DoctorLabResultSerializer(result).data


# 11. Doctor Lab Order Creation Serializer

class DoctorLabOrderCreateSerializer(serializers.ModelSerializer):

    class Meta:
        model = LabOrder
        fields = [
            "id",
            "consultation",
            "lab_test",
        ]
        read_only_fields = ["id"]

    def validate(self, attrs):
        consultation = attrs["consultation"]

        if consultation.status != Consultation.Status.IN_PROGRESS:
            raise serializers.ValidationError({
                "consultation": (
                    "Lab tests can only be ordered during an active consultation."
                )
            })

        if not attrs["lab_test"].is_active:
            raise serializers.ValidationError({
                "lab_test": "This lab test is currently inactive."
            })

        return attrs

class DoctorMedicineSerializer(serializers.ModelSerializer):
    class Meta:
        model = Medicine
        fields = [
            "id",
            "name",
            "strength",
            "dosage_form",
            "unit_of_measure",
        ]
        read_only_fields = fields

class DoctorLabTestSerializer(serializers.ModelSerializer):
    class Meta:
        model = LabTest
        fields = [
            "id",
            "name",
            "description",
            "price",
            "turnaround_time_hours",
        ]
        read_only_fields = fields


# 12. Doctor's patient list

class DoctorPatientListSerializer(serializers.ModelSerializer):
    visit_count = serializers.IntegerField(read_only=True)
    last_visit = serializers.DateField(read_only=True)

    class Meta:
        model = Patient
        fields = [
            "id",
            "patient_number",
            "first_name",
            "last_name",
            "date_of_birth",
            "gender",
            "phone_number",
            "email",
            "visit_count",
            "last_visit",
        ]
        read_only_fields = fields


# 13. Consultation details inside patient history

class PatientHistoryConsultationSerializer(serializers.ModelSerializer):
    clinical_notes = ClinicalNoteSerializer(
        many=True,
        read_only=True,
    )

    prescriptions = PrescriptionSerializer(
        many=True,
        read_only=True,
    )

    lab_orders = DoctorLabOrderSerializer(
        many=True,
        read_only=True,
    )

    surgery_advices = SurgeryAdviceSerializer(
        many=True,
        read_only=True,
    )

    class Meta:
        model = Consultation
        fields = [
            "id",
            "diagnosis",
            "started_at",
            "completed_at",
            "status",
            "clinical_notes",
            "prescriptions",
            "lab_orders",
            "surgery_advices",
        ]
        read_only_fields = fields


# 14. Appointment details inside patient history

class PatientHistoryAppointmentSerializer(serializers.ModelSerializer):
    consultation = PatientHistoryConsultationSerializer(
        read_only=True,
    )

    class Meta:
        model = Appointment
        fields = [
            "id",
            "appointment_date",
            "appointment_time",
            "status",
            "booking_type",
            "consultation",
        ]
        read_only_fields = fields


# 15. Complete patient history

class DoctorPatientHistorySerializer(serializers.ModelSerializer):
    appointments = PatientHistoryAppointmentSerializer(
        source="history_appointments",
        many=True,
        read_only=True,
    )

    class Meta:
        model = Patient
        fields = [
            "id",
            "patient_number",
            "first_name",
            "last_name",
            "date_of_birth",
            "gender",
            "phone_number",
            "email",
            "address",
            "created_at",
            "appointments",
        ]
        read_only_fields = fields
