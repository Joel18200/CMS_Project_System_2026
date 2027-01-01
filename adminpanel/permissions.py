
from rest_framework.permissions import BasePermission


class IsAdminUser(BasePermission):
    """
    Allows access to active authenticated CMS Admin accounts.

    The CMS identifies Admin accounts using Django's is_staff flag.
    This matches the unified login serializer.
    """

    message = "Only active CMS Admin users can access this resource."

    def has_permission(self, request, view):
        user = request.user

        return bool(
            user
            and user.is_authenticated
            and user.is_active
            and user.is_staff
        )
