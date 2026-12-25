
from rest_framework import viewsets
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from django.utils import timezone
from .models import LabTechnicianProfile
from receptionist.models import LabBill, LabBillItem, LabPayment
from rest_framework_simplejwt.views import TokenObtainPairView
from .auth import IsLabTechnician, LabTechnicianTokenObtainPairSerializer

from .models import (
    LabTechnicianProfile,
    LabTest,
    LabOrder,
    LabResult,
)

from .serializers import (
    LabTechnicianProfileSerializer,
    LabTestSerializer,
    LabOrderSerializer,
    LabResultSerializer,
)


class LabTechnicianLoginView(TokenObtainPairView):
    serializer_class = LabTechnicianTokenObtainPairSerializer


class LabTechnicianProfileViewSet(viewsets.ModelViewSet):
    permission_classes = [IsLabTechnician]
    queryset = LabTechnicianProfile.objects.all()
    serializer_class = LabTechnicianProfileSerializer


class LabTestViewSet(viewsets.ModelViewSet):
    permission_classes = [IsLabTechnician]
    queryset = LabTest.objects.all()
    serializer_class = LabTestSerializer

class LabOrderViewSet(viewsets.ModelViewSet):
    permission_classes = [IsLabTechnician]
    serializer_class = LabOrderSerializer

    queryset = (
        LabOrder.objects
        .select_related(
            "consultation",
            "consultation__appointment",
            "lab_test",
        )
        .order_by("-ordered_at")
    )

    def get_queryset(self):
        queryset = super().get_queryset()

        status_filter = self.request.query_params.get("status")

        if status_filter:
            queryset = queryset.filter(status=status_filter)

        return queryset


class LabResultViewSet(viewsets.ModelViewSet):
    permission_classes = [IsLabTechnician]
    queryset = LabResult.objects.all()
    serializer_class = LabResultSerializer


@api_view(["GET"])
@permission_classes([IsLabTechnician])
def today_lab_orders(request):
    today = timezone.localdate()

    orders = (
        LabOrder.objects
        .filter(ordered_at__date=today)
        .select_related("lab_test")
        .order_by("ordered_at", "id")
    )

    data = []

    for order in orders:
        data.append({
            "order_id": order.id,
            "test_name": order.lab_test.name,
            "price": str(order.lab_test.price),
            "status": order.status,
            "ordered_at": order.ordered_at,
        })

    return Response({
        "date": str(today),
        "total_orders": len(data),
        "orders": data,
    })
@api_view(["POST"])
@permission_classes([IsLabTechnician])
def start_lab_order(request, order_id):
    try:
        order = LabOrder.objects.get(id=order_id)
    except LabOrder.DoesNotExist:
        return Response(
            {"error": "Lab order not found."},
            status=404
        )

    if order.status != LabOrder.Status.ORDERED:
        return Response(
            {"error": "Only ordered tests can be started."},
            status=400
        )

    payment_completed = LabBillItem.objects.filter(
        lab_order=order,
        bill__status=LabBill.Status.PAID,
        bill__payment__payment_status=LabPayment.PaymentStatus.SUCCESSFUL,
    ).exists()

    if not payment_completed:
        return Response(
            {"error": "Laboratory payment is required before starting this test."},
            status=400
        )

    order.status = LabOrder.Status.IN_PROGRESS
    order.save(update_fields=["status"])

    return Response({"message": "Lab order started successfully."})



@api_view(["POST"])
@permission_classes([IsLabTechnician])
def record_lab_result(request, order_id):
    try:
        order = LabOrder.objects.get(id=order_id)
    except LabOrder.DoesNotExist:
        return Response(
            {"error": "Lab order not found."},
            status=404
        )

    if order.status != LabOrder.Status.IN_PROGRESS:
        return Response(
            {"error": "Only orders in progress can have results recorded."},
            status=400
        )

    if LabResult.objects.filter(lab_order=order).exists():
        return Response(
            {"error": "A result already exists for this order."},
            status=400
        )

    technician_user = request.user

    serializer = LabResultSerializer(data=request.data)

    if serializer.is_valid():
        serializer.save(
            lab_order=order,
            recorded_by=technician_user,
            result_status=LabResult.ResultStatus.DRAFT,
        )

        return Response(serializer.data, status=201)

    return Response(serializer.errors, status=400)


@api_view(["POST"])
@permission_classes([IsLabTechnician])
def release_lab_result(request, order_id):
    try:
        result = LabResult.objects.select_related("lab_order").get(
            lab_order_id=order_id
        )
    except LabResult.DoesNotExist:
        return Response(
            {"error": "Lab result not found."},
            status=404
        )

    if result.result_status != LabResult.ResultStatus.DRAFT:
        return Response(
            {"error": "Only draft results can be released."},
            status=400
        )

    result.result_status = LabResult.ResultStatus.RELEASED
    result.released_at = timezone.now()
    result.save(update_fields=["result_status", "released_at"])

    result.lab_order.status = LabOrder.Status.COMPLETED
    result.lab_order.save(update_fields=["status"])

    return Response({
        "message": "Lab result released successfully.",
        "result": LabResultSerializer(result).data,
    })


@api_view(["GET"])
@permission_classes([IsLabTechnician])
def released_lab_results(request):
    results = (
        LabResult.objects
        .filter(result_status=LabResult.ResultStatus.RELEASED)
        .select_related("lab_order", "lab_order__lab_test")
        .order_by("-released_at")
    )

    serializer = LabResultSerializer(results, many=True)

    return Response(serializer.data)
