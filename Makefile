SHELL := /bin/sh

.PHONY: setup setup-backend setup-frontend migrate seed dev api start status stop restart web test build market-deps sync report backup context research-sync premarket midday close
setup: setup-backend setup-frontend migrate
setup-backend:
	uv sync --directory backend --frozen
setup-frontend:
	pnpm --dir frontend install --frozen-lockfile
migrate:
	uv run --directory backend python -m entrypoints.cli db-upgrade
seed:
	uv run --directory backend python -m entrypoints.cli seed private/initial_snapshot.json
dev api:
	sh entrypoints/service.sh run
start status stop restart:
	sh entrypoints/service.sh $@
web:
	pnpm --dir frontend dev
test:
	uv run --directory backend pytest
build:
	pnpm --dir frontend build
market-deps:
	uv sync --directory backend --frozen
sync:
	uv run --directory backend python -m entrypoints.cli sync
report:
	uv run --directory backend python -m entrypoints.cli report --output private/latest_report.json
backup:
	uv run --directory backend python -m entrypoints.cli db-backup
context:
	sh backend/entrypoints/research.sh context
research-sync:
	sh backend/entrypoints/research.sh sync
premarket:
	sh backend/entrypoints/research.sh analyze --slot premarket
midday:
	sh backend/entrypoints/research.sh analyze --slot midday
close:
	sh backend/entrypoints/research.sh analyze --slot close
