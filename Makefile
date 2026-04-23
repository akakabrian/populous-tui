.PHONY: all venv run test test-only perf clean

all: venv

venv: .venv/bin/python
.venv/bin/python:
	python3 -m venv .venv
	.venv/bin/pip install -e .

run: venv
	.venv/bin/python populous.py

small: venv
	.venv/bin/python populous.py small

test: venv
	.venv/bin/python -m tests.qa

test-only: venv
	.venv/bin/python -m tests.qa $(PAT)

perf: venv
	.venv/bin/python -m tests.perf

clean:
	rm -rf .venv *.egg-info populous_tui/__pycache__ tests/__pycache__
