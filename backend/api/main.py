"""PlateSync API - FastAPI on top of the Django ORM (models, auth, admin, migrations)."""
import base64, binascii, io, os, re, secrets, sys, calendar, datetime as dt
import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django
django.setup()

import jwt
from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import connection, transaction
from django.db.models import Case, F, IntegerField, Q, Sum, Value, When
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from core.models import (AccountProfile, AuditLog, DailyMenu, Deposit, ListItem, MealPlan, MealRecord,
                         Member, Month, Shopping, ShoppingItem, ShopSchedule)

D = Decimal
app = FastAPI(title="PlateSync API")
local_debug_enabled = os.environ.get("DEBUG", "false").strip().lower() in {
    "1", "true", "yes", "on",
}
default_cors_origins = (
    "http://localhost:5173,http://127.0.0.1:5173" if local_debug_enabled else ""
)
cors_origins = [
    origin.strip().rstrip("/")
    for origin in os.environ.get("CORS_ALLOWED_ORIGINS", default_cors_origins).split(",")
    if origin.strip()
]
if not cors_origins:
    raise RuntimeError("Set CORS_ALLOWED_ORIGINS to the frontend origin before starting the API.")
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)
bearer = HTTPBearer(auto_error=False)



def f(x):
    return float(x or 0)


def money(x):
    return float(D(x or 0).quantize(D("0.01")))


def month_range(y, m):
    return dt.date(y, m, 1), dt.date(y + (m == 12), m % 12 + 1, 1)  


def get_month(y, m):
    return Month.objects.get_or_create(year=y, month=m)[0]


def current_user(cred: HTTPAuthorizationCredentials = Depends(bearer)):
    if not cred:
        raise HTTPException(401, "Not authenticated")
    try:
        data = jwt.decode(cred.credentials, settings.SECRET_KEY, algorithms=["HS256"])
        user = User.objects.filter(id=int(data["sub"]), is_active=True).first()
    except (jwt.PyJWTError, ValueError, KeyError):
        user = None
    if not user:
        raise HTTPException(401, "Session expired. Sign in again.")
    return user


def is_global_manager(user):
    return Member.objects.filter(
        user_id=user.id,
        is_global_manager=True,
        is_active=True,
    ).exists()


def require_admin_or_manager(user):
    if not (user.is_superuser or is_global_manager(user)):
        raise HTTPException(403, "Only the admin or designated manager can do this.")


def require_manage(user, day: dt.date):
    """The admin and designated manager can edit application data in any month."""
    get_month(day.year, day.month)
    require_admin_or_manager(user)


def require_unlocked(user, day: dt.date):
    month = get_month(day.year, day.month)
    if month.is_finalized and not (user.is_superuser or is_global_manager(user)):
        raise HTTPException(403, "This month is finalized and can no longer be changed.")


def month_info(m: Month, user):
    manager = Member.objects.filter(
        is_global_manager=True,
        is_active=True,
    ).only("id", "name", "user_id").first()
    return dict(year=m.year, month=m.month, is_finalized=m.is_finalized,
                manager_id=manager.id if manager else None,
                manager_name=manager.name if manager else None,
                can_manage=user.is_superuser or bool(manager and manager.user_id == user.id))


def day_entries(Model, d):
    got = {r.member_id: r.count for r in Model.objects.filter(date=d)}
    return [dict(member_id=m.id, name=m.name, count=f(got.get(m.id, 0)))
            for m in Member.objects.filter(is_active=True).order_by("name")]


def save_entries(Model, d, entries):
    entries_by_member = {entry.member_id: entry for entry in entries}
    if not entries_by_member:
        return

    valid = set(Member.objects.filter(
        is_active=True,
        id__in=entries_by_member,
    ).values_list("id", flat=True))
    invalid = next((member_id for member_id in entries_by_member if member_id not in valid), None)
    if invalid is not None:
        raise HTTPException(400, f"Unknown member {invalid}")

    with transaction.atomic():
        Model.objects.bulk_create(
            [
                Model(member_id=member_id, date=d, count=entry.count)
                for member_id, entry in entries_by_member.items()
            ],
            update_conflicts=True,
            unique_fields=["member", "date"],
            update_fields=["count"],
        )


def save_plan_entries(day, entries):
    entries_by_member = {entry.member_id: entry for entry in entries}
    if not entries_by_member:
        return

    valid = set(Member.objects.filter(
        is_active=True,
        id__in=entries_by_member,
    ).values_list("id", flat=True))
    invalid = next((member_id for member_id in entries_by_member if member_id not in valid), None)
    if invalid is not None:
        raise HTTPException(400, f"Unknown member {invalid}")

    with transaction.atomic():
        plans = []
        for member_id, entry in entries_by_member.items():
            choices = entry.model_dump(exclude={"member_id"})
            plans.append(MealPlan(
                member_id=member_id,
                date=day,
                **choices,
                count=D(sum(choices.values())),
            ))
        MealPlan.objects.bulk_create(
            plans,
            update_conflicts=True,
            unique_fields=["member", "date"],
            update_fields=["breakfast", "lunch", "dinner", "count"],
        )



def summary(y, m):
    s, e = month_range(y, m)
    with ThreadPoolExecutor(max_workers=3) as pool:
        deposit_future = pool.submit(
            lambda: list(
                Deposit.objects.filter(date__gte=s, date__lt=e)
                .values("member").annotate(t=Sum("amount"))
            )
        )
        meal_future = pool.submit(
            lambda: list(
                MealRecord.objects.filter(date__gte=s, date__lt=e)
                .values("member").annotate(t=Sum("count"))
            )
        )
        market_future = pool.submit(
            lambda: ShoppingItem.objects.filter(
                shopping__date__gte=s,
                shopping__date__lt=e,
            ).aggregate(t=Sum("price"))["t"] or D(0)
        )
        dep_by = {r["member"]: r["t"] for r in deposit_future.result()}
        meal_by = {r["member"]: r["t"] for r in meal_future.result()}
        total_market = market_future.result()
    total_dep = sum(dep_by.values(), D(0))
    total_meals = sum(meal_by.values(), D(0))
    rate = total_market / total_meals if total_meals else D(0)          
    member_ids = set(dep_by) | set(meal_by)
    members = Member.objects.filter(
        Q(is_active=True) | Q(id__in=member_ids),
    ).order_by("name")
    rows = []
    for mem in members:
        dep, n = dep_by.get(mem.id, D(0)), meal_by.get(mem.id, D(0))
        cost = n * rate                                                  
        bal = dep - cost                                                 
        rows.append(dict(member_id=mem.id, name=mem.name, active=mem.is_active, deposit=money(dep),
                         meals=f(n), cost=money(cost), balance=money(bal),
                         status="positive" if bal > D("0.005") else "negative" if bal < D("-0.005") else "settled"))
    return dict(year=y, month=m, total_members=sum(mem.is_active for mem in members),
                total_deposit=money(total_dep), total_market=money(total_market), total_meals=f(total_meals),
                meal_rate=round(float(rate), 4), remaining_fund=money(total_dep - total_market),  
                members=rows)


def daily_rows(y, m):
    s, e = month_range(y, m)
    market = {r["shopping__date"]: r["t"] for r in
              ShoppingItem.objects.filter(shopping__date__gte=s, shopping__date__lt=e)
              .values("shopping__date").annotate(t=Sum("price"))}
    meals = {r["date"]: r["t"] for r in
             MealRecord.objects.filter(date__gte=s, date__lt=e).values("date").annotate(t=Sum("count"))}
    out = []
    for d in sorted(set(market) | set(meals)):
        mk, ml = market.get(d, D(0)), meals.get(d, D(0))
        out.append(dict(date=d.isoformat(), meals=f(ml), market=money(mk),
                        rate=round(float(mk / ml), 4) if ml else 0))
    return out



class SignUp(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    username: str = Field(min_length=3, max_length=60)
    email: str = Field(min_length=3, max_length=120)
    password: str = Field(min_length=6)


class Login(BaseModel):
    username: str  
    password: str


class PasswordChange(BaseModel):
    old_password: str = Field(min_length=1)
    new_password: str = Field(min_length=6)


class UsernameChange(BaseModel):
    current_password: str = Field(min_length=1)
    username: str = Field(min_length=3, max_length=60)


class ProfileNameChange(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class AvatarChange(BaseModel):
    avatar_data: str | None = Field(..., max_length=3_000_100)


class Forgot(BaseModel):
    email: str


class Reset(BaseModel):
    uid: str
    token: str
    password: str = Field(min_length=6)


def token_for(user):
    exp = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=7)
    return jwt.encode({"sub": str(user.id), "exp": exp}, settings.SECRET_KEY, algorithm="HS256")


def record_audit(actor, category, action, details=None, target="", request=None):
    ip_address = None
    user_agent = ""
    if request:
        forwarded_for = request.headers.get("x-forwarded-for", "")
        ip_address = forwarded_for.split(",", 1)[0].strip() or (
            request.client.host if request.client else None
        )
        user_agent = request.headers.get("user-agent", "")[:250]
    AuditLog.objects.create(
        actor=actor,
        actor_username=actor.username if actor else "",
        actor_name=(actor.first_name.strip() or actor.username) if actor else "",
        category=category,
        action=action,
        target=target,
        details=details or {},
        ip_address=ip_address,
        user_agent=user_agent,
    )


def me_payload(user):
    member = Member.objects.filter(user=user).values("id", "name", "is_global_manager").first()
    avatar_data = AccountProfile.objects.filter(user=user).values_list("avatar_data", flat=True).first()
    is_manager = bool(member and member["is_global_manager"])
    return dict(id=user.id, username=user.username, email=user.email, is_admin=user.is_superuser,
                member_id=member["id"] if member else None,
                name=user.first_name.strip() or (member["name"] if member else user.username),
                avatar_url=avatar_data or None,
                is_manager=is_manager,
                can_manage_now=user.is_superuser or is_manager)


@app.get("/api/admin/audit")
def admin_audit(category: str | None = None, user=Depends(current_user)):
    if not user.is_superuser:
        raise HTTPException(403, "Only the admin can view audit history.")
    if category not in (None, AuditLog.CATEGORY_LOGIN, AuditLog.CATEGORY_UPDATE):
        raise HTTPException(400, "Unknown audit category.")
    logs = AuditLog.objects.all()
    if category:
        logs = logs.filter(category=category)
    return [
        dict(
            id=log.id,
            category=log.category,
            action=log.action,
            target=log.target,
            details=log.details,
            actor_username=log.actor_username,
            actor_name=log.actor_name,
            ip_address=log.ip_address,
            user_agent=log.user_agent,
            created_at=log.created_at.isoformat(),
        )
        for log in logs.select_related("actor")[:200]
    ]


@app.post("/api/auth/signup")
def signup(b: SignUp, request: Request):
    name = b.name.strip()
    if not name:
        raise HTTPException(400, "Display name cannot be empty.")
    if User.objects.filter(username__iexact=b.username).exists():
        raise HTTPException(400, "That username is taken.")
    if User.objects.filter(email__iexact=b.email).exists():
        raise HTTPException(400, "An account with that email already exists.")
    try:
        validate_password(b.password)
    except ValidationError as ex:
        raise HTTPException(400, " ".join(ex.messages))
    with transaction.atomic():
        user = User.objects.create_user(b.username, b.email, b.password)
        user.first_name = name
        user.save(update_fields=["first_name"])
        Member.objects.create(user=user, name=name)
    record_audit(
        user,
        AuditLog.CATEGORY_LOGIN,
        "signup",
        details={"username": user.username},
        target=user.username,
        request=request,
    )
    return dict(token=token_for(user), user=me_payload(user))


@app.post("/api/auth/login")
def login(b: Login, request: Request):
    user = User.objects.annotate(
        username_match=Case(
            When(username__iexact=b.username, then=Value(1)),
            default=Value(0),
            output_field=IntegerField(),
        )
    ).filter(
        Q(username__iexact=b.username) | Q(email__iexact=b.username)
    ).order_by("-username_match").first()
    if not user or not user.is_active or not user.check_password(b.password):
        raise HTTPException(401, "Wrong username/email or password.")
    record_audit(
        user,
        AuditLog.CATEGORY_LOGIN,
        "login",
        details={"username": user.username},
        target=user.username,
        request=request,
    )
    return dict(token=token_for(user), user=me_payload(user))


@app.get("/api/auth/me")
def me(user=Depends(current_user)):
    return me_payload(user)


@app.post("/api/auth/change-password")
def change_password(b: PasswordChange, user=Depends(current_user)):
    if not user.check_password(b.old_password):
        raise HTTPException(400, "Current password is incorrect.")
    if user.check_password(b.new_password):
        raise HTTPException(400, "The new password must be different from the current password.")
    try:
        validate_password(b.new_password, user)
    except ValidationError as ex:
        raise HTTPException(400, " ".join(ex.messages))
    user.set_password(b.new_password)
    user.save(update_fields=["password"])
    record_audit(user, AuditLog.CATEGORY_UPDATE, "change_password")
    return dict(detail="Password changed successfully.")


@app.post("/api/auth/change-username")
def change_username(b: UsernameChange, user=Depends(current_user)):
    if not user.check_password(b.current_password):
        raise HTTPException(400, "Current password is incorrect.")
    username = b.username.strip()
    if len(username) < 3:
        raise HTTPException(400, "Username must be at least 3 characters.")
    if User.objects.filter(username__iexact=username).exclude(pk=user.pk).exists():
        raise HTTPException(409, "That username is already taken.")
    user.username = username
    user.save(update_fields=["username"])
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "change_username",
        details={"username": username},
        target=username,
    )
    return dict(username=username, detail="Username updated successfully.")


@app.post("/api/auth/change-name")
def change_profile_name(b: ProfileNameChange, user=Depends(current_user)):
    name = b.name.strip()
    if not name:
        raise HTTPException(400, "Profile name cannot be empty.")
    user.first_name = name
    user.save(update_fields=["first_name"])
    member = Member.objects.filter(user=user, is_active=True).first()
    if member:
        member.name = name
        member.save(update_fields=["name"])
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "change_name",
        details={"name": name},
        target=name,
    )
    return dict(name=name, detail="Profile name updated successfully.")


@app.post("/api/auth/change-avatar")
def change_avatar(b: AvatarChange, user=Depends(current_user)):
    profile, _ = AccountProfile.objects.get_or_create(user=user)
    if b.avatar_data is None:
        profile.avatar_data = ""
        profile.save(update_fields=["avatar_data"])
        record_audit(user, AuditLog.CATEGORY_UPDATE, "remove_avatar")
        return dict(avatar_url=None, detail="Profile picture removed.")

    match = re.fullmatch(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=]+)", b.avatar_data)
    if not match:
        raise HTTPException(400, "Choose a PNG, JPEG, or WebP image.")
    image_type, encoded = match.groups()
    if len(encoded) > 3_000_000:
        raise HTTPException(413, "Profile pictures must be 2 MB or smaller.")
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
    except binascii.Error:
        raise HTTPException(400, "The selected image is invalid.")
    if len(image_bytes) > 2 * 1024 * 1024:
        raise HTTPException(413, "Profile pictures must be 2 MB or smaller.")

    expected_format = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}[image_type]
    try:
        with Image.open(io.BytesIO(image_bytes)) as image:
            if image.format != expected_format or image.width * image.height > 16_000_000:
                raise HTTPException(400, "The selected image is invalid or too large.")
            image.verify()
        with Image.open(io.BytesIO(image_bytes)) as image:
            image = ImageOps.exif_transpose(image)
            image.thumbnail((512, 512))
            image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
            output = io.BytesIO()
            image.save(output, format="WEBP", quality=82, method=0)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(400, "The selected image is invalid.")

    profile.avatar_data = "data:image/webp;base64," + base64.b64encode(output.getvalue()).decode("ascii")
    profile.save(update_fields=["avatar_data"])
    record_audit(user, AuditLog.CATEGORY_UPDATE, "update_avatar")
    return dict(avatar_url=profile.avatar_data, detail="Profile picture updated.")


@app.post("/api/auth/forgot")
def forgot(b: Forgot):
    if not settings.DEBUG and (
        not settings.EMAIL_HOST
        or not settings.DEFAULT_FROM_EMAIL
        or settings.EMAIL_BACKEND == "django.core.mail.backends.console.EmailBackend"
    ):
        raise HTTPException(503, "Password reset email is not configured.")
    user = User.objects.filter(email__iexact=b.email).first()
    out = dict(detail="If that email exists, a reset code has been issued.")
    if user:  
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = default_token_generator.make_token(user)
        if settings.DEBUG:
            out.update(uid=uid, token=token)
        else:
            send_mail(
                "PlateSync password reset",
                f"Reset user ID: {uid}\nReset code: {token}",
                settings.DEFAULT_FROM_EMAIL,
                [user.email],
                fail_silently=False,
            )
    return out


@app.post("/api/auth/reset")
def reset(b: Reset):
    try:
        user = User.objects.get(pk=force_str(urlsafe_base64_decode(b.uid)))
    except (TypeError, ValueError, User.DoesNotExist):
        raise HTTPException(400, "Invalid reset code.")
    if not default_token_generator.check_token(user, b.token):
        raise HTTPException(400, "Invalid or expired reset code.")
    try:
        validate_password(b.password, user)
    except ValidationError as ex:
        raise HTTPException(400, " ".join(ex.messages))
    user.set_password(b.password)
    user.save()
    record_audit(user, AuditLog.CATEGORY_UPDATE, "reset_password")
    return dict(detail="Password updated. You can sign in now.")


@app.post("/api/admin/reset")
def reset_app_data(user=Depends(current_user)):
    if not user.is_superuser:
        raise HTTPException(403, "Only the admin can reset app data.")
    with transaction.atomic():
        Shopping.objects.all().delete()
        ListItem.objects.all().delete()
        Month.objects.all().delete()
        Member.objects.all().delete()
        User.objects.exclude(pk=user.pk).delete()
    record_audit(user, AuditLog.CATEGORY_UPDATE, "reset_app_data")
    return dict(detail="App data reset. Your admin login was preserved.")



class MemberIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    phone: str = ""


class MemberUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    phone: str = ""


def new_login_id(prefix, exclude_user_id=None):
    base = prefix
    suffix = 1
    while True:
        candidate = base if suffix == 1 else f"{base}-{suffix}"
        matches = User.objects.filter(username__iexact=candidate)
        if exclude_user_id is not None:
            matches = matches.exclude(pk=exclude_user_id)
        if not matches.exists():
            return candidate
        suffix += 1


def new_password():
    return secrets.token_urlsafe(18)


def credential_result(user, password, member=None):
    return dict(
        member_id=member.id if member else None,
        name=member.name if member else user.get_full_name() or user.username,
        login_id=user.username,
        password=password,
    )


def ensure_user_credentials(user, member=None):
    username = (user.username or "").strip()
    duplicate = User.objects.filter(username__iexact=username).exclude(pk=user.pk).exists() if username else False
    username_changed = not username or duplicate
    if username_changed:
        user.username = new_login_id(f"PS-U{user.pk:06d}", user.pk)

    password = None
    if username_changed or not user.password or not user.has_usable_password():
        password = new_password()
        user.set_password(password)
        user.save(update_fields=["username", "password"])
    return credential_result(user, password, member) if password else None


def ensure_member_credentials(member):
    if not member.user_id:
        password = new_password()
        username = new_login_id(f"PS-M{member.id:06d}")
        account = User.objects.create_user(
            username=username,
            password=password,
            first_name=member.name,
        )
        member.user = account
        member.save(update_fields=["user"])
        return credential_result(account, password, member)
    if not member.user.is_active:
        return None
    return ensure_user_credentials(member.user, member)


@app.get("/api/members")
def members(all: bool = False, user=Depends(current_user)):
    qs = Member.objects.all() if all else Member.objects.filter(is_active=True)
    return [dict(
        id=m.id,
        name=m.name,
        phone=m.phone,
        is_active=m.is_active,
        has_account=bool(m.user_id),
        login_id=m.user.username if m.user_id else None,
        account_active=m.user.is_active if m.user_id else False,
        is_global_manager=m.is_global_manager,
        joined=m.joined_at.date().isoformat(),
    ) for m in qs.select_related("user").order_by("name")]


@app.post("/api/admin/provision-missing")
def provision_missing_credentials(user=Depends(current_user)):
    require_admin_or_manager(user)
    credentials = []
    with transaction.atomic():
        for member in Member.objects.filter(is_active=True).select_related("user").order_by("id"):
            result = ensure_member_credentials(member)
            if result:
                credentials.append(result)
        for account in User.objects.filter(is_active=True).order_by("id"):
            result = ensure_user_credentials(account)
            if result:
                credentials.append(result)
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "provision_credentials",
        details={"credentials_created": len(credentials)},
    )
    return dict(credentials=credentials)


@app.post("/api/members")
def add_member(b: MemberIn, user=Depends(current_user)):
    require_manage(user, timezone.localdate())
    name = b.name.strip()
    if not name:
        raise HTTPException(400, "Member name cannot be empty.")
    with transaction.atomic():
        member = Member.objects.create(name=name, phone=b.phone.strip())
        credentials = ensure_member_credentials(member)
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "add_member",
        details={"member_id": member.id, "name": member.name, "phone": member.phone},
        target=member.name,
    )
    return dict(id=member.id, name=member.name, credentials=credentials)


@app.patch("/api/members/{mid}")
def update_member(mid: int, b: MemberUpdate, user=Depends(current_user)):
    require_admin_or_manager(user)
    member = Member.objects.filter(id=mid, is_active=True).select_related("user").first()
    if not member:
        raise HTTPException(404, "Active member not found.")
    name = b.name.strip()
    if not name:
        raise HTTPException(400, "Member name cannot be empty.")
    member.name = name
    member.phone = b.phone.strip()
    member.save(update_fields=["name", "phone"])
    if member.user_id and member.user.first_name != name:
        member.user.first_name = name
        member.user.save(update_fields=["first_name"])
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "update_member",
        details={"member_id": member.id, "name": member.name, "phone": member.phone},
        target=member.name,
    )
    return dict(id=member.id, name=member.name, phone=member.phone)


@app.post("/api/members/{mid}/reset-password")
def reset_member_password(mid: int, user=Depends(current_user)):
    require_admin_or_manager(user)
    member = Member.objects.filter(id=mid, is_active=True).select_related("user").first()
    if not member:
        raise HTTPException(404, "Active member not found.")
    if member.user_id and not member.user.is_active:
        raise HTTPException(400, "This account is disabled and cannot sign in.")
    with transaction.atomic():
        credentials = ensure_member_credentials(member)
        if credentials is None:
            password = new_password()
            member.user.set_password(password)
            member.user.save(update_fields=["password"])
            credentials = credential_result(member.user, password, member)
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "reset_member_password",
        details={"member_id": member.id, "name": member.name},
        target=member.name,
    )
    return dict(credentials=credentials)


@app.delete("/api/members/{mid}")
def remove_member(mid: int, user=Depends(current_user)):
    require_manage(user, timezone.localdate())
    m = Member.objects.filter(id=mid, is_active=True).first()
    if not m:
        raise HTTPException(404, "Member not found.")
    with transaction.atomic():
        m.is_active = False
        m.is_global_manager = False
        m.save(update_fields=["is_active", "is_global_manager"])
        Month.objects.filter(manager=m).update(manager=None)
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "remove_member",
        details={"member_id": m.id, "name": m.name},
        target=m.name,
    )
    return dict(detail="removed")



@app.get("/api/months")
def months(user=Depends(current_user)):
    t = timezone.localdate()
    get_month(t.year, t.month)
    return [month_info(m, user) for m in Month.objects.select_related("manager")]


@app.get("/api/months/{y}/{m}")
def one_month(y: int, m: int, user=Depends(current_user)):
    return month_info(Month.objects.select_related("manager").get(id=get_month(y, m).id), user)


class ManagerIn(BaseModel):
    member_id: int | None


@app.get("/api/admin/manager")
def get_global_manager(user=Depends(current_user)):
    manager = Member.objects.filter(is_global_manager=True, is_active=True).first()
    return dict(member_id=manager.id if manager else None,
                member_name=manager.name if manager else None)


@app.put("/api/admin/manager")
def set_global_manager(b: ManagerIn, user=Depends(current_user)):
    if not user.is_superuser:
        raise HTTPException(403, "Only the admin can change the designated manager.")
    with transaction.atomic():
        manager = None
        if b.member_id is not None:
            manager = Member.objects.filter(
                id=b.member_id,
                is_active=True,
                user__isnull=False,
                user__is_active=True,
            ).first()
            if not manager:
                raise HTTPException(404, "An active member login is required to be manager.")
        Member.objects.filter(is_global_manager=True).update(is_global_manager=False)
        if manager:
            manager.is_global_manager = True
            manager.save(update_fields=["is_global_manager"])
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "change_manager",
        details={"member_id": manager.id if manager else None,
                 "name": manager.name if manager else None},
        target=manager.name if manager else "",
    )
    return dict(member_id=manager.id if manager else None,
                member_name=manager.name if manager else None)


class FinalizeIn(BaseModel):
    finalized: bool


@app.put("/api/months/{y}/{m}/finalize")
def finalize(y: int, m: int, b: FinalizeIn, user=Depends(current_user)):
    mo = get_month(y, m)
    require_admin_or_manager(user)
    mo.is_finalized = b.finalized
    mo.save()
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "finalize_month" if b.finalized else "reopen_month",
        details={"year": y, "month": m},
        target=f"{y}-{m:02d}",
    )
    return month_info(mo, user)



class DepositIn(BaseModel):
    member_id: int
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    action: str = "add"  
    note: str = ""
    date: dt.date | None = None


@app.get("/api/deposits")
def deposits(year: int, month: int, member_id: int | None = None, user=Depends(current_user)):
    s, e = month_range(year, month)
    qs = Deposit.objects.filter(date__gte=s, date__lt=e).select_related("member")
    if member_id:
        qs = qs.filter(member_id=member_id)
    return [dict(id=d.id, member_id=d.member_id, member=d.member.name, amount=f(d.amount), note=d.note,
                 date=d.date.isoformat(), at=timezone.localtime(d.created_at).strftime("%Y-%m-%d %H:%M"))
            for d in qs]


@app.post("/api/deposits")
def add_deposit(b: DepositIn, user=Depends(current_user)):
    day = b.date or timezone.localdate()
    if b.action not in ("add", "reduce"):
        raise HTTPException(400, "Action must be add or reduce.")
    require_manage(user, day)
    if not Member.objects.filter(id=b.member_id, is_active=True).exists():
        raise HTTPException(404, "Member not found.")
    amt = b.amount if b.action == "add" else -b.amount
    d = Deposit.objects.create(member_id=b.member_id, amount=amt, note=b.note, date=day, created_by=user)
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "add_deposit",
        details={"deposit_id": d.id, "member_id": b.member_id,
                 "amount": str(amt), "action": b.action, "date": day.isoformat()},
        target=str(b.member_id),
    )
    return dict(id=d.id)



class Entry(BaseModel):
    member_id: int
    count: Decimal = Field(ge=0, le=20, max_digits=5, decimal_places=1)


class Entries(BaseModel):
    entries: list[Entry]


class PlanEntry(BaseModel):
    member_id: int
    lunch: int = Field(ge=0, le=20, strict=True)
    dinner: int = Field(ge=0, le=20, strict=True)


class PlanEntries(BaseModel):
    entries: list[PlanEntry]


class MealChoices(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lunch: int = Field(ge=0, le=20, strict=True)
    dinner: int = Field(ge=0, le=20, strict=True)


class DailyMenuInput(BaseModel):
    lunch: str = Field(default="", max_length=500)
    dinner: str = Field(default="", max_length=500)


@app.get("/api/meals/{day}")
def meals_for_day(day: dt.date, user=Depends(current_user)):
    rows = day_entries(MealRecord, day)
    return dict(date=day.isoformat(), entries=rows, total=sum(r["count"] for r in rows))


@app.put("/api/meals/{day}")
def save_meals(day: dt.date, b: Entries, user=Depends(current_user)):
    require_manage(user, day)
    save_entries(MealRecord, day, b.entries)
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "update_meals",
        details={"date": day.isoformat(), "entries": len(b.entries)},
        target=day.isoformat(),
    )
    return meals_for_day(day, user)


@app.get("/api/meal-matrix")
def meal_matrix(year: int, month: int, user=Depends(current_user)):
    s, e = month_range(year, month)
    recs = MealRecord.objects.filter(date__gte=s, date__lt=e, count__gt=0)
    grid, day_tot, ids = {}, {}, set()
    for r in recs:
        grid.setdefault(r.member_id, {})[r.date.day] = f(r.count)
        day_tot[r.date.day] = day_tot.get(r.date.day, 0) + f(r.count)
        ids.add(r.member_id)
    ids |= set(Member.objects.filter(is_active=True).values_list("id", flat=True))
    mems = Member.objects.filter(id__in=ids).order_by("name")
    return dict(days=calendar.monthrange(year, month)[1], day_totals=day_tot,
                members=[dict(id=m.id, name=m.name, meals=grid.get(m.id, {}),
                              total=sum(grid.get(m.id, {}).values())) for m in mems])



@app.get("/api/plan/{day}")
def plan_for_day(day: dt.date, user=Depends(current_user)):
    plans = {
        plan.member_id: plan
        for plan in MealPlan.objects.filter(date=day, member__is_active=True).select_related("member")
    }
    rows = []
    for member in Member.objects.filter(is_active=True).order_by("name"):
        plan = plans.get(member.id)
        legacy = bool(plan and all(getattr(plan, meal) is None for meal in ("lunch", "dinner")))
        choices = {
            meal: getattr(plan, meal) if plan and getattr(plan, meal) is not None else 0
            for meal in ("lunch", "dinner")
        }
        count = f(plan.count) if legacy else sum(choices.values())
        rows.append(dict(member_id=member.id, name=member.name, **choices, count=count,
                         legacy_count=f(plan.count) if legacy else 0))
    meal_counts = {
        meal: sum(row[meal] for row in rows)
        for meal in ("lunch", "dinner")
    }
    return dict(date=day.isoformat(), entries=rows, total=sum(r["count"] for r in rows),
                meal_counts=meal_counts,
                legacy_total=sum(row["legacy_count"] for row in rows))


def daily_menu_payload(day, user):
    menu = DailyMenu.objects.filter(date=day).first()
    can_edit = user.is_superuser or is_global_manager(user)
    return dict(
        date=day.isoformat(),
        lunch=menu.lunch if menu else "",
        dinner=menu.dinner if menu else "",
        can_edit=can_edit,
    )


@app.get("/api/menu/{day}")
def menu_for_day(day: dt.date, user=Depends(current_user)):
    return daily_menu_payload(day, user)


@app.put("/api/menu/{day}")
def save_menu(day: dt.date, b: DailyMenuInput, user=Depends(current_user)):
    require_manage(user, day)
    values = {meal: getattr(b, meal).strip() for meal in ("lunch", "dinner")}
    if any(values.values()):
        DailyMenu.objects.update_or_create(date=day, defaults=values)
    else:
        DailyMenu.objects.filter(date=day).delete()
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "update_menu",
        details={"date": day.isoformat(), "lunch": values["lunch"], "dinner": values["dinner"]},
        target=day.isoformat(),
    )
    return daily_menu_payload(day, user)


@app.put("/api/plan/{day}")
def save_plan(day: dt.date, b: PlanEntries, user=Depends(current_user)):
    require_manage(user, day)
    save_plan_entries(day, b.entries)
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "update_plan",
        details={"date": day.isoformat(), "entries": len(b.entries)},
        target=day.isoformat(),
    )
    return plan_for_day(day, user)


def meal_cutoffs(day):
    tz = timezone.get_current_timezone()
    lunch_dinner = timezone.make_aware(dt.datetime.combine(day, dt.time(15)), tz)
    return {
        "lunch": lunch_dinner,
        "dinner": lunch_dinner,
    }


def my_plan_payload(day, member, user):
    plan = MealPlan.objects.filter(member=member, date=day).first()
    cutoffs = meal_cutoffs(day)
    now = timezone.localtime()
    month = Month.objects.filter(year=day.year, month=day.month).first()
    manager_override = user.is_superuser or is_global_manager(user)
    month_open = not month or not month.is_finalized or manager_override
    choices = {
        meal: getattr(plan, meal) if plan and getattr(plan, meal) is not None else 0
        for meal in ("lunch", "dinner")
    }
    return dict(
        date=day.isoformat(),
        member_id=member.id,
        **choices,
        editable={
            meal: month_open and (now < cutoff or manager_override)
            for meal, cutoff in cutoffs.items()
        },
        deadlines={meal: cutoff.isoformat() for meal, cutoff in cutoffs.items()},
        legacy_count=f(plan.count) if plan and all(
            getattr(plan, meal) is None for meal in ("lunch", "dinner")) else 0,
    )


def active_member_for_user(user):
    member = Member.objects.filter(user=user, is_active=True).first()
    if not member:
        raise HTTPException(403, "An active member profile is required to submit meal choices.")
    return member


@app.get("/api/my-plan/{day}")
def my_plan(day: dt.date, user=Depends(current_user)):
    return my_plan_payload(day, active_member_for_user(user), user)


@app.put("/api/my-plan/{day}")
def save_my_plan(day: dt.date, b: MealChoices, user=Depends(current_user)):
    member = active_member_for_user(user)
    require_unlocked(user, day)
    plan = MealPlan.objects.filter(member=member, date=day).first()
    previous = {
        meal: getattr(plan, meal) if plan and getattr(plan, meal) is not None else 0
        for meal in ("lunch", "dinner")
    }
    requested = b.model_dump()
    now = timezone.localtime()
    cutoffs = meal_cutoffs(day)
    locked_changes = [] if (user.is_superuser or is_global_manager(user)) else [
        meal for meal, cutoff in cutoffs.items()
        if now >= cutoff and requested[meal] != previous[meal]
    ]
    if locked_changes:
        names = ", ".join(meal.capitalize() for meal in locked_changes)
        raise HTTPException(403, f"The deadline has passed for: {names}.")
    legacy = bool(plan and all(getattr(plan, meal) is None for meal in ("lunch", "dinner")))
    if legacy and any(now >= cutoff for cutoff in cutoffs.values()) and requested == previous:
        return my_plan_payload(day, member, user)
    MealPlan.objects.update_or_create(
        member=member,
        date=day,
        defaults={**requested, "count": D(sum(requested.values()))},
    )
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "update_my_plan",
        details={"date": day.isoformat(), "member_id": member.id,
                 "lunch": requested["lunch"], "dinner": requested["dinner"]},
        target=day.isoformat(),
    )
    return my_plan_payload(day, member, user)



class ItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)


class ShoppingIn(BaseModel):
    date: dt.date
    shopper_id: int | None = None
    second_shopper_id: int | None = None
    items: list[ItemIn] = Field(min_length=1)


@app.get("/api/shopping")
def shopping_list(year: int, month: int, user=Depends(current_user)):
    s, e = month_range(year, month)
    qs = Shopping.objects.filter(date__gte=s, date__lt=e).select_related(
        "shopper", "second_shopper").prefetch_related("items")
    return [dict(id=sh.id, date=sh.date.isoformat(),
                 shopper=" + ".join(name for name in (
                     sh.shopper.name if sh.shopper_id else None,
                     sh.second_shopper.name if sh.second_shopper_id else None) if name) or "-",
                 items=[dict(name=i.name, price=f(i.price)) for i in sh.items.all()],
                 total=money(sum((i.price for i in sh.items.all()), D(0)))) for sh in qs]


@app.post("/api/shopping")
def add_shopping(b: ShoppingIn, user=Depends(current_user)):
    require_manage(user, b.date)
    if b.second_shopper_id is not None and b.shopper_id is None:
        raise HTTPException(400, "Choose a primary shopper before adding a second shopper.")
    if b.shopper_id is not None and b.shopper_id == b.second_shopper_id:
        raise HTTPException(400, "Choose two different shoppers.")
    shopper_ids = [mid for mid in (b.shopper_id, b.second_shopper_id) if mid is not None]
    if shopper_ids and Member.objects.filter(id__in=shopper_ids, is_active=True).count() != len(shopper_ids):
        raise HTTPException(404, "Shopper not found.")
    with transaction.atomic():
        sh = Shopping.objects.create(date=b.date, shopper_id=b.shopper_id,
                                     second_shopper_id=b.second_shopper_id)
        ShoppingItem.objects.bulk_create(
            [ShoppingItem(shopping=sh, name=i.name.strip(), price=i.price) for i in b.items])
        refresh_future_schedules(b.date)
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "add_shopping",
        details={"shopping_id": sh.id, "date": b.date.isoformat(),
                 "items": len(b.items), "shopper_id": b.shopper_id,
                 "second_shopper_id": b.second_shopper_id},
        target=b.date.isoformat(),
    )
    return dict(id=sh.id)


@app.delete("/api/shopping/{sid}")
def delete_shopping(sid: int, user=Depends(current_user)):
    sh = Shopping.objects.filter(id=sid).first()
    if not sh:
        raise HTTPException(404, "Entry not found.")
    require_manage(user, sh.date)
    with transaction.atomic():
        sh.delete()
        refresh_future_schedules(sh.date)
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "delete_shopping",
        details={"shopping_id": sid, "date": sh.date.isoformat()},
        target=sh.date.isoformat(),
    )
    return dict(detail="deleted")



class ScheduleIn(BaseModel):
    second_member_id: int | None = None


class AvailabilityIn(BaseModel):
    member_id: int
    unavailable: bool


def ranked_shoppers(day, excluded_ids):
    totals = {}
    primary_totals = (
        ShoppingItem.objects.filter(
            shopping__date__lt=day,
            shopping__shopper_id__isnull=False,
        )
        .order_by()
        .values(member_id=F("shopping__shopper_id"))
        .annotate(total=Sum("price"))
        .values("member_id", "total")
    )
    secondary_totals = (
        ShoppingItem.objects.filter(
            shopping__date__lt=day,
            shopping__second_shopper_id__isnull=False,
        )
        .exclude(shopping__second_shopper_id=F("shopping__shopper_id"))
        .order_by()
        .values(member_id=F("shopping__second_shopper_id"))
        .annotate(total=Sum("price"))
        .values("member_id", "total")
    )
    for row in primary_totals.union(secondary_totals, all=True):
        member_id = row["member_id"]
        totals[member_id] = totals.get(member_id, D(0)) + (row["total"] or D(0))

    members = list(Member.objects.filter(is_active=True).exclude(id__in=excluded_ids))
    members.sort(key=lambda member: (totals.get(member.id, D(0)), member.name.casefold(), member.id))
    return [
        dict(member_id=member.id, name=member.name, total_spent=money(totals.get(member.id, D(0))))
        for member in members
    ]


def refresh_schedule(day):
    schedule = ShopSchedule.objects.select_related(
        "member",
        "second_member",
    ).filter(date=day).first()
    excluded_ids = set(schedule.unavailable_members.values_list("id", flat=True)) if schedule else set()
    suggestions = ranked_shoppers(day, excluded_ids)
    primary_id = suggestions[0]["member_id"] if suggestions else None

    if schedule is None:
        if primary_id is None:
            return None, suggestions
        schedule = ShopSchedule.objects.create(date=day, member_id=primary_id)
    else:
        schedule.member_id = primary_id
        second_is_inactive = schedule.second_member_id and not schedule.second_member.is_active
        if (schedule.second_member_id == primary_id or
                schedule.second_member_id in excluded_ids or second_is_inactive):
            schedule.second_member = None
        schedule.save(update_fields=["member", "second_member"])
    return schedule, suggestions


def schedule_payload(day):
    schedule, suggestions = refresh_schedule(day)
    unavailable = schedule.unavailable_members.filter(is_active=True).order_by("name") if schedule else []
    return dict(
        date=day.isoformat(),
        member_id=schedule.member_id if schedule else None,
        name=schedule.member.name if schedule and schedule.member_id else None,
        second_member_id=schedule.second_member_id if schedule else None,
        second_name=schedule.second_member.name if schedule and schedule.second_member_id else None,
        suggestions=suggestions,
        unavailable=[dict(member_id=member.id, name=member.name) for member in unavailable],
    )


def refresh_future_schedules(after):
    dates = ShopSchedule.objects.filter(date__gt=after).values_list("date", flat=True)
    for day in dates:
        refresh_schedule(day)


@app.get("/api/schedule/{day}")
def get_schedule(day: dt.date, user=Depends(current_user)):
    return schedule_payload(day)


@app.put("/api/schedule/{day}")
def set_schedule(day: dt.date, b: ScheduleIn, user=Depends(current_user)):
    require_manage(user, day)
    schedule, _ = refresh_schedule(day)
    if not schedule or not schedule.member_id:
        raise HTTPException(400, "No available primary shopper can be assigned.")
    second = None
    if b.second_member_id is not None:
        if b.second_member_id == schedule.member_id:
            raise HTTPException(400, "The second shopper must be different from the primary shopper.")
        second = Member.objects.filter(id=b.second_member_id, is_active=True).first()
        if not second:
            raise HTTPException(404, "Member not found.")
        if schedule.unavailable_members.filter(id=second.id).exists():
            raise HTTPException(400, "An unavailable member cannot be assigned.")
    schedule.second_member = second
    schedule.save(update_fields=["second_member"])
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "update_schedule",
        details={"date": day.isoformat(), "second_member_id": b.second_member_id},
        target=day.isoformat(),
    )
    return schedule_payload(day)


@app.put("/api/schedule/{day}/availability")
def set_availability(day: dt.date, b: AvailabilityIn, user=Depends(current_user)):
    require_manage(user, day)
    schedule, _ = refresh_schedule(day)
    if not schedule:
        raise HTTPException(400, "No active members are available.")
    member = Member.objects.filter(id=b.member_id, is_active=True).first()
    if not member:
        raise HTTPException(404, "Member not found.")
    if b.unavailable:
        schedule.unavailable_members.add(member)
    else:
        schedule.unavailable_members.remove(member)
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "update_schedule_availability",
        details={"date": day.isoformat(), "member_id": b.member_id,
                 "unavailable": b.unavailable},
        target=day.isoformat(),
    )
    return schedule_payload(day)



class ListIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    quantity: str = ""


class ListPatch(BaseModel):
    name: str | None = None
    quantity: str | None = None
    done: bool | None = None


def li(i):
    return dict(id=i.id, name=i.name, quantity=i.quantity, done=i.done)


@app.get("/api/shoplist/{day}")
def get_list(day: dt.date, user=Depends(current_user)):
    return [li(i) for i in ListItem.objects.filter(date=day).order_by("done", "id")]


@app.post("/api/shoplist/{day}")
def add_list_item(day: dt.date, b: ListIn, user=Depends(current_user)):
    require_manage(user, day)
    item = ListItem.objects.create(date=day, name=b.name.strip(), quantity=b.quantity.strip())
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "add_shoplist_item",
        details={"item_id": item.id, "date": day.isoformat(), "name": item.name,
                 "quantity": item.quantity},
        target=day.isoformat(),
    )
    return li(item)


@app.patch("/api/shoplist/item/{iid}")
def patch_list_item(iid: int, b: ListPatch, user=Depends(current_user)):
    it = ListItem.objects.filter(id=iid).first()
    if not it:
        raise HTTPException(404, "Item not found.")
    require_manage(user, it.date)
    for k, v in b.model_dump(exclude_none=True).items():
        setattr(it, k, v)
    it.save()
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "update_shoplist_item",
        details={"item_id": iid, "date": it.date.isoformat(),
                 "changes": b.model_dump(exclude_none=True)},
        target=it.date.isoformat(),
    )
    return li(it)


@app.delete("/api/shoplist/item/{iid}")
def delete_list_item(iid: int, user=Depends(current_user)):
    it = ListItem.objects.filter(id=iid).first()
    if not it:
        raise HTTPException(404, "Item not found.")
    require_manage(user, it.date)
    item_date = it.date
    item_name = it.name
    it.delete()
    record_audit(
        user,
        AuditLog.CATEGORY_UPDATE,
        "delete_shoplist_item",
        details={"item_id": iid, "date": item_date.isoformat(), "name": item_name},
        target=item_date.isoformat(),
    )
    return dict(detail="deleted")



@app.get("/api/summary")
def get_summary(year: int, month: int, user=Depends(current_user)):
    return dict(summary(year, month), daily=daily_rows(year, month))


DASHBOARD_SQL = r"""
WITH params AS (
    SELECT %s::date AS today,
           %s::date AS tomorrow,
           %s::date AS summary_start,
           %s::date AS summary_end,
           %s::int AS summary_year,
           %s::int AS summary_month,
           %s::int AS current_year,
           %s::int AS current_month
),
deposit_totals AS (
    SELECT member_id, SUM(amount) AS total
    FROM core_deposit, params
    WHERE date >= summary_start AND date < summary_end
    GROUP BY member_id
),
meal_totals AS (
    SELECT member_id, SUM(count) AS total
    FROM core_mealrecord, params
    WHERE date >= summary_start AND date < summary_end
    GROUP BY member_id
),
market_total AS (
    SELECT COALESCE(SUM(i.price), 0) AS total
    FROM core_shoppingitem i
    JOIN core_shopping s ON s.id = i.shopping_id
    CROSS JOIN params
    WHERE s.date >= summary_start AND s.date < summary_end
),
summary_totals AS (
    SELECT
        COALESCE((SELECT SUM(total) FROM deposit_totals), 0) AS total_deposit,
        COALESCE((SELECT SUM(total) FROM meal_totals), 0) AS total_meals,
        (SELECT total FROM market_total) AS total_market
),
summary_totals_with_rate AS (
    SELECT *,
           CASE WHEN total_meals > 0 THEN total_market / total_meals ELSE 0 END AS rate
    FROM summary_totals
),
summary_members AS (
    SELECT m.id, m.name, m.is_active,
           COALESCE(d.total, 0) AS deposit,
           COALESCE(me.total, 0) AS meal,
           COALESCE(me.total, 0) * st.rate AS cost,
           COALESCE(d.total, 0) - COALESCE(me.total, 0) * st.rate AS balance
    FROM core_member m
    LEFT JOIN deposit_totals d ON d.member_id = m.id
    LEFT JOIN meal_totals me ON me.member_id = m.id
    CROSS JOIN summary_totals_with_rate st
    WHERE m.is_active OR d.member_id IS NOT NULL OR me.member_id IS NOT NULL
),
summary_data AS (
    SELECT jsonb_build_object(
        'year', p.summary_year,
        'month', p.summary_month,
        'total_members', (SELECT COUNT(*) FROM core_member WHERE is_active),
        'total_deposit', st.total_deposit,
        'total_market', st.total_market,
        'total_meals', st.total_meals,
        'meal_rate', st.rate,
        'remaining_fund', st.total_deposit - st.total_market,
        'members', COALESCE((
            SELECT jsonb_agg(jsonb_build_object(
                'member_id', sm.id,
                'name', sm.name,
                'active', sm.is_active,
                'deposit', sm.deposit,
                'meals', sm.meal,
                'cost', sm.cost,
                'balance', sm.balance,
                'status', CASE
                    WHEN sm.balance > 0.005 THEN 'positive'
                    WHEN sm.balance < -0.005 THEN 'negative'
                    ELSE 'settled'
                END
            ) ORDER BY sm.name)
            FROM summary_members sm
        ), '[]'::jsonb)
    ) AS data
    FROM params p
    CROSS JOIN summary_totals_with_rate st
),
today_meal AS (
    SELECT COALESCE(SUM(mr.count) FILTER (WHERE m.is_active), 0) AS active,
           COALESCE(SUM(mr.count), 0) AS all
    FROM core_mealrecord mr
    JOIN core_member m ON m.id = mr.member_id
    CROSS JOIN params
    WHERE mr.date = today
),
today_market AS (
    SELECT COALESCE(SUM(i.price), 0) AS total
    FROM core_shoppingitem i
    JOIN core_shopping s ON s.id = i.shopping_id
    CROSS JOIN params
    WHERE s.date = today
),
tomorrow_menu_data AS (
    SELECT jsonb_build_object(
        'lunch', COALESCE(dm.lunch, ''),
        'dinner', COALESCE(dm.dinner, '')
    ) AS data
    FROM params p
    LEFT JOIN core_dailymenu dm ON dm.date = p.tomorrow
),
plan_rows AS (
    SELECT m.id, m.name,
           COALESCE(p.lunch, 0) AS lunch,
           COALESCE(p.dinner, 0) AS dinner,
           p.count AS raw_count,
           p.id IS NOT NULL
               AND p.lunch IS NULL
               AND p.dinner IS NULL AS legacy
    FROM core_member m
    LEFT JOIN core_mealplan p
        ON p.member_id = m.id
        AND p.date = (SELECT tomorrow FROM params)
    WHERE m.is_active
),
plan_data AS (
    SELECT jsonb_build_object(
        'date', (SELECT tomorrow::text FROM params),
        'entries', COALESCE(jsonb_agg(jsonb_build_object(
            'member_id', id,
            'name', name,
            'lunch', lunch,
            'dinner', dinner,
            'count', CASE WHEN legacy THEN COALESCE(raw_count, 0)
                          ELSE lunch + dinner END,
            'legacy_count', CASE WHEN legacy THEN COALESCE(raw_count, 0) ELSE 0 END
        ) ORDER BY name), '[]'::jsonb),
        'total', COALESCE(SUM(CASE WHEN legacy THEN COALESCE(raw_count, 0)
                                  ELSE lunch + dinner END), 0),
        'meal_counts', jsonb_build_object(
            'lunch', COALESCE(SUM(lunch), 0),
            'dinner', COALESCE(SUM(dinner), 0)
        ),
        'legacy_total', COALESCE(SUM(CASE WHEN legacy THEN COALESCE(raw_count, 0)
                                          ELSE 0 END), 0)
    ) AS data
    FROM plan_rows
),
shoplist_data AS (
    SELECT COALESCE(jsonb_agg(jsonb_build_object(
        'id', i.id,
        'name', i.name,
        'quantity', i.quantity,
        'done', i.done
    ) ORDER BY i.done, i.id), '[]'::jsonb) AS data
    FROM core_listitem i
    CROSS JOIN params
    WHERE i.date = tomorrow
),
primary_spending AS (
    SELECT s.shopper_id AS member_id, SUM(i.price) AS total
    FROM core_shopping s
    JOIN core_shoppingitem i ON i.shopping_id = s.id
    CROSS JOIN params
    WHERE s.date < tomorrow AND s.shopper_id IS NOT NULL
    GROUP BY s.shopper_id
),
secondary_spending AS (
    SELECT s.second_shopper_id AS member_id, SUM(i.price) AS total
    FROM core_shopping s
    JOIN core_shoppingitem i ON i.shopping_id = s.id
    CROSS JOIN params
    WHERE s.date < tomorrow
        AND s.second_shopper_id IS NOT NULL
        AND s.second_shopper_id IS DISTINCT FROM s.shopper_id
    GROUP BY s.second_shopper_id
),
spending AS (
    SELECT member_id, SUM(total) AS total
    FROM (
        SELECT member_id, total FROM primary_spending
        UNION ALL
        SELECT member_id, total FROM secondary_spending
    ) all_spending
    GROUP BY member_id
),
schedule_row AS (
    SELECT s.id, s.member_id, s.second_member_id
    FROM core_shopschedule s
    CROSS JOIN params
    WHERE s.date = tomorrow
),
unavailable AS (
    SELECT su.member_id
    FROM core_shopschedule_unavailable_members su
    JOIN schedule_row sr ON sr.id = su.shopschedule_id
),
schedule_suggestions AS (
    SELECT m.id AS member_id, m.name, COALESCE(sp.total, 0) AS total
    FROM core_member m
    LEFT JOIN spending sp ON sp.member_id = m.id
    WHERE m.is_active
        AND m.id NOT IN (SELECT member_id FROM unavailable)
),
schedule_primary AS (
    SELECT member_id
    FROM schedule_suggestions
    ORDER BY total, name, member_id
    LIMIT 1
),
schedule_second AS (
    SELECT CASE
        WHEN sr.second_member_id IS NOT NULL
            AND sr.second_member_id <> sp.member_id
            AND sr.second_member_id NOT IN (SELECT member_id FROM unavailable)
            AND sm.is_active
        THEN sr.second_member_id
        ELSE NULL
    END AS member_id
    FROM schedule_row sr
    CROSS JOIN schedule_primary sp
    LEFT JOIN core_member sm ON sm.id = sr.second_member_id
),
schedule_data AS (
    SELECT jsonb_build_object(
        'date', p.tomorrow::text,
        'member_id', sp.member_id,
        'name', pm.name,
        'second_member_id', ss.member_id,
        'second_name', sm.name,
        'suggestions', COALESCE((
            SELECT jsonb_agg(jsonb_build_object(
                'member_id', ssuggestion.member_id,
                'name', ssuggestion.name,
                'total_spent', ssuggestion.total
            ) ORDER BY ssuggestion.total, ssuggestion.name, ssuggestion.member_id)
            FROM schedule_suggestions ssuggestion
        ), '[]'::jsonb),
        'unavailable', COALESCE((
            SELECT jsonb_agg(jsonb_build_object(
                'member_id', m.id,
                'name', m.name
            ) ORDER BY m.name)
            FROM unavailable u
            JOIN core_member m ON m.id = u.member_id
            WHERE m.is_active
        ), '[]'::jsonb)
    ) AS data
    FROM params p
    LEFT JOIN schedule_primary sp ON true
    LEFT JOIN core_member pm ON pm.id = sp.member_id
    LEFT JOIN schedule_second ss ON true
    LEFT JOIN core_member sm ON sm.id = ss.member_id
),
global_manager AS (
    SELECT id, name
    FROM core_member
    WHERE is_global_manager AND is_active
    LIMIT 1
),
month_row AS (
    SELECT m.is_finalized
    FROM core_month m
    CROSS JOIN params
    WHERE m.year = current_year AND m.month = current_month
),
month_data AS (
    SELECT jsonb_build_object(
        'year', p.current_year,
        'month', p.current_month,
        'is_finalized', COALESCE(mr.is_finalized, false),
        'manager_id', gm.id,
        'manager_name', gm.name,
        'can_manage', false
    ) AS data
    FROM params p
    LEFT JOIN month_row mr ON true
    LEFT JOIN global_manager gm ON true
),
dashboard_data AS (
    SELECT jsonb_build_object(
        'today', p.today::text,
        'tomorrow', p.tomorrow::text,
        'summary', sd.data,
        'month', md.data,
        'today_meals', tm.active,
        'today_rate', CASE WHEN tm.all > 0 THEN tmk.total / tm.all ELSE 0 END,
        'today_market', tmk.total,
        'tomorrow_menu', menu.data,
        'plan', pd.data,
        'shoplist', sl.data,
        'shopper', sch.data
    ) AS data
    FROM params p
    CROSS JOIN summary_data sd
    CROSS JOIN today_meal tm
    CROSS JOIN today_market tmk
    CROSS JOIN tomorrow_menu_data menu
    CROSS JOIN plan_data pd
    CROSS JOIN shoplist_data sl
    CROSS JOIN schedule_data sch
    CROSS JOIN month_data md
)
SELECT data::text FROM dashboard_data
"""


def dashboard_postgres(today, tomorrow, summary_year, summary_month):
    get_month(today.year, today.month)
    summary_start, summary_end = month_range(summary_year, summary_month)
    params = [
        today,
        tomorrow,
        summary_start,
        summary_end,
        summary_year,
        summary_month,
        today.year,
        today.month,
    ]
    with connection.cursor() as cursor:
        cursor.execute(DASHBOARD_SQL, params)
        raw_data = cursor.fetchone()[0]
    data = json.loads(raw_data)
    return data


def dashboard_orm(year: int | None = None, month: int | None = None, user=Depends(current_user)):
    today = timezone.localdate()
    tomorrow = today + dt.timedelta(days=1)
    summary_year = today.year if year is None else year
    summary_month = today.month if month is None else month
    with ThreadPoolExecutor(max_workers=8) as pool:
        summary_future = pool.submit(summary, summary_year, summary_month)
        meal_totals_future = pool.submit(
            lambda: MealRecord.objects.filter(date=today).aggregate(
                active=Sum("count", filter=Q(member__is_active=True)),
                all=Sum("count"),
            )
        )
        market_future = pool.submit(
            lambda: ShoppingItem.objects.filter(shopping__date=today).aggregate(
                total=Sum("price"),
            )["total"] or D(0)
        )
        menu_future = pool.submit(
            lambda: DailyMenu.objects.filter(date=tomorrow).first()
        )
        plan_future = pool.submit(plan_for_day, tomorrow, user)
        list_future = pool.submit(get_list, tomorrow, user)

        s = summary_future.result()
        meal_totals = meal_totals_future.result()
        today_market = market_future.result()
        tomorrow_menu = menu_future.result()
        plan = plan_future.result()
        shoplist = list_future.result()

    month = month_info(get_month(today.year, today.month), user)
    shopper = schedule_payload(tomorrow)
    today_meals = meal_totals["active"] or D(0)
    rate_meals = meal_totals["all"] or D(0)
    today_rate = today_market / rate_meals if rate_meals else D(0)
    return dict(today=today.isoformat(), tomorrow=tomorrow.isoformat(), summary=s,
                month=month,
                today_meals=f(today_meals), today_rate=round(float(today_rate), 4),
                today_market=money(today_market),
                tomorrow_menu=dict(
                    lunch=tomorrow_menu.lunch if tomorrow_menu else "",
                    dinner=tomorrow_menu.dinner if tomorrow_menu else "",
                ),
                shopper=shopper, plan=plan, shoplist=shoplist)


@app.get("/api/dashboard")
def dashboard(year: int | None = None, month: int | None = None, user=Depends(current_user)):
    today = timezone.localdate()
    tomorrow = today + dt.timedelta(days=1)
    if (year is None) != (month is None):
        raise HTTPException(400, "Year and month must be provided together.")
    summary_year = today.year if year is None else year
    summary_month = today.month if month is None else month
    if connection.vendor == "postgresql":
        return dashboard_postgres(today, tomorrow, summary_year, summary_month)
    return dashboard_orm(summary_year, summary_month, user)
