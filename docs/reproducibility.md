# Reproducibility

## Prerequisites

- Docker + Docker Compose

## One-command pipeline

From the repository root:

```bash
./scripts/run_all.sh
```

This performs:

1. `docker compose up -d --build` (services + observability)
2. Seeds baseline inventory into Core ERP
3. Runs the experiment matrix in `experiments/matrix.yml`
4. Analyzes raw outputs and exports tables/figures to `paper-assets/`

## Outputs

- Raw artifacts per run: `experiments/runs/<run-name>/`
  - `cases/<case-id>/requests.jsonl` (per-request latency samples)
  - `cases/<case-id>/service_stats.json` (ML/Twin/Ledger snapshots)
- Paper assets: `paper-assets/`
  - `tables/experiment_results.csv`
  - `tables/experiment_summary.tex` (LaTeX-ready)
  - `tables/financial_summary.csv`
  - `tables/financial_summary.tex` (LaTeX-ready)
  - `tables/results_macros.tex` (LaTeX macros for key numbers)
  - `figures/*.png`

## Controlling randomness

Experiment seeds are derived from:

- `experiments/matrix.yml:base_seed`
- case index within the matrix
- replication index

Warmup and replications:

- `experiments/matrix.yml:warmup_seconds` is discarded from the start of each case when computing summary latency/throughput.
- `experiments/matrix.yml:replications` controls repeats per factor combination.

You can override duration/replications (useful for CI/smoke runs):

```bash
docker compose -f infra/compose/docker-compose.yml --profile tools run --rm runner \
  python experiments/run_matrix.py --matrix experiments/matrix.yml --out experiments/runs/smoke --max-cases 1 --duration-seconds 3 --replications 1
```

Or use the provided small matrix:

```bash
docker compose -f infra/compose/docker-compose.yml --profile tools run --rm runner \
  python experiments/run_matrix.py --matrix experiments/matrix_smoke.yml --out experiments/runs/smoke
```

## Hardware assumptions

The default settings target a laptop-class machine. If you see timeouts or high error rates:

- Reduce `experiments/matrix.yml:workloads.*.concurrency`
- Reduce `experiments/matrix.yml:duration_seconds`

## Building the manuscript PDF

After generating `paper-assets/` (or to compile with placeholders), run:

```bash
./scripts/build_paper.sh
```

This builds `manuscript/SME_ERP_X_main.pdf` using a Dockerized LaTeX toolchain (`blang/latex:ubuntu`) when Docker is available, or falls back to a local `latexmk`/TeX installation.
