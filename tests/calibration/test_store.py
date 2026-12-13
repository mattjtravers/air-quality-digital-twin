"""Product schemas, frames, archive products, settings — CAL-STORE, CAL-CFG."""

from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest
from pandera.errors import SchemaError, SchemaErrors
from pydantic import ValidationError

from aqdt.calibration import frames, schemas
from aqdt.calibration.fit import fit_calibrations
from aqdt.calibration.products import CALIBRATED_HOURLY, FITS, SENSOR_HOURLY
from aqdt.calibration.schemas import CalibrationSettings
from aqdt.observation_store.products import Product
from tests.observation_store.test_frames import _args, _compatible

from .conftest import AS_OF

FrameError = (SchemaError, SchemaErrors)
PACKAGE = Path(__file__).resolve().parents[2] / "src" / "aqdt" / "calibration"
PAIRS = [
    (schemas.SensorHourly, frames.SensorHourlyFrame),
    (schemas.CalibrationFit, frames.CalibrationFitFrame),
    (schemas.CalibratedHourly, frames.CalibratedHourlyFrame),
]


# @spec CAL-STORE-001
def test_record_models_have_the_product_fields():
    assert set(schemas.SensorHourly.model_fields) == {
        "site_id",
        "hour",
        "pm25_corrected_mean",
        "humidity_mean",
        "n_snapshots",
        "n_flagged",
    }
    assert set(schemas.CalibrationFit.model_fields) == {
        "site_id",
        "as_of",
        "status",
        "ref_site_id",
        "distance_m",
        "window_start",
        "window_end",
        "n_pairs",
        "slope",
        "intercept",
        "r2",
        "rmse",
    }
    assert set(schemas.CalibratedHourly.model_fields) == {
        "site_id",
        "hour",
        "pm25_calibrated",
        "pm25_corrected_mean",
        "n_snapshots",
        "fit_as_of",
        "fit_status",
    }
    assert {s.value for s in schemas.FitStatus} == {"fitted", "pooled", "uncalibrated"}
    with pytest.raises(ValidationError):
        schemas.SensorHourly(
            site_id="purpleair:1",
            hour=datetime(2026, 9, 20),  # naive
            pm25_corrected_mean=1.0,
            humidity_mean=50.0,
            n_snapshots=1,
            n_flagged=0,
        )


# @spec CAL-STORE-002
@pytest.mark.parametrize("record, frame_model", PAIRS)
def test_record_and_frame_models_conform(record, frame_model):
    columns = frame_model.to_schema().columns
    assert set(columns) == set(record.model_fields)
    for name, field in record.model_fields.items():
        assert columns[name].nullable == (type(None) in _args(field.annotation)), name
        assert _compatible(field.annotation, str(columns[name].dtype)), (name, columns[name].dtype)


# @spec CAL-STORE-003
def test_frames_reject_duplicate_keys(archive_uri, settings):
    fit_calibrations(archive_uri, AS_OF, settings)
    from aqdt.observation_store.archive import read_partitioned

    for product in (SENSOR_HOURLY, FITS, CALIBRATED_HOURLY):
        frame = read_partitioned(archive_uri, product)
        if len(frame) == 0:
            continue
        product.frame_model.validate(frame)
        with pytest.raises(FrameError):
            product.frame_model.validate(pd.concat([frame, frame.iloc[[0]]], ignore_index=True))


# @spec CAL-STORE-004
def test_products_are_laid_out_under_calibration(archive_uri, settings):
    assert isinstance(SENSOR_HOURLY, Product) and isinstance(FITS, Product)
    assert isinstance(CALIBRATED_HOURLY, Product)
    assert SENSOR_HOURLY.prefix == "calibration/sensor_hourly"
    assert FITS.prefix == "calibration/fits"
    assert CALIBRATED_HOURLY.prefix == "calibration/calibrated_hourly"
    assert SENSOR_HOURLY.key_cols == ["site_id", "hour"]
    assert FITS.key_cols == ["site_id", "as_of"]
    assert CALIBRATED_HOURLY.key_cols == ["site_id", "hour"]
    assert list(SENSOR_HOURLY.partition_keys) == ["date"]
    assert list(FITS.partition_keys) == ["as_of"]
    assert list(CALIBRATED_HOURLY.partition_keys) == ["date"]

    fit_calibrations(archive_uri, AS_OF, settings)
    root = Path(archive_uri)
    assert (root / "calibration/fits/as_of=2026-09-20T00/fits.parquet").exists()
    assert (root / "calibration/sensor_hourly/date=2026-09-19/sensor_hourly.parquet").exists()


# @spec CAL-STORE-005
def test_products_are_read_back_through_read_partitioned(archive_uri, settings):
    from aqdt.observation_store.archive import read_partitioned

    written = fit_calibrations(archive_uri, AS_OF, settings)
    stored = read_partitioned(archive_uri, FITS, as_of="2026-09-20T00")
    assert len(stored) == len(written)
    assert set(stored["site_id"]) == {f.site_id for f in written}


# --- Settings -----------------------------------------------------------------


# @spec CAL-CFG-001
def test_settings_defaults_and_environment(monkeypatch):
    for name in ("AQDT_CAL_MAX_DISTANCE_M", "AQDT_CAL_WINDOW_DAYS", "AQDT_CAL_MIN_PAIRS"):
        monkeypatch.delenv(name, raising=False)
    s = CalibrationSettings()
    assert (s.max_distance_m, s.window_days, s.min_pairs) == (10_000, 30, 72)
    monkeypatch.setenv("AQDT_CAL_MAX_DISTANCE_M", "2500")
    monkeypatch.setenv("AQDT_CAL_WINDOW_DAYS", "7")
    monkeypatch.setenv("AQDT_CAL_MIN_PAIRS", "24")
    s = CalibrationSettings()
    assert (s.max_distance_m, s.window_days, s.min_pairs) == (2500, 7, 24)
    assert CalibrationSettings(window_days=14).window_days == 14


# @spec CAL-CFG-002
@pytest.mark.parametrize("name", ["max_distance_m", "window_days", "min_pairs"])
def test_non_positive_settings_fail_naming_the_setting(name):
    with pytest.raises(ValidationError, match=name):
        CalibrationSettings(**{name: 0})
    with pytest.raises(ValidationError, match=name):
        CalibrationSettings(**{name: -1})


# @spec CAL-CFG-003
def test_tests_need_neither_network_nor_any_service():
    here = Path(__file__).parent
    others = [p for p in here.glob("test_*.py") if p.name != Path(__file__).name]
    source = "\n".join(p.read_text() for p in others)
    assert "import httpx" not in source
    conftest = (here / "conftest.py").read_text()
    assert "write_observations" in conftest and "json" not in conftest  # synthetic, not recorded
