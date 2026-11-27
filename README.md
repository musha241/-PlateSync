# PlateSync

Local-only meal management app: React/Vite frontend, FastAPI/Django backend, and SQLite at
`backend/db.sqlite3`.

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
# -PlateSync
# -PlateSync
# -PlateSync
# -PlateSync
# -PlateSync
