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
docker compose -f docker-compose.full.yml up --build
```

The frontend is available at `http://localhost:3000`; the Python API listens at
`http://localhost:8000`. Set `BOVIS_BOOTSTRAP_PASSWORD` securely in your shell,
then create the first administrator after the stack is healthy:

```bash
docker compose -f docker-compose.full.yml exec \
  -e BOVIS_BOOTSTRAP_PASSWORD \
  backend python -m bovis bootstrap-admin \
  --email admin@example.com \
  --display-name "Farm Administrator"
```

This Compose configuration is for local development only; do not expose it as
a production deployment. Its PostgreSQL credentials and default signing key
are development conveniences.
