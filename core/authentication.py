
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer


class UnifiedLoginSerializer(TokenObtainPairSerializer):

    def validate(self, attrs):

        data = super().validate(attrs)

        if self.user.is_staff:
            role = "admin"

        else:

            role_profiles = {
                "doctor": "doctor_profile",
                "receptionist": "receptionist_profile",
                "pharmacist": "pharmacist_profile",
                "lab_technician": "labtechnician_profile",
            }

            matched_roles = [
                role
                for role, profile in role_profiles.items()
                if hasattr(self.user, profile)
            ]

            if len(matched_roles) != 1:
                raise AuthenticationFailed(
                    "Account does not have a valid CMS role."
                )

            role = matched_roles[0]

        data["user"] = {
            "id": self.user.id,
            "username": self.user.username,
            "first_name": self.user.first_name,
            "last_name": self.user.last_name,
            "role": role,
        }

        return data
