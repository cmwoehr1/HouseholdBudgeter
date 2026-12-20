"""Starts Household Budgeter. If it is already running, just opens its page."""
import subprocess
import sys
import urllib.request
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
# The app carries its own copy of the spreadsheet add-on (openpyxl), so a Python upgrade can't break it.
sys.path.insert(0, str(APP_DIR / "vendor"))
sys.path.insert(0, str(APP_DIR))

from config import PORT  # noqa: E402


def already_running():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/ping", timeout=1) as r:
            return b"household-budgeter" in r.read()
    except OSError:
        return False


if __name__ == "__main__":
    if already_running():
        subprocess.run(["open", f"http://127.0.0.1:{PORT}/"])
    elif "--rebuild" in sys.argv:
        import spreadsheet
        import store
        spreadsheet.build_workbook(store.load())
        print(spreadsheet.convert_to_numbers())
    else:
        import server
        server.serve(open_browser="--no-browser" not in sys.argv)
