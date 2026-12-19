# PlateSync

Meal management app with a React/Vite frontend and a FastAPI API backed by Django ORM.
SQLite is used locally by default; production can use Supabase PostgreSQL.

## Run locally

Requirements: Python, Node.js, and npm.

### Backend — Terminal 1

```sh
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export DEBUG=true
python manage.py migrate
python manage.py createsuperuser  # Only if this database has no admin yet
uvicorn api.main:app --host 127.0.0.1 --port 8000 --reload
```

### Frontend — Terminal 2

```sh
cd frontend
npm install
npm run dev -- --host 127.0.0.1
```

Open <http://127.0.0.1:5173>. API docs: <http://127.0.0.1:8000/docs>.

## Production deployment

Supabase provides the PostgreSQL database for this app; it does not run the existing
Python API or serve the Vite frontend. Deploy the API and frontend on application
hosting services, and configure the API to connect to the Supabase database.

### API service (Render)

Create a Render Web Service from this repository using the included `render.yaml`.
It uses the free instance tier. Configure these values in Render's environment
settings; do not commit them:

- `DATABASE_URL`: Supabase PostgreSQL connection URI. Use the transaction pooler
  (port `6543`) for this API service; the Django configuration disables prepared
  statements and server-side cursors for transaction-pooler compatibility. The URI
  must use `postgresql://` or `postgres://`; SSL is required by default. Enter it
  directly in Render's secret environment settings.
- `PLATESYNC_SECRET_KEY`: Render generates a private value when creating the service.
- `ALLOWED_HOSTS`: the Render API hostname, without `https://`.
- `CORS_ALLOWED_ORIGINS`: the Vercel frontend origin, including `https://`.

Render installs `backend/requirements.txt` and runs Django migrations at service
startup before launching the API. This creates the schema in the Supabase database;
it does not copy records from the local SQLite database.

The API keeps a PostgreSQL connection alive for five minutes and checks it before
reuse. This avoids opening a new transaction-pooler connection for every request,
which significantly reduces dashboard, member, signup, and calculation latency.

To create the first production administrator, set `PLATESYNC_ADMIN_USERNAME` and
`PLATESYNC_ADMIN_PASSWORD` in Render's environment settings, optionally set
`PLATESYNC_ADMIN_EMAIL`, and redeploy. Startup creates the admin only when no
superuser exists; it leaves existing admin credentials unchanged. Remove the
password variable after the account is created if you no longer need it.

Set `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, and
`DEFAULT_FROM_EMAIL` on the API host to enable production password-reset emails.

### Frontend (Vercel)

Import this repository in Vercel, set the Root Directory to `frontend`, and use
`npm run build` with `dist` as the output directory. Set `VITE_API_BASE_URL` in the
Vercel project environment to the Render API origin followed by `/api` (for example,
`https://platesync-api.onrender.com/api`). Redeploy after setting or changing it.
Use the Vercel production origin as `CORS_ALLOWED_ORIGINS` in Render.

Dashboard and meal updates use fewer database round trips, and date-filtered tables
have indexes for common reads. The free Render tier can still sleep between requests;
a cold start may take 50 seconds or more. The local SQLite database is not copied to
Supabase; only the schema is created by migrations.

### iPhone app

The `frontend/ios` directory contains a Capacitor iOS project that loads the
production PlateSync web app. A GitHub Actions workflow builds an unsigned iPhone
IPA on macOS. The artifact can be signed and installed with an Apple Developer
account, AltStore, or Sideloadly. The repository does not contain Apple signing
certificates or provisioning profiles.
# -PlateSync
# -PlateSync
# -PlateSync
# -PlateSync
# -PlateSync
