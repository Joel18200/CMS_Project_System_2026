
from django.urls import path

from .views import (
    DoctorDailyAppointmentsView,
    DoctorAppointmentDetailView,
    DoctorProfileListView,
    DoctorProfileDetailView,
    DoctorScheduleListView,
    DoctorScheduleDetailView,
    ConsultationListCreateView,
    ConsultationDetailView,
    ClinicalNoteListCreateView,
    ClinicalNoteDetailView,
    PrescriptionListCreateView,
    PrescriptionDetailView,
    PrescriptionItemListCreateView,
    PrescriptionItemDetailView,
    SurgeryAdviceListCreateView,
    SurgeryAdviceDetailView,
    DoctorLabOrderListCreateView,
    DoctorLabOrderDetailView,
    DoctorLabResultListView,
    DoctorLabResultReviewView,
    CompleteConsultationView,
    DoctorMedicineListView,
    DoctorLabTestListView,
    DoctorPatientListView,
    DoctorPatientHistoryView,
)

urlpatterns = [
    path("appointments/", DoctorDailyAppointmentsView.as_view()),
    path(
        "appointments/<int:appointment_id>/",
        DoctorAppointmentDetailView.as_view(),
    ),

    path("profile/", DoctorProfileListView.as_view()),
    path("profile/<int:doctor_id>/", DoctorProfileDetailView.as_view()),

    path("schedules/", DoctorScheduleListView.as_view()),
    path("schedules/<int:pk>/", DoctorScheduleDetailView.as_view()),

    path("consultations/", ConsultationListCreateView.as_view()),
    path("consultations/<int:pk>/", ConsultationDetailView.as_view()),

    path("notes/", ClinicalNoteListCreateView.as_view()),
    path("notes/<int:pk>/", ClinicalNoteDetailView.as_view()),

    path("prescriptions/", PrescriptionListCreateView.as_view()),
    path("prescriptions/<int:pk>/", PrescriptionDetailView.as_view()),

    path("prescription-items/", PrescriptionItemListCreateView.as_view()),
    path(
        "prescription-items/<int:pk>/",
        PrescriptionItemDetailView.as_view(),
    ),
    path("surgery-advice/", SurgeryAdviceListCreateView.as_view()),
    path("surgery-advice/<int:pk>/", SurgeryAdviceDetailView.as_view()),
    # Lab Integration
    path("lab-orders/", DoctorLabOrderListCreateView.as_view()),
    path("lab-orders/<int:pk>/", DoctorLabOrderDetailView.as_view()),
    path("lab-results/", DoctorLabResultListView.as_view()),
    path("lab-results/<int:lab_order_id>/review/",DoctorLabResultReviewView.as_view()),
    path("consultations/<int:consultation_id>/complete/",CompleteConsultationView.as_view(),name="complete-consultation",
),
path("medicines/", DoctorMedicineListView.as_view()),
path("lab-tests/", DoctorLabTestListView.as_view()),
path("patients/", DoctorPatientListView.as_view()),

path(
    "patients/<int:patient_id>/history/",
    DoctorPatientHistoryView.as_view(),
),
]
