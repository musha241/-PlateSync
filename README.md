# PlateSync – Hostel Meal and Household Management

React + Vite (JS) frontend · Django (models, auth, migrations) · FastAPI (REST API) · SQLite locally / PostgreSQL for the hosted demo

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

## Free demo deployment (Vercel + Render)

This deployment is for demos only. Render's free web service sleeps after 15 minutes without traffic,
and its free PostgreSQL database expires after 30 days (with no backups). Do not enter real member,
account, or financial data. The local SQLite database is not copied to the hosted database.

1. Push the project, including `render.yaml` and `frontend/vercel.json`, to GitHub.
2. In Render, create a Blueprint from that repository and select the free services. Set
   `PLATESYNC_ADMIN_USERNAME` and `PLATESYNC_ADMIN_PASSWORD` when prompted; keep the password only
   in Render's environment settings. The service runs migrations and creates the first admin on
   startup. Its API URL is `https://platesync-demo-api-mdabumusharony7.onrender.com`.
3. In Vercel, import the same repository and set the project root directory to `frontend`. Build
   with `npm run build` and output `dist`. The Vercel rewrites send `/api/*` requests to Render and
   route frontend paths to the React app. Use the Vercel-provided URL to sign in.
4. If Render requires a different API service name, update the API URL in both `render.yaml` and
   `frontend/vercel.json` before deploying.

The free Render service also blocks standard SMTP ports, so forgot-password email is unavailable
until an email provider is configured. The admin can still reset member passwords from the Members
page.

## How it works
- Create the initial admin with `python manage.py createsuperuser`. Public sign-ups are regular,
  view-only members until the admin designates an app manager.
- The admin can designate or replace the global **app manager** from the Members page. The manager
  can manage members, credentials, records, plans and reports across all months, including finalized
  months. Only the admin can change the manager designation or reset all app data.
- Adding a member automatically creates a unique login ID and random password. On the Members page,
  existing active accounts without usable credentials are provisioned automatically; initial and
  reset passwords are shown once to the admin or app manager.
- Each active member can submit their own next-day breakfast, lunch, and dinner choices (one serving
  per selected meal). For a meal date, breakfast and lunch close at 12:00 AM at the start of the
  previous calendar date; dinner closes at 3:00 PM on the meal date. Admins and the app manager can
  update any member's choices after those deadlines. Existing aggregate plans remain unchanged until
  choices are explicitly recorded.
- Admins and the app manager can set the planned breakfast, lunch, and dinner dishes for each date
  under Next-day plan; the dashboard displays the menu for tomorrow and the upcoming three days,
  along with tomorrow's expected serving count for each meal.
- A shopping trip can record one or two shoppers. The primary suggestion is the eligible member with
  the lowest all-time shopping spend; a joint trip credits its full total to both shoppers. Managers
  can mark someone unavailable for a date to promote the next-lowest eligible member. A second
  scheduled shopper is optional.
- Finalizing a month locks it for regular members; the admin and app manager can reopen it.
- Signed-in users can manage their display name, round profile picture, username, and password from the Profile page.
- Removing a member deactivates them, so past reports keep their data.
- Admins can reset all app data from any page; this deletes other accounts and all records, but preserves the admin who performs the reset.
- Password reset: development mode returns a code on screen. Production sends the reset user ID and code by email; configure `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, and `DEFAULT_FROM_EMAIL`.
- Before deploying outside the demo blueprint: set `DEBUG = False`, a unique `PLATESYNC_SECRET_KEY`
  of at least 32 bytes, a comma-separated `ALLOWED_HOSTS` list, and a PostgreSQL `DATABASE_URL`.
  Production mode refuses to start without a database URL. Existing deployments can continue using
  `RASHAM_SECRET_KEY` as the secret-key setting.

## Formulas (api/main.py -> summary())
Meal rate = total market / total meals · Member cost = meals x rate · Member balance = deposits - cost ·
Remaining fund = total deposits - total market (shown separately from member balances).
# PlateSync-V-0.1.1
# PlateSync-V-0.1.1
