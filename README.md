# SME-ERP-X

Reference implementation of an integrated SME ERP architecture:

- **Core ERP** APIs (orders, inventory, procurement, finance) emitting domain events
- **ML service** consuming events for forecasting/anomaly detection
- **Ledger service** providing an append-only, hash-chained audit log
- **Digital twin** service (discrete-event style synchronizer) consuming the same event stream
- **Reproducible experiments + analysis** that export IEEE paper assets (tables/figures)

## Quickstart

Prereqs: Docker + Docker Compose.

Run the full pipeline (build → run → experiment → analyze → export):

```bash
./scripts/run_all.sh
```

Build the IEEE manuscript PDF (optional; uses Dockerized LaTeX or local `latexmk`):

```bash
./scripts/build_paper.sh
```

Outputs land in:

- `experiments/runs/` (raw per-run artifacts)
- `paper-assets/` (generated tables/figures)
- `manuscript/SME_ERP_X_main.tex` auto-includes `paper-assets/` outputs when present

## Services

Default local ports:

- Core ERP: `http://localhost:8000`
- ML: `http://localhost:8001`
- Ledger: `http://localhost:8002`
- Twin: `http://localhost:8003`
- NATS: `nats://localhost:4222`
- Prometheus: `http://localhost:9090`
- Grafana: `http://localhost:3000`

## Reproducibility

See `docs/reproducibility.md`.
