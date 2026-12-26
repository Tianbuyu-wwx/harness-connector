"""Read one configured OpenCode Go meter. No inference, writes or task dispatch."""
import argparse
from datetime import datetime, timezone
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import sys

PROFILES = {"hermes": ("AppData/Local/hermes/.env", "="),
            "dsh": (".dsh/.credentials.yaml", ":")}
WINDOWS = ("rolling", "weekly", "monthly")
RESERVE = 10  # Proposed default in percentage points, not a provider requirement.


class Unavailable(Exception):
    pass


def binding(end):
    # Only support the default, unambiguous Windows scalar in each named profile.
    relative, separator = PROFILES[end]
    src = Path.home() / relative
    if src.stat().st_size > 2_000_000:
        raise Unavailable("profile_size")
    vals = []
    with src.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if not re.match(r"^\s*(?:export\s+)?OPENCODE_GO_API_KEY\b", line):
                continue
            match = re.fullmatch(r"\s*OPENCODE_GO_API_KEY\s*" + separator +
                                 r"""\s*(["']?)([A-Za-z0-9_.-]+)\1\s*""", line)
            if not match:
                raise Unavailable("profile_format")
            vals.append(match.group(2))
    if len(vals) != 1 or os.getenv("OPENCODE_GO_API_KEY", vals[0]) != vals[0]:
        raise Unavailable("ambiguous_binding")
    return vals[0]


def query(key):
    conn = HTTPSConnection("opencode.ai", timeout=6)
    try:
        conn.request("GET", "/inference/go/v1/usage", headers={
            "Authorization": "Bearer " + key, "Accept": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise Unavailable("http_" + str(response.status))
        raw = response.read(65537)
        if len(raw) > 65536:
            raise Unavailable("response_size")
        return json.loads(raw)
    finally:
        conn.close()


def assess(data, now):
    usage = data["usage"]
    windows = {}
    for name in WINDOWS:
        x = usage[name]
        amount = x["percent"]
        status = x["status"]
        if type(amount) is not int or not 0 <= amount <= 100 or status not in ("ok", "rate-limited"):
            raise Unavailable("invalid_meter")
        reset = datetime.fromisoformat(x["resetsAt"].replace("Z", "+00:00"))
        if reset.tzinfo is None or reset <= now:
            raise Unavailable("stale_meter")
        windows[name] = {"used_pct": amount, "status": status,
                         "resets_at": reset.astimezone(timezone.utc).isoformat(timespec="seconds")}
    limited = any(x["status"] != "ok" or x["used_pct"] >= 100 for x in windows.values())
    low = any(x["used_pct"] >= 100 - RESERVE for x in windows.values())
    return {"decision": "hold" if limited or low else "meter_ok",
            "reason": "limit" if limited else "reserve" if low else "ok",
            "checked_at": now.isoformat(timespec="seconds"), "windows": windows}


def check(end):
    try:
        raw = query(binding(end))
        state = assess(raw, datetime.now(timezone.utc))
    except Unavailable as error:
        state = {"decision": "hold", "reason": str(error)}
    except Exception:
        # Never report response content, profile data, exception text or auth headers.
        state = {"decision": "hold", "reason": "unavailable"}
    return {"end": end, "provider": "opencode-go", **state}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("end", choices=sorted(PROFILES))
    state = check(parser.parse_args().end)
    print(json.dumps(state, ensure_ascii=True))
    sys.exit(0 if state["decision"] == "meter_ok" else 2)
