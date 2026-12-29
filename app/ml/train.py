"""Trains, evaluates and saves the fraud model bundle.

    python -m app.ml.train            full grid search
    python -m app.ml.train --quick    two settings only, for tests and quick checks

The pipeline:
1. load the synthetic dataset (generated first if missing) and check its columns;
2. split by time: the oldest 70% trains, the next 15% validates, the newest 15% tests,
   so the model is always judged on payments that happen after everything it saw;
3. preprocess: median imputation with missing-value flags, one-hot payee category,
   fitted on the training split only;
4. balance classes by oversampling fraud in the training split only;
5. tune XGBoost on validation PR-AUC, calibrate its probabilities on validation;
6. train an Isolation Forest on normal training payments;
7. pick the anomaly weight on validation, then measure everything once on test;
8. save the bundle under a version derived from the data and the settings.

The data is synthetic, so the metrics describe how well the model separates the
simulated patterns. They say nothing about real-world fraud.
"""

import argparse
import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    precision_recall_fscore_support,
    roc_auc_score,
)
from sklearn.preprocessing import OneHotEncoder

from app.ml import dataset
from app.ml.features import ALL_FEATURES, CATEGORICAL_FEATURES, NUMERIC_FEATURES, PAYEE_CATEGORIES
from app.ml.model import FraudModel, combine, frame, source_feature

ARTIFACTS = Path("ml/artifacts/fraud")
SEED = 7
OVERSAMPLE_TO = 0.2  # fraud share of the training split after oversampling
FULL_GRID = [
    {"max_depth": d, "learning_rate": lr, "n_estimators": n, "min_child_weight": m}
    for d in (3, 5, 7)
    for lr in (0.05, 0.1)
    for n in (200, 400)
    for m in (1, 5)
]
QUICK_GRID = [
    {"max_depth": 4, "learning_rate": 0.1, "n_estimators": 150, "min_child_weight": 1},
    {"max_depth": 6, "learning_rate": 0.1, "n_estimators": 150, "min_child_weight": 5},
]
ANOMALY_WEIGHTS = (0.0, 0.1, 0.2, 0.3)
# Validation holds only fraud patterns the classifier was trained on, so it cannot show
# what the anomaly detector is for: patterns nobody labelled yet. It always keeps at least
# this weight; the search over all weights is saved alongside for comparison.
MIN_ANOMALY_WEIGHT = 0.1
# The rules the payment service runs, applied offline for comparison.
RULE_AMOUNT_CENTS = 1_000_000
RULE_VELOCITY_MAX = 5
RULE_POINTS = 40
BANDS = {"low": (0, 30), "medium": (31, 60), "high": (61, 80), "critical": (81, 100)}


def load(path: Path) -> pd.DataFrame:
    if not path.exists():
        dataset.write(path)
    data = pd.read_csv(path, parse_dates=["timestamp"])
    missing = {*ALL_FEATURES, "label", "timestamp", "amount_cents"} - set(data.columns)
    if missing:
        raise ValueError(f"dataset is missing columns: {sorted(missing)}")
    data = data.drop_duplicates().sort_values("timestamp", kind="stable")
    return data.reset_index(drop=True)


def split_by_time(data: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    first, second = data["timestamp"].quantile([0.70, 0.85])
    train = data[data["timestamp"] < first]
    valid = data[(data["timestamp"] >= first) & (data["timestamp"] < second)]
    test = data[data["timestamp"] >= second]
    return train, valid, test


def make_preprocessor() -> ColumnTransformer:
    return ColumnTransformer(
        [
            ("num", SimpleImputer(strategy="median", add_indicator=True), NUMERIC_FEATURES),
            (
                "cat",
                OneHotEncoder(
                    categories=[list(PAYEE_CATEGORIES)],
                    handle_unknown="ignore",
                    sparse_output=False,
                ),
                CATEGORICAL_FEATURES,
            ),
        ],
        verbose_feature_names_out=False,
    )


def oversample(x: np.ndarray, y: np.ndarray, rng: np.random.Generator):
    """Repeats fraud rows at random until they make up OVERSAMPLE_TO of the rows."""
    positives = np.flatnonzero(y == 1)
    negatives = int((y == 0).sum())
    wanted = int(OVERSAMPLE_TO / (1 - OVERSAMPLE_TO) * negatives)
    extra = rng.choice(positives, size=max(0, wanted - len(positives)), replace=True)
    order = rng.permutation(np.concatenate([np.arange(len(y)), extra]))
    return x[order], y[order]


def rule_points(data: pd.DataFrame) -> np.ndarray:
    amount = (data["amount_cents"] >= RULE_AMOUNT_CENTS).to_numpy()
    velocity = (data["attempts_60s"] > RULE_VELOCITY_MAX).to_numpy()
    return RULE_POINTS * (amount.astype(int) + velocity.astype(int))


def binary_metrics(y: np.ndarray, flagged: np.ndarray) -> dict:
    tn, fp, fn, tp = confusion_matrix(y, flagged, labels=[0, 1]).ravel()
    precision, recall, f1, _ = precision_recall_fscore_support(
        y, flagged, average="binary", zero_division=0
    )
    return {
        "precision": round(float(precision), 4),
        "recall": round(float(recall), 4),
        "f1": round(float(f1), 4),
        "false_positive_rate": round(float(fp / max(fp + tn, 1)), 4),
        "confusion_matrix": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
    }


def ranking_metrics(y: np.ndarray, score: np.ndarray) -> dict:
    return {
        "roc_auc": round(float(roc_auc_score(y, score)), 4),
        "pr_auc": round(float(average_precision_score(y, score)), 4),
    }


def best_f1_threshold(y: np.ndarray, probability: np.ndarray) -> float:
    candidates = np.unique(np.round(probability, 3))
    best, best_f1 = 0.5, -1.0
    for threshold in candidates:
        f1 = precision_recall_fscore_support(
            y, probability >= threshold, average="binary", zero_division=0
        )[2]
        if f1 > best_f1:
            best, best_f1 = float(threshold), f1
    return best


def shap_importance(booster: xgb.Booster, matrix: np.ndarray, columns: list[str]) -> dict:
    """Mean |SHAP value| per original feature, with the shap library where it works."""
    method = "shap.TreeExplainer"
    try:
        import shap

        values = shap.TreeExplainer(booster).shap_values(matrix)
    except Exception as exc:  # fall back to XGBoost's own TreeSHAP
        method = f"xgboost pred_contribs ({type(exc).__name__} from shap)"
        data = xgb.DMatrix(matrix, feature_names=columns)
        values = booster.predict(data, pred_contribs=True)[:, :-1]
    totals: dict[str, float] = {}
    for column, mean in zip(columns, np.abs(values).mean(axis=0), strict=True):
        name = source_feature(column)
        totals[name] = totals.get(name, 0.0) + float(mean)
    ranked = sorted(totals.items(), key=lambda item: -item[1])
    return {"method": method, "mean_abs_shap": {k: round(v, 4) for k, v in ranked}}


def band_table(y: np.ndarray, score: np.ndarray) -> dict:
    out = {}
    for band, (low, high) in BANDS.items():
        inside = (score >= low) & (score <= high)
        out[band] = {
            "payments": int(inside.sum()),
            "fraud": int(y[inside].sum()),
            "fraud_rate": round(float(y[inside].mean()), 4) if inside.any() else None,
        }
    return out


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def train(data_path: Path = dataset.DATA_PATH, out: Path = ARTIFACTS, quick: bool = False):
    started = time.monotonic()
    rng = np.random.default_rng(SEED)
    data = load(data_path)
    train_df, valid_df, test_df = split_by_time(data)
    y_train, y_valid, y_test = (d["label"].to_numpy() for d in (train_df, valid_df, test_df))

    pre = make_preprocessor()
    x_train = np.asarray(pre.fit_transform(frame(train_df.to_dict("records"))), dtype=float)
    columns = [str(c) for c in pre.get_feature_names_out()]
    x_valid = np.asarray(pre.transform(frame(valid_df.to_dict("records"))), dtype=float)
    x_test = np.asarray(pre.transform(frame(test_df.to_dict("records"))), dtype=float)
    x_balanced, y_balanced = oversample(x_train, y_train, rng)

    grid = QUICK_GRID if quick else FULL_GRID
    tuning = []
    best, best_booster = None, None
    for params in grid:
        model = xgb.XGBClassifier(
            **params,
            subsample=0.9,
            colsample_bytree=0.9,
            tree_method="hist",
            eval_metric="aucpr",
            random_state=SEED,
            n_jobs=4,
        )
        model.fit(x_balanced, y_balanced)
        score = float(average_precision_score(y_valid, model.predict_proba(x_valid)[:, 1]))
        tuning.append({**params, "validation_pr_auc": round(score, 4)})
        if best is None or score > best["validation_pr_auc"]:
            best, best_booster = {**params, "validation_pr_auc": round(score, 4)}, model
    assert best is not None and best_booster is not None
    booster = best_booster.get_booster()
    booster.feature_names = columns

    def raw_probability(x: np.ndarray) -> np.ndarray:
        return booster.predict(xgb.DMatrix(x, feature_names=columns))

    calibrator = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)
    calibrator.fit(raw_probability(x_valid), y_valid)
    p_valid = calibrator.predict(raw_probability(x_valid))
    p_test_raw = raw_probability(x_test)
    p_test = calibrator.predict(p_test_raw)
    threshold = best_f1_threshold(y_valid, p_valid)

    isoforest = IsolationForest(n_estimators=200, random_state=SEED, n_jobs=4)
    isoforest.fit(x_train[y_train == 0])
    normal_raw = -isoforest.score_samples(x_train[y_train == 0])
    quantiles = np.quantile(normal_raw, np.linspace(0, 1, 1001))

    def percentile(x: np.ndarray) -> np.ndarray:
        steps = np.searchsorted(quantiles, -isoforest.score_samples(x), side="right")
        return np.clip(steps / (len(quantiles) - 1), 0, 1)

    a_valid, a_test = percentile(x_valid), percentile(x_test)
    rules_valid, rules_test = rule_points(valid_df), rule_points(test_df)

    def hybrid(p, a, rules, weight_anomaly):
        weight_model = 1.0 - weight_anomaly
        return np.array(
            [
                combine(pi, ai, int(ri), weight_model, weight_anomaly)
                for pi, ai, ri in zip(p, a, rules, strict=True)
            ]
        )

    weight_search = {
        str(w): round(
            float(average_precision_score(y_valid, hybrid(p_valid, a_valid, rules_valid, w))), 4
        )
        for w in ANOMALY_WEIGHTS
    }
    allowed = [w for w in ANOMALY_WEIGHTS if w >= MIN_ANOMALY_WEIGHT]
    weight_anomaly = float(max(allowed, key=lambda w: weight_search[str(w)]))
    weight_model = round(1.0 - weight_anomaly, 2)
    score_test = hybrid(p_test, a_test, rules_test, weight_anomaly)

    per_pattern = {}
    for pattern, _rows in test_df.groupby("pattern"):
        mask = (test_df["pattern"] == pattern).to_numpy()
        per_pattern[str(pattern)] = {
            "payments": int(mask.sum()),
            "flagged_medium_or_above": int((score_test[mask] >= 31).sum()),
        }

    metrics = {
        "synthetic_data": True,
        "note": "Measured on the newest 15% of a synthetic, simulated dataset. These "
        "numbers describe the simulated patterns only, not real-world fraud.",
        "test_rows": len(test_df),
        "test_fraud": int(y_test.sum()),
        "classifier": {
            **ranking_metrics(y_test, p_test),
            "threshold": round(threshold, 4),
            "threshold_chosen_on": "validation, best F1",
            **binary_metrics(y_test, p_test >= threshold),
            "brier_raw": round(float(brier_score_loss(y_test, p_test_raw)), 5),
            "brier_calibrated": round(float(brier_score_loss(y_test, p_test)), 5),
        },
        "isolation_forest": {
            **ranking_metrics(y_test, a_test),
            "note": "Anomaly percentile, ranked against normal training payments. "
            "Not a probability.",
            "top_1_percent": binary_metrics(y_test, a_test >= 0.99),
        },
        "rules_only": binary_metrics(y_test, rules_test > 0),
        "hybrid_score": {
            **ranking_metrics(y_test, score_test),
            "weights": {"model": weight_model, "anomaly": weight_anomaly},
            "flag_at_31_medium_or_above": binary_metrics(y_test, score_test >= 31),
            "flag_at_61_high_or_above": binary_metrics(y_test, score_test >= 61),
            "bands": band_table(y_test, score_test),
            "by_pattern": per_pattern,
        },
        "feature_importance": shap_importance(booster, x_test[:3000], columns),
    }

    data_sha = file_digest(data_path)
    settings = {"params": best, "seed": SEED, "oversample_to": OVERSAMPLE_TO, "quick": quick}
    digest = hashlib.sha256((data_sha + json.dumps(settings, sort_keys=True)).encode())
    created = datetime.now(UTC)
    version = f"{created:%Y.%m.%d}-{digest.hexdigest()[:8]}"
    folder = out / version
    folder.mkdir(parents=True, exist_ok=True)

    def span(frame_: pd.DataFrame) -> dict:
        return {
            "rows": len(frame_),
            "fraud": int(frame_["label"].sum()),
            "from": frame_["timestamp"].min().isoformat(),
            "to": frame_["timestamp"].max().isoformat(),
        }

    metadata = {
        "version": version,
        "created_at": created.replace(microsecond=0).isoformat(),
        "synthetic_data": True,
        "dataset": {
            "path": data_path.as_posix(),
            "sha256": data_sha,
            "rows": len(data),
            "fraud_share": round(float(data["label"].mean()), 4),
            "generator_seed": dataset.DEFAULT_SEED,
        },
        "splits": {"train": span(train_df), "validation": span(valid_df), "test": span(test_df)},
        "features": ALL_FEATURES,
        "transformed_features": columns,
        "classifier": {"type": "XGBoost", "params": best, "tuning": tuning},
        "calibration": "isotonic regression on the validation split",
        "anomaly_model": {"type": "IsolationForest", "n_estimators": 200},
        "anomaly_quantiles": [float(q) for q in quantiles],
        "weights": {
            "model": weight_model,
            "anomaly": weight_anomaly,
            "minimum_anomaly_weight": MIN_ANOMALY_WEIGHT,
            "validation_pr_auc_by_anomaly_weight": weight_search,
        },
        "rules": {"amount_cents": RULE_AMOUNT_CENTS, "velocity_max_per_60s": RULE_VELOCITY_MAX},
        "classifier_threshold": round(threshold, 4),
        "training_seconds": round(time.monotonic() - started, 1),
    }
    joblib.dump(pre, folder / "preprocessor.joblib")
    joblib.dump(calibrator, folder / "calibrator.joblib")
    joblib.dump(isoforest, folder / "isoforest.joblib", compress=3)
    booster.save_model(folder / "classifier.ubj")
    (folder / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    (folder / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    FraudModel(out, version)  # the saved bundle must load before it becomes current
    (out / "CURRENT").write_text(version + "\n", encoding="utf-8")
    return version, metrics, metadata


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=dataset.DATA_PATH)
    parser.add_argument("--out", type=Path, default=ARTIFACTS)
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    version, metrics, metadata = train(args.data, args.out, args.quick)
    print(f"saved fraud model {version} in {metadata['training_seconds']}s")
    print(json.dumps({k: v for k, v in metrics.items() if k != "feature_importance"}, indent=2))
    print(json.dumps(metrics["feature_importance"], indent=2))


if __name__ == "__main__":
    main()
