VENV := .venv
PYTHON := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
PYTEST := $(VENV)/bin/pytest

.PHONY: test venv clean

$(VENV)/bin/activate:
	python3 -m venv $(VENV)
	$(PIP) install --quiet -e ".[dev]"

venv: $(VENV)/bin/activate

test: venv
	$(PYTEST) tests/ -v
