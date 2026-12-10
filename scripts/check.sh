#!/usr/bin/env bash
# Fast local quality gate mirroring CI (no Docker, no Playwright). Needs Postgres for backend tests;
# set SENTINEL_TEST_ADMIN_DSN etc. as in .github/workflows/ci.yml, or pass --no-tests.
set -euo pipefail
cd "$(dirname "$0")/.."
run_tests=1; [ "${1:-}" = "--no-tests" ] && run_tests=0
( cd backend
  uv run ruff check app tests && uv run ruff format --check app tests
  uv run mypy app
  uv run python ../scripts/check_env_docs.py
  uv run python -m app.cli export-openapi >/dev/null && git diff --exit-code ../frontend/openapi.json
  python3 ../scripts/gen_api_reference.py --check
  [ $run_tests = 1 ] && uv run pytest -q
  uv run bandit -q -r app -ll )
( cd frontend
  npm run api:generate >/dev/null && git diff --exit-code src/lib/api/schema.d.ts
  npm run lint && npm run typecheck && npm run build )
( cd backend && uv run python -m app.cli evaluate-replay --dataset v1 --min-pass-rate 0.9 >/dev/null )
echo "all checks passed"
