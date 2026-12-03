PYTHON ?= python3
VENV_DIR ?= .venv
VENV_PYTHON := $(VENV_DIR)/bin/python
VENV_UVICORN := $(VENV_DIR)/bin/uvicorn
VENV_ALEMBIC := $(VENV_DIR)/bin/alembic
REDIS_URL ?= redis://localhost:6379/0

.PHONY: help setup migrate seed redis worker api terminals

help:
	@printf '%s\n' \
	  'Supplyops local commands:' \
	  '  make setup      Create .venv and install dependencies' \
	  '  make migrate    Upgrade an existing local database and register Alembic baseline' \
	  '  make seed       Create a fresh demo database (only when no tables exist)' \
	  '  make terminals  Show the commands to run in separate terminals' \
	  '  make redis      Start Redis, or reuse it if already running' \
	  '  make worker     Start the RQ worker (Terminal 2)' \
	  '  make api        Start the FastAPI server (Terminal 3)'

setup:
	$(PYTHON) -m venv $(VENV_DIR)
	$(VENV_PYTHON) -m pip install -r requirements-dev.txt

migrate:
	$(VENV_PYTHON) -m supplyops_api.migrate
	$(VENV_ALEMBIC) upgrade head

seed:
	$(VENV_PYTHON) -m supplyops_api.seed
	$(VENV_ALEMBIC) upgrade head

terminals:
	@printf '%s\n' \
	  'One-time setup (existing database): make setup && make migrate' \
	  'One-time setup (fresh demo database): make setup && make seed' \
	  '' \
	  'Copy one command into each separate terminal:' \
	  'Terminal 1 — Redis:  make redis' \
	  'Terminal 2 — Worker: make worker' \
	  'Terminal 3 — API:    make api' \
	  '' \
	  'Then open http://127.0.0.1:8000/docs'

redis:
	@if redis-cli -u "$(REDIS_URL)" ping >/dev/null 2>&1; then \
	  printf '%s\n' 'Redis is already running; reusing it.'; \
	else \
	  printf '%s\n' 'Starting local Redis; leave this terminal open.'; \
	  redis-server; \
	fi

worker:
	$(VENV_PYTHON) -m supplyops_api.worker

api:
	$(VENV_UVICORN) supplyops_api.main:app --reload --host 127.0.0.1 --port 8000
