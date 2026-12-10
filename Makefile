.PHONY: env up down build migrate seed test reset demo logs

COMPOSE = docker compose

env:
	@test -f .env || (sed "s|^JWT_SECRET=.*|JWT_SECRET=$$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')|" .env.example > .env && echo ".env created")

up: env
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

build:
	$(COMPOSE) build

migrate:
	$(COMPOSE) run --rm api alembic upgrade head

seed:
	$(COMPOSE) run --rm api python -m scripts.seed

test:
	$(COMPOSE) run --rm api pytest -q

# Drops every table, re-runs all migrations and reseeds (local/dev only).
reset:
	@grep -q '^DATABASE_URL=.*@db:5432/' .env || { 	  echo "DATABASE_URL is NOT the local Docker database. reset will DELETE ALL DATA in it."; 	  read -p "Type WIPE to continue: " ans; [ "$$ans" = "WIPE" ] || { echo "Cancelled."; exit 1; }; }
	$(COMPOSE) run --rm api alembic downgrade base
	$(COMPOSE) run --rm api alembic upgrade head
	$(COMPOSE) run --rm api python -m scripts.seed

# Runs the whole demo loop through the API (after `make reset`).
demo:
	$(COMPOSE) run --rm api python -m scripts.demo_flow

logs:
	$(COMPOSE) logs -f api
