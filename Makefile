.PHONY: help setup dev backend frontend worker worker-check test lint migrate seed docker-up docker-down clean

PY := backend/.venv/bin/python
ifeq ($(OS),Windows_NT)
PY := backend/.venv/Scripts/python.exe
endif

help:
	@echo "Discharge Assistant AI"
	@echo ""
	@echo "  make setup       create backend venv + install backend and frontend deps"
	@echo "  make dev         start backend (8000) + frontend (5180) with health checks"
	@echo "  make backend     FastAPI only (auto-reload)"
	@echo "  make frontend    Vite only"
	@echo "  make worker      pipeline worker (optional; uploads also run inline)"
	@echo "  make worker-check claim one queued job and exit"
	@echo "  make test        backend pytest + frontend vitest"
	@echo "  make lint        ruff check + tsc typecheck"
	@echo "  make migrate     alembic upgrade head"
	@echo "  make seed        reseed demo data (idempotent)"
	@echo "  make docker-up   local PostgreSQL via docker compose"
	@echo "  make clean       remove dev database, storage and build artefacts"

setup:
	cd backend && python3 -m venv .venv
	cd backend && .venv/bin/pip install -e ".[dev]" || cd backend && .venv/Scripts/pip install -e ".[dev]"
	cd frontend && npm install
	cp -n .env.example .env || true
	@echo "Setup complete. Run: make dev"

dev:
	python3 scripts/dev.py

backend:
	cd backend && .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

frontend:
	cd frontend && npm run dev

worker:
	cd backend && .venv/bin/python -m app.pipeline.worker

worker-check:
	cd backend && .venv/bin/python -c "from app.pipeline.worker import run_once; print('processed' if run_once() else 'no jobs')"

test:
	cd backend && .venv/bin/pytest
	cd frontend && npm test

lint:
	cd backend && .venv/bin/ruff check app tests
	cd frontend && npm run typecheck

migrate:
	cd backend && .venv/bin/alembic upgrade head

seed:
	cd backend && .venv/bin/python -c "from app.seed import seed_demo_data; seed_demo_data()"

docker-up:
	docker compose up -d postgres

docker-down:
	docker compose down

clean:
	rm -rf backend/var frontend/dist frontend/.vite
