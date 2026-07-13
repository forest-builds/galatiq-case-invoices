# Galatiq invoice pipeline — thin wrapper around `uv run ...` commands.
# Every target below runs exactly what its comment says; run `make help`
# (or just `make`) to see the full list before running anything.

.DEFAULT_GOAL := help
.PHONY: help build run test run-all inbox escalation-report resolve ui check clean

# Default invoice for `make run` / `make test` when INVOICE= is not given.
INVOICE ?= data/invoices/invoice_1003.txt

help: ## Show this list (target — what it actually runs)
	@echo "Galatiq invoice pipeline — available targets:"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'
	@echo ""
	@echo "Examples:"
	@echo "  make run INVOICE=data/invoices/invoice_1005.json   # live Grok (needs XAI_API_KEY)"
	@echo "  make test INVOICE=data/invoices/invoice_1005.json  # same pipeline, offline"
	@echo "  make resolve INVOICE=INV-1014 DECISION=approve"

build: ## uv sync -- install/lock all pinned dependencies into .venv
	uv sync

run: ## uv run python main.py --invoice_path=$(INVOICE) -- the brief's command; live Grok reasoning (XAI_API_KEY)
	uv run python main.py --invoice_path=$(INVOICE)

test: ## uv run python main.py --invoice_path=$(INVOICE) --offline -- same invoice, deterministic reasoning, no API key
	uv run python main.py --invoice_path=$(INVOICE) --offline

run-all: ## uv run python main.py --all --offline -- process every fixture in data/invoices/, no API key
	uv run python main.py --all --offline

inbox: ## uv run python main.py --inbox -- list invoices currently awaiting human --resolve
	uv run python main.py --inbox

escalation-report: ## uv run python main.py --escalation-report -- historical escalation analysis
	uv run python main.py --escalation-report

resolve: ## uv run python main.py --resolve=$(INVOICE) --decision=$(DECISION) -- close out an escalated invoice
	uv run python main.py --resolve=$(INVOICE) --decision=$(DECISION)

ui: ## uv run uvicorn frontend.api:app --host 127.0.0.1 --port 8000 -- serve the built web UI + API
	uv run uvicorn frontend.api:app --host 127.0.0.1 --port 8000

check: ## ruff lint + full pytest suite -- exactly what CI runs (.github/workflows/tests.yml)
	uv run ruff check backend/core/ backend/adapters/ backend/mcp_server/ backend/db/ backend/main.py frontend/ main.py tests/
	uv run pytest tests/ -v

clean: ## Remove generated runtime artifacts -- inventory.db, reports/, logs/, caches (never touches source or fixtures)
	rm -f inventory.db
	rm -rf reports/ logs/ .pytest_cache .ruff_cache
	find . -name "__pycache__" -not -path "./.venv/*" -exec rm -rf {} + 2>/dev/null || true
