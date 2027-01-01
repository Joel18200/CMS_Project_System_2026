
from django.conf import settings
from django.db import models


class AuditLog(models.Model):

    ACTION_CHOICES = [
        ("STAFF_CREATED", "Staff Created"),
        ("STAFF_UPDATED", "Staff Updated"),
        ("STAFF_ACTIVATED", "Staff Activated"),
        ("STAFF_DEACTIVATED", "Staff Deactivated"),
        ("PASSWORD_RESET", "Password Reset"),
    ]

    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="admin_audit_actions",
    )

    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="admin_audit_targets",
    )

    action = models.CharField(
        max_length=50,
        choices=ACTION_CHOICES,
    )

    description = models.TextField()

    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-timestamp"]

    def __str__(self):
        actor = (
            self.performed_by.username
            if self.performed_by
            else "Deleted user"
        )

        return f"{self.action} by {actor} at {self.timestamp}"
