.PHONY: contracts check-contracts

# Regenerate apps/web/src/lib/contracts.ts from contracts.py (GIT-ADR-016).
# Requires the API's Python env to be available.
contracts:
	python3 scripts/gen_contracts.py --out apps/web/src/lib/contracts.ts

# CI gate: regenerate to a temp file and fail if it differs from the committed copy.
check-contracts:
	python3 scripts/gen_contracts.py > /tmp/_contracts_gen.ts
	diff /tmp/_contracts_gen.ts apps/web/src/lib/contracts.ts || \
	  (echo "contracts.ts is out of date — run 'make contracts'" && exit 1)
