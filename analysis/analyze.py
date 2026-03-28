from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import yaml  # noqa: E402


def quantile(values: List[float], q: float) -> Optional[float]:
    if not values:
        return None
    s = sorted(values)
    idx = int(round((len(s) - 1) * q))
    idx = max(0, min(idx, len(s) - 1))
    return float(s[idx])


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def fmt_float(value: Any, *, digits: int = 2) -> str:
    if value is None:
        return "--"
    try:
        return f"{float(value):.{digits}f}"
    except Exception:
        return "--"


def latex_escape(text: str) -> str:
    replacements = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    return "".join(replacements.get(ch, ch) for ch in text)


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path) -> Iterable[Dict[str, Any]]:
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            yield json.loads(line)


@dataclass(frozen=True)
class Case:
    case_dir: Path
    config: Dict[str, Any]
    service_stats: Dict[str, Any]
    requests_path: Path


def load_cases(runs_dir: Path) -> List[Case]:
    cases_dir = runs_dir / "cases"
    if not cases_dir.exists():
        raise SystemExit(f"Missing cases directory: {cases_dir}")

    cases: List[Case] = []
    for case_dir in sorted(p for p in cases_dir.iterdir() if p.is_dir()):
        config_path = case_dir / "config.json"
        requests_path = case_dir / "requests.jsonl"
        stats_path = case_dir / "service_stats.json"
        if not (config_path.exists() and requests_path.exists() and stats_path.exists()):
            continue
        cases.append(
            Case(
                case_dir=case_dir,
                config=load_json(config_path),
                service_stats=load_json(stats_path),
                requests_path=requests_path,
            )
        )
    return cases


def summarize_case_requests(requests_path: Path, *, warmup_seconds: float = 0.0) -> Dict[str, Any]:
    latencies: Dict[str, List[float]] = {}
    total = 0
    errors = 0
    records = list(read_jsonl(requests_path))
    if not records:
        return {"total": 0, "errors": 0, "error_rate": None, "endpoints": {}}

    start_t = min(float(r.get("t_monotonic", 0.0) or 0.0) for r in records)
    cutoff = start_t + max(0.0, float(warmup_seconds))

    for r in records:
        if float(r.get("t_monotonic", 0.0) or 0.0) < cutoff:
            continue
        total += 1
        endpoint = str(r.get("endpoint", "unknown"))
        status = int(r.get("status", 0) or 0)
        if status != 200:
            errors += 1
        latencies.setdefault(endpoint, []).append(float(r.get("latency_ms", 0.0)))

    per_endpoint: Dict[str, Dict[str, Any]] = {}
    for endpoint, values in latencies.items():
        per_endpoint[endpoint] = {
            "count": len(values),
            "p50_ms": quantile(values, 0.50),
            "p95_ms": quantile(values, 0.95),
            "mean_ms": float(sum(values)) / float(len(values)) if values else None,
        }

    return {"total": total, "errors": errors, "error_rate": (errors / total) if total else None, "endpoints": per_endpoint}


def flatten_case(case: Case) -> Dict[str, Any]:
    factors = case.config.get("factors", {})
    duration = int(case.config.get("duration_seconds", 0))
    warmup_s = float(case.config.get("warmup_seconds", 0) or 0.0)
    request_summary = summarize_case_requests(case.requests_path, warmup_seconds=warmup_s)
    effective_duration = max(0.001, float(duration) - warmup_s)
    throughput_rps = (request_summary["total"] / effective_duration) if duration > 0 else None

    ml = case.service_stats.get("ml", {})
    twin = case.service_stats.get("twin", {})
    ledger = case.service_stats.get("ledger", {})

    twin_stats = twin.get("stats", {}) if isinstance(twin, dict) else {}

    row: Dict[str, Any] = {
        "case": case.case_dir.name,
        "run_id": case.config.get("run_id"),
        "seed": case.config.get("seed"),
        "rep": case.config.get("rep"),
        "duration_seconds": duration,
        "warmup_seconds": warmup_s,
        "ledger_mode": factors.get("ledger_mode"),
        "twin_mode": factors.get("twin_mode"),
        "ml_mode": factors.get("ml_mode"),
        "workload": factors.get("workload"),
        "concurrency": factors.get("concurrency"),
        "throughput_rps": throughput_rps,
        "request_errors": request_summary["errors"],
        "request_error_rate": request_summary["error_rate"],
        "ledger_entries": ledger.get("entries"),
        "twin_processed_events": twin_stats.get("processed_events"),
        "twin_ignored_events": twin_stats.get("ignored_events"),
        "twin_p95_event_lag_ms": twin_stats.get("p95_event_lag_ms"),
        "twin_p95_sync_delay_ms": twin_stats.get("p95_sync_delay_ms"),
        "ml_forecast_mae": ml.get("forecast_mae"),
        "ml_anomaly_f1": ml.get("anomaly_f1"),
    }

    for endpoint in ["orders", "inventory", "finance"]:
        es = request_summary["endpoints"].get(endpoint, {})
        row[f"{endpoint}_count"] = es.get("count")
        row[f"{endpoint}_p50_ms"] = es.get("p50_ms")
        row[f"{endpoint}_p95_ms"] = es.get("p95_ms")

    return row


def write_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    if not rows:
        raise SystemExit("No rows to write")
    fieldnames = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)

def write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def ordered_levels(levels: Iterable[Any], preferred: List[Any]) -> List[Any]:
    seen = {l for l in levels if l is not None}
    ordered: List[Any] = [l for l in preferred if l in seen]
    ordered.extend(sorted([l for l in seen if l not in set(preferred)], key=lambda x: str(x)))
    return ordered


def bootstrap_mean_ci(
    values: List[float],
    *,
    rng: np.random.Generator,
    n_boot: int = 2000,
    alpha: float = 0.05,
) -> Tuple[Optional[float], Optional[float]]:
    if not values:
        return None, None
    arr = np.asarray(values, dtype=float)
    n = int(arr.size)
    if n <= 1:
        m = float(np.mean(arr))
        return m, m
    idx = rng.integers(0, n, size=(n_boot, n))
    means = arr[idx].mean(axis=1)
    lo = float(np.quantile(means, alpha / 2.0))
    hi = float(np.quantile(means, 1.0 - alpha / 2.0))
    return lo, hi


def fmt_mean_ci(values: List[float], *, rng: np.random.Generator, digits: int) -> str:
    if not values:
        return "--"
    mean = float(np.mean(values))
    lo, hi = bootstrap_mean_ci(values, rng=rng)
    if lo is None or hi is None:
        return fmt_float(mean, digits=digits)
    return f"{fmt_float(mean, digits=digits)} [{fmt_float(lo, digits=digits)}, {fmt_float(hi, digits=digits)}]"


def group_mean(rows: List[Dict[str, Any]], group_keys: List[str], value_key: str) -> Dict[Tuple[Any, ...], float]:
    buckets: Dict[Tuple[Any, ...], List[float]] = {}
    for r in rows:
        v = r.get(value_key)
        if v is None:
            continue
        key = tuple(r.get(k) for k in group_keys)
        buckets.setdefault(key, []).append(float(v))
    return {k: float(sum(vs)) / float(len(vs)) for k, vs in buckets.items() if vs}


def plot_bar_means(
    *,
    out_path: Path,
    title: str,
    x_labels: List[str],
    means: List[float],
    ylabel: str,
    ci_low: Optional[List[float]] = None,
    ci_high: Optional[List[float]] = None,
) -> None:
    plt.figure(figsize=(7, 4))
    x = np.arange(len(x_labels))
    yerr = None
    if ci_low is not None and ci_high is not None:
        yerr = [
            [max(0.0, m - lo) for m, lo in zip(means, ci_low)],
            [max(0.0, hi - m) for m, hi in zip(means, ci_high)],
        ]
    plt.bar(x, means, color="#2E86AB", yerr=yerr, capsize=5, ecolor="#1f2d3d")
    plt.xticks(x, x_labels, rotation=0)
    plt.ylabel(ylabel)
    plt.title(title)
    plt.tight_layout()
    plt.savefig(out_path, dpi=200)
    plt.close()


def compute_bar_ci(
    rows: List[Dict[str, Any]],
    *,
    group_key: str,
    value_key: str,
    levels: List[str],
    rng: np.random.Generator,
    predicate=None,
) -> Tuple[List[str], List[float], List[float], List[float]]:
    """Compute means and bootstrap 95% CIs for bar charts, in logical level order."""
    labels: List[str] = []
    means: List[float] = []
    ci_lo: List[float] = []
    ci_hi: List[float] = []
    reps = sorted({int(r.get("rep")) for r in rows if r.get("rep") is not None})
    for level in levels:
        rep_means: List[float] = []
        for rep in reps:
            values: List[float] = []
            for r in rows:
                if predicate is not None and not predicate(r):
                    continue
                if r.get(group_key) != level or int(r.get("rep") or 0) != rep:
                    continue
                v = r.get(value_key)
                if v is None:
                    continue
                values.append(float(v))
            if values:
                rep_means.append(float(np.mean(values)))
        if not rep_means:
            continue
        mean = float(np.mean(rep_means))
        lo, hi = bootstrap_mean_ci(rep_means, rng=rng)
        labels.append(level)
        means.append(mean)
        ci_lo.append(lo if lo is not None else mean)
        ci_hi.append(hi if hi is not None else mean)
    return labels, means, ci_lo, ci_hi


def plot_npv_sensitivity_tornado(
    out_path: Path,
    finance_cfg: Dict[str, Any],
) -> None:
    """Tornado chart showing one-at-a-time sensitivity of NPV to each input driver."""
    horizon_years = int(finance_cfg.get("horizon_years", 5))
    discount_rate = float(finance_cfg.get("discount_rate", 0.1))
    a = finance_cfg.get("assumptions", {})

    drivers = [
        ("CapEx", "capex", True),
        ("Annual OpEx", "annual_opex", True),
        ("Annual Benefit", "annual_benefit", False),
    ]

    pv_annuity = sum(1.0 / (1.0 + discount_rate) ** t for t in range(1, horizon_years + 1))

    # Baseline: use mode values
    base_capex = float(a["capex"]["mode"])
    base_opex = float(a["annual_opex"]["mode"])
    base_benefit = float(a["annual_benefit"]["mode"])
    base_npv = -base_capex + (base_benefit - base_opex) * pv_annuity

    swings: List[Tuple[str, float, float]] = []
    for label, key, is_cost in drivers:
        lo_val = float(a[key]["min"])
        hi_val = float(a[key]["max"])
        if key == "capex":
            npv_lo = -lo_val + (base_benefit - base_opex) * pv_annuity
            npv_hi = -hi_val + (base_benefit - base_opex) * pv_annuity
        elif key == "annual_opex":
            npv_lo = -base_capex + (base_benefit - lo_val) * pv_annuity
            npv_hi = -base_capex + (base_benefit - hi_val) * pv_annuity
        else:
            npv_lo = -base_capex + (lo_val - base_opex) * pv_annuity
            npv_hi = -base_capex + (hi_val - base_opex) * pv_annuity
        swings.append((label, min(npv_lo, npv_hi), max(npv_lo, npv_hi)))

    # Sort by total swing width (largest first)
    swings.sort(key=lambda s: s[2] - s[1], reverse=True)

    fig, ax = plt.subplots(figsize=(7, 3.5))
    y_pos = np.arange(len(swings))
    for i, (label, lo, hi) in enumerate(swings):
        ax.barh(i, hi - base_npv, left=base_npv, height=0.5, color="#2E86AB", alpha=0.8)
        ax.barh(i, lo - base_npv, left=base_npv, height=0.5, color="#E8675A", alpha=0.8)
    ax.axvline(base_npv, color="black", linewidth=1.0, linestyle="--")
    ax.axvline(0.0, color="gray", linewidth=0.7, linestyle=":")
    ax.set_yticks(y_pos)
    ax.set_yticklabels([s[0] for s in swings])
    ax.set_xlabel("Net Present Value (USD)")
    ax.set_title("NPV Sensitivity (one-at-a-time, min/max)")
    ax.invert_yaxis()
    plt.tight_layout()
    plt.savefig(out_path, dpi=200)
    plt.close()


def render_architecture_figure(out_path: Path) -> None:
    from matplotlib.patches import FancyArrowPatch, Rectangle  # local import for minimal global deps

    fig = plt.figure(figsize=(7, 3.6))
    ax = fig.add_subplot(111)
    ax.set_axis_off()

    def box(x: float, y: float, w: float, h: float, label: str, fc: str) -> Rectangle:
        r = Rectangle((x, y), w, h, linewidth=1.2, edgecolor="#1f2d3d", facecolor=fc)
        ax.add_patch(r)
        ax.text(x + w / 2, y + h / 2, label, ha="center", va="center", fontsize=9)
        return r

    core = box(0.05, 0.35, 0.22, 0.30, "Core ERP\n(APIs + Events)", "#E8F1FA")
    bus = box(0.33, 0.40, 0.16, 0.20, "Event Bus\n(NATS)", "#F5F5F5")
    ml = box(0.55, 0.62, 0.18, 0.26, "ML Service\n(forecast/anomaly)", "#EAF7EA")
    ledger = box(0.55, 0.12, 0.18, 0.26, "Ledger\n(append-only)", "#FFF2E6")
    twin = box(0.77, 0.35, 0.18, 0.30, "Digital Twin\n(sync + DES)", "#F3E8FF")

    def arrow(xy1, xy2, text: str | None = None) -> None:
        a = FancyArrowPatch(xy1, xy2, arrowstyle="->", mutation_scale=12, linewidth=1.0, color="#1f2d3d")
        ax.add_patch(a)
        if text:
            mx = (xy1[0] + xy2[0]) / 2
            my = (xy1[1] + xy2[1]) / 2
            ax.text(mx, my + 0.04, text, ha="center", va="center", fontsize=8)

    arrow((0.27, 0.50), (0.33, 0.50), "publish")
    arrow((0.49, 0.50), (0.55, 0.75), "consume")
    arrow((0.49, 0.50), (0.55, 0.25), "audit")
    arrow((0.49, 0.50), (0.77, 0.50), "sync")

    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    plt.tight_layout()
    plt.savefig(out_path, dpi=240)
    plt.close()


def sample_triangular(rng: np.random.Generator, *, low: float, mode: float, high: float, n: int) -> np.ndarray:
    return rng.triangular(left=low, mode=mode, right=high, size=n)


def npv_series(
    *,
    capex: np.ndarray,
    annual_opex: np.ndarray,
    annual_benefit: np.ndarray,
    horizon_years: int,
    discount_rate: float,
) -> np.ndarray:
    n = capex.shape[0]
    npv = -capex.copy()
    for t in range(1, horizon_years + 1):
        cash = annual_benefit - annual_opex
        npv += cash / ((1.0 + discount_rate) ** t)
    assert npv.shape == (n,)
    return npv


def discounted_payback_years(
    *,
    capex: np.ndarray,
    annual_net_cash: np.ndarray,
    horizon_years: int,
    discount_rate: float,
) -> np.ndarray:
    payback = np.full_like(capex, fill_value=np.nan, dtype=float)
    for i in range(capex.shape[0]):
        if float(annual_net_cash[i]) <= 0.0:
            continue
        cumulative = -float(capex[i])
        prev = cumulative
        for t in range(1, horizon_years + 1):
            cumulative += float(annual_net_cash[i]) / ((1.0 + discount_rate) ** t)
            if cumulative >= 0.0:
                denom = (cumulative - prev)
                frac = 0.0 if abs(denom) < 1e-12 else (0.0 - prev) / denom
                payback[i] = float(t - 1) + float(frac)
                break
            prev = cumulative
    return payback


def monte_carlo_finance(finance_cfg: Dict[str, Any]) -> Dict[str, Any]:
    horizon_years = int(finance_cfg.get("horizon_years", 5))
    discount_rate = float(finance_cfg.get("discount_rate", 0.1))
    mc = finance_cfg.get("monte_carlo", {})
    n = int(mc.get("n", 5000))
    seed = int(mc.get("seed", 1337))
    rng = np.random.default_rng(seed)

    a = finance_cfg.get("assumptions", {})
    cap = a.get("capex", {})
    op = a.get("annual_opex", {})
    ben = a.get("annual_benefit", {})

    capex = sample_triangular(rng, low=float(cap["min"]), mode=float(cap["mode"]), high=float(cap["max"]), n=n)
    annual_opex = sample_triangular(rng, low=float(op["min"]), mode=float(op["mode"]), high=float(op["max"]), n=n)
    annual_benefit = sample_triangular(rng, low=float(ben["min"]), mode=float(ben["mode"]), high=float(ben["max"]), n=n)
    annual_net_cash = annual_benefit - annual_opex

    npv = npv_series(
        capex=capex,
        annual_opex=annual_opex,
        annual_benefit=annual_benefit,
        horizon_years=horizon_years,
        discount_rate=discount_rate,
    )

    roi_simple = ((annual_net_cash * float(horizon_years)) - capex) / capex
    roi_npv = npv / capex
    payback_years = discounted_payback_years(
        capex=capex,
        annual_net_cash=annual_net_cash,
        horizon_years=horizon_years,
        discount_rate=discount_rate,
    )

    return {
        "horizon_years": horizon_years,
        "discount_rate": discount_rate,
        "n": n,
        "seed": seed,
        "npv": npv,
        "capex": capex,
        "annual_opex": annual_opex,
        "annual_benefit": annual_benefit,
        "annual_net_cash": annual_net_cash,
        "roi_simple": roi_simple,
        "roi_npv": roi_npv,
        "payback_years": payback_years,
    }


def finance_summary(mc: Dict[str, Any]) -> Dict[str, Any]:
    npv = mc["npv"]
    roi_simple = mc["roi_simple"]
    roi_npv = mc["roi_npv"]
    payback = mc["payback_years"]
    payback_valid = payback[~np.isnan(payback)]
    return {
        "npv_mean": float(np.mean(npv)),
        "npv_median": float(np.median(npv)),
        "npv_p05": float(np.quantile(npv, 0.05)),
        "npv_p95": float(np.quantile(npv, 0.95)),
        "prob_npv_positive": float(np.mean(npv > 0.0)),
        "roi_simple_mean": float(np.mean(roi_simple)),
        "roi_simple_median": float(np.median(roi_simple)),
        "roi_simple_p05": float(np.quantile(roi_simple, 0.05)),
        "roi_simple_p95": float(np.quantile(roi_simple, 0.95)),
        "roi_npv_mean": float(np.mean(roi_npv)),
        "prob_payback_within_horizon": float(np.mean(~np.isnan(payback))),
        "payback_years_median": float(np.median(payback_valid)) if payback_valid.size else None,
    }


def plot_npv_hist(out_path: Path, npv: np.ndarray) -> None:
    plt.figure(figsize=(7, 4))
    plt.hist(npv, bins=40, color="#2E86AB", edgecolor="white", alpha=0.9)
    plt.axvline(0.0, color="black", linewidth=1.0)
    plt.title("NPV Distribution (Monte Carlo)")
    plt.xlabel("Net Present Value")
    plt.ylabel("Frequency")
    plt.tight_layout()
    plt.savefig(out_path, dpi=200)
    plt.close()


def group_mean_filtered(
    rows: List[Dict[str, Any]],
    *,
    predicate,
    group_keys: List[str],
    value_key: str,
) -> Dict[Tuple[Any, ...], float]:
    buckets: Dict[Tuple[Any, ...], List[float]] = {}
    for r in rows:
        if not predicate(r):
            continue
        v = r.get(value_key)
        if v is None:
            continue
        key = tuple(r.get(k) for k in group_keys)
        buckets.setdefault(key, []).append(float(v))
    return {k: float(sum(vs)) / float(len(vs)) for k, vs in buckets.items() if vs}


def latex_table_experiment_summary(rows: List[Dict[str, Any]]) -> str:
    # Marginal means (main effects) across all other factor levels.
    workload_levels = ["low", "medium", "high"]
    ledger_levels = ordered_levels((r.get("ledger_mode") for r in rows), ["off", "audit_critical", "audit_all"])
    twin_levels = ordered_levels((r.get("twin_mode") for r in rows), ["off", "des"])
    ml_levels = ordered_levels((r.get("ml_mode") for r in rows), ["rules", "ml"])

    rng = np.random.default_rng(1337)

    reps = sorted({int(r.get("rep")) for r in rows if r.get("rep") is not None})

    def rep_means_for(filter_key: str, level: Any, value_key: str) -> List[float]:
        rep_means: List[float] = []
        for rep in reps:
            values: List[float] = []
            for r in rows:
                if r.get(filter_key) != level or int(r.get("rep") or 0) != rep:
                    continue
                v = r.get(value_key)
                if v is None:
                    continue
                values.append(float(v))
            if values:
                rep_means.append(float(np.mean(values)))
        return rep_means

    lines: List[str] = []
    lines.append(r"\begin{table}[t]")
    lines.append(r"\caption{Marginal means across the factorial design (main effects) with bootstrap 95\% CIs.}")
    lines.append(r"\label{tab:experiment_summary}")
    lines.append(r"\centering")
    lines.append(r"\scriptsize")
    lines.append(r"\begin{tabular}{llrr}")
    lines.append(r"\toprule")
    lines.append(r"Factor & Level & Orders p95 (ms) & Throughput (rps)\\")
    lines.append(r"\midrule")
    for level in ledger_levels:
        o = rep_means_for("ledger_mode", level, "orders_p95_ms")
        th = rep_means_for("ledger_mode", level, "throughput_rps")
        lines.append(
            f"{latex_escape('ledger_mode')} & {latex_escape(str(level))} & "
            f"{fmt_mean_ci(o, rng=rng, digits=1)} & "
            f"{fmt_mean_ci(th, rng=rng, digits=1)}\\\\"
        )
    lines.append(r"\midrule")
    for level in workload_levels:
        if level not in {r.get('workload') for r in rows}:
            continue
        o = rep_means_for("workload", level, "orders_p95_ms")
        th = rep_means_for("workload", level, "throughput_rps")
        lines.append(
            f"{latex_escape('workload')} & {latex_escape(str(level))} & "
            f"{fmt_mean_ci(o, rng=rng, digits=1)} & "
            f"{fmt_mean_ci(th, rng=rng, digits=1)}\\\\"
        )
    lines.append(r"\midrule")
    for level in twin_levels:
        o = rep_means_for("twin_mode", level, "orders_p95_ms")
        th = rep_means_for("twin_mode", level, "throughput_rps")
        lines.append(
            f"{latex_escape('twin_mode')} & {latex_escape(str(level))} & "
            f"{fmt_mean_ci(o, rng=rng, digits=1)} & "
            f"{fmt_mean_ci(th, rng=rng, digits=1)}\\\\"
        )
    lines.append(r"\midrule")
    for level in ml_levels:
        o = rep_means_for("ml_mode", level, "orders_p95_ms")
        th = rep_means_for("ml_mode", level, "throughput_rps")
        lines.append(
            f"{latex_escape('ml_mode')} & {latex_escape(str(level))} & "
            f"{fmt_mean_ci(o, rng=rng, digits=1)} & "
            f"{fmt_mean_ci(th, rng=rng, digits=1)}\\\\"
        )
    lines.append(r"\bottomrule")
    lines.append(r"\end{tabular}")
    lines.append(r"\end{table}")
    return "\n".join(lines) + "\n"


def _fmt_prob(value: Any) -> str:
    if value is None:
        return "--"
    return fmt_float(float(value) * 100.0, digits=1)


def latex_table_financial_summary(fin_rows: List[Dict[str, Any]], cloud_rows: Optional[List[Dict[str, Any]]] = None) -> str:
    if not fin_rows:
        raise ValueError("missing financial rows")
    r0 = fin_rows[0]
    has_cloud = cloud_rows is not None and len(cloud_rows) > 0
    rc = cloud_rows[0] if has_cloud else {}

    lines: List[str] = []
    lines.append(r"\begin{table}[t]")
    lines.append(r"\caption{Financial feasibility summary (Monte Carlo, two scenarios).}")
    lines.append(r"\label{tab:financial_summary}")
    lines.append(r"\centering")
    if has_cloud:
        lines.append(r"\begin{tabular}{lrr}")
        lines.append(r"\toprule")
        lines.append(r"Metric & On-premise & Cloud-hosted\\")
    else:
        lines.append(r"\begin{tabular}{lr}")
        lines.append(r"\toprule")
        lines.append(r"Metric & Value\\")
    lines.append(r"\midrule")

    def row2(key: str, label: str, *, digits: int = 0, is_pct: bool = False) -> str:
        if is_pct:
            v1 = _fmt_prob(r0.get(key))
            v2 = _fmt_prob(rc.get(key)) if has_cloud else None
        else:
            v1 = fmt_float(r0.get(key), digits=digits)
            v2 = fmt_float(rc.get(key), digits=digits) if has_cloud else None
        suffix = r"\%" if is_pct else ""
        if has_cloud:
            return f"{label} & {v1}{suffix} & {v2}{suffix}\\\\"
        return f"{label} & {v1}{suffix}\\\\"

    lines.append(row2("npv_mean", "NPV mean"))
    lines.append(row2("npv_median", "NPV median"))
    lines.append(row2("npv_p05", "NPV p05"))
    lines.append(row2("npv_p95", "NPV p95"))
    lines.append(row2("prob_npv_positive", "P(NPV$>0$)", is_pct=True))
    lines.append(r"\midrule")
    lines.append(row2("roi_simple_mean", "ROI (simple) mean", digits=2))
    lines.append(row2("roi_simple_p05", "ROI (simple) p05", digits=2))
    lines.append(row2("roi_simple_p95", "ROI (simple) p95", digits=2))
    lines.append(row2("roi_npv_mean", "Discounted ROI mean", digits=2))
    lines.append(r"\midrule")
    lines.append(row2("prob_payback_within_horizon", "P(payback within horizon)", is_pct=True))
    lines.append(row2("payback_years_median", "Payback (median years)", digits=2))
    lines.append(r"\bottomrule")
    lines.append(r"\end{tabular}")
    lines.append(r"\end{table}")
    return "\n".join(lines) + "\n"


def latex_table_finance_assumptions(finance_cfg: Dict[str, Any]) -> str:
    a = finance_cfg.get("assumptions", {})
    cap = a.get("capex", {})
    op = a.get("annual_opex", {})
    ben = a.get("annual_benefit", {})
    horizon_years = int(finance_cfg.get("horizon_years", 5))
    discount_rate = float(finance_cfg.get("discount_rate", 0.1))

    lines: List[str] = []
    lines.append(r"\begin{table}[t]")
    lines.append(r"\caption{Financial assumptions for Monte Carlo sensitivity (triangular distributions).}")
    lines.append(r"\label{tab:finance_assumptions}")
    lines.append(r"\centering")
    lines.append(r"\begin{tabular}{lrrr}")
    lines.append(r"\toprule")
    lines.append(r"Driver & Min & Mode & Max\\")
    lines.append(r"\midrule")
    lines.append(
        f"CapEx (USD) & {fmt_float(cap.get('min'), digits=0)} & {fmt_float(cap.get('mode'), digits=0)} & {fmt_float(cap.get('max'), digits=0)}\\\\"
    )
    lines.append(
        f"Annual OpEx (USD/yr) & {fmt_float(op.get('min'), digits=0)} & {fmt_float(op.get('mode'), digits=0)} & {fmt_float(op.get('max'), digits=0)}\\\\"
    )
    lines.append(
        f"Annual Benefit (USD/yr) & {fmt_float(ben.get('min'), digits=0)} & {fmt_float(ben.get('mode'), digits=0)} & {fmt_float(ben.get('max'), digits=0)}\\\\"
    )
    lines.append(r"\midrule")
    lines.append(rf"Horizon (years) & \multicolumn{{3}}{{c}}{{{horizon_years}}}\\")
    lines.append(rf"Discount rate & \multicolumn{{3}}{{c}}{{{fmt_float(discount_rate * 100.0, digits=0)}\%}}\\")
    lines.append(r"\bottomrule")
    lines.append(r"\end{tabular}")
    lines.append(r"\end{table}")
    return "\n".join(lines) + "\n"


def write_results_macros(
    *,
    out_path: Path,
    ledger_means: Dict[Tuple[Any, ...], float],
    throughput_means: Dict[Tuple[Any, ...], float],
    twin_sync_means: Dict[Tuple[Any, ...], float],
    anomaly_f1_means: Dict[Tuple[Any, ...], float],
    finance: Dict[str, Any],
    finance_cloud: Optional[Dict[str, Any]] = None,
) -> None:
    def suffix(value: Any) -> str:
        s = str(value)
        parts = [p for p in s.replace("-", "_").split("_") if p]
        return "".join(p[:1].upper() + p[1:] for p in parts)

    lines: List[str] = []
    lines.append("% Auto-generated by analysis/analyze.py. Do not edit.")

    def define(name: str, value: str) -> None:
        # Ensure the macro always exists, even if the run matrix is partial.
        lines.append(f"\\providecommand{{\\{name}}}{{--}}")
        lines.append(f"\\renewcommand{{\\{name}}}{{{value}}}")

    expected_ledger = ["off", "audit_critical", "audit_all"]
    for level in expected_ledger:
        mean = ledger_means.get((level,))
        define(f"OrdersPNinetyFiveLedger{suffix(level)}", fmt_float(mean, digits=1))

    expected_workloads = ["low", "medium", "high"]
    for level in expected_workloads:
        mean = throughput_means.get((level,))
        define(f"Throughput{suffix(level)}", fmt_float(mean, digits=1))

    for level in expected_workloads:
        mean = twin_sync_means.get((level,))
        define(f"TwinSyncPNinetyFive{suffix(level)}", fmt_float(mean, digits=1))

    expected_ml = ["rules", "ml"]
    for level in expected_ml:
        mean = anomaly_f1_means.get((level,))
        define(f"AnomalyFOne{suffix(level)}", fmt_float(mean, digits=2))

    define("NPVMean", fmt_float(finance.get("npv_mean"), digits=0))
    define("ProbNPVPositive", fmt_float(float(finance["prob_npv_positive"]) * 100.0, digits=1) if finance.get("prob_npv_positive") is not None else "--")
    define("ROISimpleMean", fmt_float(finance.get("roi_simple_mean"), digits=2))
    define("ROINpvMean", fmt_float(finance.get("roi_npv_mean"), digits=2))
    define("ProbPaybackWithinHorizon", fmt_float(float(finance["prob_payback_within_horizon"]) * 100.0, digits=1) if finance.get("prob_payback_within_horizon") is not None else "--")
    define("PaybackMedianYears", fmt_float(finance.get("payback_years_median"), digits=2))

    # Cloud-hosted scenario macros
    if finance_cloud is not None:
        define("NPVMeanCloud", fmt_float(finance_cloud.get("npv_mean"), digits=0))
        define("ProbNPVPositiveCloud", fmt_float(float(finance_cloud["prob_npv_positive"]) * 100.0, digits=1) if finance_cloud.get("prob_npv_positive") is not None else "--")
        define("ROISimpleMeanCloud", fmt_float(finance_cloud.get("roi_simple_mean"), digits=2))
        define("PaybackMedianYearsCloud", fmt_float(finance_cloud.get("payback_years_median"), digits=2))

    write_text(out_path, "\n".join(lines) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", required=True, help="Path to experiments run directory (contains cases/)")
    parser.add_argument("--out", required=True, help="Output directory for paper-assets")
    parser.add_argument("--finance", default="analysis/finance.yml")
    args = parser.parse_args()

    runs_dir = Path(args.runs)
    out_dir = Path(args.out)
    ensure_dir(out_dir)
    ensure_dir(out_dir / "tables")
    ensure_dir(out_dir / "figures")

    cases = load_cases(runs_dir)
    rows = [flatten_case(c) for c in cases]
    write_csv(out_dir / "tables" / "experiment_results.csv", rows)

    bar_rng = np.random.default_rng(42)

    # --- Ledger mode chart (logical order: off -> audit_critical -> audit_all) ---
    ledger_means = group_mean(rows, ["ledger_mode"], "orders_p95_ms")
    ledger_labels, ledger_m, ledger_lo, ledger_hi = compute_bar_ci(
        rows, group_key="ledger_mode", value_key="orders_p95_ms",
        levels=["off", "audit_critical", "audit_all"], rng=bar_rng,
    )
    plot_bar_means(
        out_path=out_dir / "figures" / "orders_p95_by_ledger_mode.png",
        title="Orders API p95 latency vs ledger mode",
        x_labels=ledger_labels,
        means=ledger_m,
        ylabel="p95 latency (ms)",
        ci_low=ledger_lo,
        ci_high=ledger_hi,
    )

    # --- Throughput chart (logical order: low -> medium -> high) ---
    throughput_means = group_mean(rows, ["workload"], "throughput_rps")
    workload_labels = ["low", "medium", "high"]
    tp_labels, tp_m, tp_lo, tp_hi = compute_bar_ci(
        rows, group_key="workload", value_key="throughput_rps",
        levels=workload_labels, rng=bar_rng,
    )
    plot_bar_means(
        out_path=out_dir / "figures" / "throughput_by_workload.png",
        title="Throughput vs workload",
        x_labels=tp_labels,
        means=tp_m,
        ylabel="Throughput (requests/sec)",
        ci_low=tp_lo,
        ci_high=tp_hi,
    )

    # --- Twin sync delay chart (logical order: low -> medium -> high, twin=des only) ---
    twin_sync_means = group_mean_filtered(
        rows,
        predicate=lambda r: r.get("twin_mode") == "des",
        group_keys=["workload"],
        value_key="twin_p95_sync_delay_ms",
    )
    if twin_sync_means:
        tw_labels, tw_m, tw_lo, tw_hi = compute_bar_ci(
            rows, group_key="workload", value_key="twin_p95_sync_delay_ms",
            levels=workload_labels, rng=bar_rng,
            predicate=lambda r: r.get("twin_mode") == "des",
        )
        plot_bar_means(
            out_path=out_dir / "figures" / "twin_p95_sync_delay_by_workload.png",
            title="Twin p95 sync delay vs workload (twin=des)",
            x_labels=tw_labels,
            means=tw_m,
            ylabel="p95 sync delay (ms)",
            ci_low=tw_lo,
            ci_high=tw_hi,
        )

    # --- Anomaly F1 chart (logical order: rules -> ml) ---
    anomaly_f1_means = group_mean(rows, ["ml_mode"], "ml_anomaly_f1")
    if anomaly_f1_means:
        f1_labels, f1_m, f1_lo, f1_hi = compute_bar_ci(
            rows, group_key="ml_mode", value_key="ml_anomaly_f1",
            levels=["rules", "ml"], rng=bar_rng,
        )
        plot_bar_means(
            out_path=out_dir / "figures" / "anomaly_f1_by_ml_mode.png",
            title="Anomaly detection F1 vs ML mode",
            x_labels=f1_labels,
            means=f1_m,
            ylabel="F1 score",
            ci_low=f1_lo,
            ci_high=f1_hi,
        )

    finance_path = Path(args.finance)
    finance_cfg = yaml.safe_load(finance_path.read_text(encoding="utf-8"))
    mc = monte_carlo_finance(finance_cfg)
    fsum = finance_summary(mc)

    # Cloud-hosted scenario (if present in finance.yml)
    cloud_fsum: Optional[Dict[str, Any]] = None
    if "scenario_cloud" in finance_cfg:
        cloud_cfg = dict(finance_cfg)
        cloud_cfg["assumptions"] = finance_cfg["scenario_cloud"]
        mc_cloud = monte_carlo_finance(cloud_cfg)
        cloud_fsum = finance_summary(mc_cloud)

    all_fin_rows = [fsum] if cloud_fsum is None else [fsum, cloud_fsum]
    write_csv(out_dir / "tables" / "financial_summary.csv", all_fin_rows)
    plot_npv_hist(out_dir / "figures" / "npv_distribution.png", mc["npv"])
    plot_npv_sensitivity_tornado(out_dir / "figures" / "npv_sensitivity_tornado.png", finance_cfg)

    # Architecture figure (scripted; no manual editing)
    render_architecture_figure(out_dir / "figures" / "architecture_overview.png")

    # LaTeX-ready tables (included by the manuscript via \\input{...})
    write_text(out_dir / "tables" / "experiment_summary.tex", latex_table_experiment_summary(rows))
    write_text(
        out_dir / "tables" / "financial_summary.tex",
        latex_table_financial_summary([fsum], cloud_rows=[cloud_fsum] if cloud_fsum else None),
    )
    write_text(out_dir / "tables" / "finance_assumptions.tex", latex_table_finance_assumptions(finance_cfg))
    write_results_macros(
        out_path=out_dir / "tables" / "results_macros.tex",
        ledger_means=ledger_means,
        throughput_means=throughput_means,
        twin_sync_means=twin_sync_means,
        anomaly_f1_means=anomaly_f1_means,
        finance=fsum,
        finance_cloud=cloud_fsum,
    )

    manifest_tables = [
        "tables/experiment_results.csv",
        "tables/experiment_summary.tex",
        "tables/finance_assumptions.tex",
        "tables/financial_summary.csv",
        "tables/financial_summary.tex",
        "tables/results_macros.tex",
    ]
    manifest_figures = [
        "figures/architecture_overview.png",
        "figures/orders_p95_by_ledger_mode.png",
        "figures/throughput_by_workload.png",
        "figures/npv_distribution.png",
        "figures/npv_sensitivity_tornado.png",
    ]
    if twin_sync_means:
        manifest_figures.append("figures/twin_p95_sync_delay_by_workload.png")
    if anomaly_f1_means:
        manifest_figures.append("figures/anomaly_f1_by_ml_mode.png")

    (out_dir / "manifest.json").write_text(
        json.dumps(
            {"runs_dir": str(runs_dir), "n_cases": len(cases), "tables": manifest_tables, "figures": manifest_figures},
            indent=2,
        ),
        encoding="utf-8",
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
