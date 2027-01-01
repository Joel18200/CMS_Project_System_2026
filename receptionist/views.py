from datetime import date
from decimal import Decimal
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView
from doctor.models import DoctorProfile
from labtechnician.models import LabOrder
from .slot_utils import get_available_slots
from .auth import IsReceptionist
from .models import (
    Appointment,
    ConsultationPayment,
    DailyDoctorQueue,
    Patient,
    QueueToken,
    LabBill,
    LabBillItem,
    LabPayment,
)

from .serializers import (
    AppointmentBookingSerializer,
    AppointmentCancelSerializer,
    AppointmentRescheduleSerializer,
    BookingDoctorSerializer,
    ConsultationPaymentSerializer,
    PatientSerializer,
    QueueTokenSerializer,
    ReceptionistTokenObtainPairSerializer,
    LabBillSerializer,
    LabPaymentSerializer,
)

from adminpanel.views import create_audit_log


# Statuses from which a patient may be checked in.
CHECK_IN_ELIGIBLE = (
    Appointment.Status.PAYMENT_PENDING,
    Appointment.Status.BOOKED,
)

# Statuses that may still be rescheduled / cancelled.
CHANGEABLE = (
    Appointment.Status.PAYMENT_PENDING,
    Appointment.Status.BOOKED,
)

CANCELLABLE = CHANGEABLE + (
    Appointment.Status.CHECKED_IN,
)


def parse_date_param(value, field="date"):
    """Parse YYYY-MM-DD from a query string; 400 on bad input."""
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError({
            field: "Use YYYY-MM-DD format."
        })


def lock_doctor(doctor_id):
    """Serialise bookings per doctor."""
    try:
        DoctorProfile.objects.select_for_update().filter(
            pk=int(doctor_id)
        ).first()
    except (TypeError, ValueError):
        pass


# ---------------------------------------------------------------- UC-01 Login

class ReceptionistLoginView(TokenObtainPairView):
    serializer_class = ReceptionistTokenObtainPairSerializer


# ------------------------------------------------------- UC-02 / UC-03 Patients

class PatientListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = PatientSerializer
    permission_classes = [IsReceptionist]

    def get_queryset(self):
        queryset = Patient.objects.all().order_by("-created_at")
        search = self.request.query_params.get("search", "").strip()

        if search:
            conditions = (
                Q(patient_number__iexact=search)
                | Q(phone_number__icontains=search)
                | Q(first_name__icontains=search)
                | Q(last_name__icontains=search)
            )

            if search.isdigit():
                conditions |= Q(id=int(search))

            queryset = queryset.filter(conditions)

        return queryset

    def perform_create(self, serializer):
        patient = serializer.save()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="PATIENT_CREATED",
            description=(
                f"Receptionist {self.request.user.username} registered "
                f"patient {patient.first_name} {patient.last_name} "
                f"(ID {patient.id})."
            ),
        )


class PatientDetailUpdateAPIView(generics.RetrieveUpdateAPIView):
    queryset = Patient.objects.all()
    serializer_class = PatientSerializer
    permission_classes = [IsReceptionist]

    def perform_update(self, serializer):
        patient = serializer.save()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="PATIENT_UPDATED",
            description=(
                f"Receptionist {self.request.user.username} updated "
                f"patient ID {patient.id}."
            ),
        )


# ------------------------------------------------------------ UC-04 Doctors

class BookingDoctorDropdownAPIView(generics.ListAPIView):
    serializer_class = BookingDoctorSerializer
    permission_classes = [AllowAny]

    def get_queryset(self):
        today = timezone.localdate()

        return (
            DoctorProfile.objects
            .filter(
                accepting_bookings=True,
                schedules__effective_from__lte=today
            )
            .select_related("user")
            .distinct()
            .order_by("user__first_name", "user__last_name")
        )


class AvailableAppointmentSlotsAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        doctor_id = request.query_params.get("doctor")
        date_value = request.query_params.get("date")

        if not doctor_id or not date_value:
            raise ValidationError({
                "detail": "Both doctor and date are required."
            })

        if not doctor_id.isdigit():
            raise ValidationError({
                "doctor": "Must be a numeric ID."
            })

        appointment_date = parse_date_param(date_value, "date")

        doctor = get_object_or_404(
            DoctorProfile,
            pk=int(doctor_id)
        )

        available_slots = get_available_slots(
            doctor=doctor,
            appointment_date=appointment_date,
        )

        return Response({
            "doctor": doctor.id,
            "doctor_name": (
                doctor.user.get_full_name() or doctor.user.username
            ),
            "date": appointment_date.isoformat(),
            "duration_minutes": doctor.consultation_duration_minutes,
            "available_slots": [
                slot.strftime("%H:%M")
                for slot in available_slots
            ],
        })


# --------------------------------------------- UC-04 Book / list appointments

class AppointmentListCreateAPIView(generics.ListCreateAPIView):
    """GET filters: ?patient=<id>&doctor=<id>&date=YYYY-MM-DD&status=BOOKED"""

    serializer_class = AppointmentBookingSerializer
    permission_classes = [IsReceptionist]

    def get_queryset(self):
        params = self.request.query_params

        qs = Appointment.objects.select_related(
            "patient",
            "doctor__user",
            "queue_token"
        )

        for key in ("patient", "doctor"):
            value = params.get(key)

            if value:
                if not value.isdigit():
                    raise ValidationError({
                        key: "Must be a numeric ID."
                    })

                qs = qs.filter(**{f"{key}_id": int(value)})

        if params.get("date"):
            qs = qs.filter(
                appointment_date=parse_date_param(params["date"])
            )

        if params.get("status"):
            wanted = params["status"].upper()

            if wanted not in Appointment.Status.values:
                raise ValidationError({
                    "status": (
                        f"Choose one of: "
                        f"{', '.join(Appointment.Status.values)}."
                    )
                })

            qs = qs.filter(status=wanted)

        return qs

    def create(self, request, *args, **kwargs):
        # Lock the doctor row first so the conflict check + insert are atomic.
        with transaction.atomic():
            lock_doctor(request.data.get("doctor"))
            return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        appointment = serializer.save()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="APPOINTMENT_BOOKED",
            description=(
                f"Receptionist {self.request.user.username} booked "
                f"appointment ID {appointment.id} for patient "
                f"ID {appointment.patient_id} with doctor "
                f"ID {appointment.doctor_id}."
            ),
        )


# ------------------------------------------ UC-05 View / reschedule appointment

class AppointmentDetailRescheduleAPIView(generics.RetrieveUpdateAPIView):
    """GET one appointment; PATCH appointment_date/appointment_time to reschedule."""

    queryset = Appointment.objects.select_related(
        "patient",
        "doctor__user"
    )

    serializer_class = AppointmentRescheduleSerializer
    permission_classes = [IsReceptionist]

    http_method_names = ["get", "patch", "head", "options"]

    def update(self, request, *args, **kwargs):
        with transaction.atomic():
            appointment = self.get_object()

            lock_doctor(appointment.doctor_id)

            # Re-read inside the lock so the status check is current.
            appointment.refresh_from_db()

            if appointment.status not in CHANGEABLE:
                raise ValidationError({
                    "status": (
                        f"A {appointment.status} appointment "
                        f"cannot be rescheduled."
                    )
                })

            response = super().update(request, *args, **kwargs)

            create_audit_log(
                performed_by=request.user,
                target_user=None,
                action="APPOINTMENT_RESCHEDULED",
                description=(
                    f"Receptionist {request.user.username} rescheduled "
                    f"appointment ID {appointment.id}."
                ),
            )

            return response


class AppointmentCancelAPIView(APIView):
    """POST cancellation_reason -> status CANCELLED."""

    permission_classes = [IsReceptionist]

    def post(self, request, pk):
        serializer = AppointmentCancelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            appointment = get_object_or_404(
                Appointment.objects.select_for_update(),
                pk=pk
            )

            if appointment.status not in CANCELLABLE:
                raise ValidationError({
                    "status": (
                        f"A {appointment.status} appointment "
                        f"cannot be cancelled."
                    )
                })

            appointment.status = Appointment.Status.CANCELLED

            appointment.cancellation_reason = (
                serializer.validated_data["cancellation_reason"]
            )

            appointment.save(
                update_fields=["status", "cancellation_reason"]
            )

            # Keep the queue accurate if the patient had already checked in.
            QueueToken.objects.filter(
                appointment=appointment
            ).update(
                status=QueueToken.Status.CANCELLED
            )

        create_audit_log(
            performed_by=request.user,
            target_user=None,
            action="APPOINTMENT_CANCELLED",
            description=(
                f"Receptionist {request.user.username} cancelled "
                f"appointment ID {appointment.id}."
            ),
        )

        return Response(
            AppointmentBookingSerializer(appointment).data,
            status=status.HTTP_200_OK
        )


# ------------------------------------------------ UC-06 Check-in and token

class AppointmentCheckInAPIView(APIView):
    """POST (no body): check in an appointment and issue the next queue token."""

    permission_classes = [IsReceptionist]

    def post(self, request, pk):
        with transaction.atomic():

            # Lock the appointment so a double-click cannot create two tokens.
            appointment = get_object_or_404(
                Appointment.objects.select_for_update(),
                pk=pk
            )

            if appointment.status == Appointment.Status.CANCELLED:
                raise ValidationError({
                    "status": "Cancelled appointments cannot be checked in."
                })

            # Repeat request: return the existing token instead of creating another.
            existing = QueueToken.objects.filter(
                appointment=appointment
            ).first()

            if existing:
                return Response(
                    {
                        "message": "Patient is already checked in.",
                        "token": QueueTokenSerializer(existing).data
                    },
                    status=status.HTTP_200_OK,
                )

            if appointment.status not in CHECK_IN_ELIGIBLE:
                raise ValidationError({
                    "status": (
                        f"A {appointment.status} appointment "
                        f"cannot be checked in."
                    )
                })

            if appointment.appointment_date != timezone.localdate():
                raise ValidationError({
                    "appointment_date": (
                        "Check-in is only allowed on the appointment date."
                    )
                })

            # One queue per doctor per day.
            queue, _ = DailyDoctorQueue.objects.get_or_create(
                doctor=appointment.doctor,
                queue_date=appointment.appointment_date,
            )

            # Lock the queue row, then take max+1.
            queue = DailyDoctorQueue.objects.select_for_update().get(
                pk=queue.pk
            )

            last = queue.tokens.aggregate(
                m=Max("token_number")
            )["m"] or 0

            token = QueueToken.objects.create(
                queue=queue,
                appointment=appointment,
                token_number=last + 1,
            )

            # Token creation and status update commit together or not at all.
            appointment.status = Appointment.Status.CHECKED_IN
            appointment.save(update_fields=["status"])

        create_audit_log(
            performed_by=request.user,
            target_user=None,
            action="PATIENT_CHECKED_IN",
            description=(
                f"Receptionist {request.user.username} checked in "
                f"appointment ID {appointment.id}. "
                f"Queue token: {token.token_number}."
            ),
        )

        return Response(
            {
                "message": "Patient checked in.",
                "token": QueueTokenSerializer(token).data
            },
            status=status.HTTP_201_CREATED,
        )


class QueueListAPIView(generics.ListAPIView):
    """GET ?date=YYYY-MM-DD (default today)&doctor=<id>: tokens in queue order."""

    serializer_class = QueueTokenSerializer
    permission_classes = [IsReceptionist]

    def get_queryset(self):
        params = self.request.query_params

        queue_date = (
            parse_date_param(params["date"])
            if params.get("date")
            else timezone.localdate()
        )

        qs = QueueToken.objects.filter(
            queue__queue_date=queue_date
        ).select_related(
            "queue",
            "appointment__patient"
        ).order_by(
            "queue__doctor_id",
            "token_number"
        )

        if params.get("doctor"):
            if not params["doctor"].isdigit():
                raise ValidationError({
                    "doctor": "Must be a numeric ID."
                })

            qs = qs.filter(
                queue__doctor_id=int(params["doctor"])
            )

        return qs


# ------------------------------------------------------- UC-07 Payment

class AppointmentPaymentAPIView(APIView):
    """
    GET the payment for an appointment; POST to record it.
    """

    permission_classes = [IsReceptionist]

    def get(self, request, pk):
        appointment = get_object_or_404(
            Appointment,
            pk=pk
        )

        payment = ConsultationPayment.objects.filter(
            appointment=appointment
        ).first()

        if not payment:
            return Response(
                {
                    "detail": (
                        "No payment recorded for this appointment."
                    )
                },
                status=status.HTTP_404_NOT_FOUND
            )

        return Response(
            ConsultationPaymentSerializer(payment).data
        )

    def post(self, request, pk):
        serializer = ConsultationPaymentSerializer(
            data=request.data
        )

        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():

            appointment = get_object_or_404(
                Appointment.objects.select_for_update().select_related(
                    "doctor"
                ),
                pk=pk
            )

            if appointment.status in (
                Appointment.Status.CANCELLED,
                Appointment.Status.NO_SHOW,
                Appointment.Status.COMPLETED,
            ):
                raise ValidationError({
                    "status": (
                        f"Cannot record payment for a "
                        f"{appointment.status} appointment."
                    )
                })

            payment = ConsultationPayment.objects.filter(
                appointment=appointment
            ).first()

            # Prevent duplicate successful payments.
            if (
                payment
                and payment.payment_status
                == ConsultationPayment.PaymentStatus.SUCCESSFUL
            ):
                return Response(
                    {
                        "detail": (
                            "A successful payment already exists."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            is_success = (
                data["payment_status"]
                == ConsultationPayment.PaymentStatus.SUCCESSFUL
            )

            fields = dict(
                amount=data.get(
                    "amount",
                    appointment.doctor.consultation_fee
                ),
                payment_method=data["payment_method"],
                payment_status=data["payment_status"],
                transaction_reference=data["transaction_reference"],
                paid_at=timezone.now() if is_success else None,
                received_by=(
                    request.user
                    if request.user.is_authenticated
                    else None
                ),
            )

            if payment:
                # A previous FAILED/PENDING attempt is retried in place.
                for key, value in fields.items():
                    setattr(payment, key, value)

                payment.save()

            else:
                payment = ConsultationPayment.objects.create(
                    appointment=appointment,
                    **fields
                )

            # Paid appointments become confirmed.
            if (
                is_success
                and appointment.status == Appointment.Status.PAYMENT_PENDING
            ):
                appointment.status = Appointment.Status.BOOKED
                appointment.save(update_fields=["status"])

        create_audit_log(
            performed_by=request.user,
            target_user=None,
            action="CONSULTATION_PAYMENT_RECORDED",
            description=(
                f"Receptionist {request.user.username} recorded "
                f"consultation payment ID {payment.id} for "
                f"appointment ID {appointment.id}. "
                f"Status: {payment.payment_status}. "
                f"Amount: {payment.amount}."
            ),
        )

        return Response(
            ConsultationPaymentSerializer(payment).data,
            status=status.HTTP_201_CREATED
        )


# ------------------------------------------------------- UC-08 Daily report

class DailyReportAPIView(APIView):
    """GET ?date=YYYY-MM-DD (default today). Empty days return zero counts."""

    permission_classes = [IsReceptionist]

    def get(self, request):
        raw = request.query_params.get("date")

        report_date = (
            parse_date_param(raw)
            if raw
            else timezone.localdate()
        )

        appointments = Appointment.objects.filter(
            appointment_date=report_date
        )

        payments = ConsultationPayment.objects.filter(
            appointment__appointment_date=report_date
        )

        tokens = QueueToken.objects.filter(
            queue__queue_date=report_date
        )

        # Every status appears in the output, even with a zero count.
        by_status = {
            s: 0 for s in Appointment.Status.values
        }

        for row in appointments.values("status").annotate(
            n=Count("id")
        ):
            by_status[row["status"]] = row["n"]

        successful = payments.filter(
            payment_status=ConsultationPayment.PaymentStatus.SUCCESSFUL
        ).aggregate(
            count=Count("id"),
            total=Sum("amount")
        )

        # Active appointments with no successful payment yet.
        awaiting_payment = (
            appointments
            .exclude(
                status__in=[
                    Appointment.Status.CANCELLED,
                    Appointment.Status.NO_SHOW
                ]
            )
            .exclude(
                consultation_payment__payment_status=(
                    ConsultationPayment.PaymentStatus.SUCCESSFUL
                )
            )
            .count()
        )

        # Doctor-wise appointment and token counts.
        doctors = {}

        for row in appointments.values(
            "doctor_id",
            "doctor__employee_id"
        ).annotate(n=Count("id")):

            doctors[row["doctor_id"]] = {
                "doctor_id": row["doctor_id"],
                "employee_id": row["doctor__employee_id"],
                "appointments": row["n"],
                "tokens_issued": 0,
            }

        for row in tokens.values(
            "queue__doctor_id"
        ).annotate(n=Count("id")):

            if row["queue__doctor_id"] in doctors:
                doctors[row["queue__doctor_id"]]["tokens_issued"] = row["n"]

        return Response({
            "date": report_date.isoformat(),
            "total_appointments": appointments.count(),
            "appointments_by_status": by_status,
            "patients_registered": Patient.objects.filter(
                created_at__date=report_date
            ).count(),
            "check_ins": tokens.count(),
            "payments": {
                "successful_count": successful["count"],
                "successful_total": (
                    f'{Decimal(successful["total"] or 0):.2f}'
                ),
                "failed_count": payments.filter(
                    payment_status=(
                        ConsultationPayment.PaymentStatus.FAILED
                    )
                ).count(),
                "appointments_awaiting_payment": awaiting_payment,
            },
            "doctors": list(doctors.values()),
        })


# ------------------------------------------------------- Laboratory billing

class PendingLabOrdersAPIView(APIView):
    """List ordered lab tests that have not yet been added to a lab bill."""

    permission_classes = [IsReceptionist]

    def get(self, request):
        orders = (
            LabOrder.objects
            .filter(
                status=LabOrder.Status.ORDERED,
                billing_item__isnull=True
            )
            .select_related(
                "consultation",
                "consultation__appointment",
                "consultation__appointment__patient",
                "consultation__appointment__doctor__user",
                "lab_test",
            )
            .order_by("ordered_at", "id")
        )

        data = []

        for order in orders:
            appointment = order.consultation.appointment
            patient = appointment.patient
            doctor = appointment.doctor

            data.append({
                "order_id": order.id,
                "consultation_id": order.consultation_id,
                "patient_number": patient.patient_number,
                "patient_name": (
                    f"{patient.first_name} {patient.last_name}"
                ).strip(),
                "doctor_name": (
                    doctor.user.get_full_name()
                    or doctor.user.username
                ),
                "lab_test_id": order.lab_test_id,
                "test_name": order.lab_test.name,
                "price": str(order.lab_test.price),
                "status": order.status,
                "ordered_at": order.ordered_at,
            })

        return Response({
            "total_orders": len(data),
            "orders": data
        })


class LabBillListCreateAPIView(APIView):
    """
    GET: list laboratory bills.
    POST: create an unpaid bill from {"lab_order_ids": [3, 4]}.
    All selected orders must belong to the same consultation.
    """

    permission_classes = [IsReceptionist]

    def get(self, request):
        bills = (
            LabBill.objects
            .select_related(
                "consultation",
                "created_by"
            )
            .prefetch_related(
                "items__lab_order__lab_test"
            )
            .order_by("-created_at")
        )

        return Response(
            LabBillSerializer(bills, many=True).data
        )

    def post(self, request):
        order_ids = request.data.get("lab_order_ids")

        if not isinstance(order_ids, list) or not order_ids:
            raise ValidationError({
                "lab_order_ids": (
                    "Provide a non-empty list of lab order IDs."
                )
            })

        if len(order_ids) != len(set(order_ids)):
            raise ValidationError({
                "lab_order_ids": (
                    "Duplicate lab order IDs are not allowed."
                )
            })

        with transaction.atomic():

            orders = list(
                LabOrder.objects
                .select_for_update()
                .select_related("lab_test")
                .filter(id__in=order_ids)
                .order_by("id")
            )

            if len(orders) != len(order_ids):
                raise ValidationError({
                    "lab_order_ids": (
                        "One or more lab order IDs do not exist."
                    )
                })

            if len({
                order.consultation_id for order in orders
            }) != 1:
                raise ValidationError({
                    "lab_order_ids": (
                        "All lab orders in one bill must belong "
                        "to the same consultation."
                    )
                })

            if any(
                order.status != LabOrder.Status.ORDERED
                for order in orders
            ):
                raise ValidationError({
                    "lab_order_ids": (
                        "Only ordered lab tests can be billed "
                        "before testing starts."
                    )
                })

            if LabBillItem.objects.filter(
                lab_order_id__in=order_ids
            ).exists():
                raise ValidationError({
                    "lab_order_ids": (
                        "One or more lab orders have already been billed."
                    )
                })

            total = sum(
                (order.lab_test.price for order in orders),
                Decimal("0.00")
            )

            bill = LabBill.objects.create(
                consultation_id=orders[0].consultation_id,
                total_amount=total,
                status=LabBill.Status.UNPAID,
                created_by=request.user,
            )

            LabBillItem.objects.bulk_create([
                LabBillItem(
                    bill=bill,
                    lab_order=order,
                    unit_price=order.lab_test.price,
                )
                for order in orders
            ])

        bill = (
            LabBill.objects
            .select_related(
                "consultation",
                "created_by"
            )
            .prefetch_related(
                "items__lab_order__lab_test"
            )
            .get(pk=bill.pk)
        )

        create_audit_log(
            performed_by=request.user,
            target_user=None,
            action="LAB_BILL_CREATED",
            description=(
                f"Receptionist {request.user.username} created "
                f"lab bill ID {bill.id} for consultation "
                f"ID {bill.consultation_id}. "
                f"Total amount: {bill.total_amount}."
            ),
        )

        return Response(
            LabBillSerializer(bill).data,
            status=status.HTTP_201_CREATED
        )


class LabBillDetailAPIView(APIView):
    permission_classes = [IsReceptionist]

    def get(self, request, bill_id):
        bill = get_object_or_404(
            LabBill.objects
            .select_related(
                "consultation",
                "created_by"
            )
            .prefetch_related(
                "items__lab_order__lab_test"
            ),
            pk=bill_id,
        )

        return Response(
            LabBillSerializer(bill).data
        )


class LabBillPaymentAPIView(APIView):
    """
    GET: retrieve a bill's payment.
    POST: record a laboratory bill payment.
    """

    permission_classes = [IsReceptionist]

    def get(self, request, bill_id):
        bill = get_object_or_404(
            LabBill,
            pk=bill_id
        )

        try:
            payment = bill.payment

        except LabPayment.DoesNotExist:
            return Response(
                {
                    "detail": (
                        "No payment recorded for this lab bill."
                    )
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        return Response(
            LabPaymentSerializer(payment).data
        )

    def post(self, request, bill_id):
        serializer = LabPaymentSerializer(
            data=request.data
        )

        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():

            bill = get_object_or_404(
                LabBill.objects.select_for_update(),
                pk=bill_id,
            )

            if bill.status == LabBill.Status.CANCELLED:
                raise ValidationError({
                    "status": "Cancelled lab bills cannot be paid."
                })

            try:
                payment = LabPayment.objects.select_for_update().get(
                    lab_bill=bill
                )

            except LabPayment.DoesNotExist:
                payment = None

            if (
                payment
                and payment.payment_status
                == LabPayment.PaymentStatus.SUCCESSFUL
            ):
                return Response(
                    {
                        "detail": (
                            "A successful payment already exists "
                            "for this lab bill."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            is_success = (
                data["payment_status"]
                == LabPayment.PaymentStatus.SUCCESSFUL
            )

            fields = {
                "amount": bill.total_amount,
                "payment_method": data["payment_method"],
                "payment_status": data["payment_status"],
                "transaction_reference": data.get(
                    "transaction_reference",
                    ""
                ),
                "paid_at": timezone.now() if is_success else None,
                "received_by": request.user,
            }

            if payment:
                for field, value in fields.items():
                    setattr(payment, field, value)

                payment.save()

            else:
                payment = LabPayment.objects.create(
                    lab_bill=bill,
                    **fields
                )

            bill.status = (
                LabBill.Status.PAID
                if is_success
                else LabBill.Status.UNPAID
            )

            bill.save(update_fields=["status"])

        create_audit_log(
            performed_by=request.user,
            target_user=None,
            action="LAB_PAYMENT_RECORDED",
            description=(
                f"Receptionist {request.user.username} recorded "
                f"lab payment ID {payment.id} for bill ID {bill.id}. "
                f"Status: {payment.payment_status}. "
                f"Amount: {payment.amount}."
            ),
        )

        return Response(
            LabPaymentSerializer(payment).data,
            status=status.HTTP_201_CREATED,
        )
