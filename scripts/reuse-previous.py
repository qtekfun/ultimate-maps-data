#!/usr/bin/env python3
"""Fills the gaps of a data release with the files of the previous one.

The weekly job builds several optional files (speed cameras, chargers, zones, bikes, routes and one transit index per city).
When a source fails that day the file is missing from `out/`, and the app would lose that data. This script takes the missing
ones from the latest published release:

  scripts/reuse-previous.py --out out --base https://github.com/<owner>/<repo>/releases/ --cities app/scripts/transit

Rules:
  * a file that was built today is never touched;
  * a file is used only if its size and SHA-256 are the ones its own release declares;
  * nothing older than MAX_AGE_DAYS (counted from the day it was really built, however many times it was reused);
  * a transit index also needs to be valid today, and its city to be still in the configuration.

`out/reused.json` ({file: date it was built}) is published with the release: it keeps the real age from one week to the next,
and the daily feed check of the app repository reads it to notice a source that fails week after week.

A problem with one file only leaves that file out. Standard library only.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request

BLOCKS = ("cameras", "chargers", "zbe", "bikeshare", "routes")
MAX_AGE_DAYS = 45
MAX_BYTES = 64 << 20
SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def http_get(url):
    with urllib.request.urlopen(url, timeout=120) as r:
        body = r.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("file too large")
    return body


def checked(body, sha256, size=None):
    if size is not None and len(body) != size:
        raise ValueError(f"{len(body)} bytes instead of {size}")
    if hashlib.sha256(body).hexdigest() != sha256.lower():
        raise ValueError("SHA-256 mismatch")
    return body


def write_all(out, files):
    """Writes the files of one item; all of them or none."""
    for name, body in files.items():
        with open(os.path.join(out, name + ".part"), "wb") as f:
            f.write(body)
    for name in files:
        os.replace(os.path.join(out, name + ".part"), os.path.join(out, name))


def reuse(out, base, cities, today, get=http_get, log=print):
    """Returns {file: build date} of what was taken from the previous release."""
    latest = base + "latest/download/"
    catalog = json.loads(get(latest + "catalog.json"))
    release_date = catalog["catalogVersion"][:10]
    try:
        before = json.loads(get(latest + "reused.json"))
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise  # the real age is unknown: better to reuse nothing
        before = {}
    items = [(b, catalog[b]) for b in BLOCKS if catalog.get(b)] + [("transit " + t["id"], t) for t in catalog.get("transit", [])]
    reused = {}
    for label, item in items:
        name = item["file"]
        try:
            if not SAFE_NAME.fullmatch(name) or not item["url"].startswith(base):
                raise ValueError("unexpected name or address")
            if os.path.exists(os.path.join(out, name)):
                continue
            built = before.get(name, release_date)
            age = (today - datetime.date.fromisoformat(built)).days
            if age > MAX_AGE_DAYS:
                raise ValueError(f"built on {built}, too old")
            sidecar = None
            if label.startswith("transit "):
                if not os.path.isfile(os.path.join(cities, item["id"] + ".json")):
                    raise ValueError("the city is no longer in the configuration")
                if datetime.date.fromisoformat(item["validTo"]) < today:
                    raise ValueError(f"timetables ended on {item['validTo']}")
                sidecar = os.path.splitext(name)[0] + ".json"
            files = {name: checked(get(item["url"]), item["sha256"], item["size"])}
            if sidecar:
                folder = item["url"].rsplit("/", 1)[0] + "/"
                sums = dict(reversed(l.split(None, 1)) for l in get(folder + "SHA256SUMS").decode().splitlines() if l.strip())
                files[sidecar] = checked(get(folder + sidecar), sums[sidecar])
            write_all(out, files)
            reused[name] = built
            log(f"::warning::{label}: not built today; reusing {name}, built on {built}")
        except (OSError, ValueError, KeyError) as e:
            log(f"::warning::{label}: not built today and not reused: {e}")
    if reused:
        write_all(out, {"reused.json": (json.dumps(reused, indent=1, sort_keys=True) + "\n").encode()})
    return reused


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--base", required=True, help="address of the releases, ending in /releases/")
    ap.add_argument("--cities", required=True, help="directory with one <city>.json per transit index")
    a = ap.parse_args()
    reused = reuse(a.out, a.base, a.cities, datetime.datetime.now(datetime.timezone.utc).date())
    line = "Reused from the previous release: " + (", ".join(f"{n} (built on {d})" for n, d in sorted(reused.items())) or "nothing") + "."
    print(line)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(line + "\n")


if __name__ == "__main__":
    sys.exit(main())
