.PHONY: test demo
test:
	python3 -m unittest -v
	cd phone && python3 test.py
	node --check integrations/check.mjs
	node --check integrations/prepare-prod.cjs
	node --check tools/export.js
demo:
	python3 data.py demo
