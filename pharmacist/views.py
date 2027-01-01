
# from django.shortcuts import render

from django.shortcuts import get_object_or_404
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from receptionist.models import Patient
from doctor.models import Prescription, PrescriptionItem
from .serializers import PatientPrescriptionSerializer
from rest_framework import viewsets
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework import generics
from rest_framework.exceptions import ValidationError
from django.db.models import Q
import uuid
from decimal import Decimal, InvalidOperation
from rest_framework_simplejwt.views import TokenObtainPairView

from .auth import IsPharmacist, PharmacistTokenObtainPairSerializer

from .models import (
    PharmacistProfile,
    MedicineCategory,
    Medicine,
    Supplier,
    InventoryBatch,
    StockMovement,
    MedicinePayment,
    MedicineBill,
    MedicineBillItem,
)

from .serializers import (
    PharmacistProfileSerializer,
    MedicineCategorySerializer,
    MedicineSerializer,
    SupplierSerializer,
    InventoryBatchSerializer,
    StockMovementSerializer,
    MedicinePaymentSerializer,
    MedicineBillDetailSerializer,
    StockReceiptSerializer,
)


class PharmacistLoginView(TokenObtainPairView):
    serializer_class = PharmacistTokenObtainPairSerializer


class PharmacistProfileViewSet(viewsets.ModelViewSet):
    permission_classes = [IsPharmacist]
    queryset = PharmacistProfile.objects.all()
    serializer_class = PharmacistProfileSerializer


class MedicineCategoryViewSet(viewsets.ModelViewSet):
    permission_classes = [IsPharmacist]
    queryset = MedicineCategory.objects.all()
    serializer_class = MedicineCategorySerializer


class MedicineViewSet(viewsets.ModelViewSet):
    permission_classes = [IsPharmacist]
    queryset = Medicine.objects.all()
    serializer_class = MedicineSerializer


class SupplierViewSet(viewsets.ModelViewSet):
    permission_classes = [IsPharmacist]
    queryset = Supplier.objects.all()
    serializer_class = SupplierSerializer


class InventoryBatchViewSet(viewsets.ModelViewSet):
    permission_classes = [IsPharmacist]
    queryset = InventoryBatch.objects.all()
    serializer_class = InventoryBatchSerializer


class StockMovementViewSet(viewsets.ModelViewSet):
    permission_classes = [IsPharmacist]
    queryset = StockMovement.objects.all()
    serializer_class = StockMovementSerializer


class StockReceiptView(APIView):
    permission_classes = [IsPharmacist]

    def post(self, request):
        serializer = StockReceiptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        performed_by = request.user

        with transaction.atomic():

            medicine = Medicine.objects.get(
                pk=data["medicine_id"]
            )

            supplier = Supplier.objects.get(
                pk=data["supplier_id"]
            )

            batch = InventoryBatch.objects.select_for_update().filter(
                medicine=medicine,
                batch_number=data["batch_number"],
            ).first()

            if batch:
                if (
                    batch.supplier_id != supplier.id
                    or batch.expiry_date != data["expiry_date"]
                    or batch.purchase_price_per_unit != data["purchase_price_per_unit"]
                    or batch.selling_price_per_unit != data["selling_price_per_unit"]
                    or batch.mrp_per_unit != data["mrp_per_unit"]
                ):
                    return Response(
                        {
                            "error": (
                                "This batch already exists, but its supplier, "
                                "expiry date or prices do not match."
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                message = "Stock added to existing batch."

            else:
                batch = InventoryBatch.objects.create(
                    medicine=medicine,
                    supplier=supplier,
                    batch_number=data["batch_number"],
                    expiry_date=data["expiry_date"],
                    purchase_price_per_unit=data["purchase_price_per_unit"],
                    selling_price_per_unit=data["selling_price_per_unit"],
                    mrp_per_unit=data["mrp_per_unit"],
                )

                message = "New inventory batch created."

            movement = StockMovement.objects.create(
                inventory_batch=batch,
                movement_type=StockMovement.MovementType.STOCK_RECEIVED,
                quantity_change=data["quantity"],
                performed_by=performed_by,
            )

        return Response(
            {
                "message": message,
                "medicine": medicine.name,
                "supplier": supplier.name,
                "batch_number": batch.batch_number,
                "quantity_received": movement.quantity_change,
                "current_stock": batch.available_quantity,
                "movement_id": movement.id,
            },
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------
# PRESCRIPTION STOCK ALLOCATION
# ---------------------------------------------------------

def _prescription_stock_allocations(prescription, lock_batches=False):
    """
    Calculate outstanding prescription quantities using FEFO.

    FEFO = First Expiry, First Out.

    Only unexpired batches with available stock are considered.
    """

    items = list(
        PrescriptionItem.objects.filter(
            prescription=prescription
        )
        .select_related("medicine")
        .order_by("id")
    )

    allocations = []
    shortages = []
    all_fulfilled = True
    total_value = Decimal("0.00")

    for item in items:

        already_dispensed = (
            StockMovement.objects.filter(
                prescription_item=item,
                movement_type=StockMovement.MovementType.DISPENSED,
            )
            .aggregate(total=Sum("quantity_change"))["total"] or 0
        )

        already_dispensed = abs(already_dispensed)

        remaining_required = max(
            0,
            item.quantity - already_dispensed
        )

        if remaining_required == 0:
            continue

        batches_query = InventoryBatch.objects.filter(
            medicine=item.medicine,
            expiry_date__gte=timezone.localdate(),
        ).order_by(
            "expiry_date",
            "id"
        )

        if lock_batches:
            batches_query = batches_query.select_for_update()

        remaining = remaining_required
        available_total = 0
        item_available = 0

        for batch in batches_query:

            available = (
                batch.stock_movements.aggregate(
                    total=Sum("quantity_change")
                )["total"] or 0
            )

            if available <= 0:
                continue

            available_total += available

            quantity = min(
                available,
                remaining
            )

            if quantity:
                allocations.append({
                    "item": item,
                    "batch": batch,
                    "quantity": quantity,
                })

                total_value += (
                    batch.selling_price_per_unit * quantity
                )

                item_available += quantity
                remaining -= quantity

            if remaining == 0:
                break

        if remaining > 0:
            all_fulfilled = False

            shortages.append({
                "medicine": item.medicine.name,
                "prescribed_quantity": item.quantity,
                "already_dispensed": already_dispensed,
                "available_quantity": item_available,
                "remaining_quantity": remaining,
                "total_stock_available": available_total,
            })

    return (
        items,
        allocations,
        shortages,
        all_fulfilled,
        total_value,
    )


# ---------------------------------------------------------
# MEDICINE PAYMENT
# ---------------------------------------------------------

class MedicinePaymentViewSet(viewsets.ReadOnlyModelViewSet):

    permission_classes = [IsPharmacist]

    queryset = MedicinePayment.objects.select_related(
        "prescription",
        "received_by"
    ).all().order_by("-paid_at", "-id")

    serializer_class = MedicinePaymentSerializer

    def create(self, request, *args, **kwargs):

        prescription_id = (
            request.data.get("prescription")
            or request.data.get("prescription_id")
        )

        amount_raw = request.data.get("amount")
        method = request.data.get("payment_method")

        reference = request.data.get(
            "transaction_reference",
            ""
        )

        if not prescription_id or amount_raw in (None, "") or not method:
            return Response(
                {
                    "error": (
                        "Prescription, amount and payment method are required."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            amount_received = Decimal(str(amount_raw))

        except (InvalidOperation, TypeError, ValueError):
            return Response(
                {"error": "Enter a valid payment amount."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not amount_received.is_finite() or amount_received <= 0:
            return Response(
                {"error": "Amount received must be greater than zero."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if amount_received.quantize(Decimal("0.01")) != amount_received:
            return Response(
                {"error": "Payment amount can have a maximum of two decimal places."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if method not in MedicinePayment.PaymentMethod.values:
            return Response(
                {"error": "Select a valid payment method."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():

            prescription = get_object_or_404(
                Prescription.objects.select_for_update(),
                pk=prescription_id
            )

            if prescription.status != Prescription.Status.ACTIVE:
                return Response(
                    {
                        "error": "Only active prescriptions can receive payment."
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            (
                _,
                _,
                _,
                _,
                outstanding_value,
            ) = _prescription_stock_allocations(
                prescription,
                lock_batches=True
            )

            payment = MedicinePayment.objects.select_for_update().filter(
                prescription=prescription
            ).first()

            already_received = (
                payment.amount if payment
                else Decimal("0.00")
            )

            already_billed = (
                MedicineBill.objects.filter(
                    prescription=prescription
                ).aggregate(
                    total=Sum("total_amount")
                )["total"] or Decimal("0.00")
            )

            unused_credit = max(
                Decimal("0.00"),
                already_received - already_billed
            )

            amount_still_collectible = max(
                Decimal("0.00"),
                outstanding_value - unused_credit
            )

            if amount_received > amount_still_collectible:
                return Response(
                    {
                        "error": (
                            "Amount received cannot exceed the value "
                            "of the remaining available medicines."
                        ),
                        "maximum_collectible": str(
                            amount_still_collectible
                        ),
                        "remaining_medicine_value": str(
                            outstanding_value
                        ),
                        "unused_paid_balance": str(
                            unused_credit
                        ),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if payment:

                payment.amount = already_received + amount_received

                payment.payment_method = method
                payment.transaction_reference = reference

                payment.payment_status = (
                    MedicinePayment.PaymentStatus.SUCCESSFUL
                )

                payment.received_by = request.user
                payment.paid_at = timezone.now()

                payment.save()

            else:

                payment = MedicinePayment.objects.create(
                    prescription=prescription,
                    amount=amount_received,
                    payment_method=method,
                    transaction_reference=reference,
                    payment_status=(
                        MedicinePayment.PaymentStatus.SUCCESSFUL
                    ),
                    received_by=request.user,
                    paid_at=timezone.now(),
                )

        return Response(
            {
                "message": (
                    "Payment recorded successfully. "
                    "You can now dispense medicines up to the paid balance."
                ),
                "payment": MedicinePaymentSerializer(payment).data,
                "amount_received_now": str(amount_received),
                "total_received": str(payment.amount),
                "remaining_prescription_value": str(outstanding_value),
            },
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------
# PAYMENT PREVIEW
# ---------------------------------------------------------

class PrescriptionPaymentPreviewView(APIView):

    permission_classes = [IsPharmacist]

    def get(self, request, prescription_id):

        prescription = get_object_or_404(
            Prescription.objects.select_related(
                "consultation",
                "consultation__appointment",
                "consultation__appointment__patient",
            ),
            pk=prescription_id
        )

        (
            _,
            allocations,
            shortages,
            _,
            total_value,
        ) = _prescription_stock_allocations(prescription)

        payment = MedicinePayment.objects.filter(
            prescription=prescription
        ).first()

        total_received = (
            payment.amount if payment
            else Decimal("0.00")
        )

        billed = (
            MedicineBill.objects.filter(
                prescription=prescription
            ).aggregate(
                total=Sum("total_amount")
            )["total"] or Decimal("0.00")
        )

        unused_credit = max(
            Decimal("0.00"),
            total_received - billed
        )

        maximum_additional_payment = max(
            Decimal("0.00"),
            total_value - unused_credit
        )

        patient = prescription.consultation.appointment.patient

        return Response(
            {
                "prescription_id": prescription.id,

                "patient_name": (
                    f"{patient.first_name} {patient.last_name}"
                ).strip(),

                "estimated_remaining_total": str(total_value),

                "total_received": str(total_received),

                "already_dispensed_value": str(billed),

                "unused_paid_balance": str(unused_credit),

                "maximum_additional_payment": str(
                    maximum_additional_payment
                ),

                "items": [
                    {
                        "medicine": allocation["item"].medicine.name,

                        "quantity_available_to_dispense": (
                            allocation["quantity"]
                        ),

                        "unit_price": str(
                            allocation["batch"].selling_price_per_unit
                        ),

                        "line_total": str(
                            allocation["batch"].selling_price_per_unit
                            * allocation["quantity"]
                        ),
                    }
                    for allocation in allocations
                ],

                "shortages": shortages,
            }
        )


# ---------------------------------------------------------
# PATIENT PRESCRIPTIONS
# ---------------------------------------------------------

class PatientPrescriptionView(generics.ListAPIView):

    permission_classes = [IsPharmacist]

    serializer_class = PatientPrescriptionSerializer

    def get_queryset(self):

        queryset = Prescription.objects.filter(
            consultation__status="COMPLETED"
        ).select_related(
            "consultation",
            "consultation__appointment",
            "consultation__appointment__patient",
        ).prefetch_related(
            "items",
            "items__medicine",
        ).order_by("-prescribed_at")

        params = self.request.query_params

        patient_number = params.get("patient_number")
        patient_name = params.get("patient_name")
        phone_number = params.get("phone_number")
        prescription_id = params.get("prescription_id")
        consultation_id = params.get("consultation_id")

        if patient_number:
            queryset = queryset.filter(
                consultation__appointment__patient__patient_number__icontains=patient_number
            )

        if patient_name:
            queryset = queryset.filter(
                Q(
                    consultation__appointment__patient__first_name__icontains=patient_name
                )
                | Q(
                    consultation__appointment__patient__last_name__icontains=patient_name
                )
            )

        if phone_number:
            queryset = queryset.filter(
                consultation__appointment__patient__phone_number__icontains=phone_number
            )

        if prescription_id:
            queryset = queryset.filter(
                id=prescription_id
            )

        if consultation_id:
            queryset = queryset.filter(
                consultation_id=consultation_id
            )

        return queryset


# ---------------------------------------------------------
# DISPENSE PRESCRIPTION
# ---------------------------------------------------------


class DispensePrescriptionView(APIView):

    permission_classes = [IsPharmacist]

    def post(self, request):

        prescription_id = request.data.get("prescription_id")

        if not prescription_id:
            return Response(
                {"error": "Please provide a prescription_id."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        performed_by = request.user

        with transaction.atomic():

            prescription = get_object_or_404(
                Prescription.objects.select_for_update(),
                pk=prescription_id
            )

            if prescription.status != Prescription.Status.ACTIVE:
                return Response(
                    {
                        "error": "Only active prescriptions can be dispensed."
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            payment = MedicinePayment.objects.select_for_update().filter(
                prescription=prescription
            ).first()

            if (
                not payment
                or payment.payment_status
                != MedicinePayment.PaymentStatus.SUCCESSFUL
            ):
                return Response(
                    {
                        "error": (
                            "No successful payment is available "
                            "for this prescription."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            already_billed = (
                MedicineBill.objects.filter(
                    prescription=prescription
                ).aggregate(
                    total=Sum("total_amount")
                )["total"] or Decimal("0.00")
            )

            paid_balance = max(
                Decimal("0.00"),
                payment.amount - already_billed
            )

            if paid_balance <= 0:
                return Response(
                    {
                        "error": (
                            "No unused payment balance. "
                            "Collect another payment before dispensing more medicines."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            (
                items,
                available_allocations,
                shortages,
                all_quantities_fulfilled,
                _,
            ) = _prescription_stock_allocations(
                prescription,
                lock_batches=True
            )

            if not items:
                return Response(
                    {"error": "This prescription has no medicines."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Allocate only medicine quantities affordable
            # within the amount actually received.

            allocations = []
            remaining_budget = paid_balance

            for available in available_allocations:

                batch = available["batch"]
                unit_price = batch.selling_price_per_unit

                quantity = available["quantity"]

                if unit_price > 0:

                    affordable = int(
                        remaining_budget // unit_price
                    )

                    quantity = min(
                        quantity,
                        affordable
                    )

                if quantity <= 0:
                    continue

                allocations.append(
                    {
                        "item": available["item"],
                        "batch": batch,
                        "quantity": quantity,
                    }
                )

                remaining_budget -= (
                    unit_price * quantity
                )

            if not allocations:
                return Response(
                    {
                        "error": (
                            "The amount received is not enough "
                            "to cover one unit of the available medicines."
                        ),
                        "paid_balance": str(paid_balance),
                        "shortages": shortages,
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            movements = []

            for allocation in allocations:

                movement = StockMovement.objects.create(
                    inventory_batch=allocation["batch"],
                    prescription_item=allocation["item"],
                    movement_type=(
                        StockMovement.MovementType.DISPENSED
                    ),
                    quantity_change=-allocation["quantity"],
                    performed_by=performed_by,
                )

                movements.append(
                    (allocation, movement)
                )

            subtotal = Decimal("0.00")
            bill_lines = []

            for allocation, movement in movements:

                batch = allocation["batch"]

                rate = batch.selling_price_per_unit
                mrp = batch.mrp_per_unit

                line_amount = (
                    rate * allocation["quantity"]
                )

                subtotal += line_amount

                bill_lines.append(
                    {
                        "allocation": allocation,
                        "movement": movement,
                        "rate": rate,
                        "mrp": mrp,
                        "line_amount": line_amount,
                    }
                )

            bill_number = (
                f"MB-{prescription.id}-"
                f"{uuid.uuid4().hex[:8].upper()}"
            )

            bill = MedicineBill.objects.create(
                bill_number=bill_number,
                prescription=prescription,
                payment=payment,
                subtotal=subtotal,
                discount_amount=Decimal("0.00"),
                tax_amount=Decimal("0.00"),
                total_amount=subtotal,
                dispensed_by=performed_by,
            )

            for line in bill_lines:

                allocation = line["allocation"]

                MedicineBillItem.objects.create(
                    bill=bill,
                    prescription_item=allocation["item"],
                    inventory_batch=allocation["batch"],
                    stock_movement=line["movement"],
                    quantity=allocation["quantity"],
                    rate=line["rate"],
                    mrp=line["mrp"],
                    discount_amount=Decimal("0.00"),
                    gst_rate=Decimal("0.00"),
                    cgst_amount=Decimal("0.00"),
                    sgst_amount=Decimal("0.00"),
                    net_amount=line["line_amount"],
                )

            # Check whether all prescribed quantities have
            # now been dispensed.

            still_remaining = False

            for item in items:

                dispensed = (
                    StockMovement.objects.filter(
                        prescription_item=item,
                        movement_type=(
                            StockMovement.MovementType.DISPENSED
                        ),
                    )
                    .aggregate(
                        total=Sum("quantity_change")
                    )["total"] or 0
                )

                if abs(dispensed) < item.quantity:
                    still_remaining = True
                    break

            if not still_remaining:

                prescription.status = (
                    Prescription.Status.DISPENSED
                )

                prescription.save(
                    update_fields=["status"]
                )

            (
                _,
                _,
                current_shortages,
                _,
                remaining_value,
            ) = _prescription_stock_allocations(
                prescription
            )

            # Cumulative dispensing summary for every
            # prescribed medicine.

            dispensing_summary = []

            for item in items:

                total_dispensed = abs(
                    StockMovement.objects.filter(
                        prescription_item=item,
                        movement_type=(
                            StockMovement.MovementType.DISPENSED
                        ),
                    ).aggregate(
                        total=Sum("quantity_change")
                    )["total"] or 0
                )

                dispensing_summary.append(
                    {
                        "prescription_item_id": item.id,
                        "medicine": item.medicine.name,
                        "dosage": item.dosage,
                        "frequency": item.frequency,
                        "duration_days": item.duration_days,
                        "instructions": item.instructions,
                        "prescribed_quantity": item.quantity,
                        "total_dispensed": total_dispensed,
                        "remaining_quantity": max(
                            0,
                            item.quantity - total_dispensed
                        ),
                    }
                )

        return Response(
            {
                "message": (
                    "Partial dispensing completed. "
                    "Collect the remaining amount and dispense again."
                    if still_remaining
                    else "Prescription fully dispensed."
                ),

                "prescription_id": prescription.id,
                "prescription_status": prescription.status,

                "bill_number": bill.bill_number,
                "bill_id": bill.id,

                "subtotal": str(bill.subtotal),
                "total_amount": str(bill.total_amount),

                "paid_balance_before_dispensing": str(paid_balance),

                "unused_paid_balance": str(
                    max(
                        Decimal("0.00"),
                        paid_balance - bill.total_amount
                    )
                ),

                "remaining_prescription_value": str(
                    remaining_value
                ),

                "dispensed_by": performed_by.get_username(),

                "dispensed_items": [
                    {
                        "medicine": line["allocation"]["item"].medicine.name,
                        "batch_number": line["allocation"]["batch"].batch_number,
                        "expiry_date": str(
                            line["allocation"]["batch"].expiry_date
                        ),
                        "quantity": line["allocation"]["quantity"],
                        "rate": str(line["rate"]),
                        "mrp": str(line["mrp"]),
                        "amount": str(line["line_amount"]),
                    }
                    for line in bill_lines
                ],

                # NEW: Cumulative quantity given for each medicine.
                "dispensing_summary": dispensing_summary,

                "shortages": current_shortages,
            },
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------
# MEDICINE BILL DETAILS
# ---------------------------------------------------------

class MedicineBillDetailView(APIView):

    permission_classes = [IsPharmacist]

    def get(self, request, bill_id):

        bill = get_object_or_404(
            MedicineBill.objects.select_related(
                "prescription",
                "dispensed_by",
            ).prefetch_related(
                "items__prescription_item__medicine",
                "items__inventory_batch",
            ),
            pk=bill_id,
        )

        serializer = MedicineBillDetailSerializer(bill)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )
