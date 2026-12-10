import asyncio
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np

from async_engine import DataEngine
from database import Database
from market import AsyncBinanceClient
from ml import _walk_forward_validate, _time_series_cv, predict_latest


class LocalRuntimeTests(unittest.TestCase):
    def test_seven_day_history_supports_24h_validation(self):
        # 2015 five-minute candles, minus 49 warm-up rows and a 288-row target.
        X = np.ones((1678, 12))
        for requested in (5, 3):
            folds = list(_time_series_cv(len(X), requested, 288).split(X))
            self.assertEqual(len(folds), requested)
            for train, validation in folds:
                self.assertGreaterEqual(len(train), 50)
                self.assertGreaterEqual(len(validation), 50)
                self.assertLess(train[-1] + 288, validation[0])

    def test_short_history_reduces_fold_count_without_shrinking_gap(self):
        X = np.ones((500, 12))
        folds = list(_time_series_cv(len(X), 5, 288).split(X))
        self.assertEqual(len(folds), 2)
        for train, validation in folds:
            self.assertLess(train[-1] + 288, validation[0])

    def test_insufficient_history_has_actionable_error(self):
        with self.assertRaisesRegex(ValueError, "Load more history"):
            _time_series_cv(711, 5, 1440)

    def test_train_all_reports_partial_and_total_failure(self):
        for fail_all in (False, True):
            with self.subTest(fail_all=fail_all):
                db = MagicMock()
                db.last_timestamp.return_value = 123
                engine = DataEngine(db, demo=True)
                engine._load_features_matrix = MagicMock(
                    return_value=(np.ones((600, 6)), np.ones((600, 12))))
                events = []
                engine.subscribe(lambda event, payload: events.append((event, payload)))

                def train(symbol, timeframe, candles, X, threshold, seconds):
                    if fail_all or seconds == 86400:
                        raise ValueError("Load more history")
                    return {"horizon_seconds": seconds}

                engine.start()
                try:
                    with patch("ml.train_model", side_effect=train):
                        records = engine.request_train_all_horizons("BTCUSDT", "5m").result(timeout=10)
                    summary = next(p for e, p in events if e == "train_all_finished")
                    self.assertEqual(len(records), 0 if fail_all else 4)
                    self.assertEqual(len(summary["completed"]), len(records))
                    self.assertEqual(len(summary["failures"]), 5 if fail_all else 1)
                    self.assertEqual(summary["failures"][-1]["horizon"], "24h")
                    self.assertEqual(summary["failures"][-1]["error"], "Load more history")
                    if fail_all:
                        db.set_state.assert_not_called()
                finally:
                    engine.stop()

    def test_access_restriction_fails_without_retry(self):
        response = MagicMock(status=451)
        response.read = AsyncMock(return_value=b'{"msg":"Restricted location"}')
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=response)
        context.__aexit__ = AsyncMock(return_value=False)
        session = MagicMock()
        session.get.return_value = context
        with patch("market.asyncio.sleep", new_callable=AsyncMock) as sleep:
            with self.assertRaisesRegex(RuntimeError, "HTTP 451.*restricted"):
                asyncio.run(AsyncBinanceClient()._request(session, "https://example.invalid", {}))
        session.get.assert_called_once()
        sleep.assert_not_awaited()

    def test_only_closed_candles_are_loaded(self):
        client = AsyncBinanceClient()
        client._request = AsyncMock(return_value=[
            [0, "1", "2", "0.5", "1.5", "10", 999],
            [1000, "1", "2", "0.5", "1.5", "10", 1999],
        ])
        with patch("market.time.time", return_value=1.5):
            rows = asyncio.run(client.fetch_klines(None, "BTCUSDT", "1m"))
        self.assertEqual([r[0] for r in rows], [0])

    def test_prediction_uses_model_class_labels(self):
        class Classifier:
            classes_ = np.array([1, 2])

            def predict_proba(self, x):
                return np.array([[0.2, 0.8]])

        class Regressor:
            def predict(self, x):
                return np.array([0.01])

        pred = predict_latest(np.array([[0, 1, 2, 0.5, 1.5, 10]]),
                              np.ones((1, 12)), Classifier(), Regressor())
        self.assertEqual(pred["direction"], "UP")
        self.assertEqual(pred["probability"], 0.8)

    def test_validation_keeps_labels_before_validation_period(self):
        from sklearn.model_selection import TimeSeriesSplit
        observed = []

        class CheckedSplit(TimeSeriesSplit):
            def split(self, X, *args, **kwargs):
                for train, validation in super().split(X, *args, **kwargs):
                    observed.append((train[-1], validation[0]))
                    yield train, validation

        class Estimator:
            def fit(self, X, y):
                return self

            def predict(self, X):
                return np.zeros(len(X))

        with patch("ml.TimeSeriesSplit", CheckedSplit), \
                patch("ml._make_classifier", return_value=Estimator()), \
                patch("ml._make_regressor", return_value=Estimator()):
            _walk_forward_validate(np.ones((600, 12)), np.zeros(600),
                                   np.zeros(600), 5, horizon_idx=12)
        self.assertTrue(observed)
        for train_end, validation_start in observed:
            self.assertLess(train_end + 12, validation_start)

    def test_offline_load_never_creates_network_session(self):
        db = Database(":memory:")
        engine = DataEngine(db, offline=True)
        engine.start()
        try:
            inserted, rows = engine.request_sync("BTCUSDT", "5m").result(timeout=10)
            self.assertEqual((inserted, rows), (0, []))
            self.assertIsNone(engine._session)
        finally:
            engine.stop()
            db.close()
        self.assertFalse(engine._thread.is_alive())

    def test_failed_operation_is_reported_and_finished(self):
        db = Database(":memory:")
        engine = DataEngine(db, offline=True)
        events = []
        engine.subscribe(lambda event, payload: events.append((event, payload)))
        engine.start()
        try:
            with self.assertRaisesRegex(ValueError, "No data"):
                engine.request_train("BTCUSDT", "5m").result(timeout=10)
            self.assertTrue(any(event == "sync_error" for event, _ in events))
            self.assertIn(("operation_finished", {"action": "train"}), events)
        finally:
            engine.stop()
            db.close()

    def test_demo_train_all_predict_and_reload(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch("ml.ML_MODELS_DIR", directory):
            db = Database(":memory:")
            engine = DataEngine(db, demo=True)
            engine.start()
            try:
                inserted, rows = engine.request_sync("BTCUSDT", "5m").result(timeout=60)
                self.assertEqual(inserted, 2200)
                self.assertEqual(len(rows), 2200)
                self.assertIsNone(engine._session)
                models = engine.request_train_all_horizons("BTCUSDT", "5m").result(timeout=180)
                self.assertEqual({m["horizon_seconds"] for m in models}, {300, 900, 3600, 14400, 86400})
                preds = engine.request_predict_all_horizons("BTCUSDT", "5m").result(timeout=60)
                self.assertEqual(len(preds), 5)
                self.assertEqual(len(db.get_predictions()), 5)
                self.assertTrue(all(p["direction"] in ("UP", "FLAT", "DOWN") for p in preds))
                inserted, _ = engine.request_sync("BTCUSDT", "5m").result(timeout=60)
                self.assertEqual(inserted, 0)
            finally:
                engine.stop()
                db.close()


if __name__ == "__main__":
    unittest.main()
