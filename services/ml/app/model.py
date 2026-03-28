from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


def clamp_non_negative(x: float) -> float:
    return x if x > 0 else 0.0


def moving_average_forecast(values: List[int], window: int = 5) -> float:
    if not values:
        return 0.0
    w = values[-window:] if len(values) >= window else values
    return float(sum(w)) / float(len(w))


def linear_regression_forecast(values: List[int], window: int = 20) -> float:
    if not values:
        return 0.0
    w = values[-window:] if len(values) >= window else values
    n = len(w)
    if n < 2:
        return float(w[-1])
    x_mean = (n - 1) / 2.0
    y_mean = float(sum(w)) / float(n)
    num = 0.0
    den = 0.0
    for i, y in enumerate(w):
        dx = float(i) - x_mean
        dy = float(y) - y_mean
        num += dx * dy
        den += dx * dx
    slope = num / den if den > 0 else 0.0
    intercept = y_mean - slope * x_mean
    return clamp_non_negative(slope * float(n) + intercept)


@dataclass
class ForecastState:
    ml_mode: str
    last_bucket: Optional[int] = None
    bucket_counts: Dict[int, int] = field(default_factory=dict)
    history: List[int] = field(default_factory=list)
    predictions: Dict[int, float] = field(default_factory=dict)
    abs_error_sum: float = 0.0
    n_forecasts_scored: int = 0

    def _forecast_next(self) -> float:
        if self.ml_mode == "ml":
            return linear_regression_forecast(self.history)
        return moving_average_forecast(self.history)

    def add_order(self, bucket: int) -> None:
        if self.last_bucket is None:
            self.last_bucket = bucket
            self.bucket_counts[bucket] = self.bucket_counts.get(bucket, 0) + 1
            return

        if bucket == self.last_bucket:
            self.bucket_counts[bucket] = self.bucket_counts.get(bucket, 0) + 1
            return

        if bucket < self.last_bucket:
            return

        for b in range(self.last_bucket, bucket):
            actual = int(self.bucket_counts.get(b, 0))
            predicted = self.predictions.pop(b, None)
            if predicted is not None:
                self.abs_error_sum += abs(float(actual) - float(predicted))
                self.n_forecasts_scored += 1
            self.history.append(actual)
            self.predictions[b + 1] = self._forecast_next()

        self.last_bucket = bucket
        self.bucket_counts[bucket] = self.bucket_counts.get(bucket, 0) + 1

    def mae(self) -> Optional[float]:
        if self.n_forecasts_scored <= 0:
            return None
        return self.abs_error_sum / float(self.n_forecasts_scored)


@dataclass
class AnomalyState:
    ml_mode: str
    deltas: List[int] = field(default_factory=list)
    tp: int = 0
    fp: int = 0
    tn: int = 0
    fn: int = 0

    def _predict(self, delta: int) -> bool:
        if self.ml_mode != "ml":
            return abs(delta) > 500
        w = self.deltas[-50:] if len(self.deltas) >= 50 else self.deltas
        if len(w) < 10:
            return abs(delta) > 500
        mean = float(sum(w)) / float(len(w))
        var = sum((float(x) - mean) ** 2 for x in w) / float(len(w))
        std = var ** 0.5
        if std <= 1e-9:
            return False
        z = (float(delta) - mean) / std
        return abs(z) > 3.0

    def observe(self, delta: int, is_anomaly: bool) -> bool:
        predicted = self._predict(delta)
        self.deltas.append(int(delta))
        if is_anomaly and predicted:
            self.tp += 1
        elif is_anomaly and not predicted:
            self.fn += 1
        elif (not is_anomaly) and predicted:
            self.fp += 1
        else:
            self.tn += 1
        return predicted

    def precision(self) -> Optional[float]:
        denom = self.tp + self.fp
        if denom == 0:
            return None
        return float(self.tp) / float(denom)

    def recall(self) -> Optional[float]:
        denom = self.tp + self.fn
        if denom == 0:
            return None
        return float(self.tp) / float(denom)

    def f1(self) -> Optional[float]:
        p = self.precision()
        r = self.recall()
        if p is None or r is None or (p + r) == 0:
            return None
        return 2.0 * p * r / (p + r)


@dataclass
class RunState:
    run_id: str
    ml_mode: str
    forecasts: ForecastState = field(init=False)
    anomalies: AnomalyState = field(init=False)

    def __post_init__(self) -> None:
        self.forecasts = ForecastState(ml_mode=self.ml_mode)
        self.anomalies = AnomalyState(ml_mode=self.ml_mode)

