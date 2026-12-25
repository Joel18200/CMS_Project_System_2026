
from rest_framework_simplejwt.views import TokenObtainPairView

from .authentication import UnifiedLoginSerializer


class UnifiedLoginView(TokenObtainPairView):
    serializer_class = UnifiedLoginSerializer
