# Project Constitution: Team Non-Negotiables

This document defines the binding engineering, statistical, accessibility, and documentation standards for `evallog`.

## 1. Statistical Integrity & Anti-Cherry-Picking

- **Single statistical engine (`STA-8`):** Every decision command (`evallog status`, `evallog replay`, `evallog report`) must obtain intervals and decisions from `evallog.stats.evaluate_sequence` (anytime-valid betting confidence sequences per Waudby-Smith & Ramdas, 2024). Replay and reporting must never implement separate statistical logic.
- **Locked study rules (`STU-7`):** Study parameters (`baseline`, `policies`, `tasks`, `metric`, `alpha`, `delta`, `max_trials`, `correction`) are fixed at `evallog init` time and protected by `study.yaml.sha256` (canonical JSON SHA-256). Every read verifies the fingerprint and refuses modified or missing settings.
- **No silent dropping or hiding of outcomes:** Undecided comparisons (`keep going`, `inconclusive`) and empty comparisons (`no data`) must always remain visible in status outputs, replay summaries, HTML reports, and CSV tables.
- **Duplicate and unpaired trial safeguards:** Trials are paired by `(task, pair_id)`. Repeated submissions for the same `(policy, pair_id)` never overwrite earlier outcomes (the first chronological/file-order trial is used), and unpaired trials, duplicate counts, and empty running intersections (`interval_reset_pair`) must be surfaced as explicit warnings.
- **No non-commercial reference code:** External implementations with non-commercial or missing licenses (e.g., STEP or N-SCORE codebases) must never be copied into `evallog`. Statistical validation relies on stored `confseq` (MIT) test fixtures and synthetic simulations (`tests/stats/test_simulation.py`).

## 2. Accessibility & Reporting Clarity

- **Colorblind-safe visuals (`REP-10`):** All evidence plots and HTML status badges must use a colorblind-safe palette (Okabe-Ito) combined with redundant non-color cues—distinct line styles, point markers, direct text labels/badges, and explicit text prefixes (`[+]`, `[-]`, `[=]`, `[?]`, `[...]`, `[0]`). Meaning must never rely on color alone.
- **Self-contained, magnifier-readable HTML reports (`REP-11`):** `evallog report` writes a single self-contained `report.html` using inline CSS, vector inline SVG plots, responsive tables, and zero external network assets (`<script>`, `<link>`, or remote `src`/`href`) so readers can inspect reports offline or zoomed in any browser.
- **HTML/CSV single source of truth (`REP-12`):** `report.html` and `summary.csv` must be generated from the exact same `ReportData` model so tables, intervals, stopping points, and conclusions match.

## 3. Data Safety, Reproducibility & Offline Execution

- **Append-only trial logging & crash safety:** `CsvTrialStore` only appends validated complete rows to `trials.csv` under an exclusive `fcntl.flock` file lock; invalid rows reject atomically before any file modification.
- **Atomic artifact writes:** Report HTML, CSV summaries, and standalone SVG/PNG evidence plots are written via temporary files and atomic `os.replace` so failed writes leave no corrupt or partial files.
- **Read commands stay read-only:** `evallog status` never writes files; `evallog replay` and `evallog report` never modify `study.yaml`, `study.yaml.sha256`, or `trials.csv`.
- **CLI and Python API parity:** Core logging, import, status, replay, and reporting paths share the same validation and execution logic across CLI commands and Python functions.
- **Minimal dependencies & offline installation:** Runtime dependencies are kept minimal (`numpy`, `pandas`, `pyyaml`, `scipy`, `matplotlib`, `click<9`) in `pyproject.toml`, managed via Conda (`environment.yaml`, Python 3.12, `conda-forge`) and installable offline with `pip install --no-deps .` alongside bundled `evallog.sample_data`. Streamlit is an optional extra (`evallog[dashboard]`) for the dashboard only; no other module may import it.

## 4. Engineering Quality & Documentation

- **Testing & lint gate:** All tracked code changes must pass `ruff check .`, `ruff format --check .`, `lint-imports` (the import rules in `pyproject.toml`), and the full `pytest` suite (`pytest --cov=evallog --cov-fail-under=90` in CI, on Python 3.12 and 3.13) on a clean feature branch before merging into `main`.
- **Plain-language errors & warnings:** Input errors must report all problems in plain English, state allowed values, and return explicit exit codes (`1` for study/file/runtime errors, `2` for invalid arguments/data; `0`/`3`/`4` for `evallog status`).
- **Human-reviewed documentation:** All documentation (`README.md`, `design/*.md`, `examples/*.md`, and public module/function docstrings) must be human-reviewed for clarity and verified against actual CLI/API behavior.
