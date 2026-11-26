# PlateSync – Hostel Meal and Household Management

React + Vite (JS) frontend · Django (models, auth, admin, migrations) · FastAPI (REST API) · SQLite

## Run

**Backend** (terminal 1)
```
cd backend
# Local development only (PowerShell: $env:DEBUG = "true")
export DEBUG=true
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser                    # create the initial app admin
uvicorn api.main:app --reload --port 8000              # API docs: http://127.0.0.1:8000/docs
```
**Frontend** (terminal 2)
```
cd frontend
npm install
npm run dev                                            # http://localhost:5173
```
Optional Django admin: `python manage.py createsuperuser` then `python manage.py runserver 8001` -> /admin

## How it works
- Create the initial admin with `python manage.py createsuperuser`. Public sign-ups are regular members and can edit records only after an admin assigns them as a manager for the relevant month.
- Admin assigns each month's **manager**. Only the admin and that month's manager can add or remove
  members, record deposits, meals, shopping, schedules and plans, or finalize the month's report.
  All other signed-in users have view-only access.
- Each active member can submit their own next-day breakfast, lunch, and dinner choices (one serving
  per selected meal). Breakfast and lunch close at 12:00 AM at the start of the meal date; dinner
  closes at 3:00 PM that date. Admins and the assigned manager can update any member's choices after
  those deadlines. Existing aggregate plans remain unchanged until choices are explicitly recorded.
- A shopping trip can record one or two shoppers. The primary suggestion is the eligible member with
  the lowest all-time shopping spend; a joint trip credits its full total to both shoppers. Managers
  can mark someone unavailable for a date to promote the next-lowest eligible member. A second
  scheduled shopper is optional.
- Finalizing a month locks it for everyone except the admin (who can reopen it).
- Signed-in users can change their own username or password from the sidebar after confirming their current password.
- Removing a member deactivates them, so past reports keep their data.
- Admins can reset all app data from any page; this deletes other accounts and all records, but preserves the admin who performs the reset.
- Password reset: development mode returns a code on screen. Production sends the reset user ID and code by email; configure `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, and `DEFAULT_FROM_EMAIL`.
- Before deploying: set `DEBUG = False`, a unique `PLATESYNC_SECRET_KEY` of at least 32 bytes, and a comma-separated `ALLOWED_HOSTS` list. Existing deployments can continue using `RASHAM_SECRET_KEY` as the secret-key setting.

## Formulas (api/main.py -> summary())
Meal rate = total market / total meals · Member cost = meals x rate · Member balance = deposits - cost ·
Remaining fund = total deposits - total market (shown separately from member balances).
# PlateSync-V-0.1.1
# PlateSync-V-0.1.1
