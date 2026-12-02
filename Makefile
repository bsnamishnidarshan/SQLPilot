.PHONY: setup index eval test lint load-test dev

setup:
	cd backend && python data/seed_enterprise_db.py && alembic upgrade head
	cd frontend && npm ci

index:
	cd backend && python scripts/build_indexes.py

eval:
	cd backend && python scripts/run_eval.py

test:
	cd backend && pytest -v

lint:
	cd backend && ruff check . && mypy app
	cd frontend && npm run typecheck && npm run lint

load-test:
	locust -f load_tests/locustfile.py --host http://localhost:8000 --headless -u 15 -r 5 -t 30s

dev:
	docker compose up --build
