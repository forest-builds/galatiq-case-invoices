# Galatiq invoice pipeline — thin wrapper around `uv run ...` commands.
# Run `make help` (or just `make`) to see what each command does. The
# exact underlying command is always the one line inside that target below,
# so nothing here is hidden — read the recipe if you want the technical detail.

.DEFAULT_GOAL := help
.PHONY: help demo build run test run-all inbox escalation-report resolve ui check clean

# Default invoice for `make run` / `make test` when INVOICE= is not given.
INVOICE ?= data/invoices/invoice_1003.txt

help: ## Show this list of commands
	@echo "Galatiq invoice pipeline — available commands:"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'
	@echo ""
	@echo "New here? Just run:  make demo"
	@echo ""
	@echo "Other examples:"
	@echo "  make run INVOICE=data/invoices/invoice_1005.json   # live AI (needs an API key)"
	@echo "  make test INVOICE=data/invoices/invoice_1005.json  # same thing, no API key needed"
	@echo "  make resolve INVOICE=INV-1014 DECISION=approve"

demo: build clean ## START HERE: set up and run the whole thing end to end (uses live AI if you set a key, works fine without one)
	@echo ""
	@if [ -n "$$XAI_API_KEY" ]; then \
		echo ">>> XAI_API_KEY found — using live Grok reasoning"; \
	else \
		echo ">>> No XAI_API_KEY set — using the built-in offline reasoning (no key needed)"; \
	fi
	@echo ""
	@echo ">>> Step 1: process every sample invoice through all 5 agents"
	uv run python main.py --all $(if $(XAI_API_KEY),,--offline)
	@echo ""
	@echo ">>> Step 2: show which invoices are now waiting on a human"
	uv run python main.py --inbox
	@echo ""
	@echo ">>> Step 3: show a summary of what got escalated and why"
	uv run python main.py --escalation-report

build: ## Install everything needed to run the project (do this first)
	uv sync

run: ## Process one invoice using live AI (Grok) reasoning — needs an XAI_API_KEY
	uv run python main.py --invoice_path=$(INVOICE)

test: ## Process one invoice with no API key needed (uses built-in rule-based logic instead of live AI)
	uv run python main.py --invoice_path=$(INVOICE) --offline

run-all: ## Process every sample invoice at once, no API key needed
	uv run python main.py --all --offline

inbox: ## Show invoices that are waiting on a human decision
	uv run python main.py --inbox

escalation-report: ## Show a summary of past escalations and why they happened
	uv run python main.py --escalation-report

resolve: ## Approve or reject an invoice that's waiting for a human decision
	uv run python main.py --resolve=$(INVOICE) --decision=$(DECISION)

ui: ## Start the web dashboard at http://localhost:8000 with a fresh demo ledger (wipes past runs first)
	rm -f inventory.db backend/inventory.db
	rm -rf reports/ logs/
	uv run uvicorn frontend.api:app --host 127.0.0.1 --port 8000

check: ## Run all the automated checks (code style + full test suite) — same as CI
	uv run ruff check backend/core/ backend/adapters/ backend/mcp_server/ backend/db/ backend/main.py frontend/ main.py tests/
	uv run pytest tests/ -v

clean: ## Delete generated files (database, reports, logs, caches) to start fresh
	rm -f inventory.db backend/inventory.db
	rm -rf reports/ logs/ .pytest_cache .ruff_cache
	find . -name "__pycache__" -not -path "./.venv/*" -exec rm -rf {} + 2>/dev/null || true
