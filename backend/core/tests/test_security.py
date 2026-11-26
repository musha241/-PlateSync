import os
import subprocess
import sys
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.utils import timezone
from fastapi.testclient import TestClient

import api.main as api
from core.models import Member, Month


class ProductionSettingsTests(SimpleTestCase):
    def run_settings_import(self, **updates):
        env = os.environ.copy()
        env.pop("PLATESYNC_SECRET_KEY", None)
        env.pop("RASHAM_SECRET_KEY", None)
        env.pop("ALLOWED_HOSTS", None)
        env.pop("DEBUG", None)
        env.update(updates)
        return subprocess.run(
            [sys.executable, "-c", "import config.settings"],
            cwd=os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_production_requires_secret_and_specific_hosts(self):
        unsafe_default = self.run_settings_import()
        self.assertNotEqual(unsafe_default.returncode, 0)
        self.assertIn("Set PLATESYNC_SECRET_KEY", unsafe_default.stderr)

        missing_secret = self.run_settings_import(DEBUG="false", ALLOWED_HOSTS="api.example.test")
        self.assertNotEqual(missing_secret.returncode, 0)
        self.assertIn("Set PLATESYNC_SECRET_KEY", missing_secret.stderr)

        missing_hosts = self.run_settings_import(DEBUG="false", PLATESYNC_SECRET_KEY="s" * 32)
        self.assertNotEqual(missing_hosts.returncode, 0)
        self.assertIn("Set ALLOWED_HOSTS", missing_hosts.stderr)

        wildcard_hosts = self.run_settings_import(
            DEBUG="false", PLATESYNC_SECRET_KEY="s" * 32, ALLOWED_HOSTS="*"
        )
        self.assertNotEqual(wildcard_hosts.returncode, 0)
        self.assertIn("specific hostnames", wildcard_hosts.stderr)

        valid = self.run_settings_import(
            DEBUG="false", PLATESYNC_SECRET_KEY="s" * 32, ALLOWED_HOSTS="api.example.test"
        )
        self.assertEqual(valid.returncode, 0, valid.stderr)

        legacy_secret = self.run_settings_import(
            DEBUG="false", RASHAM_SECRET_KEY="l" * 32, ALLOWED_HOSTS="api.example.test"
        )
        self.assertEqual(legacy_secret.returncode, 0, legacy_secret.stderr)


class PasswordResetSecurityTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="reset-user",
            email="reset-user@example.test",
            password="OriginalPassword123!",
        )
        self.client = TestClient(api.app)

    @override_settings(
        DEBUG=False,
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_HOST="smtp.example.test",
        DEFAULT_FROM_EMAIL="noreply@example.test",
    )
    @patch("api.main.send_mail")
    def test_production_reset_sends_credentials_without_returning_them(self, send_mail):
        response = self.client.post(
            "/api/auth/forgot", json={"email": self.user.email}
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("uid", response.json())
        self.assertNotIn("token", response.json())
        send_mail.assert_called_once()
        body = send_mail.call_args.args[1].splitlines()
        uid = body[0].removeprefix("Reset user ID: ")
        token = body[1].removeprefix("Reset code: ")

        reset_response = self.client.post(
            "/api/auth/reset",
            json={"uid": uid, "token": token, "password": "NewStrongPassword456!"},
        )
        self.assertEqual(reset_response.status_code, 200, reset_response.text)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("NewStrongPassword456!"))

    @override_settings(
        DEBUG=False,
        EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
        EMAIL_HOST="",
        DEFAULT_FROM_EMAIL="",
    )
    def test_production_reset_fails_explicitly_without_mail_configuration(self):
        for address in (self.user.email, "unknown@example.test"):
            response = self.client.post("/api/auth/forgot", json={"email": address})
            self.assertEqual(response.status_code, 503)
            self.assertNotIn("uid", response.json())
            self.assertNotIn("token", response.json())

    @override_settings(DEBUG=True)
    def test_development_reset_keeps_local_code_flow(self):
        response = self.client.post(
            "/api/auth/forgot", json={"email": self.user.email}
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("uid", response.json())
        self.assertIn("token", response.json())


class ChangePasswordTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="change-password-user",
            password="OriginalPassword123!",
        )
        self.client = TestClient(api.app)
        self.headers = {"Authorization": f"Bearer {api.token_for(self.user)}"}

    def test_change_password_requires_authentication_and_correct_old_password(self):
        payload = {
            "old_password": "OriginalPassword123!",
            "new_password": "NewStrongPassword456!",
        }
        response = self.client.post("/api/auth/change-password", json=payload)
        self.assertEqual(response.status_code, 401)

        payload["old_password"] = "IncorrectPassword123!"
        response = self.client.post(
            "/api/auth/change-password", headers=self.headers, json=payload
        )
        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("OriginalPassword123!"))

        payload["old_password"] = "OriginalPassword123!"
        payload["new_password"] = "OriginalPassword123!"
        response = self.client.post(
            "/api/auth/change-password", headers=self.headers, json=payload
        )
        self.assertEqual(response.status_code, 400)

        payload["new_password"] = "NewStrongPassword456!"
        response = self.client.post(
            "/api/auth/change-password", headers=self.headers, json=payload
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("NewStrongPassword456!"))
        self.assertFalse(self.user.check_password("OriginalPassword123!"))


class ChangeUsernameTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="username-owner",
            password="OriginalPassword123!",
        )
        User.objects.create_user(
            username="another-user",
            password="AnotherPassword123!",
        )
        self.client = TestClient(api.app)
        self.headers = {"Authorization": f"Bearer {api.token_for(self.user)}"}

    def test_change_username_requires_password_and_rejects_duplicates(self):
        response = self.client.post(
            "/api/auth/change-username",
            json={"current_password": "OriginalPassword123!", "username": "new-username"},
        )
        self.assertEqual(response.status_code, 401)

        payload = {"current_password": "wrong-password", "username": "new-username"}
        response = self.client.post(
            "/api/auth/change-username", headers=self.headers, json=payload
        )
        self.assertEqual(response.status_code, 400)

        payload["current_password"] = "OriginalPassword123!"
        payload["username"] = "ANOTHER-USER"
        response = self.client.post(
            "/api/auth/change-username", headers=self.headers, json=payload
        )
        self.assertEqual(response.status_code, 409)

        payload["username"] = "  new-username  "
        response = self.client.post(
            "/api/auth/change-username", headers=self.headers, json=payload
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["username"], "new-username")
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "new-username")


class DeactivatedManagerTests(TransactionTestCase):
    def setUp(self):
        self.client = TestClient(api.app)
        self.manager_user = User.objects.create_user(
            username="inactive-manager",
            password="ManagerPassword123!",
        )
        self.manager_member = Member.objects.create(
            user=self.manager_user,
            name="Inactive Manager",
        )
        self.admin = User.objects.create_superuser(
            username="security-admin",
            email="security-admin@example.test",
            password="AdminPassword123!",
        )
        today = timezone.localdate()
        self.day = today.isoformat()
        self.month = Month.objects.create(
            year=today.year,
            month=today.month,
            manager=self.manager_member,
        )
        self.manager_headers = {
            "Authorization": f"Bearer {api.token_for(self.manager_user)}"
        }
        self.admin_headers = {"Authorization": f"Bearer {api.token_for(self.admin)}"}

    def test_inactive_manager_cannot_write_and_removal_clears_assignment(self):
        self.manager_member.is_active = False
        self.manager_member.save(update_fields=["is_active"])
        response = self.client.put(
            f"/api/meals/{self.day}",
            headers=self.manager_headers,
            json={"entries": []},
        )
        self.assertEqual(response.status_code, 403, response.text)

        self.manager_member.is_active = True
        self.manager_member.save(update_fields=["is_active"])
        response = self.client.delete(
            f"/api/members/{self.manager_member.id}",
            headers=self.admin_headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.month.refresh_from_db()
        self.assertIsNone(self.month.manager_id)

        response = self.client.put(
            f"/api/meals/{self.day}",
            headers=self.manager_headers,
            json={"entries": []},
        )
        self.assertEqual(response.status_code, 403, response.text)
