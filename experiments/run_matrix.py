from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import itertools
import json
import os
from pathlib import Path
import random
import shutil
import string
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

import httpx
import yaml


def utc_now_compact() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def safe_slug(value: str) -> str:
    allowed = set(string.ascii_letters + string.digits + "-_.=")
    cleaned = "".join(ch if ch in allowed else "_" for ch in value)
    return cleaned[:200]


def quantile(values: List[float], q: float) -> Optional[float]:
    if not values:
        return None
    s = sorted(values)
    idx = int(round((len(s) - 1) * q))
    idx = max(0, min(idx, len(s) - 1))
    return float(s[idx])


def ensure_empty_dir(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class Workload:
    name: str
    concurrency: int


@dataclass(frozen=True)
class Factors:
    ledger_mode: str
    twin_mode: str
    ml_mode: str
    workload: Workload


def load_matrix(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def factor_product(factors: Dict[str, List[str]], workloads: Dict[str, Workload]) -> Iterable[Factors]:
    for ledger_mode, twin_mode, ml_mode, workload_name in itertools.product(
        factors["ledger_mode"], factors["twin_mode"], factors["ml_mode"], factors["workload"]
    ):
        yield Factors(
            ledger_mode=str(ledger_mode),
            twin_mode=str(twin_mode),
            ml_mode=str(ml_mode),
            workload=workloads[str(workload_name)],
        )


def case_id(f: Factors, rep: int) -> str:
    return safe_slug(
        f"ledger={f.ledger_mode}__twin={f.twin_mode}__ml={f.ml_mode}__workload={f.workload.name}__rep={rep}"
    )


def make_run_id(prefix: str, f: Factors, rep: int) -> str:
    return safe_slug(
        f"{prefix}__ledger={f.ledger_mode}__twin={f.twin_mode}__ml={f.ml_mode}__workload={f.workload.name}__rep={rep}"
    )


async def post_json(client: httpx.AsyncClient, url: str, *, json_body: Dict[str, Any], headers: Dict[str, str]):
    resp = await client.post(url, json=json_body, headers=headers)
    resp.raise_for_status()
    return resp.json()


async def _retry(coro_fn, *, retries: int = 5, delay: float = 3.0):
    """Retry an async callable up to *retries* times on transient errors."""
    for attempt in range(retries):
        try:
            return await coro_fn()
        except (httpx.ConnectError, httpx.ReadTimeout, httpx.PoolTimeout) as exc:
            if attempt == retries - 1:
                raise
            wait = delay * (attempt + 1)
            print(f"  [retry {attempt+1}/{retries}] {type(exc).__name__} - retrying in {wait}s")
            await asyncio.sleep(wait)


async def reset_all(
    client: httpx.AsyncClient,
    *,
    core_erp_url: str,
    ledger_url: str,
    ml_url: str,
    twin_url: str,
    admin_token: str,
    run_id: str,
) -> None:
    headers = {"X-Admin-Token": admin_token}
    # Send run_id=null to clear ALL in-memory state (not just the upcoming run_id).
    # This ensures no stale data from previous cases leaks into the new case.
    async def _do():
        await asyncio.gather(
            post_json(client, f"{core_erp_url}/admin/reset", json_body={}, headers=headers),
            post_json(client, f"{ledger_url}/admin/reset", json_body={}, headers=headers),
            post_json(client, f"{ml_url}/admin/reset", json_body={}, headers=headers),
            post_json(client, f"{twin_url}/admin/reset", json_body={}, headers=headers),
        )
    await _retry(_do)


async def seed_core(
    client: httpx.AsyncClient,
    *,
    core_erp_url: str,
    admin_token: str,
    inventory: Dict[str, int],
) -> None:
    await post_json(
        client,
        f"{core_erp_url}/admin/seed",
        json_body={"inventory": inventory},
        headers={"X-Admin-Token": admin_token},
    )


def random_sku(rng: random.Random, skus: List[str]) -> str:
    return skus[rng.randrange(0, len(skus))]


def pick_endpoint(rng: random.Random, *, progress: float) -> str:
    # Simple non-stationary mix to make forecasting meaningful (ramp-up in order volume).
    p = max(0.0, min(float(progress), 1.0))
    finance_p = 0.10
    orders_p = 0.65 + (0.15 * p)  # 0.65 -> 0.80
    inventory_p = max(0.0, 1.0 - finance_p - orders_p)

    x = rng.random()
    if x < orders_p:
        return "orders"
    if x < (orders_p + inventory_p):
        return "inventory"
    return "finance"


async def worker(
    *,
    worker_id: int,
    client: httpx.AsyncClient,
    start_at: float,
    stop_at: float,
    duration_s: float,
    rng: random.Random,
    base_headers: Dict[str, str],
    core_erp_url: str,
    skus: List[str],
    out_queue: "asyncio.Queue[Optional[Dict[str, Any]]]",
) -> None:
    while time.perf_counter() < stop_at:
        progress = (time.perf_counter() - start_at) / max(duration_s, 1e-9)
        endpoint = pick_endpoint(rng, progress=progress)
        url: str
        body: Dict[str, Any]
        if endpoint == "orders":
            sku = random_sku(rng, skus)
            body = {"sku": sku, "quantity": rng.randint(1, 5), "unit_price": round(rng.uniform(5.0, 50.0), 2)}
            url = f"{core_erp_url}/orders"
        elif endpoint == "inventory":
            sku = random_sku(rng, skus)
            # Create an overlapping distribution to avoid trivial thresholding:
            # - typical small adjustments
            # - periodic legitimate restocks (large but *not* anomalies)
            # - rare anomalous spikes
            restock = rng.random() < 0.10
            is_anomaly = False
            delta = rng.randint(-50, 50)
            if restock:
                delta = rng.randint(200, 800)
            elif rng.random() < 0.05:
                is_anomaly = True
                delta = rng.choice([-1, 1]) * rng.randint(600, 2000)
            body = {"sku": sku, "delta": delta, "is_synthetic_anomaly": is_anomaly}
            url = f"{core_erp_url}/inventory/adjust"
        else:
            body = {"account": "CASH", "amount": round(rng.uniform(-250.0, 250.0), 2), "memo": "synthetic"}
            url = f"{core_erp_url}/finance/postings"

        start = time.perf_counter()
        status = 0
        err: Optional[str] = None
        try:
            resp = await client.post(url, json=body, headers=base_headers)
            status = resp.status_code
        except Exception as e:
            err = type(e).__name__
        latency_ms = (time.perf_counter() - start) * 1000.0
        await out_queue.put(
            {
                "t_monotonic": start,
                "worker": worker_id,
                "endpoint": endpoint,
                "status": status,
                "latency_ms": latency_ms,
                "error": err,
            }
        )


async def writer(path: Path, q: "asyncio.Queue[Optional[Dict[str, Any]]]") -> None:
    with path.open("w", encoding="utf-8") as f:
        while True:
            item = await q.get()
            try:
                if item is None:
                    return
                f.write(json.dumps(item, ensure_ascii=False) + "\n")
            finally:
                q.task_done()


def summarize_requests(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not records:
        return {"errors": 0, "endpoints": {}}
    return summarize_requests_with_warmup(records, warmup_seconds=0.0)


def summarize_requests_with_warmup(records: List[Dict[str, Any]], *, warmup_seconds: float) -> Dict[str, Any]:
    by_endpoint: Dict[str, List[float]] = {}
    errors = 0
    start_t = min(float(r.get("t_monotonic", 0.0) or 0.0) for r in records)
    cutoff = start_t + max(0.0, float(warmup_seconds))
    for r in records:
        if float(r.get("t_monotonic", 0.0) or 0.0) < cutoff:
            continue
        if r.get("status") != 200:
            errors += 1
        by_endpoint.setdefault(str(r.get("endpoint")), []).append(float(r.get("latency_ms", 0.0)))
    summary: Dict[str, Any] = {"errors": errors, "endpoints": {}}
    for endpoint, latencies in by_endpoint.items():
        summary["endpoints"][endpoint] = {
            "count": len(latencies),
            "p50_ms": quantile(latencies, 0.50),
            "p95_ms": quantile(latencies, 0.95),
        }
    return summary


async def fetch_stats(client: httpx.AsyncClient, url: str, *, params: Dict[str, str] | None = None) -> Dict[str, Any]:
    async def _do():
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        return resp.json()
    return await _retry(_do)


async def run_case(
    *,
    out_dir: Path,
    f: Factors,
    rep: int,
    duration_s: int,
    warmup_s: float,
    seed: int,
    core_erp_url: str,
    ledger_url: str,
    ml_url: str,
    twin_url: str,
    admin_token: str,
    run_prefix: str,
) -> Dict[str, Any]:
    cid = case_id(f, rep)
    case_dir = out_dir / "cases" / cid
    case_dir.mkdir(parents=True, exist_ok=True)

    run_id = make_run_id(run_prefix, f, rep)
    rng = random.Random(seed)

    limits = httpx.Limits(max_connections=200, max_keepalive_connections=50)
    async with httpx.AsyncClient(timeout=10.0, limits=limits) as client:
        await reset_all(
            client,
            core_erp_url=core_erp_url,
            ledger_url=ledger_url,
            ml_url=ml_url,
            twin_url=twin_url,
            admin_token=admin_token,
            run_id=run_id,
        )
        await seed_core(
            client,
            core_erp_url=core_erp_url,
            admin_token=admin_token,
            inventory={f"SKU-{i}": 1_000 for i in range(1, 11)},
        )

        base_headers = {
            "X-Run-Id": run_id,
            "X-Ledger-Mode": f.ledger_mode,
            "X-ML-Mode": f.ml_mode,
            "X-Twin-Mode": f.twin_mode,
        }

        q: asyncio.Queue[Optional[Dict[str, Any]]] = asyncio.Queue(maxsize=100_000)
        writer_task = asyncio.create_task(writer(case_dir / "requests.jsonl", q))
        start_at = time.perf_counter()
        stop_at = start_at + float(duration_s)

        workers = [
            asyncio.create_task(
                worker(
                    worker_id=i,
                    client=client,
                    start_at=start_at,
                    stop_at=stop_at,
                    duration_s=float(duration_s),
                    rng=random.Random(rng.randint(0, 2**31 - 1)),
                    base_headers=base_headers,
                    core_erp_url=core_erp_url,
                    skus=[f"SKU-{i}" for i in range(1, 11)],
                    out_queue=q,
                )
            )
            for i in range(int(f.workload.concurrency))
        ]

        await asyncio.gather(*workers)
        await q.put(None)
        await writer_task

        # Allow NATS event queue to drain so ML/Twin services finish processing.
        await asyncio.sleep(2.0)

        records: List[Dict[str, Any]] = []
        with (case_dir / "requests.jsonl").open("r", encoding="utf-8") as rf:
            for line in rf:
                records.append(json.loads(line))

        request_summary = summarize_requests_with_warmup(records, warmup_seconds=warmup_s)
        elapsed_s = max(0.001, float(duration_s) - float(warmup_s))
        total_requests = sum(v["count"] for v in request_summary["endpoints"].values())
        throughput_rps = float(total_requests) / elapsed_s if elapsed_s > 0 else None

        service_stats = {
            "ledger": await fetch_stats(client, f"{ledger_url}/stats"),
            "ml": await fetch_stats(client, f"{ml_url}/stats", params={"run_id": run_id}),
            "twin": await fetch_stats(client, f"{twin_url}/stats", params={"run_id": run_id}),
            "core": await fetch_stats(client, f"{core_erp_url}/stats", params={"x_run_id": run_id}),
        }
        (case_dir / "service_stats.json").write_text(json.dumps(service_stats, indent=2), encoding="utf-8")

    config = {
        "run_id": run_id,
        "seed": seed,
        "rep": rep,
        "duration_seconds": duration_s,
        "warmup_seconds": warmup_s,
        "factors": {
            "ledger_mode": f.ledger_mode,
            "twin_mode": f.twin_mode,
            "ml_mode": f.ml_mode,
            "workload": f.workload.name,
            "concurrency": f.workload.concurrency,
        },
    }
    (case_dir / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")

    return {
        "case_id": cid,
        "run_id": run_id,
        "rep": rep,
        "seed": seed,
        "duration_seconds": duration_s,
        "throughput_rps": throughput_rps,
        "errors": request_summary["errors"],
        "endpoints": request_summary["endpoints"],
        "ml": service_stats["ml"],
        "twin": service_stats["twin"],
        "ledger_entries": service_stats["ledger"].get("entries"),
    }


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--matrix", default="experiments/matrix.yml")
    parser.add_argument("--out", default=None)
    parser.add_argument("--max-cases", type=int, default=None)
    parser.add_argument("--duration-seconds", type=int, default=None)
    parser.add_argument("--replications", type=int, default=None)
    parser.add_argument("--warmup-seconds", type=float, default=None)
    parser.add_argument("--core-erp-url", default=os.getenv("CORE_ERP_URL", "http://localhost:8000"))
    parser.add_argument("--ledger-url", default=os.getenv("LEDGER_URL", "http://localhost:8002"))
    parser.add_argument("--ml-url", default=os.getenv("ML_URL", "http://localhost:8001"))
    parser.add_argument("--twin-url", default=os.getenv("TWIN_URL", "http://localhost:8003"))
    parser.add_argument("--admin-token", default=os.getenv("ADMIN_TOKEN", "devtoken"))
    parser.add_argument("--resume", action="store_true", help="Resume a partial run, skipping completed cases")
    args = parser.parse_args()

    matrix_path = Path(args.matrix)
    cfg = load_matrix(matrix_path)
    replications = int(args.replications) if args.replications is not None else int(cfg.get("replications", 1))
    duration_s = int(args.duration_seconds) if args.duration_seconds is not None else int(cfg.get("duration_seconds", 10))
    base_seed = int(cfg.get("base_seed", 1337))
    warmup_s = float(args.warmup_seconds) if args.warmup_seconds is not None else float(cfg.get("warmup_seconds", 0))

    workloads_cfg = cfg.get("workloads", {})
    workloads: Dict[str, Workload] = {
        name: Workload(name=str(name), concurrency=int(w.get("concurrency", 10)))
        for name, w in workloads_cfg.items()
    }
    factors_cfg = cfg.get("factors", {})
    all_cases = list(factor_product(factors_cfg, workloads))

    if args.max_cases is not None:
        all_cases = all_cases[: int(args.max_cases)]

    out_dir = Path(args.out) if args.out else Path("experiments/runs") / utc_now_compact()

    # Resume mode: reload existing index and skip completed cases
    existing_ids: set = set()
    index: List[Dict[str, Any]] = []
    if args.resume and out_dir.exists():
        idx_path = out_dir / "index.json"
        if idx_path.exists():
            index = json.loads(idx_path.read_text(encoding="utf-8"))
            existing_ids = {entry["case_id"] for entry in index}
            print(f"Resuming: {len(existing_ids)} cases already completed")
    else:
        ensure_empty_dir(out_dir)

    (out_dir / "matrix.yml").write_text(matrix_path.read_text(encoding="utf-8"), encoding="utf-8")

    run_prefix = out_dir.name
    for i, f in enumerate(all_cases):
        for rep in range(1, replications + 1):
            cid = case_id(f, rep)
            if cid in existing_ids:
                continue
            seed = base_seed + (i * 1000) + rep
            result = await run_case(
                out_dir=out_dir,
                f=f,
                rep=rep,
                duration_s=duration_s,
                warmup_s=warmup_s,
                seed=seed,
                core_erp_url=args.core_erp_url,
                ledger_url=args.ledger_url,
                ml_url=args.ml_url,
                twin_url=args.twin_url,
                admin_token=args.admin_token,
                run_prefix=run_prefix,
            )
            index.append(result)
            (out_dir / "index.json").write_text(json.dumps(index, indent=2), encoding="utf-8")

    print(str(out_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
