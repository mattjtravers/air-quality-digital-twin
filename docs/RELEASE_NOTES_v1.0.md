# v1.0 — Final class project release

An hourly PM2.5 digital twin for the Washington, D.C. metro area, completed for GGS 590 Digital
Twins at George Mason University, Fall 2026. This release freezes the code, design documents and
report as submitted.

## What the release contains

- **The pipeline** (`src/aqdt/`): PurpleAir and AirNow ingest with quality flags, per-sensor
  calibration against the nearest AirNow monitor, hourly ordinary kriging onto a 100 m grid with a
  kriging-variance band, evaluation against held-out monitors, and the static dashboard build —
  all invoked through the `aqdt` command.
- **The infrastructure** (`infra/`): AWS SAM templates for the S3 archive and for the EventBridge
  schedules and Lambda dispatcher that start the GitHub Actions workflows.
- **The design** (`docs/`): the high-level design, one design doc and EARS requirements file per
  component, and 750+ tests citing those requirements.
- **The class documents** (`docs/report/`): the final report and the presentation slides.

## Headline results

Test window October 26 – November 15, 2026, scored against AirNow monitors the surface never
used:

- RMSE 2.59 µg/m³ [95% CI 2.24–2.98], bias 0.00, R² 0.53 over 4,194 monitor-hours.
- Better than the hour mean of the sensors (2.86) and a tuned random forest (2.98); statistically
  tied with inverse-distance weighting (2.53).
- 95% prediction intervals contain 96% of monitor readings, against 61% for the kriging variance
  alone.
- Leaving each monitor out of its neighbours' calibration raises RMSE by 11–13%.

## Status

The hourly pipeline was paused on December 8, 2026, when the scheduled dispatches were switched
off. The dashboard remains online and shows the last published 48 hours (December 6, 14:00 –
December 8, 13:00 UTC). The S3 archive is retained.

## Links

- Live dashboard: <https://mattjtravers.github.io/air-quality-digital-twin/>
- Final report: [Final_Report.pdf](https://github.com/mattjtravers/air-quality-digital-twin/blob/v1.0/docs/report/Final_Report.pdf)
- Slides: [AQ_Digital_Twin_Slides.pdf](https://github.com/mattjtravers/air-quality-digital-twin/blob/v1.0/docs/report/AQ_Digital_Twin_Slides.pdf)
