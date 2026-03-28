# Copilot Instructions for SME-ERP-X

## Project Architecture
- **Modular microservices**: Core ERP, ML, Ledger, and Twin are separate Python services under `services/`, each with its own Dockerfile and API.
- **Event-driven**: Core ERP emits domain events (orders, inventory, etc.) via NATS; ML and Twin consume these for analytics and synchronization.
- **Ledger**: Provides an append-only, hash-chained audit log for traceability.
- **Experiments**: The `experiments/` folder contains experiment configs, runners, and stores all run artifacts in `experiments/runs/`.
- **Paper assets**: Results and figures for the manuscript are generated into `paper-assets/` and auto-included in `manuscript/SME_ERP_X_main.tex`.

## Developer Workflows
- **Full pipeline**: Use `./scripts/run_all.sh` to build, run, experiment, analyze, and export results.
- **Build manuscript**: Use `./scripts/build_paper.sh` to generate the IEEE PDF (requires Docker).
- **Service startup**: All services are orchestrated via `infra/compose/docker-compose.yml`.
- **Testing**: Each service may have a `tests/` directory (e.g., `services/ledger/tests/`).
- **Analysis**: Use scripts in `analysis/` for post-experiment data processing.

## Conventions & Patterns
- **Config**: Each service loads config from its `app/config.py` and `requirements.txt`.
- **Metrics**: All services expose Prometheus metrics endpoints (see `metrics.py`).
- **Observability**: Prometheus and Grafana configs are in `observability/`.
- **Experiments**: Matrix configs in `experiments/matrix.yml` and `experiments/matrix_smoke.yml` define experiment parameters.
- **Artifacts**: All experiment outputs are versioned and reproducible; do not overwrite existing runs.

## Integration Points
- **NATS**: All inter-service communication is via NATS (see `infra/compose/docker-compose.yml`).
- **Prometheus/Grafana**: For monitoring and dashboards, see `observability/`.
- **LaTeX**: Manuscript auto-includes generated tables/figures from `paper-assets/`.

## Examples
- To add a new experiment: create a new config in `experiments/`, run the pipeline, and check `experiments/runs/` for outputs.
- To extend a service: update its `app/` code and config, rebuild via Docker Compose, and verify metrics and logs.

Refer to `README.md` and `docs/` for further details.