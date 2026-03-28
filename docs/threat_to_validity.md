# Threats to Validity

## Construct validity

- Metrics are collected from client-side request timing (`requests.jsonl`) plus service-side snapshots (`service_stats.json`); they represent a synthetic workload rather than production traffic.

## Internal validity

- Services run on a single Docker host; contention (CPU scheduling, disk IO, networking) may affect measured latency/throughput and differs from multi-node deployments.
- Python async runtime and garbage collection may introduce jitter; replications should be increased for tighter confidence intervals.

## External validity

- Workloads and datasets are synthetic by default; results may not generalize to specific SME domains without calibration using real traces.
- Ledger implementation is a lightweight append-only hash chain (not a full permissioned blockchain network); overhead and trust assumptions differ from Hyperledger Fabric deployments.

## Conclusion validity

- Small sample sizes (few replications, short durations) can produce unstable tail-latency estimates. Use longer runs and multiple replications for publication-grade results.

