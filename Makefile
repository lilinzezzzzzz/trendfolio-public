.DEFAULT_GOAL := help

SHELL := /bin/sh
PNPM ?= mise exec -- pnpm

.PHONY: help setup setup-backend setup-frontend doctor dev-config dev-api dev-web \
	api-types api-types-check db-check db-upgrade db-backup migrate seed \
	run dev api start status stop restart web build lint format format-check \
	test check e2e market-deps sync report backup context research-sync \
	premarket midday close

help: ## 显示常用命令
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_-]+:.*## / {printf "  %-18s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

setup: setup-backend setup-frontend migrate ## 按锁文件安装前后端依赖并升级数据库

setup-backend:
	uv sync --directory backend --frozen

setup-frontend:
	$(PNPM) --dir frontend install --frozen-lockfile

doctor: ## 只读检查运行环境、工具链与配置一致性
	uv run --directory backend python -m entrypoints.cli doctor

dev-config: ## 生成被 Git 忽略的本地 Vite 联调配置 configs/app.dev.local.toml
	uv run --directory backend python -m entrypoints.cli prepare-dev-config

dev-api: dev-config ## 以 API-only 本地配置前台启动后端，配合 Vite 热更新
	sh entrypoints/service.sh run --config configs/app.dev.local.toml

dev-web: ## 启动 Vite 前端热更新开发服务器
	$(PNPM) --dir frontend dev

api-types: ## 离线导出 OpenAPI 并更新前端 TypeScript 类型
	$(PNPM) --dir frontend api:types

api-types-check: ## 检查前端生成接口类型是否与后端 Schema 一致
	$(PNPM) --dir frontend api:types:check

db-check: ## 在独占临时库重放迁移并比对模型
	uv run --directory backend python -m entrypoints.cli db-check

db-upgrade: ## 显式升级当前配置对应的 SQLite 数据库
	uv run --directory backend python -m entrypoints.cli db-upgrade

db-backup: ## 创建并校验 SQLite 一致性快照
	uv run --directory backend python -m entrypoints.cli db-backup

migrate: db-upgrade

seed:
	uv run --directory backend python -m entrypoints.cli seed private/initial_snapshot.json

run: ## 前台启动应用服务（按 Ctrl+C 停止）
	sh entrypoints/service.sh run

dev api: run

start: ## 后台启动应用服务并验证健康检查
	sh entrypoints/service.sh start

status: ## 查看当前应用服务状态与健康检查
	sh entrypoints/service.sh status

stop: ## 停止当前已登记的应用服务
	sh entrypoints/service.sh stop

restart: ## 预校验配置后重启后台应用服务
	sh entrypoints/service.sh restart

web: dev-web

build: ## 执行前端 TypeScript 类型检查与生产构建
	$(PNPM) --dir frontend build

lint: ## 检查 Shell 语法、后端 Ruff 与前端 ESLint/TypeScript
	sh -n entrypoints/service.sh
	uv run --directory backend ruff check --config pyproject.toml .
	$(PNPM) --dir frontend lint
	$(PNPM) --dir frontend typecheck

format: ## 格式化后端 Python 与前端/Markdown 文件
	uv run --directory backend ruff format --config pyproject.toml .
	$(PNPM) --dir frontend format

format-check: ## 检查后端 Python 与前端/Markdown 格式
	uv run --directory backend ruff format --check --config pyproject.toml .
	$(PNPM) --dir frontend format:check

test: ## 运行后端 pytest 与前端单元测试
	uv run --directory backend pytest
	$(PNPM) --dir frontend test:unit

check: lint format-check db-check ## 运行快速静态、格式、迁移与前端单测门禁
	$(PNPM) --dir frontend test:unit

e2e: ## 运行隔离生产构建与 Playwright Chromium 端到端测试
	$(PNPM) --dir frontend test:e2e

market-deps:
	uv sync --directory backend --frozen

sync:
	uv run --directory backend python -m entrypoints.cli sync

report:
	uv run --directory backend python -m entrypoints.cli report --output private/latest_report.json

backup: db-backup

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

.PHONY: snapshot-check snapshot-validate snapshot-report

snapshot-check: ## 离线检查快照验证条件和今日剩余采样窗口
	sh backend/entrypoints/backend.sh -m entrypoints.snapshot_validation check

snapshot-validate: ## 前台采集当日快照，可用 WINDOW=10:15 选择窗口
	sh backend/entrypoints/backend.sh -m entrypoints.snapshot_validation validate

snapshot-report: ## 离线重建最新批次报告，可用 RUN=日期/批次号 指定
	sh backend/entrypoints/backend.sh -m entrypoints.snapshot_validation report
