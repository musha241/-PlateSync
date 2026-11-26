"""PlateSync API - FastAPI on top of the Django ORM (models, auth, admin, migrations)."""
import os, sys, calendar, datetime as dt
from decimal import Decimal
from pathlib import Path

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
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from core.models import (Deposit, ListItem, MealPlan, MealRecord, Member, Month, Shopping,
                         ShoppingItem, ShopSchedule)

D = Decimal
app = FastAPI(title="PlateSync API")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])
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


def manager_of(m: Month, user):
    return bool(m.manager_id and m.manager.is_active and m.manager.user_id == user.id)


def require_manage(user, day: dt.date):
    """Admin or the month's assigned manager; finalized months are locked except for admin."""
    m = get_month(day.year, day.month)
    if not (user.is_superuser or manager_of(m, user)):
        raise HTTPException(403, "Only the admin or this month's manager can do this.")
    if m.is_finalized and not user.is_superuser:
        raise HTTPException(403, "This month is finalized and can no longer be changed.")


def require_unlocked(user, day: dt.date):
    month = get_month(day.year, day.month)
    if month.is_finalized and not user.is_superuser:
        raise HTTPException(403, "This month is finalized and can no longer be changed.")


def month_info(m: Month, user):
    return dict(year=m.year, month=m.month, is_finalized=m.is_finalized,
                manager_id=m.manager_id, manager_name=m.manager.name if m.manager_id else None,
                can_manage=user.is_superuser or manager_of(m, user))


def day_entries(Model, d):
    got = {r.member_id: r.count for r in Model.objects.filter(date=d)}
    return [dict(member_id=m.id, name=m.name, count=f(got.get(m.id, 0)))
            for m in Member.objects.filter(is_active=True).order_by("name")]


def save_entries(Model, d, entries):
    valid = set(Member.objects.filter(is_active=True).values_list("id", flat=True))
    with transaction.atomic():
        for e in entries:
            if e.member_id not in valid:
                raise HTTPException(400, f"Unknown member {e.member_id}")
            Model.objects.update_or_create(member_id=e.member_id, date=d, defaults={"count": e.count})


def save_plan_entries(day, entries):
    valid = set(Member.objects.filter(is_active=True).values_list("id", flat=True))
    with transaction.atomic():
        for entry in entries:
            if entry.member_id not in valid:
                raise HTTPException(400, f"Unknown member {entry.member_id}")
            choices = entry.model_dump(exclude={"member_id"})
            MealPlan.objects.update_or_create(
                member_id=entry.member_id,
                date=day,
                defaults={**choices, "count": D(sum(choices.values()))},
            )



def summary(y, m):
    s, e = month_range(y, m)
    dep_by = {r["member"]: r["t"] for r in
              Deposit.objects.filter(date__gte=s, date__lt=e).values("member").annotate(t=Sum("amount"))}
    meal_by = {r["member"]: r["t"] for r in
               MealRecord.objects.filter(date__gte=s, date__lt=e).values("member").annotate(t=Sum("count"))}
    total_dep = sum(dep_by.values(), D(0))
    total_meals = sum(meal_by.values(), D(0))
    total_market = ShoppingItem.objects.filter(shopping__date__gte=s, shopping__date__lt=e) \
        .aggregate(t=Sum("price"))["t"] or D(0)
    rate = total_market / total_meals if total_meals else D(0)          
    ids = set(dep_by) | set(meal_by) | set(Member.objects.filter(is_active=True).values_list("id", flat=True))
    rows = []
    for mem in Member.objects.filter(id__in=ids).order_by("name"):
        dep, n = dep_by.get(mem.id, D(0)), meal_by.get(mem.id, D(0))
        cost = n * rate                                                  
        bal = dep - cost                                                 
        rows.append(dict(member_id=mem.id, name=mem.name, active=mem.is_active, deposit=money(dep),
                         meals=f(n), cost=money(cost), balance=money(bal),
                         status="positive" if bal > D("0.005") else "negative" if bal < D("-0.005") else "settled"))
    return dict(year=y, month=m, total_members=Member.objects.filter(is_active=True).count(),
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


class Forgot(BaseModel):
    email: str


class Reset(BaseModel):
    uid: str
    token: str
    password: str = Field(min_length=6)


def token_for(user):
    exp = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=7)
    return jwt.encode({"sub": str(user.id), "exp": exp}, settings.SECRET_KEY, algorithm="HS256")


def me_payload(user):
    mem = Member.objects.filter(user=user).first()
    today = timezone.localdate()
    m = get_month(today.year, today.month)
    return dict(id=user.id, username=user.username, email=user.email, is_admin=user.is_superuser,
                member_id=mem.id if mem else None, name=mem.name if mem else user.username,
                can_manage_now=user.is_superuser or manager_of(m, user))


@app.post("/api/auth/signup")
def signup(b: SignUp):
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
        Member.objects.create(user=user, name=b.name)
    return dict(token=token_for(user), user=me_payload(user))


@app.post("/api/auth/login")
def login(b: Login):
    user = User.objects.filter(username__iexact=b.username).first() or \
        User.objects.filter(email__iexact=b.username).first()
    if not user or not user.is_active or not user.check_password(b.password):
        raise HTTPException(401, "Wrong username/email or password.")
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
    return dict(username=username, detail="Username updated successfully.")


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
    return dict(detail="App data reset. Your admin login was preserved.")



class MemberIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    phone: str = ""


@app.get("/api/members")
def members(all: bool = False, user=Depends(current_user)):
    qs = Member.objects.all() if all else Member.objects.filter(is_active=True)
    return [dict(id=m.id, name=m.name, phone=m.phone, is_active=m.is_active, has_account=bool(m.user_id),
                 joined=m.joined_at.date().isoformat()) for m in qs.order_by("name")]


@app.post("/api/members")
def add_member(b: MemberIn, user=Depends(current_user)):
    require_manage(user, timezone.localdate())
    m = Member.objects.create(name=b.name.strip(), phone=b.phone.strip())
    return dict(id=m.id, name=m.name)


@app.delete("/api/members/{mid}")
def remove_member(mid: int, user=Depends(current_user)):
    require_manage(user, timezone.localdate())
    m = Member.objects.filter(id=mid, is_active=True).first()
    if not m:
        raise HTTPException(404, "Member not found.")
    with transaction.atomic():
        m.is_active = False
        m.save(update_fields=["is_active"])
        Month.objects.filter(manager=m).update(manager=None)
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
    member_id: int


@app.put("/api/months/{y}/{m}/manager")
def set_manager(y: int, m: int, b: ManagerIn, user=Depends(current_user)):
    if not user.is_superuser:
        raise HTTPException(403, "Only the admin can assign a manager.")
    mo = get_month(y, m)
    if mo.is_finalized:
        raise HTTPException(403, "This month is finalized.")
    mo.manager = Member.objects.filter(id=b.member_id, is_active=True).first()
    if not mo.manager:
        raise HTTPException(404, "Member not found.")
    mo.save()
    return month_info(mo, user)


class FinalizeIn(BaseModel):
    finalized: bool


@app.put("/api/months/{y}/{m}/finalize")
def finalize(y: int, m: int, b: FinalizeIn, user=Depends(current_user)):
    mo = get_month(y, m)
    if b.finalized and not (user.is_superuser or manager_of(mo, user)):
        raise HTTPException(403, "Only the admin or this month's manager can finalize.")
    if not b.finalized and not user.is_superuser:
        raise HTTPException(403, "Only the admin can reopen a finalized month.")
    mo.is_finalized = b.finalized
    mo.save()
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
    return dict(id=d.id)



class Entry(BaseModel):
    member_id: int
    count: Decimal = Field(ge=0, le=20, max_digits=5, decimal_places=1)


class Entries(BaseModel):
    entries: list[Entry]


class PlanEntry(BaseModel):
    member_id: int
    breakfast: bool
    lunch: bool
    dinner: bool


class PlanEntries(BaseModel):
    entries: list[PlanEntry]


class MealChoices(BaseModel):
    model_config = ConfigDict(extra="forbid")

    breakfast: bool
    lunch: bool
    dinner: bool


@app.get("/api/meals/{day}")
def meals_for_day(day: dt.date, user=Depends(current_user)):
    rows = day_entries(MealRecord, day)
    return dict(date=day.isoformat(), entries=rows, total=sum(r["count"] for r in rows))


@app.put("/api/meals/{day}")
def save_meals(day: dt.date, b: Entries, user=Depends(current_user)):
    require_manage(user, day)
    save_entries(MealRecord, day, b.entries)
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
        legacy = bool(plan and all(getattr(plan, meal) is None for meal in ("breakfast", "lunch", "dinner")))
        choices = {
            meal: getattr(plan, meal) if plan and getattr(plan, meal) is not None else False
            for meal in ("breakfast", "lunch", "dinner")
        }
        count = f(plan.count) if legacy else sum(choices.values())
        rows.append(dict(member_id=member.id, name=member.name, **choices, count=count,
                         legacy_count=f(plan.count) if legacy else 0))
    return dict(date=day.isoformat(), entries=rows, total=sum(r["count"] for r in rows))


@app.put("/api/plan/{day}")
def save_plan(day: dt.date, b: PlanEntries, user=Depends(current_user)):
    require_manage(user, day)
    save_plan_entries(day, b.entries)
    return plan_for_day(day, user)


def meal_cutoffs(day):
    tz = timezone.get_current_timezone()
    breakfast_lunch = timezone.make_aware(dt.datetime.combine(day, dt.time.min), tz)
    dinner = timezone.make_aware(dt.datetime.combine(day, dt.time(15)), tz)
    return {
        "breakfast": breakfast_lunch,
        "lunch": breakfast_lunch,
        "dinner": dinner,
    }


def my_plan_payload(day, member, user):
    plan = MealPlan.objects.filter(member=member, date=day).first()
    cutoffs = meal_cutoffs(day)
    now = timezone.localtime()
    month = Month.objects.filter(year=day.year, month=day.month).first()
    month_open = not month or not month.is_finalized or user.is_superuser
    choices = {
        meal: bool(getattr(plan, meal)) if plan and getattr(plan, meal) is not None else False
        for meal in ("breakfast", "lunch", "dinner")
    }
    return dict(
        date=day.isoformat(),
        member_id=member.id,
        **choices,
        editable={meal: month_open and now < cutoff for meal, cutoff in cutoffs.items()},
        deadlines={meal: cutoff.isoformat() for meal, cutoff in cutoffs.items()},
        legacy_count=f(plan.count) if plan and all(
            getattr(plan, meal) is None for meal in ("breakfast", "lunch", "dinner")) else 0,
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
        meal: bool(getattr(plan, meal)) if plan and getattr(plan, meal) is not None else False
        for meal in ("breakfast", "lunch", "dinner")
    }
    requested = b.model_dump()
    now = timezone.localtime()
    cutoffs = meal_cutoffs(day)
    locked_changes = [meal for meal, cutoff in cutoffs.items()
                      if now >= cutoff and requested[meal] != previous[meal]]
    if locked_changes:
        names = ", ".join(meal.capitalize() for meal in locked_changes)
        raise HTTPException(403, f"The deadline has passed for: {names}.")
    legacy = bool(plan and all(getattr(plan, meal) is None for meal in ("breakfast", "lunch", "dinner")))
    if legacy and any(now >= cutoff for cutoff in cutoffs.values()) and requested == previous:
        return my_plan_payload(day, member, user)
    MealPlan.objects.update_or_create(
        member=member,
        date=day,
        defaults={**requested, "count": D(sum(requested.values()))},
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
    return dict(detail="deleted")



class ScheduleIn(BaseModel):
    second_member_id: int | None = None


class AvailabilityIn(BaseModel):
    member_id: int
    unavailable: bool


def ranked_shoppers(day, excluded_ids):
    totals = {}
    trips = (Shopping.objects.filter(date__lt=day)
             .annotate(total=Sum("items__price"))
             .values("shopper_id", "second_shopper_id", "total"))
    for trip in trips:
        total = trip["total"] or D(0)
        for mid in {trip["shopper_id"], trip["second_shopper_id"]} - {None}:
            totals[mid] = totals.get(mid, D(0)) + total

    members = list(Member.objects.filter(is_active=True).exclude(id__in=excluded_ids))
    members.sort(key=lambda member: (totals.get(member.id, D(0)), member.name.casefold(), member.id))
    return [
        dict(member_id=member.id, name=member.name, total_spent=money(totals.get(member.id, D(0))))
        for member in members
    ]


def refresh_schedule(day):
    schedule = ShopSchedule.objects.filter(date=day).first()
    excluded_ids = set(schedule.unavailable_members.values_list("id", flat=True)) if schedule else set()
    suggestions = ranked_shoppers(day, excluded_ids)
    primary_id = suggestions[0]["member_id"] if suggestions else None

    if schedule is None:
        if primary_id is None:
            return None, suggestions
        schedule = ShopSchedule.objects.create(date=day, member_id=primary_id)
    else:
        schedule.member_id = primary_id
        second_is_inactive = schedule.second_member_id and not Member.objects.filter(
            id=schedule.second_member_id, is_active=True).exists()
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
    return li(ListItem.objects.create(date=day, name=b.name.strip(), quantity=b.quantity.strip()))


@app.patch("/api/shoplist/item/{iid}")
def patch_list_item(iid: int, b: ListPatch, user=Depends(current_user)):
    it = ListItem.objects.filter(id=iid).first()
    if not it:
        raise HTTPException(404, "Item not found.")
    require_manage(user, it.date)
    for k, v in b.model_dump(exclude_none=True).items():
        setattr(it, k, v)
    it.save()
    return li(it)


@app.delete("/api/shoplist/item/{iid}")
def delete_list_item(iid: int, user=Depends(current_user)):
    it = ListItem.objects.filter(id=iid).first()
    if not it:
        raise HTTPException(404, "Item not found.")
    require_manage(user, it.date)
    it.delete()
    return dict(detail="deleted")



@app.get("/api/summary")
def get_summary(year: int, month: int, user=Depends(current_user)):
    return dict(summary(year, month), daily=daily_rows(year, month))


@app.get("/api/dashboard")
def dashboard(user=Depends(current_user)):
    today = timezone.localdate()
    tomorrow = today + dt.timedelta(days=1)
    s = summary(today.year, today.month)
    today_meals = sum(r["count"] for r in day_entries(MealRecord, today))
    plan = plan_for_day(tomorrow, user)
    day_row = next((r for r in daily_rows(today.year, today.month) if r["date"] == today.isoformat()), None)
    return dict(today=today.isoformat(), tomorrow=tomorrow.isoformat(), summary=s,
                month=month_info(get_month(today.year, today.month), user),
                today_meals=today_meals, today_rate=day_row["rate"] if day_row else 0,
                today_market=day_row["market"] if day_row else 0,
                shopper=schedule_payload(tomorrow), plan=plan, shoplist=get_list(tomorrow, user))
