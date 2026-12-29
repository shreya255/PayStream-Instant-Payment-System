"""The trained fraud model bundle and the hybrid risk score.

A bundle lives in ml/artifacts/fraud/<version>/ and ml/artifacts/fraud/CURRENT names the
one in use. It holds the preprocessing, an XGBoost classifier, the isotonic calibration
fitted on the validation split, an Isolation Forest trained on normal payments, and
metadata.json and metrics.json from training.

What each part gives:
* probability        the classifier's calibrated fraud probability (calibrated on
                     synthetic validation data, so it is only as good as that data);
* anomaly_percentile where the payment sits among normal training payments by the
                     Isolation Forest's score. A rank, not a probability;
* contributions      per-feature SHAP values (TreeSHAP, computed by XGBoost) in the
                     classifier's log-odds, before calibration.
"""

import json
import logging
import math
import threading
from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import xgboost as xgb

from app.ml.features import ALL_FEATURES, CATEGORICAL_FEATURES

log = logging.getLogger("paystream.fraud")


@dataclass(frozen=True)
class Prediction:
    probability: float
    anomaly_percentile: float
    contributions: dict[str, float]  # original feature name -> SHAP value (log-odds)


def source_feature(transformed: str) -> str:
    """Maps a preprocessed column back to the feature it came from."""
    if transformed.startswith("missingindicator_"):
        return transformed.removeprefix("missingindicator_")
    for name in CATEGORICAL_FEATURES:
        if transformed.startswith(f"{name}_"):
            return name
    return transformed


def anomaly_points(percentile: float) -> float:
    """Only the most unusual tenth of payments add anything: 0 at the 90th percentile,
    1 at the very top."""
    return max(0.0, (percentile - 0.9) / 0.1)


def combine(
    probability: float | None,
    anomaly_percentile: float | None,
    rule_points: int,
    weight_model: float,
    weight_anomaly: float,
) -> int:
    """The 0-100 risk score: the model blend plus rule points, capped at 100.

    Without a model (probability None) the rules alone set the score."""
    blend = 0.0
    if probability is not None:
        blend += weight_model * probability
    if anomaly_percentile is not None:
        blend += weight_anomaly * anomaly_points(anomaly_percentile)
    return max(0, min(100, round(100 * blend + rule_points)))


def frame(rows: list[dict]) -> pd.DataFrame:
    data = pd.DataFrame([{name: row.get(name) for name in ALL_FEATURES} for row in rows])
    numeric = [c for c in ALL_FEATURES if c not in CATEGORICAL_FEATURES]
    data[numeric] = data[numeric].astype(float)  # None becomes NaN, for the imputer
    return data


class FraudModel:
    def __init__(self, root: Path, version: str):
        folder = root / version
        self.version = version
        self.folder = folder
        self.meta = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
        self.preprocessor = joblib.load(folder / "preprocessor.joblib")
        self.calibrator = joblib.load(folder / "calibrator.joblib")
        self.isoforest = joblib.load(folder / "isoforest.joblib")
        self.booster = xgb.Booster()
        self.booster.load_model(folder / "classifier.ubj")
        self.columns: list[str] = list(self.meta["transformed_features"])
        self.quantiles = np.asarray(self.meta["anomaly_quantiles"], dtype=float)
        self._lock = threading.Lock()

    def metrics(self) -> dict:
        path = self.folder / "metrics.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def transform(self, rows: list[dict]) -> np.ndarray:
        return np.asarray(self.preprocessor.transform(frame(rows)), dtype=float)

    def anomaly_percentile(self, matrix: np.ndarray) -> np.ndarray:
        raw = -self.isoforest.score_samples(matrix)  # higher is more unusual
        steps = np.searchsorted(self.quantiles, raw, side="right")
        return np.clip(steps / (len(self.quantiles) - 1), 0.0, 1.0)

    def predict(self, rows: list[dict]) -> list[Prediction]:
        matrix = self.transform(rows)
        with self._lock:
            data = xgb.DMatrix(matrix, feature_names=self.columns)
            raw = self.booster.predict(data)
            contribs = self.booster.predict(data, pred_contribs=True)
            percentiles = self.anomaly_percentile(matrix)
        calibrated = self.calibrator.predict(raw)
        out = []
        for i in range(len(rows)):
            per_feature: dict[str, float] = {}
            for column, value in zip(self.columns, contribs[i][:-1], strict=True):
                name = source_feature(column)
                per_feature[name] = per_feature.get(name, 0.0) + float(value)
            probability = float(calibrated[i])
            if math.isnan(probability):
                probability = float(raw[i])
            out.append(Prediction(probability, float(percentiles[i]), per_feature))
        return out


_loaded: dict[tuple[str, str | None], FraudModel | None] = {}
_load_lock = threading.Lock()


def current_version(root: Path) -> str | None:
    marker = root / "CURRENT"
    if not marker.exists():
        return None
    return marker.read_text(encoding="utf-8").strip() or None


def load(root: Path) -> FraudModel | None:
    """The model CURRENT points at, loaded once per process and version. None if it is
    missing or unreadable; callers then score with the rules alone. CURRENT is read on
    every call, so a newly trained model is used without a restart."""
    version = current_version(root)
    key = (str(root.resolve()), version)
    with _load_lock:
        if key in _loaded:
            return _loaded[key]
        model = None
        if version is None:
            log.warning("no fraud model at %s: scoring with rules only", root)
        else:
            try:
                model = FraudModel(root, version)
                log.info("fraud model %s loaded", version)
            except Exception:
                log.exception("fraud model %s could not be loaded: rules only", version)
        _loaded[key] = model
        return model


def forget() -> None:
    """Drops loaded models, so the next load() reads the files again."""
    with _load_lock:
        _loaded.clear()
