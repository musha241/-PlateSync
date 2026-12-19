from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


class AccountProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="account_profile")
    avatar_data = models.TextField(blank=True)


class AuditLog(models.Model):
    CATEGORY_LOGIN = "login"
    CATEGORY_UPDATE = "update"
    CATEGORY_CHOICES = [
        (CATEGORY_LOGIN, "User log"),
        (CATEGORY_UPDATE, "Update history"),
    ]

    actor = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_logs",
    )
    actor_username = models.CharField(max_length=150)
    actor_name = models.CharField(max_length=150)
    category = models.CharField(max_length=10, choices=CATEGORY_CHOICES)
    action = models.CharField(max_length=50)
    target = models.CharField(max_length=150, blank=True)
    details = models.JSONField(default=dict)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=250, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["category", "-created_at"], name="audit_category_time_idx"),
        ]


class Member(models.Model):
    user = models.OneToOneField(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="member")
    name = models.CharField(max_length=100)
    phone = models.CharField(max_length=30, blank=True)
    is_active = models.BooleanField(default=True)  # removal = deactivate, history is kept
    is_global_manager = models.BooleanField(default=False)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["is_active", "name"], name="member_active_name_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("is_global_manager",),
                condition=models.Q(is_global_manager=True),
                name="one_global_manager",
            ),
        ]

    def __str__(self):
        return self.name


class Month(models.Model):
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    manager = models.ForeignKey(Member, null=True, blank=True, on_delete=models.SET_NULL, related_name="managed_months")
    is_finalized = models.BooleanField(default=False)

    class Meta:
        unique_together = ("year", "month")
        ordering = ["-year", "-month"]

    def __str__(self):
        return f"{self.year}-{self.month:02d}"


class Deposit(models.Model):
    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name="deposits")
    amount = models.DecimalField(max_digits=12, decimal_places=2)  # negative = decrease
    note = models.CharField(max_length=200, blank=True)
    date = models.DateField(default=timezone.localdate)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL)

    class Meta:
        indexes = [
            models.Index(fields=["date", "member"], name="deposit_date_member_idx"),
        ]
        ordering = ["-created_at"]


class MealRecord(models.Model):
    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name="meals")
    date = models.DateField()
    count = models.DecimalField(max_digits=5, decimal_places=1, default=0)

    class Meta:
        unique_together = ("member", "date")
        indexes = [
            models.Index(fields=["date"], name="mealrecord_date_idx"),
        ]


class MealPlan(models.Model):
    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name="plans")
    date = models.DateField()
    count = models.DecimalField(max_digits=5, decimal_places=1, default=0)
    breakfast = models.PositiveSmallIntegerField(null=True, blank=True)
    lunch = models.PositiveSmallIntegerField(null=True, blank=True)
    dinner = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        unique_together = ("member", "date")
        indexes = [
            models.Index(fields=["date", "member"], name="mealplan_date_member_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(breakfast__isnull=True) | models.Q(breakfast__lte=20),
                name="mealplan_breakfast_lte_20",
            ),
            models.CheckConstraint(
                condition=models.Q(lunch__isnull=True) | models.Q(lunch__lte=20),
                name="mealplan_lunch_lte_20",
            ),
            models.CheckConstraint(
                condition=models.Q(dinner__isnull=True) | models.Q(dinner__lte=20),
                name="mealplan_dinner_lte_20",
            ),
        ]


class DailyMenu(models.Model):
    date = models.DateField(unique=True)
    breakfast = models.TextField(blank=True)
    lunch = models.TextField(blank=True)
    dinner = models.TextField(blank=True)


class Shopping(models.Model):
    date = models.DateField()
    shopper = models.ForeignKey(Member, null=True, blank=True, on_delete=models.SET_NULL)
    second_shopper = models.ForeignKey(
        Member, null=True, blank=True, on_delete=models.SET_NULL, related_name="second_shopping_trips")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [
            models.Index(fields=["date"], name="shopping_date_idx"),
        ]
        ordering = ["-date", "-id"]


class ShoppingItem(models.Model):
    shopping = models.ForeignKey(Shopping, on_delete=models.CASCADE, related_name="items")
    name = models.CharField(max_length=120)
    price = models.DecimalField(max_digits=12, decimal_places=2)


class ShopSchedule(models.Model):
    date = models.DateField(unique=True)
    member = models.ForeignKey(Member, null=True, blank=True, on_delete=models.SET_NULL)
    second_member = models.ForeignKey(
        Member, null=True, blank=True, on_delete=models.SET_NULL, related_name="second_shop_schedules")
    unavailable_members = models.ManyToManyField(Member, blank=True, related_name="unavailable_shop_schedules")


class ListItem(models.Model):
    date = models.DateField()  # the day the items are needed for
    name = models.CharField(max_length=120)
    quantity = models.CharField(max_length=40, blank=True)
    done = models.BooleanField(default=False)

    class Meta:
        indexes = [
            models.Index(fields=["date", "done", "id"], name="listitem_date_done_idx"),
        ]
