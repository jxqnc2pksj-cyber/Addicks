#!/usr/bin/env python3
"""Pull Addicks/Barker reservoir data and write data/latest.json.

Runs on a GitHub Actions runner (which has full internet egress), fetching the
same endpoints the dashboard uses client-side:
  - USACE Galveston District CDA timeseries API (elevation, storage, inflow, Barker stage)
  - USGS legacy gage page (gate positions, scraped)

Last-good values are preserved: if a given series fails to fetch this run, the
previously committed value is kept rather than blanked out.
"""

import datetime
import json
import os
import re
import sys
import urllib.request
from urllib.parse import urlencode

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120 Safari/537.36")
USACE_BASE = "https://water.usace.army.mil/cda/reporting/providers/swg/timeseries"
USGS_URL = "https://waterdata.usgs.gov/nwis/uv?site_no=08073000&legacy=1"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "latest.json")

SERIES = {
    "elev":   "ADDT2-Alt.Elev.Inst.1Hour.0.Decodes-Rev",
    "stor":   "ADDT2.Stor.Inst.1Hour.0.Decodes-Rev",
    "inflow": "ADDT2.Flow-In.Inst.1Hour.0.Decodes-Comp-Screened",
    "barker": "ARPT2.Stage.Inst.1Hour.0.Decodes-Rev",
}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=45) as resp:
        return resp.read().decode("utf-8", "replace")


def fetch_series(name):
    now = datetime.datetime.now(datetime.timezone.utc)
    begin = (now - datetime.timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    end = now.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    url = USACE_BASE + "?" + urlencode({"name": name, "begin": begin, "end": end})
    data = json.loads(get(url))
    out = []
    for row in (data.get("values") or []):
        if len(row) >= 2 and row[1] is not None:
            out.append([row[0], row[1]])
    return out


def fetch_gates(html):
    def extract(label):
        m = re.search(label + r"[\s\S]*?value:\s*([\d.]+)", html)
        return float(m.group(1)) if m else 0.0
    return {
        "emg": [extract("Emergency Gate 1"),
                extract("Emergency Gate 2"),
                extract("Emergency Gate 3")],
        "svc": [extract("Service Gate 1"),
                extract("Service Gate 2"),
                extract("Service Gate 3")],
    }


def load_existing():
    try:
        with open(OUT) as f:
            return json.load(f)
    except Exception:
        return {}


def main():
    prev = load_existing()
    out = dict(prev)
    out["generated"] = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")

    ok, fail = [], []
    for key, name in SERIES.items():
        try:
            series = fetch_series(name)
            if series:
                out[key] = series
                ok.append(key)
            else:
                fail.append(key + " (empty)")
        except Exception as exc:  # noqa: BLE001 - best-effort, keep last-good
            fail.append("%s (%s)" % (key, exc))

    try:
        out["gates"] = fetch_gates(get(USGS_URL))
        ok.append("gates")
    except Exception as exc:  # noqa: BLE001
        fail.append("gates (%s)" % exc)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)

    print("Updated:", ", ".join(ok) or "(none)")
    if fail:
        print("Failed/kept last-good:", ", ".join(fail))

    # Only hard-fail when nothing could be fetched and there is no prior cache,
    # so a transient outage never wipes good data. Don't write a data-less file.
    if not ok and not prev:
        sys.exit("No data fetched and no existing cache to fall back on.")

    with open(OUT, "w") as f:
        json.dump(out, f, separators=(",", ":"))


if __name__ == "__main__":
    main()
