"""Desktop entry point. Run ./run.sh --help for local startup options."""
import argparse
import os
from pathlib import Path
import sys


def configure_runtime():
    """Expose optional project-local Tkinter and a writable Matplotlib cache."""
    import ctypes
    project = Path(__file__).resolve().parent
    local_lib = project / ".local-runtime/usr/lib"
    for path in (local_lib / "python3/dist-packages",
                 local_lib / f"python{sys.version_info.major}.{sys.version_info.minor}",
                 local_lib / f"python{sys.version_info.major}.{sys.version_info.minor}/lib-dynload"):
        if path.is_dir():
            sys.path.append(str(path))
    for library in local_lib.glob("**/libBLT.2.5.so.8.6"):
        ctypes.CDLL(str(library), mode=ctypes.RTLD_GLOBAL)
    os.environ.setdefault("MPLCONFIGDIR", str(project / ".local-runtime/matplotlib"))


def main():
    parser = argparse.ArgumentParser(description="CCSMonitor desktop market analyzer")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="use synthetic data, without network access")
    mode.add_argument("--offline", action="store_true", help="open the existing local database without networking")
    parser.add_argument("--data-dir", type=Path, help="directory for database, models and exports")
    parser.add_argument("--check", action="store_true", help="check imports and desktop display, then exit")
    args = parser.parse_args()

    project = Path(__file__).resolve().parent
    if args.demo:
        # Always isolate generated data from real market history, even with --data-dir.
        base = args.data_dir or Path(os.environ.get("CCSMONITOR_DATA_DIR", project))
        os.environ["CCSMONITOR_DATA_DIR"] = str(base / "demo-data")
    elif args.data_dir:
        os.environ["CCSMONITOR_DATA_DIR"] = str(args.data_dir)

    try:
        configure_runtime()
        import tkinter as tk
        from config import DATA_DIR, DB_PATH
        from database import Database
        from async_engine import DataEngine
        from ui import CCSMonitorApp
    except (ImportError, OSError) as exc:
        print(f"Missing runtime dependency: {exc}\nRun ./setup.sh first.", file=sys.stderr)
        return 1

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print(f"Cannot open desktop window: {exc}\nRun in a graphical desktop session (DISPLAY required on Linux).", file=sys.stderr)
        return 1
    if args.check:
        print(f"Runtime OK: Python {sys.version.split()[0]}, Tk {tk.TkVersion}; desktop display available.")
        root.destroy()
        return 0

    db = engine = app = None
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        db = Database(DB_PATH)
        engine = DataEngine(db, demo=args.demo, offline=args.offline)
        engine.start()
        app = CCSMonitorApp(root, db, engine)
        root.mainloop()
    finally:
        if app is not None:
            app._shutdown_tray()
        if engine is not None:
            engine.stop()
        if db is not None:
            db.close()
        try:
            root.destroy()
        except tk.TclError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
