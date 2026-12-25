from doctor.models import Prescription, PrescriptionItem
from rest_framework import serializers
from .models import (
    PharmacistProfile,
    MedicineCategory,
    Medicine,
    Supplier,
    InventoryBatch,
    StockMovement,
    MedicinePayment,
    MedicineBill, 
    MedicineBillItem
)


class PharmacistProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = PharmacistProfile
        fields = "__all__"


class MedicineCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = MedicineCategory
        fields = "__all__"


class MedicineSerializer(serializers.ModelSerializer):
    class Meta:
        model = Medicine
        fields = "__all__"


class SupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        fields = "__all__"


class InventoryBatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = InventoryBatch
        fields = "__all__"


class StockMovementSerializer(serializers.ModelSerializer):
    class Meta:
        model = StockMovement
        fields = "__all__"


class StockReceiptSerializer(serializers.Serializer):
    medicine_id = serializers.IntegerField()
    supplier_id = serializers.IntegerField()
    batch_number = serializers.CharField(max_length=100)
    expiry_date = serializers.DateField()
    quantity = serializers.IntegerField(min_value=1)
    purchase_price_per_unit = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=0,
    )
    selling_price_per_unit = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=0,
    )
    mrp_per_unit = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=0,
    )

    def validate_medicine_id(self, value):
        if not Medicine.objects.filter(id=value, is_active=True).exists():
            raise serializers.ValidationError(
                "Medicine does not exist or is inactive."
            )
        return value

    def validate_supplier_id(self, value):
        if not Supplier.objects.filter(id=value).exists():
            raise serializers.ValidationError(
                "Supplier does not exist."
            )
        return value

    def validate(self, attrs):
        if attrs["selling_price_per_unit"] > attrs["mrp_per_unit"]:
            raise serializers.ValidationError({
                "selling_price_per_unit":
                    "Selling price cannot exceed MRP."
            })

        return attrs


class MedicinePaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = MedicinePayment
        fields = "__all__"

class PrescriptionItemSerializer(serializers.ModelSerializer):
    medicine = MedicineSerializer(read_only=True)

    class Meta:
        model = PrescriptionItem
        fields = [
            "id",
            "medicine",
            "dosage",
            "frequency",
            "duration_days",
            "quantity",
            "instructions",
        ]


class PatientPrescriptionSerializer(serializers.ModelSerializer):
    items = PrescriptionItemSerializer(many=True, read_only=True)

    patient_number = serializers.CharField(
        source="consultation.appointment.patient.patient_number",
        read_only=True,
    )

    patient_name = serializers.SerializerMethodField()

    class Meta:
        model = Prescription
        fields = [
            "id",
            "patient_number",
            "patient_name",
            "prescribed_at",
            "instructions",
            "status",
            "items",
        ]

    def get_patient_name(self, obj):
        patient = obj.consultation.appointment.patient
        return f"{patient.first_name} {patient.last_name}".strip()


class MedicineBillItemDetailSerializer(serializers.ModelSerializer):
    medicine_name = serializers.CharField(
        source="prescription_item.medicine.name",
        read_only=True,
    )
    batch_number = serializers.CharField(
        source="inventory_batch.batch_number",
        read_only=True,
    )
    expiry_date = serializers.DateField(
        source="inventory_batch.expiry_date",
        read_only=True,
    )

    class Meta:
        model = MedicineBillItem
        fields = [
            "id",
            "medicine_name",
            "batch_number",
            "expiry_date",
            "quantity",
            "rate",
            "mrp",
            "discount_amount",
            "net_amount",
        ]


class MedicineBillDetailSerializer(serializers.ModelSerializer):
    items = MedicineBillItemDetailSerializer(many=True, read_only=True)
    dispensed_by_name = serializers.CharField(
        source="dispensed_by.username",
        read_only=True,
    )

    class Meta:
        model = MedicineBill
        fields = [
            "id",
            "bill_number",
            "bill_date",
            "prescription",
            "subtotal",
            "discount_amount",
            "tax_amount",
            "total_amount",
            "dispensed_by_name",
            "items",
        ]