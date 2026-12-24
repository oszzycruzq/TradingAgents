"""Start the TradingAgents web UI: python -m webapp [--port 8000] [--no-browser]"""

import argparse
import os
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description="TradingAgents web UI")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    # Saved runs (eval_results/) and .env are relative to the project root.
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")

    import uvicorn

    url = f"http://127.0.0.1:{args.port}"
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"TradingAgents UI running at {url}")
    from .lock import status
    print("  phone access:", {"on": "ON, protected by your PIN", "off": "OFF, this computer only (set TA_WEB_PIN in .env)",
                              "bad": "BLOCKED, TA_WEB_PIN in .env must be 6 to 12 digits"}[status()])
    uvicorn.run("webapp.server:app", host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
