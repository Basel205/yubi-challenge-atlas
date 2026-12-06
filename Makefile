.PHONY: lint format-check typecheck schemas-check schemas test check run run-local verify report dashboard benchmark benchmark-stats stress perf scale prove tamper-demo mutation words clean

lint:
	uv run ruff check .

format-check:
	uv run ruff format --check .

typecheck:
	uv run mypy --strict src tests scripts

schemas:
	uv run python scripts/gen_schemas.py

schemas-check:
	uv run python scripts/gen_schemas.py --check

test:
	uv run pytest

run-local:
	uv run atlas run-all --config configs/sample.yaml --out results --golden benchmarks/golden/sample_logical_hash.txt

run:
	docker build -t atlas:local .
	mkdir -p results
	docker run --rm --network none -v "$(CURDIR)/results:/app/results" atlas:local

verify:
	uv run atlas verify results

report:
	uv run atlas report results

dashboard:
	uv run atlas dashboard

benchmark:
	uv run atlas benchmark --seeds 10 --strategies reject_all,static_policy,atlas_mv,atlas_cvar --runs-dir results/benchmark_runs --out benchmarks/results
	uv run atlas benchmark-stats --runs-dir results/benchmark_runs --strategies reject_all,static_policy,atlas_mv,atlas_cvar --out benchmarks/results

perf:
	uv run atlas perf --workers 1,2,4 --sessions 50 --out benchmarks/results

scale:
	uv run atlas perf --config configs/scale_10x.yaml --workers 4 --sessions 50 --name perf_scale_10x --out benchmarks/results

benchmark-stats:
	uv run atlas benchmark-stats --runs-dir results/benchmark_runs --strategies reject_all,static_policy,atlas_mv,atlas_cvar --out benchmarks/results

stress:
	uv run atlas stress --runs-dir results/stress_runs --out benchmarks/results

prove:
	uv run atlas prove --out benchmarks/results

tamper-demo:
	uv run atlas tamper-demo

mutation:
	uv run python -m atlas.adversarial.mutation_runner --workers 6 --out benchmarks/results/mutation_report.json

words:
	uv run python scripts/check_submission_words.py SUBMISSION.md

check: lint format-check typecheck schemas-check test

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov
