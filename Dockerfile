# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS build
RUN pip install --no-cache-dir uv==0.13.13
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY configs ./configs
COPY policies ./policies
COPY schemas ./schemas
COPY datasets ./datasets
COPY benchmarks/golden ./benchmarks/golden
RUN uv sync --frozen --no-dev

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS runtime
RUN useradd --create-home --uid 10001 atlas
WORKDIR /app
COPY --from=build /app /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONHASHSEED=0 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
# `atlas run` and `run-all` write the package on the container disk and copy it to the results
# mount at the end: on Docker Desktop, a bind mount made the 500-session run 3.5x slower.
ENV ATLAS_STAGE_DIR=/tmp/atlas-stage
RUN mkdir -p /app/results && chown atlas /app/results
# No USER line: the entrypoint starts as root only to pick a user that can write the results
# mount (bind mounts keep their host owner), then drops privileges before running atlas.
COPY --chmod=0755 docker/entrypoint.sh /usr/local/bin/atlas-entrypoint
ENTRYPOINT ["/usr/local/bin/atlas-entrypoint"]
CMD ["run-all", "--config", "configs/sample.yaml", "--out", "/app/results", "--golden", "benchmarks/golden/sample_logical_hash.txt"]
