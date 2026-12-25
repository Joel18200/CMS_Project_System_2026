from rest_framework.permissions import BasePermission
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer


class IsLabTechnician(BasePermission):
    message = "Only authorized Lab Technicians can access this endpoint."

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        return hasattr(user, "labtechnician_profile")


class LabTechnicianTokenObtainPairSerializer(TokenObtainPairSerializer):
    def validate(self, attrs):
        data = super().validate(attrs)

        if not hasattr(self.user, "labtechnician_profile"):
            raise AuthenticationFailed(
                "Access denied. Lab Technician account required."
            )

        return data