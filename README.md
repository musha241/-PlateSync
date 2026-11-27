# PlateSync – Hostel Meal and Household Management

React + Vite (JS) frontend · Django (models, auth, migrations) · FastAPI (REST API) · SQLite for direct local runs / PostgreSQL for Docker, AWS, or Supabase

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
For a Cloudflare Quick Tunnel to the Vite dev server, add its exact hostname (without scheme or
port) to `frontend/.env.local` as `VITE_DEV_ALLOWED_HOSTS=<tunnel-hostname>` and restart Vite when
the temporary hostname changes. If the Docker API uses a non-default host port, set
`VITE_API_PROXY_TARGET=http://127.0.0.1:<api-port>` in that file; keep `VITE_API_BASE_URL` unset so
the browser uses Vite's same-origin `/api` proxy. Do not use `true` or a wildcard host allowlist.
Optional Django admin: `python manage.py createsuperuser` then `python manage.py runserver 8001` -> /admin

## Docker Compose (local API and PostgreSQL)

From the project root:

```
cp .env.example .env
# Replace the example local passwords and secret in .env.
docker compose up --build
```

The API runs at `http://localhost:8000` and its docs at `/docs`. PostgreSQL data is stored in the
`platesync-db` Docker volume; the database port is not exposed to the host. The initial admin is
created from the `PLATESYNC_ADMIN_USERNAME` and `PLATESYNC_ADMIN_PASSWORD` values in `.env`.
Run the frontend separately with `cd frontend && npm install && npm run dev`.

## Vercel frontend + Docker backend

The backend image is built from `backend/Dockerfile`. The container applies database migrations,
creates the initial admin if needed, and starts the FastAPI server. It can connect to PostgreSQL
hosted by RDS or Supabase.

Configure these values in AWS task secrets/environment; never commit production secrets:

- `DEBUG=false`
- `DATABASE_URL` for the RDS or Supabase PostgreSQL database
- `PLATESYNC_SECRET_KEY` (at least 32 bytes)
- `PLATESYNC_ADMIN_USERNAME` and `PLATESYNC_ADMIN_PASSWORD` for initial admin creation
- `ALLOWED_HOSTS` for the API hostname
- `CORS_ALLOWED_ORIGINS` for the exact Vercel site origin
- `PORT=8000` (or the port configured for the container)

Import the repository into Vercel with the project root set to `frontend`. Set
`VITE_API_BASE_URL` to the public API URL ending in `/api` (for example,
`https://api.example.com/api`) and build with `npm run build` to `dist`. Add the Vercel production
domain to AWS `CORS_ALLOWED_ORIGINS`; add preview domains only if they should be allowed.

AWS resources can incur charges. Review current AWS pricing before creating ECS, load-balancer, or
RDS resources. Configure an email provider separately if users need forgot-password email; the
admin can reset member passwords from the Members page.

## Supabase PostgreSQL

Supabase provides the PostgreSQL database; the FastAPI/Django backend still runs in the Docker
container. In the Supabase dashboard, open **Connect** and copy the connection URI. For a persistent
Docker backend on an IPv4-only host, use Supabase's **Session pooler** URI; use the direct URI when
the host supports the project's IPv6 endpoint. Use the actual host, username, and port Supabase
shows. URL-encode reserved characters in the database password.

The `SUPABASE_URL`, publishable key, secret key, and JWKS URL are not PostgreSQL connection
credentials and are not used by this PostgreSQL-only integration. Do not put Supabase API keys in
the frontend or backend environment for this setup.

Set `DATABASE_URL` to that URI in the backend's secret/environment settings. Production settings
already require PostgreSQL and require SSL when `DEBUG=false`. The container runs Django migrations
on startup. For local Compose testing, setting `DATABASE_URL` in `.env` overrides the bundled local
PostgreSQL URL; leave it unset to use the local database. Never put the Supabase database password
in the frontend or commit it to source control.

See Supabase's [PostgreSQL connection guide](https://supabase.com/docs/guides/database/connecting-to-postgres)
for choosing direct versus pooled connections and copying the correct project URI.

## Cloudflare Tunnel for the API

Use this optional Compose overlay when the API host is exposed through a named Cloudflare Tunnel.
The tunnel connector reaches the backend over the Compose network, so the API does not need a
publicly exposed host port.

1. Add a domain you control to Cloudflare and create a remotely-managed tunnel in the Cloudflare
   dashboard. DuckDNS-only hostnames are not Cloudflare zones; use a hostname on a domain managed
   by Cloudflare for a stable published application route.
2. Copy the tunnel token into the ignored `.env` file as `CLOUDFLARED_TUNNEL_TOKEN`. Never commit
   or share the token.
3. Add a published application route in the tunnel dashboard, for example
   `api.example.com` -> `http://backend:8000`. The tunnel route preserves the `/api` path.
4. Configure the API production environment with `DEBUG=false`, a production `DATABASE_URL`, a
   unique `PLATESYNC_SECRET_KEY`, `ALLOWED_HOSTS=api.example.com`, and
   `CORS_ALLOWED_ORIGINS=https://<your-vercel-project>.vercel.app`.
5. In Vercel, set `VITE_API_BASE_URL=https://api.example.com/api`, then redeploy the frontend.
6. Start the stack on the API host:

   ```
   docker compose -f compose.yaml -f compose.cloudflared.yaml up --build -d
   ```

Cloudflare Tunnel establishes outbound connections to Cloudflare, so the API host does not need
inbound port forwarding for the tunnel. Keep production credentials in `.env` or a secrets manager.
Cloudflare Quick Tunnels use temporary hostnames and are for testing, not stable production URLs.

## How it works
- Create the initial admin with `python manage.py createsuperuser`. Public sign-ups are regular,
  view-only members until the admin designates an app manager.
- The admin can designate or replace the global **app manager** from the Members page. The manager
  can manage members, credentials, records, plans and reports across all months, including finalized
  months. Only the admin can change the manager designation or reset all app data.
- Adding a member automatically creates a unique login ID and random password. On the Members page,
  existing active accounts without usable credentials are provisioned automatically; initial and
  reset passwords are shown once to the admin or app manager.
- Each active member can submit 0–20 servings for their next-day breakfast, lunch, and dinner.
  Breakfast closes at 10:00 PM the previous night; lunch and dinner close at 3:00 PM on the meal
  date. Admins and the app manager can update any member's quantities after those deadlines.
  Existing aggregate plans are preserved as legacy totals until choices are explicitly recorded.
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
- Before deploying: set `DEBUG = False`, a unique `PLATESYNC_SECRET_KEY`
  of at least 32 bytes, a comma-separated `ALLOWED_HOSTS` list, and a PostgreSQL `DATABASE_URL`.
  Production mode refuses to start without a database URL. Existing deployments can continue using
  `RASHAM_SECRET_KEY` as the secret-key setting.

## Formulas (api/main.py -> summary())
Meal rate = total market / total meals · Member cost = meals x rate · Member balance = deposits - cost ·
Remaining fund = total deposits - total market (shown separately from member balances).
# PlateSync-V-0.1.1
# PlateSync-V-0.1.1
