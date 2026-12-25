# from django.shortcuts import render

# # Create your views here.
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
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework import generics
from doctor.models import Prescription
from .serializers import PatientPrescriptionSerializer
from rest_framework.exceptions import ValidationError
from django.db.models import Q
import uuid
from decimal import Decimal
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

        # The JWT-authenticated pharmacist is recorded as the actor.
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
                # Do not silently change existing batch details.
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

class MedicinePaymentViewSet(viewsets.ModelViewSet):
    permission_classes = [IsPharmacist]
    queryset = MedicinePayment.objects.all()
    serializer_class = MedicinePaymentSerializer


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
                Q(consultation__appointment__patient__first_name__icontains=patient_name)
                | Q(consultation__appointment__patient__last_name__icontains=patient_name)
            )

        if phone_number:
            queryset = queryset.filter(
                consultation__appointment__patient__phone_number__icontains=phone_number
            )

        if prescription_id:
            queryset = queryset.filter(id=prescription_id)

        if consultation_id:
            queryset = queryset.filter(consultation_id=consultation_id)

        return queryset


class DispensePrescriptionView(APIView):
    permission_classes = [IsPharmacist]

    def post(self, request):
        prescription_id = request.data.get("prescription_id")

        if not prescription_id:
            return Response(
                {"error": "Please provide a prescription_id."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # The JWT-authenticated pharmacist is recorded as the actor.
        performed_by = request.user

        with transaction.atomic():

            prescription = get_object_or_404(
                Prescription.objects.select_for_update(),
                pk=prescription_id,
            )

            if prescription.status != Prescription.Status.ACTIVE:
                return Response(
                    {"error": "Only active prescriptions can be dispensed."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Preserve the existing payment requirement.
            try:
                payment = prescription.medicine_payment
            except MedicinePayment.DoesNotExist:
                return Response(
                    {"error": "No payment record exists for this prescription."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if payment.payment_status != MedicinePayment.PaymentStatus.SUCCESSFUL:
                return Response(
                    {"error": "Payment must be successful before dispensing."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            items = list(
                PrescriptionItem.objects.filter(
                    prescription=prescription
                ).select_related("medicine")
            )

            if not items:
                return Response(
                    {"error": "This prescription has no medicines."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            allocations = []
            shortages = []
            all_quantities_fulfilled = True

            # Calculate outstanding quantities and allocate available stock.
            for item in items:

                already_dispensed = (
                    StockMovement.objects.filter(
                        prescription_item=item,
                        movement_type=StockMovement.MovementType.DISPENSED,
                    ).aggregate(total=Sum("quantity_change"))["total"]
                    or 0
                )

                already_dispensed = abs(already_dispensed)
                remaining_required = max(
                    0, item.quantity - already_dispensed
                )

                if remaining_required == 0:
                    continue

                remaining = remaining_required

                batches = list(
                    InventoryBatch.objects.select_for_update()
                    .filter(
                        medicine=item.medicine,
                        expiry_date__gte=timezone.localdate(),
                    )
                    .order_by("expiry_date", "id")
                )

                available_total = 0

                for batch in batches:
                    available = (
                        batch.stock_movements.aggregate(
                            total=Sum("quantity_change")
                        )["total"] or 0
                    )

                    if available <= 0:
                        continue

                    available_total += available

                    quantity_to_dispense = min(available, remaining)

                    allocations.append({
                        "item": item,
                        "batch": batch,
                        "quantity": quantity_to_dispense,
                    })

                    remaining -= quantity_to_dispense

                    if remaining == 0:
                        break

                if remaining > 0:
                    all_quantities_fulfilled = False

                    shortages.append({
                        "medicine": item.medicine.name,
                        "prescribed_quantity": item.quantity,
                        "already_dispensed": already_dispensed,
                        "dispensed_this_time": (
                            remaining_required - remaining
                        ),
                        "available_quantity": available_total,
                        "remaining_quantity": remaining,
                    })

            # Nothing can be dispensed: do not create an empty bill.
            if not allocations:
                return Response(
                    {
                        "error": "No additional quantities are available to dispense.",
                        "shortages": shortages,
                        "doctor_review_required": bool(shortages),
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            # Record actual dispensing movements.
            movements = []

            for allocation in allocations:
                movement = StockMovement.objects.create(
                    inventory_batch=allocation["batch"],
                    prescription_item=allocation["item"],
                    movement_type=StockMovement.MovementType.DISPENSED,
                    quantity_change=-allocation["quantity"],
                    performed_by=performed_by,
                )

                movements.append((allocation, movement))

            # Calculate this bill from quantities dispensed NOW.
            subtotal = Decimal("0.00")
            bill_lines = []

            for allocation, movement in movements:
                batch = allocation["batch"]
                quantity = allocation["quantity"]

                rate = batch.selling_price_per_unit
                mrp = batch.mrp_per_unit
                line_amount = rate * quantity

                subtotal += line_amount

                bill_lines.append({
                    "allocation": allocation,
                    "movement": movement,
                    "rate": rate,
                    "mrp": mrp,
                    "line_amount": line_amount,
                })

            # A unique bill number for each dispensing transaction.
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

            # One bill line per actual stock movement.
            for line in bill_lines:
                allocation = line["allocation"]
                batch = allocation["batch"]

                MedicineBillItem.objects.create(
                    bill=bill,
                    prescription_item=allocation["item"],
                    inventory_batch=batch,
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

            # Keep ACTIVE while any prescribed quantity remains.
            if all_quantities_fulfilled:
                prescription.status = Prescription.Status.DISPENSED
                prescription.save(update_fields=["status"])

        return Response(
            {
                "message": (
                    "Prescription fully dispensed."
                    if all_quantities_fulfilled
                    else "Partial dispensing completed."
                ),
                "prescription_id": prescription.id,
                "prescription_status": prescription.status,
                "bill_number": bill.bill_number,
                "bill_id": bill.id,
                "subtotal": str(bill.subtotal),
                "total_amount": str(bill.total_amount),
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
                "shortages": shortages,
            },
            status=status.HTTP_200_OK,
        )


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
        return Response(serializer.data, status=status.HTTP_200_OK)