from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from datetime import date, datetime

from .models import (
    ReceptionistProfile,
    Patient,
    Appointment,
    DailyDoctorQueue,
    QueueToken,
    ConsultationPayment,
)
from doctor.models import DoctorProfile
from .slot_utils import get_available_slots

@admin.register(ReceptionistProfile)
class ReceptionistProfileAdmin(admin.ModelAdmin):
    list_display = ("employee_id", "user")
    readonly_fields = ("employee_id",)


@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "patient_number",
        "first_name",
        "last_name",
        "phone_number",
        "gender",
        "created_at",
    )

    search_fields = (
        "patient_number",
        "first_name",
        "last_name",
        "phone_number",
        "email",
    )

    list_filter = ("gender", "created_at")
    ordering = ("-created_at",)
    readonly_fields = ("patient_number", "created_at")



class AppointmentAdminForm(forms.ModelForm):

    appointment_time = forms.TypedChoiceField(
        choices=[("", "Select doctor and date first")],
        coerce=lambda value: datetime.strptime(value, "%H:%M").time(),
        required=True,
        label="Appointment Time",
    )

    class Meta:
        model = Appointment
        fields = "__all__"
        widgets = {
            "appointment_date": forms.DateInput(
                attrs={"type": "date"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["appointment_time"].choices = [
            ("", "Select doctor and date first")
        ]

        doctor_id = (
            self.data.get("doctor")
            or self.initial.get("doctor")
            or getattr(self.instance, "doctor_id", None)
        )

        date_value = (
            self.data.get("appointment_date")
            or self.initial.get("appointment_date")
            or getattr(self.instance, "appointment_date", None)
        )

        if doctor_id and date_value:
            try:
                doctor = DoctorProfile.objects.get(pk=doctor_id)

                if isinstance(date_value, str):
                    appointment_date = date.fromisoformat(date_value)
                else:
                    appointment_date = date_value

                slots = get_available_slots(
                    doctor,
                    appointment_date,
                    exclude_appointment_id=self.instance.pk,
                )

                self.fields["appointment_time"].choices = [
                    ("", "Select an available time")
                ] + [
                    (slot.strftime("%H:%M"), slot.strftime("%I:%M %p"))
                    for slot in slots
                ]

            except (DoctorProfile.DoesNotExist, ValueError):
                pass

    def clean_appointment_time(self):
        selected_time = self.cleaned_data["appointment_time"]

        doctor = self.cleaned_data.get("doctor")
        appointment_date = self.cleaned_data.get("appointment_date")

        if not doctor or not appointment_date:
            raise ValidationError("Select a doctor and appointment date first.")

        available_slots = get_available_slots(
            doctor,
            appointment_date,
            exclude_appointment_id=self.instance.pk,
        )

        if selected_time not in available_slots:
            raise ValidationError(
                "This appointment slot is no longer available. Please select another."
            )

        return selected_time


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):

    form = AppointmentAdminForm

    list_display = (
        "id",
        "patient",
        "doctor",
        "appointment_date",
        "appointment_time",
        "status",
        "booking_type",
    )

    list_filter = (
        "appointment_date",
        "status",
        "booking_type",
    )

    search_fields = (
        "patient__patient_number",
        "patient__first_name",
        "doctor__employee_id",
        "doctor__user__first_name",
    )

    class Media:
        js = (
            "receptionist/js/appointment_admin.js",
        )

admin.site.register(DailyDoctorQueue)
admin.site.register(QueueToken)
admin.site.register(ConsultationPayment)
