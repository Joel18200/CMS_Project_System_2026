
from datetime import date

from django.db import transaction
from django.db.models import Count, Max, Q, Prefetch
from django.shortcuts import get_object_or_404
from django.utils import timezone

from rest_framework import generics, status
from rest_framework.exceptions import ValidationError, PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from receptionist.models import Appointment, Patient
from labtechnician.models import LabOrder, LabResult, LabTest
from pharmacist.models import Medicine

from .auth import IsDoctor
from .models import (
    DoctorProfile,
    DoctorSchedule,
    Consultation,
    ClinicalNote,
    Prescription,
    PrescriptionItem,
    SurgeryAdvice,
)
from .serializers import (
    DoctorDailyAppointmentSerializer,
    DoctorProfileSerializer,
    DoctorScheduleSerializer,
    ConsultationSerializer,
    ClinicalNoteSerializer,
    PrescriptionSerializer,
    PrescriptionItemSerializer,
    SurgeryAdviceSerializer,
    DoctorLabOrderSerializer,
    DoctorLabOrderCreateSerializer,
    DoctorLabResultSerializer,
    DoctorMedicineSerializer,
    DoctorLabTestSerializer,
    DoctorPatientListSerializer,
    DoctorPatientHistorySerializer,
)

from adminpanel.views import create_audit_log


def get_request_doctor(request):
    """
    Return the DoctorProfile belonging to the authenticated doctor.
    IsDoctor protects these views; this helper keeps ownership filtering
    consistent across list, detail, and create operations.
    """
    try:
        return request.user.doctor_profile
    except (DoctorProfile.DoesNotExist, AttributeError):
        raise PermissionDenied("Doctor profile not found.")


def ensure_consultation_belongs_to_doctor(consultation, doctor):
    if consultation.appointment.doctor_id != doctor.id:
        raise PermissionDenied(
            "You cannot access or modify another doctor's consultation."
        )


def ensure_appointment_belongs_to_doctor(appointment, doctor):
    if appointment.doctor_id != doctor.id:
        raise PermissionDenied(
            "You cannot access or modify another doctor's appointment."
        )


# 1. Appointments: only the logged-in doctor's checked-in appointments

class DoctorDailyAppointmentsView(generics.ListAPIView):
    permission_classes = [IsDoctor]
    serializer_class = DoctorDailyAppointmentSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)

        queryset = Appointment.objects.filter(
            doctor=doctor
        ).select_related(
            "patient",
            "doctor",
            "queue_token",
        )

        selected_date = self.request.query_params.get("date")
        selected_status = self.request.query_params.get("status")

        if selected_date:
            try:
                selected_date = date.fromisoformat(selected_date)
            except ValueError:
                raise ValidationError({
                    "date": "Use YYYY-MM-DD format."
                })

            queryset = queryset.filter(
                appointment_date=selected_date
            )

        if selected_status:
            selected_status = selected_status.upper()

            if selected_status not in Appointment.Status.values:
                raise ValidationError({
                    "status": "Invalid appointment status."
                })

            queryset = queryset.filter(
                status=selected_status
            )

        return queryset.order_by(
            "-appointment_date",
            "appointment_time",
        )


class DoctorAppointmentDetailView(generics.RetrieveAPIView):
    permission_classes = [IsDoctor]
    serializer_class = DoctorDailyAppointmentSerializer
    lookup_url_kwarg = "appointment_id"

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        return Appointment.objects.filter(
            doctor=doctor
        ).select_related("patient", "doctor", "queue_token")


# 2. Doctor profiles: expose only the logged-in doctor's own profile

class DoctorProfileListView(generics.ListAPIView):
    permission_classes = [IsDoctor]
    serializer_class = DoctorProfileSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        return DoctorProfile.objects.filter(
            pk=doctor.pk
        ).select_related("user")


class DoctorProfileDetailView(generics.RetrieveAPIView):
    permission_classes = [IsDoctor]
    serializer_class = DoctorProfileSerializer
    lookup_url_kwarg = "doctor_id"

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        return DoctorProfile.objects.filter(
            pk=doctor.pk
        ).select_related("user")


# 3. Schedules: only the logged-in doctor's schedules

class DoctorScheduleListView(generics.ListAPIView):
    permission_classes = [IsDoctor]
    serializer_class = DoctorScheduleSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        return DoctorSchedule.objects.filter(
            doctor=doctor
        ).order_by("day_of_week", "start_time")


class DoctorScheduleDetailView(generics.RetrieveAPIView):
    permission_classes = [IsDoctor]
    serializer_class = DoctorScheduleSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        return DoctorSchedule.objects.filter(doctor=doctor)


# 4. Consultations: list/create or retrieve/update, scoped to assigned doctor

class ConsultationListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsDoctor]
    serializer_class = ConsultationSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        return Consultation.objects.filter(
            appointment__doctor=doctor
        ).select_related(
            "appointment",
            "appointment__patient",
            "appointment__doctor",
        ).order_by("-started_at")

    def perform_create(self, serializer):
        consultation = serializer.save()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="CONSULTATION_CREATED",
            description=(
                f"Doctor {self.request.user.username} created "
                f"consultation ID {consultation.id}."
            ),
        )


class ConsultationDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = [IsDoctor]
    serializer_class = ConsultationSerializer

    http_method_names = [
        "get",
        "put",
        "patch",
        "head",
        "options",
    ]

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        return Consultation.objects.filter(
            appointment__doctor=doctor
        ).select_related(
            "appointment",
            "appointment__patient",
            "appointment__doctor",
        )

    def perform_update(self, serializer):
        consultation = self.get_object()

        if consultation.status == Consultation.Status.COMPLETED:
            raise ValidationError(
                "A completed consultation cannot be modified."
            )

        new_status = serializer.validated_data.get(
            "status",
            consultation.status,
        )

        if new_status == Consultation.Status.COMPLETED:
            raise ValidationError(
                "Use the complete consultation endpoint to complete a consultation."
            )

        consultation = serializer.save()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="CONSULTATION_UPDATED",
            description=(
                f"Doctor {self.request.user.username} updated "
                f"consultation ID {consultation.id}."
            ),
        )


# 5. Clinical notes: list/create or retrieve, scoped through consultation

class ClinicalNoteListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsDoctor]
    serializer_class = ClinicalNoteSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        queryset = ClinicalNote.objects.filter(
            consultation__appointment__doctor=doctor
        ).select_related("consultation", "created_by")

        consultation_id = self.request.query_params.get("consultation_id")
        if consultation_id:
            queryset = queryset.filter(consultation_id=consultation_id)

        return queryset

    def perform_create(self, serializer):
        consultation_id = self.request.data.get("consultation")
        doctor = get_request_doctor(self.request)

        consultation = get_object_or_404(
            Consultation.objects.select_related("appointment"),
            pk=consultation_id,
        )
        ensure_consultation_belongs_to_doctor(consultation, doctor)

        note = serializer.save(
            consultation=consultation,
            created_by=self.request.user,
        )

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="CLINICAL_NOTE_CREATED",
            description=(
                f"Doctor {self.request.user.username} created "
                f"clinical note ID {note.id} for consultation "
                f"ID {consultation.id}."
            ),
        )


class ClinicalNoteDetailView(generics.RetrieveAPIView):
    permission_classes = [IsDoctor]
    serializer_class = ClinicalNoteSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        return ClinicalNote.objects.filter(
            consultation__appointment__doctor=doctor
        ).select_related("consultation", "created_by")


# 6. Prescriptions: list/create or retrieve, scoped through consultation

class PrescriptionListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsDoctor]
    serializer_class = PrescriptionSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        queryset = Prescription.objects.filter(
            consultation__appointment__doctor=doctor
        ).prefetch_related("items__medicine")

        consultation_id = self.request.query_params.get("consultation_id")
        if consultation_id:
            queryset = queryset.filter(consultation_id=consultation_id)

        return queryset

    def perform_create(self, serializer):
        consultation = serializer.validated_data["consultation"]
        doctor = get_request_doctor(self.request)

        ensure_consultation_belongs_to_doctor(consultation, doctor)

        if consultation.status != Consultation.Status.IN_PROGRESS:
            raise ValidationError({
                "consultation": "Consultation must be in progress."
            })

        prescription = serializer.save()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="PRESCRIPTION_CREATED",
            description=(
                f"Doctor {self.request.user.username} created "
                f"prescription ID {prescription.id} for consultation "
                f"ID {consultation.id}."
            ),
        )


class PrescriptionDetailView(generics.RetrieveAPIView):
    permission_classes = [IsDoctor]
    serializer_class = PrescriptionSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        return Prescription.objects.filter(
            consultation__appointment__doctor=doctor
        ).prefetch_related("items__medicine")


# 7. Prescription items: list/create or retrieve, scoped through prescription

class PrescriptionItemListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsDoctor]
    serializer_class = PrescriptionItemSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        queryset = PrescriptionItem.objects.filter(
            prescription__consultation__appointment__doctor=doctor
        ).select_related("prescription", "medicine")

        prescription_id = self.request.query_params.get("prescription_id")
        if prescription_id:
            queryset = queryset.filter(prescription_id=prescription_id)

        return queryset

    def perform_create(self, serializer):
        prescription = serializer.validated_data["prescription"]
        doctor = get_request_doctor(self.request)

        ensure_consultation_belongs_to_doctor(
            prescription.consultation,
            doctor,
        )

        if prescription.status != Prescription.Status.ACTIVE:
            raise ValidationError({
                "prescription": "Prescription must be active."
            })

        item = serializer.save()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="PRESCRIPTION_ITEM_CREATED",
            description=(
                f"Doctor {self.request.user.username} added "
                f"prescription item ID {item.id} to prescription "
                f"ID {prescription.id}."
            ),
        )


class PrescriptionItemDetailView(generics.RetrieveAPIView):
    permission_classes = [IsDoctor]
    serializer_class = PrescriptionItemSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        return PrescriptionItem.objects.filter(
            prescription__consultation__appointment__doctor=doctor
        ).select_related("prescription", "medicine")


# 8. Surgery advice: list/create or retrieve, scoped through consultation

class SurgeryAdviceListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsDoctor]
    serializer_class = SurgeryAdviceSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        queryset = SurgeryAdvice.objects.filter(
            consultation__appointment__doctor=doctor
        ).select_related("consultation")

        consultation_id = self.request.query_params.get("consultation_id")
        if consultation_id:
            queryset = queryset.filter(consultation_id=consultation_id)

        return queryset

    def perform_create(self, serializer):
        consultation = serializer.validated_data["consultation"]
        doctor = get_request_doctor(self.request)
        ensure_consultation_belongs_to_doctor(consultation, doctor)

        advice = serializer.save()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="SURGERY_ADVICE_CREATED",
            description=(
                f"Doctor {self.request.user.username} created "
                f"surgery advice ID {advice.id} for consultation "
                f"ID {consultation.id}."
            ),
        )


class SurgeryAdviceDetailView(generics.RetrieveAPIView):
    permission_classes = [IsDoctor]
    serializer_class = SurgeryAdviceSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        return SurgeryAdvice.objects.filter(
            consultation__appointment__doctor=doctor
        ).select_related("consultation")


# 9. Lab Orders: list/create, scoped through consultation

class DoctorLabOrderListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsDoctor]

    def get_serializer_class(self):
        if self.request.method == "POST":
            return DoctorLabOrderCreateSerializer
        return DoctorLabOrderSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        queryset = LabOrder.objects.filter(
            consultation__appointment__doctor=doctor
        ).select_related(
            "consultation",
            "consultation__appointment",
            "consultation__appointment__doctor",
            "lab_test",
        ).prefetch_related("result")

        consultation_id = self.request.query_params.get("consultation_id")
        if consultation_id:
            queryset = queryset.filter(consultation_id=consultation_id)

        # Any doctor_id query parameter is deliberately ignored.
        return queryset.order_by("-ordered_at")

    def perform_create(self, serializer):
        consultation = serializer.validated_data["consultation"]
        doctor = get_request_doctor(self.request)
        ensure_consultation_belongs_to_doctor(consultation, doctor)

        lab_order = serializer.save()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="LAB_ORDER_CREATED",
            description=(
                f"Doctor {self.request.user.username} created "
                f"lab order ID {lab_order.id} for consultation "
                f"ID {consultation.id}."
            ),
        )


# 10. Individual Lab Order

class DoctorLabOrderDetailView(generics.RetrieveAPIView):
    permission_classes = [IsDoctor]
    serializer_class = DoctorLabOrderSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        return LabOrder.objects.filter(
            consultation__appointment__doctor=doctor
        ).select_related(
            "consultation",
            "consultation__appointment",
            "lab_test",
        ).prefetch_related("result")


# 11. View released Lab Results, scoped to assigned doctor

class DoctorLabResultListView(generics.ListAPIView):
    permission_classes = [IsDoctor]
    serializer_class = DoctorLabResultSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)
        queryset = LabResult.objects.filter(
            result_status=LabResult.ResultStatus.RELEASED,
            lab_order__consultation__appointment__doctor=doctor,
        ).select_related(
            "lab_order",
            "lab_order__consultation",
            "lab_order__consultation__appointment",
        )

        consultation_id = self.request.query_params.get("consultation_id")
        if consultation_id:
            queryset = queryset.filter(
                lab_order__consultation_id=consultation_id
            )

        return queryset.order_by("-released_at")


# 12. Doctor reviews a Lab Result

class DoctorLabResultReviewView(APIView):
    permission_classes = [IsDoctor]

    def post(self, request, lab_order_id):
        doctor = get_request_doctor(request)

        result = get_object_or_404(
            LabResult.objects.select_related(
                "lab_order__consultation__appointment__doctor"
            ).filter(
                lab_order__consultation__appointment__doctor=doctor
            ),
            lab_order_id=lab_order_id,
        )

        if result.result_status != LabResult.ResultStatus.RELEASED:
            return Response(
                {"error": "Only released results can be reviewed."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if result.doctor_review_status == "REVIEWED":
            return Response(
                {"error": "This result has already been reviewed."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        result.doctor_review_status = "REVIEWED"
        result.reviewed_by = doctor
        result.reviewed_at = timezone.now()

        result.save(update_fields=[
            "doctor_review_status",
            "reviewed_by",
            "reviewed_at",
        ])

        create_audit_log(
            performed_by=request.user,
            target_user=None,
            action="LAB_RESULT_REVIEWED",
            description=(
                f"Doctor {request.user.username} reviewed lab result "
                f"ID {result.id} for lab order ID {lab_order_id}."
            ),
        )

        return Response({
            "message": "Lab result reviewed successfully.",
            "doctor_review_status": result.doctor_review_status,
            "reviewed_by": doctor.id,
            "reviewed_at": result.reviewed_at,
        }, status=status.HTTP_200_OK)


# 13. Complete Consultation: only its assigned doctor can complete it

class CompleteConsultationView(APIView):
    permission_classes = [IsDoctor]

    def post(self, request, consultation_id):
        doctor = get_request_doctor(request)

        with transaction.atomic():
            consultation = get_object_or_404(
                Consultation.objects.select_for_update().filter(
                    appointment__doctor=doctor
                ),
                id=consultation_id,
            )

            if consultation.status == Consultation.Status.COMPLETED:
                return Response(
                    {"message": "Consultation is already completed."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            consultation.status = Consultation.Status.COMPLETED
            consultation.completed_at = timezone.now()
            consultation.save(
                update_fields=["status", "completed_at"]
            )

            appointment = consultation.appointment
            appointment.status = Appointment.Status.COMPLETED
            appointment.save(update_fields=["status"])

        create_audit_log(
            performed_by=request.user,
            target_user=None,
            action="CONSULTATION_COMPLETED",
            description=(
                f"Doctor {request.user.username} completed "
                f"consultation ID {consultation.id} and appointment "
                f"ID {appointment.id}."
            ),
        )

        return Response({
            "message": "Consultation completed successfully.",
            "consultation_id": consultation.id,
            "consultation_status": consultation.status,
            "completed_at": consultation.completed_at,
            "appointment_id": appointment.id,
            "appointment_status": appointment.status,
        }, status=status.HTTP_200_OK)


class DoctorMedicineListView(generics.ListAPIView):
    permission_classes = [IsDoctor]
    serializer_class = DoctorMedicineSerializer

    def get_queryset(self):
        return Medicine.objects.filter(
            is_active=True
        ).order_by("name")


class DoctorLabTestListView(generics.ListAPIView):
    permission_classes = [IsDoctor]
    serializer_class = DoctorLabTestSerializer

    def get_queryset(self):
        return LabTest.objects.filter(
            is_active=True
        ).order_by("name")


# 14. List patients previously consulted by the logged-in doctor

class DoctorPatientListView(generics.ListAPIView):
    permission_classes = [IsDoctor]
    serializer_class = DoctorPatientListSerializer

    def get_queryset(self):
        doctor = get_request_doctor(self.request)

        queryset = Patient.objects.filter(
            appointments__doctor=doctor,
            appointments__consultation__isnull=False,
        ).annotate(
            visit_count=Count(
                "appointments__consultation",
                filter=Q(
                    appointments__doctor=doctor,
                    appointments__consultation__isnull=False,
                ),
                distinct=True,
            ),
            last_visit=Max(
                "appointments__appointment_date",
                filter=Q(
                    appointments__doctor=doctor,
                    appointments__consultation__isnull=False,
                ),
            ),
        ).distinct().order_by("first_name", "last_name")

        search = self.request.query_params.get("search")

        if search:
            queryset = queryset.filter(
                Q(first_name__icontains=search)
                | Q(last_name__icontains=search)
                | Q(patient_number__icontains=search)
                | Q(phone_number__icontains=search)
            )

        return queryset


# 15. Complete medical history of one patient

class DoctorPatientHistoryView(generics.RetrieveAPIView):
    permission_classes = [IsDoctor]
    serializer_class = DoctorPatientHistorySerializer
    lookup_url_kwarg = "patient_id"

    def get_queryset(self):
        doctor = get_request_doctor(self.request)

        history_appointments = (
            Appointment.objects.filter(
                doctor=doctor,
                consultation__isnull=False,
            )
            .select_related("consultation")
            .prefetch_related(
                "consultation__clinical_notes",
                "consultation__prescriptions__items__medicine",
                "consultation__lab_orders__lab_test",
                "consultation__lab_orders__result",
                "consultation__surgery_advices",
            )
            .order_by("-appointment_date", "-appointment_time")
        )

        return Patient.objects.filter(
            appointments__doctor=doctor,
            appointments__consultation__isnull=False,
        ).distinct().prefetch_related(
            Prefetch(
                "appointments",
                queryset=history_appointments,
                to_attr="history_appointments",
            )
        )
