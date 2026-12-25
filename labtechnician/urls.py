
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()

router.register(
    "profiles",
    views.LabTechnicianProfileViewSet,
    basename="labtechnicianprofile",
)

router.register(
    "tests",
    views.LabTestViewSet,
    basename="labtest",
)

router.register(
    "orders",
    views.LabOrderViewSet,
    basename="laborder",
)

router.register(
    "results",
    views.LabResultViewSet,
    basename="labresult",
)

urlpatterns = [
    path("login/", views.LabTechnicianLoginView.as_view(), name="labtechnician-login"),
    path("", include(router.urls)),

    path(
        "today-orders/",
        views.today_lab_orders,
        name="today_lab_orders",
    ),

    path(
        "orders/<int:order_id>/start/",
        views.start_lab_order,
        name="start_lab_order",
    ),

    path(
        "orders/<int:order_id>/record-result/",
        views.record_lab_result,
        name="record_lab_result",
    ),

    path(
        "orders/<int:order_id>/release/",
        views.release_lab_result,
        name="release_lab_result",
    ),

    path(
        "released-results/",
        views.released_lab_results,
        name="released_lab_results",
    ),
    
]
