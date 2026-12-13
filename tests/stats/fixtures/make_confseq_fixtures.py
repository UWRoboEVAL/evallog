"""Write confseq_betting_cs.json: reference intervals from the confseq package.

Run once by hand; the tests only read the JSON file. confseq is not a
dependency of evallog.

confseq 0.0.11 does not build on Python 3.11 or later, but its betting module
is pure Python. Download the source from PyPI, unpack it, and run:

    python make_confseq_fixtures.py path/to/confseq-0.0.11/src

Needs numpy, scipy, matplotlib and multiprocess.

Each case in the JSON file has:

- ``name``: shown in the pytest output, e.g. ``test_matches_confseq[drift]``.
- ``alpha``: the error rate passed to confseq.
- ``x``: the input values, each between 0 and 1.
- ``lower``, ``upper``: the expected interval after each value, rounded to
  six decimals.
- ``steps_with_empty_intersection``: how many steps had no value in common
  with all earlier steps. There the expected interval is the interval of
  that step alone (the evallog rule), not confseq's raw output.
"""

import json
import sys
from pathlib import Path

import numpy as np


def main(confseq_src: str) -> None:
    np.float_ = np.float64  # confseq 0.0.11 uses this name, removed in NumPy 2
    sys.path.insert(0, confseq_src)
    from confseq.betting import betting_cs

    rng = np.random.default_rng(583)
    # Differences of a success metric are -1, 0 or +1, so z is 0, 0.5 or 1.
    success = rng.choice([0.0, 0.5, 1.0], size=120, p=[0.1, 0.6, 0.3]).tolist()
    # Differences of a progress metric can be any value, so z is any value
    # in [0, 1].
    progress = (rng.beta(4, 2, 100) - rng.beta(3, 3, 100) + 1) / 2
    progress = np.round(progress, 3).tolist()
    # A longer study: 500 pairs.
    long_run = rng.choice([0.0, 0.5, 1.0], size=500, p=[0.25, 0.4, 0.35]).tolist()

    inputs = [
        ("success", success, 0.05),
        ("success, alpha / 20", success, 0.0025),
        ("progress", progress, 0.05),
        ("500 values, alpha 0.01", long_run, 0.01),
        ("all ties", [0.5] * 60, 0.05),
        ("all wins", [1.0] * 40, 0.05),
        # The mean changes, so the running intersection becomes empty.
        ("drift", [0.0] * 50 + [1.0] * 150, 0.05),
    ]

    cases = []
    for name, x, alpha in inputs:
        data = np.array(x)
        lower, upper = betting_cs(data, alpha=alpha, running_intersection=True)
        own_lower, own_upper = betting_cs(data, alpha=alpha, running_intersection=False)
        # evallog rule: where the running intersection is empty (lower above
        # upper), use the interval of that step alone.
        empty = lower > upper
        lower = np.where(empty, own_lower, lower)
        upper = np.where(empty, own_upper, upper)
        cases.append(
            {
                "name": name,
                "alpha": alpha,
                "x": x,
                "lower": np.round(lower, 6).tolist(),
                "upper": np.round(upper, 6).tolist(),
                "steps_with_empty_intersection": int(empty.sum()),
            }
        )

    out = {
        "source": (
            "confseq 0.0.11, betting_cs(x, alpha=alpha, "
            "running_intersection=True), all other arguments at their defaults"
        ),
        "cases": cases,
    }
    path = Path(__file__).with_name("confseq_betting_cs.json")
    path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {path}")


if __name__ == "__main__":
    main(sys.argv[1])
