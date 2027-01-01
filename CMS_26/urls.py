from django.contrib import admin
from django.urls import path, include

from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
)

urlpatterns = [
    path("admin/", admin.site.urls),

    # JWT Authentication
    path("api/token/", TokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("api/token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path('api/auth/', include('core.urls')),
    # Application APIs
    path("api/receptionist/", include("receptionist.urls")),
    path("api/lab/", include("labtechnician.urls")),
    path("api/doctor/", include("doctor.urls")),
    path("api/pharmacist/", include("pharmacist.urls")),
    path("api/admin/", include("adminpanel.urls")),
]