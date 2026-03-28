from __future__ import annotations

from pathlib import Path
import sys


SERVICE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.model import linear_regression_forecast, moving_average_forecast  # noqa: E402


def test_moving_average_forecast() -> None:
    assert moving_average_forecast([]) == 0.0
    assert moving_average_forecast([10]) == 10.0
    assert moving_average_forecast([10, 20, 30], window=2) == 25.0


def test_linear_regression_forecast_non_negative() -> None:
    # Increasing trend -> forecast above last point
    v = [1, 2, 3, 4, 5]
    pred = linear_regression_forecast(v, window=5)
    assert pred >= 5.0

    # Decreasing trend -> must clamp to >= 0
    v2 = [5, 4, 3, 2, 1]
    pred2 = linear_regression_forecast(v2, window=5)
    assert pred2 >= 0.0

