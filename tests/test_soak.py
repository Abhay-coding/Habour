"""Accelerated reliability run. Longer ones: python -m tests.soak --days 30."""

import os

from tests.soak import soak


def test_simulated_days_stay_bounded_and_recover(tmp_path):
    days = int(os.getenv("HARBOR_SOAK_DAYS", "1"))
    result = soak(tmp_path, days)
    assert not result["violations"]
    assert result["failures"] >= 2 * days
    assert result["restarts"] >= days
    assert result["meanMinutesToRecover"] < 120
    # Nothing is scored before there is evidence.
    if days < 3:
        assert result["confidence"]["score"] is None and not result["patterns"]
