# Developer task runner. Override the interpreter with `make PY=python3.12 ...`.
PY ?= python3
VENV := .venv
BIN := $(VENV)/bin

.DEFAULT_GOAL := help

.PHONY: help
help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "} {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

$(VENV): ## Create the virtual environment
	$(PY) -m venv $(VENV)

.PHONY: setup
setup: $(VENV) ## Create venv and install the package + dev tools
	$(BIN)/pip install --upgrade pip
	$(BIN)/pip install -e ".[dev]"

.PHONY: test
test: ## Run the full unittest suite (no data dependency)
	$(BIN)/python -m unittest discover -v

.PHONY: lint
lint: ## Lint with ruff
	$(BIN)/ruff check src scripts tests strategies

.PHONY: format
format: ## Auto-format with ruff
	$(BIN)/ruff format src scripts tests strategies

.PHONY: check
check: lint test ## Lint then test (what CI runs)

.PHONY: clean
clean: ## Remove caches and build artifacts
	rm -rf build dist *.egg-info .ruff_cache .mypy_cache .pytest_cache
	find . -type d -name __pycache__ -prune -exec rm -rf {} +

.PHONY: data
data: ## How to (re)build the dataset
	@echo "The 2.8 GB dataset is not committed. See data/README.md to rebuild it"
	@echo "via scripts/download_*.py and 'hca-backtest build-market-files'."
