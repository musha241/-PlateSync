import base64
import datetime as dt
import io
import os
import subprocess
import sys
from unittest.mock import patch

from PIL import Image
from django.contrib.auth.models import User
from django.db import connection
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from fastapi.testclient import TestClient

import api.main as api
from core.models import (
    AccountProfile,
    AuditLog,
    DailyMenu,
    Deposit,
    MealPlan,
    MealRecord,
    Member,
    Month,
    Shopping,
    ShoppingItem,
)


class ProductionSettingsTests(SimpleTestCase):
    def run_settings_import(self, **updates):
        env = os.environ.copy()
        env.pop("PLATESYNC_SECRET_KEY", None)
        env.pop("RASHAM_SECRET_KEY", None)
        env.pop("ALLOWED_HOSTS", None)
        env.pop("DATABASE_URL", None)
        env.pop("DEBUG", None)
        env.update(updates)
        return subprocess.run(
            [
                sys.executable,
                "-c",
                "import config.settings as settings; "
                "print(settings.DATABASES['default']['ENGINE']); "
                "print(settings.DATABASES['default'].get('OPTIONS', {}).get('sslmode', '')); "
                "print(settings.DISABLE_SERVER_SIDE_CURSORS); "
                "print(settings.DATABASES['default'].get('OPTIONS', {}).get('prepare_threshold', 'not-set')); "
                "print(settings.DATABASES['default'].get('CONN_MAX_AGE')); "
                "print(settings.DATABASES['default'].get('CONN_HEALTH_CHECKS'))",
            ],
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
            DEBUG="false",
            PLATESYNC_SECRET_KEY="s" * 32,
            ALLOWED_HOSTS="api.example.test",
            DATABASE_URL="postgresql://test:test@db.example.test/platesync",
        )
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertEqual(valid.stdout.splitlines()[0], "django.db.backends.postgresql")

        legacy_secret = self.run_settings_import(
            DEBUG="false",
            RASHAM_SECRET_KEY="l" * 32,
            ALLOWED_HOSTS="api.example.test",
            DATABASE_URL="postgresql://test:test@db.example.test/platesync",
        )
        self.assertEqual(legacy_secret.returncode, 0, legacy_secret.stderr)
        self.assertEqual(legacy_secret.stdout.splitlines()[0], "django.db.backends.postgresql")

    def test_production_requires_database_url(self):
        result = self.run_settings_import(
            DEBUG="false",
            PLATESYNC_SECRET_KEY="s" * 32,
            ALLOWED_HOSTS="api.example.test",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Set DATABASE_URL to Supabase PostgreSQL", result.stderr)

    def test_development_defaults_to_sqlite(self):
        result = self.run_settings_import(DEBUG="true")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[0], "django.db.backends.sqlite3")

    def test_database_url_selects_postgresql_and_defaults_to_ssl(self):
        result = self.run_settings_import(
            DEBUG="true",
            DATABASE_URL="postgresql://test:secret@db.example.test:6543/platesync",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            ["django.db.backends.postgresql", "require", "True", "None", "300", "True"],
        )

        session_pooler = self.run_settings_import(
            DEBUG="true",
            DATABASE_URL="postgresql://test:secret@db.example.test:5432/platesync",
        )
        self.assertEqual(session_pooler.returncode, 0, session_pooler.stderr)
        self.assertEqual(
            session_pooler.stdout.splitlines(),
            ["django.db.backends.postgresql", "require", "False", "not-set", "300", "True"],
        )

    def test_database_url_rejects_non_postgresql_schemes(self):
        result = self.run_settings_import(DEBUG="true", DATABASE_URL="sqlite:///tmp/app.db")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DATABASE_URL must use the postgres or postgresql scheme", result.stderr)


class PerformanceOptimizationTests(TransactionTestCase):
    def test_summary_includes_historical_members(self):
        active = Member.objects.create(name="Active member")
        inactive = Member.objects.create(name="Former member", is_active=False)
        Deposit.objects.create(member=active, amount=100, date=dt.date(2026, 1, 2))
        Deposit.objects.create(member=inactive, amount=25, date=dt.date(2026, 1, 3))
        MealRecord.objects.create(member=active, date=dt.date(2026, 1, 2), count=4)
        shopping = Shopping.objects.create(date=dt.date(2026, 1, 2))
        ShoppingItem.objects.create(shopping=shopping, name="Rice", price=50)

        result = api.summary(2026, 1)

        self.assertEqual(result["total_members"], 1)
        self.assertEqual(
            [member["name"] for member in result["members"]],
            ["Active member", "Former member"],
        )
        self.assertEqual(result["total_deposit"], 125)
        self.assertEqual(result["total_market"], 50)

    def test_meal_saves_use_one_bulk_write_and_keep_last_duplicate(self):
        members = [Member.objects.create(name=f"Member {i}") for i in range(10)]
        day = dt.date(2026, 1, 5)
        entries = [
            api.Entry(member_id=member.id, count=1)
            for member in members
        ]
        entries.append(api.Entry(member_id=members[0].id, count=3))

        with CaptureQueriesContext(connection) as queries:
            api.save_entries(MealRecord, day, entries)

        writes = [
            query for query in queries
            if query["sql"].lstrip().upper().startswith(("INSERT", "UPDATE"))
        ]
        self.assertEqual(len(writes), 1)
        self.assertEqual(MealRecord.objects.filter(date=day).count(), len(members))
        self.assertEqual(
            MealRecord.objects.get(member=members[0], date=day).count,
            3,
        )

    def test_plan_saves_use_one_bulk_write(self):
        members = [Member.objects.create(name=f"Planner {i}") for i in range(10)]
        day = dt.date(2026, 1, 6)
        entries = [
            api.PlanEntry(member_id=member.id, breakfast=1, lunch=2, dinner=3)
            for member in members
        ]

        with CaptureQueriesContext(connection) as queries:
            api.save_plan_entries(day, entries)

        writes = [
            query for query in queries
            if query["sql"].lstrip().upper().startswith(("INSERT", "UPDATE"))
        ]
        self.assertEqual(len(writes), 1)
        self.assertEqual(MealPlan.objects.filter(date=day).count(), len(members))
        plan = MealPlan.objects.get(member=members[0], date=day)
        self.assertEqual((plan.breakfast, plan.lunch, plan.dinner, plan.count), (1, 2, 3, 6))

    def test_shopper_totals_are_aggregated_without_double_counting_same_shopper(self):
        first = Member.objects.create(name="First")
        second = Member.objects.create(name="Second")
        split_trip = Shopping.objects.create(
            date=dt.date(2026, 1, 1),
            shopper=first,
            second_shopper=second,
        )
        duplicate_trip = Shopping.objects.create(
            date=dt.date(2026, 1, 2),
            shopper=first,
            second_shopper=first,
        )
        ShoppingItem.objects.create(shopping=split_trip, name="Item", price=10)
        ShoppingItem.objects.create(shopping=duplicate_trip, name="Item", price=5)

        ranked = api.ranked_shoppers(dt.date(2026, 1, 3), set())

        self.assertEqual([shopper["member_id"] for shopper in ranked], [second.id, first.id])
        self.assertEqual([shopper["total_spent"] for shopper in ranked], [10, 15])

    def test_dashboard_returns_the_requested_month_summary(self):
        user = User.objects.create_user(username="dashboard-user", password="test-pass")
        Member.objects.create(name="Dashboard member")

        result = api.dashboard(year=2025, month=12, user=user)

        self.assertEqual((result["summary"]["year"], result["summary"]["month"]), (2025, 12))


class AdminAuditTests(TransactionTestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username="audit-admin",
            email="audit-admin@example.test",
            password="test-pass",
        )
        self.member = User.objects.create_user(
            username="audit-member",
            email="audit-member@example.test",
            password="test-pass",
        )
        self.client = TestClient(api.app)

    def auth_headers(self, user):
        return {"Authorization": f"Bearer {api.token_for(user)}"}

    def test_admin_can_filter_login_and_update_history(self):
        AuditLog.objects.create(
            actor=self.admin,
            actor_username=self.admin.username,
            actor_name="Audit Admin",
            category=AuditLog.CATEGORY_LOGIN,
            action="login",
            target=self.admin.username,
        )
        AuditLog.objects.create(
            actor=self.member,
            actor_username=self.member.username,
            actor_name="Audit Member",
            category=AuditLog.CATEGORY_UPDATE,
            action="update_meals",
            target="2026-01-01",
            details={"entries": 2},
        )

        login_response = self.client.get(
            "/api/admin/audit?category=login",
            headers=self.auth_headers(self.admin),
        )
        update_response = self.client.get(
            "/api/admin/audit?category=update",
            headers=self.auth_headers(self.admin),
        )

        self.assertEqual(login_response.status_code, 200)
        self.assertEqual([log["action"] for log in login_response.json()], ["login"])
        self.assertEqual(update_response.status_code, 200)
        self.assertEqual([log["action"] for log in update_response.json()], ["update_meals"])
        self.assertEqual(update_response.json()[0]["details"], {"entries": 2})

    def test_regular_user_cannot_view_audit_history(self):
        response = self.client.get(
            "/api/admin/audit",
            headers=self.auth_headers(self.member),
        )

        self.assertEqual(response.status_code, 403)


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


class ProfileNameTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="profile-owner",
            password="OriginalPassword123!",
        )
        self.member = Member.objects.create(user=self.user, name="Old Name")
        self.client = TestClient(api.app)
        self.headers = {"Authorization": f"Bearer {api.token_for(self.user)}"}

    def test_profile_name_change_works_with_and_without_member_profiles(self):
        payload = {"name": "New Name"}
        response = self.client.post("/api/auth/change-name", json=payload)
        self.assertEqual(response.status_code, 401)

        payload["name"] = "  New Name  "
        response = self.client.post(
            "/api/auth/change-name", headers=self.headers, json=payload
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["name"], "New Name")
        self.member.refresh_from_db()
        self.assertEqual(self.member.name, "New Name")

        self.member.is_active = False
        self.member.save(update_fields=["is_active"])
        payload["name"] = "Inactive Profile Name"
        response = self.client.post(
            "/api/auth/change-name", headers=self.headers, json=payload
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["name"], "Inactive Profile Name")
        self.member.refresh_from_db()
        self.assertEqual(self.member.name, "New Name")

        standalone_user = User.objects.create_user(
            username="standalone-profile",
            password="OriginalPassword123!",
        )
        standalone_headers = {
            "Authorization": f"Bearer {api.token_for(standalone_user)}"
        }
        response = self.client.post(
            "/api/auth/change-name",
            headers=standalone_headers,
            json={"name": "Admin Display"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["name"], "Admin Display")
        standalone_user.refresh_from_db()
        self.assertEqual(api.me_payload(standalone_user)["name"], "Admin Display")


class ProfileAvatarTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="avatar-owner",
            password="OriginalPassword123!",
        )
        self.client = TestClient(api.app)
        self.headers = {"Authorization": f"Bearer {api.token_for(self.user)}"}

    def test_avatar_upload_validation_and_removal(self):
        output = io.BytesIO()
        Image.new("RGB", (4, 4), color="red").save(output, format="PNG")
        image_data = "data:image/png;base64," + base64.b64encode(output.getvalue()).decode()

        response = self.client.post(
            "/api/auth/change-avatar",
            headers=self.headers,
            json={"avatar_data": image_data},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["avatar_url"].startswith("data:image/webp;base64,"))
        profile = AccountProfile.objects.get(user=self.user)
        self.assertEqual(profile.avatar_data, response.json()["avatar_url"])
        self.assertEqual(api.me_payload(self.user)["avatar_url"], profile.avatar_data)
        stored_avatar = profile.avatar_data

        response = self.client.post(
            "/api/auth/change-avatar",
            headers=self.headers,
            json={"avatar_data": "data:image/svg+xml;base64,PHN2Zy8+"},
        )
        self.assertEqual(response.status_code, 400)
        profile.refresh_from_db()
        self.assertEqual(profile.avatar_data, stored_avatar)

        response = self.client.post(
            "/api/auth/change-avatar",
            headers=self.headers,
            json={"avatar_data": None},
        )
        self.assertEqual(response.status_code, 200, response.text)
        profile.refresh_from_db()
        self.assertEqual(profile.avatar_data, "")


class DashboardMealMenuTests(TransactionTestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username="dashboard-admin",
            password="AdminPassword123!",
        )
        self.admin_headers = {"Authorization": f"Bearer {api.token_for(self.admin)}"}
        self.member_user = User.objects.create_user(
            username="dashboard-member",
            password="MemberPassword123!",
        )
        self.member = Member.objects.create(user=self.member_user, name="Meal Planner")
        self.member_headers = {"Authorization": f"Bearer {api.token_for(self.member_user)}"}
        self.client = TestClient(api.app)
        self.tomorrow = timezone.localdate() + dt.timedelta(days=1)
        MealPlan.objects.create(
            member=self.member,
            date=self.tomorrow,
            breakfast=1,
            lunch=1,
            dinner=0,
            count=2,
        )

    def test_assigned_manager_can_set_menu_and_dashboard_lists_three_days(self):
        response = self.client.get(
            f"/api/menu/{self.tomorrow.isoformat()}",
            headers=self.member_headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["can_edit"])

        payload = {
            "breakfast": "Oatmeal and banana",
            "lunch": "Rice, lentil soup, and chicken curry",
            "dinner": "Vegetable khichuri",
        }
        response = self.client.put(
            f"/api/menu/{self.tomorrow.isoformat()}",
            headers=self.member_headers,
            json=payload,
        )
        self.assertEqual(response.status_code, 403)

        self.member.is_global_manager = True
        self.member.save(update_fields=["is_global_manager"])
        response = self.client.put(
            f"/api/menu/{self.tomorrow.isoformat()}",
            headers=self.member_headers,
            json=payload,
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["can_edit"])
        self.assertEqual(DailyMenu.objects.get(date=self.tomorrow).lunch, payload["lunch"])

        response = self.client.get("/api/dashboard", headers=self.admin_headers)
        self.assertEqual(response.status_code, 200, response.text)
        upcoming = response.json()["upcoming_menus"]
        self.assertEqual(len(upcoming), 3)
        self.assertEqual(upcoming[0]["date"], self.tomorrow.isoformat())
        self.assertEqual(upcoming[0]["breakfast"], payload["breakfast"])
        self.assertEqual(upcoming[0]["lunch"], payload["lunch"])
        self.assertEqual(upcoming[0]["dinner"], payload["dinner"])
        self.assertEqual(upcoming[1]["lunch"], "")
        self.assertEqual(response.json()["plan"]["meal_counts"], {
            "breakfast": 1,
            "lunch": 1,
            "dinner": 0,
        })

    def test_member_plan_changes_update_dashboard_expected_meals(self):
        before_cutoff = api.meal_cutoffs(self.tomorrow)["breakfast"] - dt.timedelta(seconds=1)
        with patch("api.main.timezone.localtime", return_value=before_cutoff):
            response = self.client.put(
                f"/api/my-plan/{self.tomorrow.isoformat()}",
                headers=self.member_headers,
                json={"breakfast": 0, "lunch": 4, "dinner": 2},
            )
        self.assertEqual(response.status_code, 200, response.text)
        plan = MealPlan.objects.get(member=self.member, date=self.tomorrow)
        self.assertEqual((plan.breakfast, plan.lunch, plan.dinner, plan.count), (0, 4, 2, 6))

        response = self.client.get("/api/dashboard", headers=self.member_headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["plan"]["meal_counts"], {
            "breakfast": 0,
            "lunch": 4,
            "dinner": 2,
        })

    def test_regular_member_cutoffs_are_10_pm_previous_night_and_3_pm_meal_day(self):
        timezone_instance = timezone.get_current_timezone()
        breakfast_cutoff = timezone.make_aware(
            dt.datetime.combine(self.tomorrow - dt.timedelta(days=1), dt.time(22)),
            timezone_instance,
        )
        before_cutoff = breakfast_cutoff - dt.timedelta(seconds=1)

        with patch("api.main.timezone.localtime", return_value=before_cutoff):
            response = self.client.put(
                f"/api/my-plan/{self.tomorrow.isoformat()}",
                headers=self.member_headers,
                json={"breakfast": 2, "lunch": 3, "dinner": 4},
            )
        self.assertEqual(response.status_code, 200, response.text)

        with patch("api.main.timezone.localtime", return_value=breakfast_cutoff):
            response = self.client.get(
                f"/api/my-plan/{self.tomorrow.isoformat()}",
                headers=self.member_headers,
            )
            self.assertEqual(response.json()["editable"], {
                "breakfast": False,
                "lunch": True,
                "dinner": True,
            })
            response = self.client.put(
                f"/api/my-plan/{self.tomorrow.isoformat()}",
                headers=self.member_headers,
                json={"breakfast": 3, "lunch": 3, "dinner": 4},
            )
            self.assertEqual(response.status_code, 403)
            response = self.client.put(
                f"/api/my-plan/{self.tomorrow.isoformat()}",
                headers=self.member_headers,
                json={"breakfast": 2, "lunch": 5, "dinner": 4},
            )
        self.assertEqual(response.status_code, 200, response.text)

        lunch_dinner_cutoff = timezone.make_aware(
            dt.datetime.combine(self.tomorrow, dt.time(15)),
            timezone_instance,
        )
        before_lunch_dinner_cutoff = lunch_dinner_cutoff - dt.timedelta(seconds=1)
        with patch("api.main.timezone.localtime", return_value=before_lunch_dinner_cutoff):
            response = self.client.get(
                f"/api/my-plan/{self.tomorrow.isoformat()}",
                headers=self.member_headers,
            )
            self.assertEqual(response.json()["editable"], {
                "breakfast": False,
                "lunch": True,
                "dinner": True,
            })
            response = self.client.put(
                f"/api/my-plan/{self.tomorrow.isoformat()}",
                headers=self.member_headers,
                json={"breakfast": 2, "lunch": 6, "dinner": 7},
            )
        self.assertEqual(response.status_code, 200, response.text)

        with patch("api.main.timezone.localtime", return_value=lunch_dinner_cutoff):
            response = self.client.get(
                f"/api/my-plan/{self.tomorrow.isoformat()}",
                headers=self.member_headers,
            )
            self.assertEqual(response.json()["editable"], {
                "breakfast": False,
                "lunch": False,
                "dinner": False,
            })
            response = self.client.put(
                f"/api/my-plan/{self.tomorrow.isoformat()}",
                headers=self.member_headers,
                json={"breakfast": 2, "lunch": 6, "dinner": 8},
            )
        self.assertEqual(response.status_code, 403)

    def test_member_meal_quantities_must_be_integers_between_zero_and_twenty(self):
        before_cutoff = api.meal_cutoffs(self.tomorrow)["breakfast"] - dt.timedelta(seconds=1)
        invalid_payloads = (
            {"breakfast": 21, "lunch": 0, "dinner": 0},
            {"breakfast": 1.5, "lunch": 0, "dinner": 0},
            {"breakfast": -1, "lunch": 0, "dinner": 0},
        )
        with patch("api.main.timezone.localtime", return_value=before_cutoff):
            for payload in invalid_payloads:
                with self.subTest(payload=payload):
                    response = self.client.put(
                        f"/api/my-plan/{self.tomorrow.isoformat()}",
                        headers=self.member_headers,
                        json=payload,
                    )
                    self.assertEqual(response.status_code, 422)

    def test_admin_and_manager_can_edit_after_all_meal_cutoffs(self):
        self.member.is_global_manager = True
        self.member.save(update_fields=["is_global_manager"])
        other_member = Member.objects.create(name="Other Meal Planner")
        late = timezone.make_aware(
            dt.datetime.combine(self.tomorrow, dt.time(15)) + dt.timedelta(seconds=1),
            timezone.get_current_timezone(),
        )

        with patch("api.main.timezone.localtime", return_value=late):
            response = self.client.put(
                f"/api/my-plan/{self.tomorrow.isoformat()}",
                headers=self.member_headers,
                json={"breakfast": 3, "lunch": 4, "dinner": 5},
            )
            self.assertEqual(response.status_code, 200, response.text)

            response = self.client.put(
                f"/api/plan/{self.tomorrow.isoformat()}",
                headers=self.member_headers,
                json={"entries": [{
                    "member_id": other_member.id,
                    "breakfast": 1,
                    "lunch": 2,
                    "dinner": 3,
                }]},
            )
            self.assertEqual(response.status_code, 200, response.text)

            response = self.client.put(
                f"/api/plan/{self.tomorrow.isoformat()}",
                headers=self.admin_headers,
                json={"entries": [{
                    "member_id": self.member.id,
                    "breakfast": 0,
                    "lunch": 0,
                    "dinner": 0,
                }]},
            )
        self.assertEqual(response.status_code, 200, response.text)


class GeneratedCredentialsTests(TransactionTestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username="credential-admin",
            password="AdminPassword123!",
        )
        self.headers = {"Authorization": f"Bearer {api.token_for(self.admin)}"}
        self.client = TestClient(api.app)

    def test_new_member_gets_login_and_admin_can_reset_password(self):
        response = self.client.post(
            "/api/members",
            headers=self.headers,
            json={"name": "New Member", "phone": ""},
        )
        self.assertEqual(response.status_code, 200, response.text)
        credentials = response.json()["credentials"]
        account = User.objects.get(username=credentials["login_id"])
        self.assertTrue(account.check_password(credentials["password"]))
        self.assertEqual(account.member.name, "New Member")

        response = self.client.post(
            "/api/auth/login",
            json={"username": credentials["login_id"], "password": credentials["password"]},
        )
        self.assertEqual(response.status_code, 200, response.text)

        response = self.client.post(
            f"/api/members/{account.member.id}/reset-password",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        reset = response.json()["credentials"]
        account.refresh_from_db()
        self.assertTrue(account.check_password(reset["password"]))
        self.assertNotEqual(credentials["password"], reset["password"])

    def test_existing_members_and_unusable_passwords_are_provisioned_once(self):
        member_without_account = Member.objects.create(name="Legacy Member")
        unusable_user = User.objects.create_user(
            username="legacy-user",
            password=None,
        )
        Member.objects.create(user=unusable_user, name="Legacy User")

        response = self.client.post("/api/admin/provision-missing", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        credentials = response.json()["credentials"]
        self.assertEqual(len(credentials), 2)
        self.assertEqual(len({entry["login_id"].casefold() for entry in credentials}), 2)

        member_without_account.refresh_from_db()
        self.assertIsNotNone(member_without_account.user_id)
        unusable_user.refresh_from_db()
        self.assertTrue(unusable_user.has_usable_password())
        self.assertTrue(any(entry["login_id"] == unusable_user.username for entry in credentials))

        response = self.client.post("/api/admin/provision-missing", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["credentials"], [])


class GlobalManagerPermissionTests(TransactionTestCase):
    def setUp(self):
        self.client = TestClient(api.app)
        self.admin = User.objects.create_superuser(
            username="global-admin",
            password="AdminPassword123!",
        )
        self.manager_user = User.objects.create_user(
            username="global-manager",
            password="ManagerPassword123!",
        )
        self.manager = Member.objects.create(
            user=self.manager_user,
            name="Global Manager",
            is_global_manager=True,
        )
        self.regular_user = User.objects.create_user(
            username="regular-member",
            password="MemberPassword123!",
        )
        self.admin_headers = {"Authorization": f"Bearer {api.token_for(self.admin)}"}
        self.manager_headers = {"Authorization": f"Bearer {api.token_for(self.manager_user)}"}
        self.regular_headers = {"Authorization": f"Bearer {api.token_for(self.regular_user)}"}

    def test_manager_has_global_data_access_but_not_reset_or_manager_assignment(self):
        today = timezone.localdate()
        Month.objects.create(year=today.year, month=today.month, is_finalized=True)

        response = self.client.post(
            "/api/members",
            headers=self.manager_headers,
            json={"name": "Manager Added Member", "phone": ""},
        )
        self.assertEqual(response.status_code, 200, response.text)
        manager_added_member_id = response.json()["id"]
        response = self.client.post(
            f"/api/members/{manager_added_member_id}/reset-password",
            headers=self.manager_headers,
        )
        self.assertEqual(response.status_code, 200, response.text)

        response = self.client.post(
            "/api/admin/reset",
            headers=self.manager_headers,
        )
        self.assertEqual(response.status_code, 403)

        response = self.client.put(
            "/api/admin/manager",
            headers=self.manager_headers,
            json={"member_id": None},
        )
        self.assertEqual(response.status_code, 403)

        response = self.client.post(
            "/api/members",
            headers=self.regular_headers,
            json={"name": "Unauthorized Member", "phone": ""},
        )
        self.assertEqual(response.status_code, 403)

        replacement_user = User.objects.create_user(
            username="replacement-manager",
            password="ReplacementPassword123!",
        )
        replacement = Member.objects.create(user=replacement_user, name="Replacement")
        response = self.client.put(
            "/api/admin/manager",
            headers=self.admin_headers,
            json={"member_id": replacement.id},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.manager.refresh_from_db()
        replacement.refresh_from_db()
        self.assertFalse(self.manager.is_global_manager)
        self.assertTrue(replacement.is_global_manager)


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
            is_global_manager=True,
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
