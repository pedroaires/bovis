# Bovis

Monorepo containing the **Bovis** application: backend API and web frontend.

## Structure

```
bovis/
├── backend/    # Spring Boot application (Java 11, Maven, PostgreSQL)
├── backend-python/ # FastAPI replacement backend (Python 3.12, PostgreSQL)
└── frontend/   # Vue 3 application (Vuetify, Axios)
```

---

## Getting Started

### Python backend (`backend-python/`)

Requirements: Python 3.12+ and `uv`

```bash
cd backend-python
uv sync
uv run python -m bovis serve
```

API documentation is available at `http://localhost:8000/docs`.

The previous Java backend remains under `backend/` for reference; the full-stack
Docker Compose setup below runs the Python backend.

### Frontend (`frontend/`)

Requirements: Node.js (v16+) and npm

```bash
cd frontend
npm install
npm run serve
```

The frontend application will run on `http://localhost:3000`.

### Full stack with Docker Compose

The local full-stack Compose file runs PostgreSQL, the Python API, and the Vue
development server:

```bash
cp .env.example .env
```

Set `BOVIS_BOOTSTRAP_PASSWORD` in `.env` to a strong local development password,
then start the stack:

```bash
docker compose -f docker-compose.full.yml up --build -d
docker compose -f docker-compose.full.yml up -d --no-deps --wait \
  --wait-timeout 240 frontend
```

The second command waits until the frontend HTTP healthcheck succeeds. The
frontend is available at `http://localhost:3000`; the Python API listens at
`http://localhost:8000`. Compose creates the first administrator from the
bootstrap values in `.env` after the API is healthy. On later starts, it leaves
existing accounts unchanged. Check startup with
`docker compose -f docker-compose.full.yml ps` and follow logs with
`docker compose -f docker-compose.full.yml logs -f`.

To populate the development database with example breeds, cattle, purchase and
sale transactions, and weighings, run:

```bash
docker compose -f docker-compose.full.yml exec backend \
  uv run --frozen --no-dev python -m bovis seed-demo
```

The command is safe to repeat and does not delete existing records. Sign in to
the frontend using the bootstrap email and password from `.env`.

This Compose configuration is for local development only; do not expose it as
a production deployment. Its PostgreSQL credentials and default signing key
are development conveniences.
