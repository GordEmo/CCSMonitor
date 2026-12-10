"""Exercise the actual desktop entry point. Requires a display (or xvfb-run)."""
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
from demo import demo_candles

app.configure_runtime()

with tempfile.TemporaryDirectory(prefix="ccsmonitor-gui-") as directory:
    # Set before importing ui/config, just as app.main does in normal startup.
    os.environ["CCSMONITOR_DATA_DIR"] = str(Path(directory) / "demo-data")
    import ui

    failures = []
    checked = []

    class SmokeApp(ui.CCSMonitorApp):
        def __init__(self, root, db, engine):
            super().__init__(root, db, engine)
            root.report_callback_exception = self.failed
            self.deadline = time.monotonic() + 180
            self.stage = "chart"
            root.after(100, self.verify)

        def failed(self, kind, value, tb):
            failures.append("".join(traceback.format_exception(kind, value, tb)))
            self.root.destroy()

        def verify(self):
            try:
                if time.monotonic() > self.deadline:
                    raise AssertionError(f"GUI smoke timeout at {self.stage}")
                if self._x is None:
                    self.root.after(100, self.verify)
                    return
                assert self._n == 2015, self._n
                assert "DEMO" in self.root.title()
                assert not self.auto_var.get()
                assert str(self.btn_load["state"]) == "normal"
                if self.stage == "chart":
                    checked.append("seven-day chart: 2015 candles")
                    self._on_train_all()
                    assert str(self.btn_train_all["state"]) == "disabled"
                    self.stage = "training"
                    self.root.after(100, self.verify)
                    return
                if self.stage == "training":
                    if str(self.btn_train_all["state"]) != "normal":
                        self.root.after(100, self.verify)
                        return
                    assert len(self.db.get_all_models("BTCUSDT", "5m")) == 5
                    assert self.lbl_status.cget("text") == "Train All: 5/5 succeeded"
                    checked.append("Train All button completes and recovers")
                    self._on_predict_all()
                    self.stage = "predictions"
                    self.root.after(100, self.verify)
                    return
                if (len(self.db.get_predictions()) < 5 or self.engine._predict_running
                        or self._prediction is None):
                    self.root.after(100, self.verify)
                    return
                checked.append("Predict All stores 5 forecasts")
                self.root.update_idletasks()
                for button in (self.btn_train_all, self.btn_predict_all, self.btn_consensus):
                    assert button.winfo_y() + button.winfo_height() <= self._toolbar.winfo_height()
                screenshot = os.environ.get("CCSMONITOR_SMOKE_SCREENSHOT")
                if screenshot:
                    from PIL import ImageGrab
                    x, y = self.root.winfo_rootx(), self.root.winfo_rooty()
                    ImageGrab.grab(bbox=(x, y, x + self.root.winfo_width(),
                                         y + self.root.winfo_height())).save(screenshot)
                for callback in [self._open_predictions_window,
                                 self._open_genomes_window,
                                 self._open_database_window,
                                 self._open_simulation_window,
                                 self._open_export_window]:
                    callback()
                    checked.append(callback.__name__)
                self.root.after(300, self._on_close)
            except Exception:
                self.failed(*sys.exc_info())

    with patch.object(ui, "CCSMonitorApp", SmokeApp), \
            patch.object(ui.CCSMonitorApp, "_setup_tray"), \
            patch("demo.demo_candles", side_effect=lambda symbol, tf: demo_candles(symbol, tf, count=2015)), \
            patch.object(sys, "argv", ["app.py", "--demo", "--data-dir", directory]):
        result = app.main()
    if failures:
        raise AssertionError("\n".join(failures))
    assert result == 0 and "Predict All stores 5 forecasts" in checked, (
        "GUI test closed before training and prediction completed", checked)
    print("GUI smoke OK:", ", ".join(checked))
