PYTHON ?= python3
.PHONY: demo test check
demo:
	$(PYTHON) -m bisaigou_cli demo

test:
	$(PYTHON) -m unittest discover -s tests

check: test
	$(PYTHON) tools/check_public.py
