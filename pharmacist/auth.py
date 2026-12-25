
from rest_framework.permissions import BasePermission
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .models import PharmacistProfile


class IsPharmacist(BasePermission):
    message = "Only authorized Pharmacists can access this endpoint."

    def has_permission(self, request, view):
        user = request.user

        if not user or not user.is_authenticated:
            return False

        return PharmacistProfile.objects.filter(user=user).exists()


class PharmacistTokenObtainPairSerializer(TokenObtainPairSerializer):

    def validate(self, attrs):
        data = super().validate(attrs)

        if not PharmacistProfile.objects.filter(user=self.user).exists():
            raise AuthenticationFailed(
                "Access denied. Pharmacist account required."
            )

        return data
