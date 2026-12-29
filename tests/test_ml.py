"""The fraud model's pipeline: features without leakage, preprocessing of missing values,
the synthetic dataset, training on a small dataset, and inference with SHAP."""

import json
from datetime import datetime, timedelta

import numpy as np
import pytest

from app.ml import dataset, train
from app.ml import model as fraud_model
from app.ml.features import ALL_FEATURES, Inbound, PaymentContext, PriorPayment, compute
from app.services import risk

AT = datetime(2026, 6, 1, 14, 30)


def _context(history, inbound=()) -> PaymentContext:
    return PaymentContext(
        at=AT,
        amount_cents=12_000,
        balance_before_cents=50_000,
        payee_id=9,
        payee_category="gift_cards",
        device_id="phone",
        payer_created_at=AT - timedelta(days=400),
        payee_created_at=AT - timedelta(days=3),
        payer_history=list(history),
        payee_inbound=list(inbound),
    )


PAST = [
    PriorPayment(AT - timedelta(days=20), 2_000, 4, "food_drink", "phone", False),
    PriorPayment(AT - timedelta(days=5), 3_000, 5, "groceries", "phone", False),
    PriorPayment(AT - timedelta(hours=2), 1_500, 4, "food_drink", "laptop", True),
]


def test_features_only_use_what_happened_before_the_payment():
    later = [
        PriorPayment(AT, 99_999, 9, "gift_cards", "other", False),  # same instant
        PriorPayment(AT + timedelta(minutes=1), 5_000, 9, "gift_cards", "phone", False),
    ]
    inbound_later = [Inbound(AT + timedelta(seconds=5), 77)]
    assert compute(_context(PAST + later, inbound_later)) == compute(_context(PAST))


def test_features_of_a_payment():
    f = compute(_context(PAST, [Inbound(AT - timedelta(hours=1), 70)]))
    assert set(f) == set(ALL_FEATURES)
    assert f["new_payee"] == 1.0  # never paid payee 9
    assert f["new_device"] == 0.0  # "phone" paid successfully before; "laptop" only failed
    assert f["failed_24h"] == 1.0
    assert f["txn_count_24h"] == 1.0 and f["txn_count_30d"] == 3.0
    assert f["amount_to_avg_ratio"] == pytest.approx(12_000 / 2_500)
    assert f["amount_to_balance"] == pytest.approx(0.24)
    assert f["payee_distinct_senders_24h"] == 1.0
    assert f["payee_category"] == "gift_cards" and f["category_share_90d"] == 0.0


def test_a_first_payment_has_no_history_features():
    f = compute(_context([]))
    for name in ("seconds_since_last_log", "avg_amount_90d_log", "amount_to_avg_ratio"):
        assert f[name] is None
    assert f["new_payee"] == 1.0


@pytest.mark.filterwarnings("ignore:Skipping features without any observed values")
def test_preprocessing_fills_missing_values_and_ignores_unknown_categories():
    rows = [compute(_context(PAST)), compute(_context([]))]
    rows[1]["payee_category"] = "something new"
    pre = train.make_preprocessor()
    matrix = np.asarray(pre.fit_transform(fraud_model.frame(rows)), dtype=float)
    assert not np.isnan(matrix).any()
    columns = list(pre.get_feature_names_out())
    assert "missingindicator_amount_to_avg_ratio" in columns  # missing is itself a signal
    one_hot = [i for i, c in enumerate(columns) if c.startswith("payee_category_")]
    assert matrix[1, one_hot].sum() == 0  # unknown category: no column set


SMALL = {"n_users": 160, "n_merchants": 15, "n_mules": 8, "takeovers": 14, "rapid_fire": 8}


def test_the_dataset_is_reproducible_labelled_and_synthetic():
    first = dataset.generate(seed=11, **SMALL)
    second = dataset.generate(seed=11, **SMALL)
    assert first.equals(second)
    assert not first.equals(dataset.generate(seed=12, **SMALL))
    assert set(ALL_FEATURES) <= set(first.columns)
    assert set(first["label"]) == {0, 1}
    fraud_patterns = set(first.loc[first["label"] == 1, "pattern"])
    assert fraud_patterns <= {"account_takeover", "rapid_fire", "mule_scam"}
    assert first["timestamp"].is_monotonic_increasing


def test_oversampling_repeats_fraud_rows_only():
    y = np.array([0] * 90 + [1] * 10)
    x = np.arange(100).reshape(-1, 1)
    xb, yb = train.oversample(x, y, np.random.default_rng(0))
    assert (yb == 0).sum() == 90 and (yb == 1).mean() == pytest.approx(0.2, abs=0.01)
    assert set(xb[yb == 1, 0]) <= set(range(90, 100))  # copies of fraud rows, nothing new


def test_training_writes_a_versioned_bundle_with_measured_metrics(tmp_path):
    data_path = tmp_path / "data.csv.gz"
    frame = dataset.generate(seed=5, **SMALL)
    frame.to_csv(data_path, index=False)
    out = tmp_path / "fraud"
    version, metrics, metadata = train.train(data_path, out, quick=True)

    assert (out / "CURRENT").read_text().strip() == version
    loaded = fraud_model.FraudModel(out, version)
    assert loaded.meta["synthetic_data"] is True
    # The test split is scored as it is: resampling touched only the training split.
    _, _, test = train.split_by_time(train.load(data_path))
    assert metrics["test_rows"] == len(test)
    assert metrics["test_fraud"] == int(test["label"].sum())
    cm = metrics["classifier"]["confusion_matrix"]
    assert sum(cm.values()) == len(test)
    assert json.loads((out / version / "metrics.json").read_text()) == metrics
    predictions = loaded.predict(test.head(5).to_dict("records"))
    assert all(0 <= p.probability <= 1 for p in predictions)


TRAINED = risk.PROJECT_ROOT / "ml/artifacts/fraud"
trained = pytest.mark.skipif(
    fraud_model.current_version(TRAINED) is None,
    reason="no trained model: run python -m app.ml.train",
)


@trained
def test_inference_explains_each_score_with_shap_values():
    shap = pytest.importorskip("shap")
    model = fraud_model.load(TRAINED)
    rows = [compute(_context(PAST)), compute(_context([]))]
    predictions = model.predict(rows)
    for p in predictions:
        assert 0 <= p.probability <= 1 and 0 <= p.anomaly_percentile <= 1
        assert set(p.contributions) <= set(ALL_FEATURES)

    # XGBoost's own contributions are exact TreeSHAP values: they match the shap library
    # and add up to the model's raw output.
    import xgboost as xgb

    matrix = model.transform(rows)
    data = xgb.DMatrix(matrix, feature_names=model.columns)
    contribs = model.booster.predict(data, pred_contribs=True)
    margin = model.booster.predict(data, output_margin=True)
    assert np.allclose(contribs.sum(axis=1), margin, atol=1e-4)
    explained = shap.TreeExplainer(model.booster).shap_values(matrix)
    assert np.allclose(explained, contribs[:, :-1], atol=1e-3)
