from rest_framework.permissions import BasePermission

class IsDoctor(BasePermission):
    message = "Only authorized Doctors can access this endpoint."

    def has_permission(self, request, view):
        user = request.user

        if not user or not user.is_authenticated:
            return False

        return hasattr(user, "doctor_profile")