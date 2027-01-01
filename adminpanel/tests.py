
from django.contrib.auth.models import User
from django.urls import reverse

from rest_framework.test import APITestCase
from rest_framework import status

from doctor.models import DoctorProfile
from receptionist.models import ReceptionistProfile
from pharmacist.models import PharmacistProfile
from labtechnician.models import LabTechnicianProfile

from .models import AuditLog


class AdminPanelAPITests(APITestCase):

    def setUp(self):

        self.admin = User.objects.create_user(
            username="cms_admin_test",
            password="StrongAdminPass@987",
            is_staff=True,
            is_superuser=True,
        )

        self.receptionist_user = User.objects.create_user(
            username="receptionist_test",
            password="StrongReceptionistPass@987",
            first_name="Test",
            last_name="Receptionist",
            email="receptionist_test@example.com",
        )

        ReceptionistProfile.objects.create(
            user=self.receptionist_user
        )

        self.staff_url = reverse(
            "admin-staff-list-create"
        )

        self.dashboard_url = reverse(
            "admin-dashboard"
        )

        self.audit_url = reverse(
            "admin-audit-logs"
        )

        self.client.force_authenticate(
            user=self.admin
        )

    def test_admin_can_list_staff(self):

        response = self.client.get(self.staff_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(
            len(response.data),
            1,
        )

    def test_non_admin_cannot_access_admin_api(self):

        self.client.force_authenticate(
            user=self.receptionist_user
        )

        response = self.client.get(self.staff_url)

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_admin_can_create_receptionist(self):

        data = {
            "username": "new_receptionist",
            "password": "UniqueReceptionistPass@987",
            "first_name": "New",
            "last_name": "Receptionist",
            "email": "new_receptionist@example.com",
            "role": "receptionist",
        }

        response = self.client.post(
            self.staff_url,
            data,
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_201_CREATED,
        )

        created_user = User.objects.get(
            username="new_receptionist"
        )

        self.assertTrue(
            ReceptionistProfile.objects.filter(
                user=created_user
            ).exists()
        )

        self.assertTrue(
            AuditLog.objects.filter(
                target_user=created_user,
                action="STAFF_CREATED",
            ).exists()
        )

    def test_admin_can_update_staff(self):

        url = reverse(
            "admin-staff-update",
            kwargs={"pk": self.receptionist_user.pk},
        )

        response = self.client.patch(
            url,
            {
                "first_name": "Updated",
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.receptionist_user.refresh_from_db()

        self.assertEqual(
            self.receptionist_user.first_name,
            "Updated",
        )

        self.assertTrue(
            AuditLog.objects.filter(
                target_user=self.receptionist_user,
                action="STAFF_UPDATED",
            ).exists()
        )

    def test_admin_can_deactivate_staff(self):

        url = reverse(
            "admin-staff-update",
            kwargs={"pk": self.receptionist_user.pk},
        )

        response = self.client.patch(
            url,
            {
                "is_active": False,
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.receptionist_user.refresh_from_db()

        self.assertFalse(
            self.receptionist_user.is_active
        )

        self.assertTrue(
            AuditLog.objects.filter(
                target_user=self.receptionist_user,
                action="STAFF_DEACTIVATED",
            ).exists()
        )

    def test_admin_can_reset_staff_password(self):

        url = reverse(
            "admin-staff-reset-password",
            kwargs={"pk": self.receptionist_user.pk},
        )

        response = self.client.patch(
            url,
            {
                "new_password": "NewUniquePassword@987",
            },
            format="json",
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.receptionist_user.refresh_from_db()

        self.assertTrue(
            self.receptionist_user.check_password(
                "NewUniquePassword@987"
            )
        )

        self.assertTrue(
            AuditLog.objects.filter(
                target_user=self.receptionist_user,
                action="PASSWORD_RESET",
            ).exists()
        )

    def test_admin_dashboard_returns_counts(self):

        response = self.client.get(
            self.dashboard_url
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(
            response.data["total_staff"],
            1,
        )

        self.assertEqual(
            response.data["total_receptionists"],
            1,
        )

        self.assertEqual(
            response.data["active_staff"],
            1,
        )

    def test_audit_logs_are_readable(self):

        AuditLog.objects.create(
            performed_by=self.admin,
            target_user=self.receptionist_user,
            action="STAFF_CREATED",
            description="Test audit event",
        )

        response = self.client.get(
            self.audit_url
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_200_OK,
        )

        self.assertEqual(
            len(response.data),
            1,
        )
