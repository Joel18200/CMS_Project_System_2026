
from rest_framework import viewsets
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from django.utils import timezone

from .models import (
    LabTechnicianProfile,
    LabTest,
    LabOrder,
    LabResult,
)

from receptionist.models import LabBill, LabBillItem, LabPayment

from rest_framework_simplejwt.views import TokenObtainPairView

from .auth import (
    IsLabTechnician,
    LabTechnicianTokenObtainPairSerializer,
)

from .serializers import (
    LabTechnicianProfileSerializer,
    LabTestSerializer,
    LabOrderSerializer,
    LabResultSerializer,
)

from adminpanel.views import create_audit_log


class LabTechnicianLoginView(TokenObtainPairView):
    serializer_class = LabTechnicianTokenObtainPairSerializer


class LabTechnicianProfileViewSet(viewsets.ModelViewSet):
    permission_classes = [IsLabTechnician]
    queryset = LabTechnicianProfile.objects.all()
    serializer_class = LabTechnicianProfileSerializer

    def perform_update(self, serializer):
        profile = serializer.save()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="LAB_TECHNICIAN_PROFILE_UPDATED",
            description=(
                f"{self.request.user.username} updated "
                f"lab technician profile ID {profile.id}."
            ),
        )


class LabTestViewSet(viewsets.ModelViewSet):
    permission_classes = [IsLabTechnician]
    queryset = LabTest.objects.all()
    serializer_class = LabTestSerializer

    def perform_create(self, serializer):
        lab_test = serializer.save()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="LAB_TEST_CREATED",
            description=(
                f"{self.request.user.username} created lab test "
                f"'{lab_test.name}' (ID {lab_test.id})."
            ),
        )

    def perform_update(self, serializer):
        lab_test = serializer.save()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="LAB_TEST_UPDATED",
            description=(
                f"{self.request.user.username} updated lab test "
                f"'{lab_test.name}' (ID {lab_test.id})."
            ),
        )

    def perform_destroy(self, instance):
        test_id = instance.id
        test_name = instance.name
        instance.delete()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="LAB_TEST_DELETED",
            description=(
                f"{self.request.user.username} deleted lab test "
                f"'{test_name}' (ID {test_id})."
            ),
        )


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

    def perform_update(self, serializer):
        order = serializer.save()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="LAB_ORDER_UPDATED",
            description=(
                f"{self.request.user.username} updated lab order "
                f"ID {order.id}."
            ),
        )


class LabResultViewSet(viewsets.ModelViewSet):
    permission_classes = [IsLabTechnician]
    queryset = LabResult.objects.all()
    serializer_class = LabResultSerializer

    def perform_create(self, serializer):
        result = serializer.save()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="LAB_RESULT_CREATED",
            description=(
                f"{self.request.user.username} created lab result "
                f"ID {result.id}."
            ),
        )

    def perform_update(self, serializer):
        result = serializer.save()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="LAB_RESULT_UPDATED",
            description=(
                f"{self.request.user.username} updated lab result "
                f"ID {result.id}."
            ),
        )

    def perform_destroy(self, instance):
        result_id = instance.id
        instance.delete()

        create_audit_log(
            performed_by=self.request.user,
            target_user=None,
            action="LAB_RESULT_DELETED",
            description=(
                f"{self.request.user.username} deleted lab result "
                f"ID {result_id}."
            ),
        )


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

    create_audit_log(
        performed_by=request.user,
        target_user=None,
        action="LAB_ORDER_STARTED",
        description=(
            f"{request.user.username} started lab order "
            f"ID {order.id} for {order.lab_test.name}."
        ),
    )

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
        result = serializer.save(
            lab_order=order,
            recorded_by=technician_user,
            result_status=LabResult.ResultStatus.DRAFT,
        )

        create_audit_log(
            performed_by=request.user,
            target_user=None,
            action="LAB_RESULT_RECORDED",
            description=(
                f"{request.user.username} recorded lab result "
                f"ID {result.id} for order ID {order.id}."
            ),
        )

        return Response(
            LabResultSerializer(result).data,
            status=201
        )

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

    create_audit_log(
        performed_by=request.user,
        target_user=None,
        action="LAB_RESULT_RELEASED",
        description=(
            f"{request.user.username} released lab result "
            f"ID {result.id} for order ID {order_id}."
        ),
    )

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
