"""Capture genuine screenshots of the locally running SCAR dashboard.

    python -m streamlit run streamlit/app.py --server.port 8000 &
    python scripts/capture_dashboard.py [--url http://127.0.0.1:8000/]

Requires Playwright + Chromium. Writes screenshots/*.png and screenshots/capture_log.json.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "screenshots"
TABS = [("Overview", "01_overview"), ("Consumption trends", "02_consumption_trends"),
        ("Actual vs expected", "03_actual_vs_expected_timeline"), ("Model comparison", "04_model_comparison"),
        ("Root causes", "05_root_cause_explanation"), ("Remediation", "06_remediation_dry_run"),
        ("Confusion matrices", "07_confusion_matrices"), ("Experiments", "08_experiments"),
        ("Run history", "09_run_history"), ("Snowflake telemetry", "10_snowflake_actual_telemetry"),
        ("Limitations", "11_limitations")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000/")
    ap.add_argument("--chromium", default="/usr/bin/chromium")
    a = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    log = []
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=a.chromium, args=["--no-sandbox"])
        pg = b.new_page(viewport={"width": 1500, "height": 1900}, device_scale_factor=1.0)
        pg.goto(a.url, wait_until="networkidle")
        pg.wait_for_selector("text=SCAR - Snowflake Cost Anomaly", timeout=120000)
        time.sleep(4)
        for tab, name in TABS:
            pg.get_by_role("tab", name=tab).click()
            time.sleep(3.5)
            errs = pg.locator("[data-testid='stException']").count()
            path = OUT / f"{name}.png"
            pg.screenshot(path=str(path), full_page=True)
            log.append(dict(tab=tab, file=str(path.relative_to(ROOT)), streamlit_exceptions=int(errs),
                            captured_utc=datetime.now(timezone.utc).isoformat()))
            print(tab, "exceptions:", errs)
        b.close()
    (OUT / "capture_log.json").write_text(json.dumps(dict(url=a.url, method="playwright chromium headless",
                                                          shots=log), indent=2))


if __name__ == "__main__":
    main()
