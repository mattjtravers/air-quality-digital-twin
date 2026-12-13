# Air Quality Digital Twin — Washington, D.C. Metro

[![CI](https://github.com/mattjtravers/air-quality-digital-twin/actions/workflows/ci.yaml/badge.svg)](https://github.com/mattjtravers/air-quality-digital-twin/actions/workflows/ci.yaml)

**Completed class project** (GGS 590 Digital Twins, George Mason University, Fall 2026). The
hourly pipeline was paused on December 8, 2026; the dashboard shows the last published 48 hours.

## Overview

Nine EPA AirNow reference monitors in the study area are accurate but sparse; about 140
PurpleAir low-cost sensors report in a typical hour, dense but biased. Every hour the twin
calibrates each sensor against a nearby monitor, kriges a 100 m PM2.5 surface over a
70 × 46 km study area, and attaches a 95% prediction interval to every cell. The AirNow monitors
never enter the surface, so they serve as an independent check on it.

## Live dashboard

**<https://mattjtravers.github.io/air-quality-digital-twin/>**

Three views — **Estimate** (kriged PM2.5), **Difference** (each cell minus the hour's metro-wide
average) and **Uncertainty** (kriging standard deviation) — with a 48-hour animated playback, and
a popup for each monitor that charts its observed values against the surface over the window.

## Results

Test window October 26 – November 15, 2026, scored against the held-out AirNow monitors; all
settings were frozen after the October 1–25 development window. Details in Sections 7–9 of the
[final report](docs/report/Final_Report.pdf).

- **RMSE 2.59 µg/m³** [95% CI 2.24–2.98], bias 0.00, R² 0.53 (4,194 unflagged monitor-hours).
- **Beats** the hour mean of the sensors (RMSE 2.86) and a tuned random forest (2.98);
  **statistically tied** with inverse-distance weighting (2.53).
- **95% prediction intervals contain 96% of monitor readings** (95.9%). The kriging variance
  alone covers only 61%; the full interval adds calibration error and an error shared by all
  sensors in the same hour.
- **Leave-one-monitor-out** raises RMSE by 11–13%, because nearby sensors are calibrated against
  the same monitors that score the surface.

## How it works

Five hourly steps, each an `aqdt` command (times are minutes past the hour, UTC):

1. **Ingest** — AirNow at :20, PurpleAir at :30. Records are schema-validated and written to the
   archive.
2. **Quality flags** — applied during ingest. Failing values are flagged, never dropped; raw values
   and the raw source record are always kept.
3. **Calibration** — the Barkjohn et al. (2021) humidity correction, then a per-sensor OLS line
   against the nearest monitor within 10 km over a trailing 30-day window, refit daily at 00:30
   and applied hourly at :40. Sensors without a usable fit get a pooled network-wide line.
4. **Fusion** — at :50, ordinary kriging with the variogram refit every hour, onto a 100 m grid,
   written as a two-band Cloud-Optimized GeoTIFF (estimate and kriging variance).
5. **Dashboard** — at :55, a static site rebuilt from the archive and published to GitHub Pages.

Evaluation runs on demand:

```bash
aqdt evaluate --start 2026-10-26T00Z --end 2026-11-16T00Z --out report/
aqdt evaluate holdout --dev-start 2026-10-01T00Z --dev-end 2026-10-25T17Z \
  --test-start 2026-10-26T00Z --test-end 2026-11-16T00Z --out holdout/
aqdt evaluate influence --hour 2026-10-30T12Z --out influence/
```

The holdout command with `--mc-hours 24 --mc-draws 500 --lomo-hours 24 --seed 0` reproduces every
evaluation table and figure in the report.

## Architecture

| Piece | Role |
|---|---|
| AWS EventBridge Scheduler | Six schedules (five hourly, one daily) that fire at a fixed minute |
| AWS Lambda | Dispatcher: each schedule calls it, and it starts the matching GitHub Actions workflow through `workflow_dispatch` |
| AWS Secrets Manager | Holds the GitHub token the dispatcher uses |
| AWS IAM | Least-privilege roles for the dispatcher and the runners |
| Amazon CloudWatch | Dispatcher logs and an alarm on dispatch errors |
| Amazon S3 | The archive and system of record: GeoParquet tables and Cloud-Optimized GeoTIFFs |
| AWS SAM | All AWS resources as code, in two stacks: `infra/foundation` (archive) and `infra/dispatch` (scheduling) |
| GitHub Actions | Runs each pipeline step, and CI on every push |
| GitHub Codespaces | Development environment |
| GitHub Pages | Hosts the dashboard |

AWS keeps the time because GitHub's own scheduler can start runs late or skip them under load.
Scheduled runs are switched on and off with `bin/schedules.sh on|off|status`.

## Limitations and possible next steps

**Limitations**

- Near-road monitors, short plumes and single-sensor hotspots are smoothed out or misplaced.
- No smoke event or other very high concentration occurred in either evaluation window.
- Only nine monitors are available to validate against.

**Next steps**

1. Correct the shared hourly error each hour using the monitors.
2. Add predictors (distance to roads, land use, weather) through regression kriging.
3. Adopt EPA's extended smoke correction for high concentrations.

On the dashboard, the Uncertainty view shades the kriging standard deviation only; a note in its
legend gives the full 95% range of about ±4 µg/m³. The Estimate colour scale is fixed at
0–10 µg/m³, so higher values all show as the top colour.

## Documents

- [Final report](docs/report/Final_Report.pdf)
- [Presentation slides](docs/report/AQ_Digital_Twin_Slides.pdf)
- [High-level design](docs/high-level-design.md), with one design doc and requirements file per
  component under [`docs/intent/`](docs/intent/)

## Development approach

Built with [Linked-Intent Development](https://github.com/jszmajda/lid): every change flows from
the design docs to EARS requirements, then tests, then code, with each test and function citing
the requirements it implements. Tests were written first; CI runs lint and 750+ tests on every
push (the final report's 800+ included tests for an unused PostGIS layer, since removed).
Dependencies are managed with [uv](https://docs.astral.sh/uv/).

```bash
uv sync --all-groups
uv run ruff check .
uv run pytest
```

## Tech stack

- **Python 3.12** (pipeline; the Lambda dispatcher runs 3.13), uv, PyKrige, NumPy, SciPy,
  pandas, GeoPandas, Shapely, pyproj, rasterio, PyArrow (GeoParquet), Pydantic, Pandera, httpx,
  fsspec/s3fs
- **Evaluation:** scikit-learn, SHAP, Matplotlib
- **AWS:** S3, EventBridge Scheduler, Lambda, Secrets Manager, IAM, CloudWatch, SAM
- **GitHub:** Actions, Pages, Codespaces
- **Dashboard:** Leaflet

## Course context and license

GGS 590 Digital Twins, George Mason University, Fall 2026. Released under the [MIT License](LICENSE).
