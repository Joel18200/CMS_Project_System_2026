
from datetime import datetime, timedelta

from django.utils import timezone

from doctor.models import DoctorSchedule
from .models import Appointment


def get_available_slots(doctor, appointment_date, exclude_appointment_id=None):
    """
    Return available appointment start times for a doctor on a given date.
    """

    # Check whether the doctor accepts bookings.
    if not doctor.accepting_bookings:
        return []

    today = timezone.localdate()

    # Past dates cannot have available slots.
    if appointment_date < today:
        return []

    # Find the latest schedule applicable to this date and weekday.
    schedule = (
        DoctorSchedule.objects
        .filter(
            doctor=doctor,
            day_of_week=appointment_date.weekday(),
            effective_from__lte=appointment_date,
        )
        .order_by("-effective_from")
        .first()
    )

    if not schedule:
        return []

    duration = doctor.consultation_duration_minutes

    if duration <= 0:
        return []

    # Get existing appointments that occupy slots.
    inactive_statuses = [
        Appointment.Status.CANCELLED,
        Appointment.Status.NO_SHOW,
    ]

    appointments = Appointment.objects.filter(
        doctor=doctor,
        appointment_date=appointment_date,
    ).exclude(status__in=inactive_statuses)

    if exclude_appointment_id:
        appointments = appointments.exclude(
            id=exclude_appointment_id
        )

    # Convert existing appointments into occupied time intervals.
    occupied_slots = []

    for appointment in appointments:
        start = datetime.combine(
            appointment_date,
            appointment.appointment_time,
        )

        end = start + timedelta(
            minutes=appointment.doctor.consultation_duration_minutes
        )

        occupied_slots.append((start, end))

    schedule_start = datetime.combine(
        appointment_date,
        schedule.start_time,
    )

    schedule_end = datetime.combine(
        appointment_date,
        schedule.end_time,
    )

    current_time = timezone.localtime().replace(tzinfo=None)

    available_slots = []
    slot_start = schedule_start

    # Generate slots using the doctor's consultation duration.
    while slot_start + timedelta(minutes=duration) <= schedule_end:

        slot_end = slot_start + timedelta(minutes=duration)

        # Exclude elapsed slots for today.
        if appointment_date == today and slot_start <= current_time:
            slot_start = slot_end
            continue

        # Check whether this slot overlaps an existing appointment.
        is_occupied = any(
            slot_start < existing_end and slot_end > existing_start
            for existing_start, existing_end in occupied_slots
        )

        if not is_occupied:
            available_slots.append(slot_start.time())

        slot_start = slot_end

    return available_slots
