#!/usr/bin/env python3
"""Build the static map of one dataset release.

Input: a release folder as written by ``python -m clusters.release build`` in animal-farm-mapping
(``clusters.csv``, ``clusters.parquet``, ``README.md``, ``release_record.yaml``).
Output, in ``<out>/<version>/``: the viewer (HTML, JS, CSS, pinned libraries) and its data:

- ``data/clusters.json``: every cluster's representative point and release columns (compact, columnar);
- ``data/outlines.pmtiles``: the cluster polygons as vector tiles (zoom 10-13, shown at any higher zoom);
- ``data/README.txt``: what the data files are, their licence and the required attribution;
- ``meta.json``: release record, column descriptions, sources, licence and attribution, counts;
- ``SHA256SUMS``: checksums of every file of the version folder.

With ``--latest`` it also writes ``<out>/index.html``, which forwards to ``<version>/`` (keeping any
``#map=...&cluster=...`` part of the link).

Rules:
- the release's own checksums and row counts are checked first;
- the map shows the release's ``is_farm`` and ``is_poultry`` as they are (never re-thresholded), and
  clusters without a prediction stay without one; every row is decoded back and compared with the
  release before the version is written;
- a release built under a test licence decision is refused unless ``--practice`` is given; a practice
  build never goes into this repository's ``site/``, except the synthetic test release
  (``build/make_synthetic_release.py``), and that only into ``site/_test/``;
- a version folder in ``site/`` is never replaced; the folder is built in a staging folder and renamed
  into place only after every check has passed.

    python build/build_site.py --release ../release/v1.0 --version v1.0 --out site --latest
    python build/build_site.py --release <practice release> --version v1.0 --out /tmp/x --practice --latest
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import shapely
import yaml

REPO = Path(__file__).resolve().parents[1]
WEB = REPO / "web"
SITE = REPO / "site"
SITE_TEST = SITE / "_test"
MAP_CODE_URL = "https://github.com/FilipZawadka/global-reach-map"
COUNTRY_NAMES = REPO / "build" / "country_names.csv"

FORMAT = "global-reach-points/2"
PROB_SCALE = 1_000_000                  # probabilities kept to 6 decimals in the map file
COORD_SCALE = 1_000_000                 # the release's 6 decimals, kept exactly
PROBABILITIES = ("notfarm_probability", "poultry_probability", "pigs_probability", "cattle_probability",
                 "farm_probability")
REQUIRED = ("cluster_id", "country", *PROBABILITIES, "is_farm", "is_poultry", "final_label", "split",
            "longitude", "latitude")
OUTLINE_MINZOOM, OUTLINE_MAXZOOM = 10, 13
ID_RE = re.compile(r"^([A-Z]{3})_cluster_(0|[1-9]\d{0,14})$")   # no leading zeros, fits a JavaScript number

# Groups of final_label shown by the map's label colouring. Every label must be listed: an unknown label
# stops the build instead of landing in a wrong group.
LABEL_GROUPS = [
    {"code": 1, "name": "Poultry farm"},
    {"code": 2, "name": "Pig farm"},
    {"code": 3, "name": "Cattle farm"},
    {"code": 4, "name": "Other, mixed or unknown farm"},
    {"code": 5, "name": "NotFarm"},
    {"code": 6, "name": "Ambiguous"},
]
LABEL_GROUP_OF = {
    "Farm: Poultry: Eggs": 1, "Farm: Poultry: Meat Chickens": 1, "Farm: Poultry: Unspecified/Other": 1,
    "Farm: Pigs": 2, "Farm: Cattle": 3,
    "Farm: PigsOrPoultry": 4, "Farm: Mixed": 4, "Farm: Other": 4, "Farm: Unknown": 4,
    "NotFarm": 5, "Ambiguous": 6,
}


class BuildError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def generated_block(readme: str, name: str) -> str:
    m = re.search(rf"<!-- generated:{name} -->\n(.*?)<!-- /generated:{name} -->", readme, re.S)
    if not m:
        raise BuildError(f"README.md has no generated '{name}' block")
    return m.group(1).strip()


def markdown_table(block: str) -> list[dict]:
    lines = [ln for ln in block.splitlines() if ln.startswith("|")]
    if len(lines) < 2:
        raise BuildError("expected a markdown table")
    head = [c.strip() for c in lines[0].strip("|").split("|")]
    rows = []
    for ln in lines[2:]:
        cells = [c.strip() for c in ln.strip("|").split("|")]
        rows.append(dict(zip(head, cells)))
    return rows


def section(readme: str, title: str) -> str:
    m = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", readme, re.S | re.M)
    return m.group(1).strip() if m else ""


# -- release ---------------------------------------------------------------------------------------

def load_release(rel: Path) -> tuple[dict, str]:
    record_path, readme_path = rel / "release_record.yaml", rel / "README.md"
    for p in (record_path, readme_path, rel / "clusters.csv", rel / "clusters.parquet"):
        if not p.is_file():
            raise BuildError(f"{p} is missing: not a release folder")
    record = yaml.safe_load(record_path.read_text(encoding="utf-8"))
    files = record.get("files") or {}
    for need in ("clusters.csv", "clusters.parquet"):
        if need not in files:
            raise BuildError(f"the release record does not list {need}")
    for fname, info in files.items():
        got = sha256(rel / fname)
        if got != info["sha256"]:
            raise BuildError(f"{fname}: sha256 {got[:16]} does not match the release record {info['sha256'][:16]}")
    return record, readme_path.read_text(encoding="utf-8")


def is_test_release(record: dict) -> bool:
    """True unless the release record says, as a real boolean, that it is not a test file."""
    value = (record.get("licence_decision") or {}).get("test_file")
    if not isinstance(value, bool):
        raise BuildError(f"licence_decision.test_file must be true or false, not {value!r}")
    return value


def is_synthetic(record: dict) -> bool:
    value = record.get("synthetic", False)
    if not isinstance(value, bool):
        raise BuildError(f"synthetic must be true or false when present, not {value!r}")
    return value


def thresholds(record: dict) -> dict:
    s = record.get("settings") or {}
    out = {"farm": s.get("farm_threshold"), "poultry": s.get("poultry_threshold")}
    for k, v in out.items():
        if not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 < v < 1:
            raise BuildError(f"settings.{k}_threshold must be a number between 0 and 1, not {v!r}")
    return out


# -- points ----------------------------------------------------------------------------------------

def boolean_codes(s: pd.Series, col: str) -> np.ndarray:
    m = s.map({"True": 1, "False": 0})
    bad = s.notna() & m.isna()
    if bad.any():
        raise BuildError(f"{col}: values other than True/False: {s[bad].unique()[:5].tolist()}")
    return m.fillna(-1).astype(np.int64).to_numpy()


def encode_points(csv_path: Path, record: dict) -> tuple[dict, pd.DataFrame]:
    columns = record["files"]["clusters.csv"]["columns"]
    df = pd.read_csv(csv_path, dtype=str, keep_default_na=False, na_values=[""], low_memory=False)
    if list(df.columns) != columns:
        raise BuildError("clusters.csv columns differ from the release record")
    if len(df) != record["files"]["clusters.csv"]["rows"]:
        raise BuildError("clusters.csv rows differ from the release record")
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise BuildError(f"clusters.csv lacks {missing}")

    ids = df["cluster_id"].astype(str)
    parsed = ids.str.extract(ID_RE)
    if parsed.isna().any().any():
        bad = ids[parsed.isna().any(axis=1)].head(3).tolist()
        raise BuildError(f"cluster ids that are not ISO_cluster_N (N without leading zeros): {bad}")
    if (parsed[0] != df["country"]).any():
        raise BuildError("a cluster id's country prefix differs from its country column")
    if ids.duplicated().any():
        raise BuildError("duplicate cluster ids")

    lon = pd.to_numeric(df["longitude"]); lat = pd.to_numeric(df["latitude"])
    if lon.isna().any() or lat.isna().any() or (lon.abs() > 180).any() or (lat.abs() > 90).any():
        raise BuildError("missing or invalid coordinates")

    # A cluster either has a prediction (all probabilities and both decisions) or has none of them.
    has = pd.DataFrame({c: df[c].notna() for c in (*PROBABILITIES, "is_farm", "is_poultry")})
    mixed = has.any(axis=1) & ~has.all(axis=1)
    if mixed.any():
        raise BuildError(f"{int(mixed.sum())} clusters have only part of a prediction, e.g. {ids[mixed].head(3).tolist()}")

    t = thresholds(record)
    for flag, col, thr in (("is_farm", "farm_probability", t["farm"]), ("is_poultry", "poultry_probability", t["poultry"])):
        has_pred = df[flag].notna()
        meets = pd.to_numeric(df.loc[has_pred, col]) >= thr
        if not (meets == (df.loc[has_pred, flag] == "True")).all():
            raise BuildError(f"{flag} is not '{col} >= {thr}' for every cluster: the release and its thresholds disagree")

    labels = df["final_label"].dropna().unique().tolist()
    unknown = sorted(set(labels) - set(LABEL_GROUP_OF))
    if unknown:
        raise BuildError(f"final_label values without a label group: {unknown} (add them to LABEL_GROUP_OF)")
    label_group = df["final_label"].map(LABEL_GROUP_OF).fillna(0).astype(np.int64)

    out = {"format": FORMAT, "n": int(len(df)), "prob_scale": PROB_SCALE, "coord_scale": COORD_SCALE,
           "x": [int(round(v * COORD_SCALE)) for v in lon], "y": [int(round(v * COORD_SCALE)) for v in lat],
           "num": [int(v) for v in parsed[1]], "label_group": label_group.tolist(), "columns": {}}
    for col in columns:
        if col in ("cluster_id", "longitude", "latitude"):
            continue
        s = df[col]
        if col.endswith("_probability"):
            v = pd.to_numeric(s)
            # float rounding: farm_probability = 1 - notfarm_probability can exceed 1 by ~1e-7
            if ((v < -1e-6) | (v > 1 + 1e-6)).any():
                raise BuildError(f"{col}: values outside [0, 1]")
            out["columns"][col] = {"kind": "probability",
                                   "values": [-1 if math.isnan(x) else int(round(x * PROB_SCALE)) for x in v.clip(0, 1)]}
        elif col.startswith("is_") or col == "random_sample":
            out["columns"][col] = {"kind": "boolean", "values": boolean_codes(s, col).tolist()}
        else:
            values = sorted(s.dropna().unique().tolist(), key=str)
            index = {v: i for i, v in enumerate(values)}
            out["columns"][col] = {"kind": "category", "dict": values,
                                   "values": [-1 if (isinstance(v, float) and math.isnan(v)) else index[v]
                                              for v in s.tolist()]}
    return out, df


def verify_points(path: Path, df: pd.DataFrame) -> dict:
    """Decode the written clusters.json the way the viewer does and compare every row with the release."""
    d = json.loads(path.read_text(encoding="utf-8"))
    n = len(df)
    if d["n"] != n or len(d["x"]) != n or len(d["y"]) != n or len(d["num"]) != n:
        raise BuildError("clusters.json: wrong number of rows")
    country = d["columns"]["country"]
    rebuilt = [f"{country['dict'][c]}_cluster_{k}" for c, k in zip(country["values"], d["num"])]
    if rebuilt != df["cluster_id"].tolist():
        raise BuildError("clusters.json: rebuilt cluster ids differ from the release")
    for axis, col in (("x", "longitude"), ("y", "latitude")):
        diff = np.abs(np.array(d[axis]) / d["coord_scale"] - pd.to_numeric(df[col]).to_numpy())
        if diff.max() > 5e-7:
            raise BuildError(f"clusters.json: {col} differs by {diff.max()}")
    clipped = 0
    for col, spec in d["columns"].items():
        s = df[col]
        if spec["kind"] == "probability":
            got = np.array(spec["values"], dtype=float)
            want = pd.to_numeric(s).to_numpy()
            if not np.array_equal(got < 0, np.isnan(want)):
                raise BuildError(f"clusters.json: {col} blanks differ from the release")
            ok = ~np.isnan(want)
            diff = np.abs(got[ok] / d["prob_scale"] - want[ok])
            if diff.max(initial=0) > 1.5e-6:
                raise BuildError(f"clusters.json: {col} differs by {diff.max()}")
            clipped += int(((want[ok] > 1) | (want[ok] < 0)).sum())
        elif spec["kind"] == "boolean":
            want = s.map({"True": 1, "False": 0}).fillna(-1).astype(int).tolist()
            if spec["values"] != want:
                raise BuildError(f"clusters.json: {col} differs from the release")
        else:
            got = [None if v < 0 else spec["dict"][v] for v in spec["values"]]
            want = [None if (isinstance(v, float) and math.isnan(v)) else v for v in s.tolist()]
            if got != want:
                raise BuildError(f"clusters.json: {col} differs from the release")
    return {"rows": n, "probabilities_clipped_to_0_1": clipped}


# -- outlines --------------------------------------------------------------------------------------

def write_outlines(parquet_path: Path, ids: pd.Series, points: dict, dest: Path, tippecanoe: str,
                   title: str, attribution: str) -> dict:
    t = pq.read_table(parquet_path, columns=["cluster_id", "geometry"])
    if t.column("cluster_id").to_pylist() != ids.tolist():
        raise BuildError("clusters.parquet rows are not in the order of clusters.csv")
    geoms = shapely.from_wkb(t.column("geometry").to_numpy(zero_copy_only=False))
    if shapely.is_missing(geoms).any() or shapely.is_empty(geoms).any():
        raise BuildError("a cluster without a polygon")
    geoms = shapely.set_precision(geoms, 1e-6)       # a 1e-6 degree grid (about 0.1 m); tippecanoe simplifies further
    # Properties the map filters on, the same codes as in clusters.json, so that filters hide outlines too.
    C = points["columns"]
    props = {"F": C["is_farm"]["values"], "P": C["is_poultry"]["values"], "L": points["label_group"],
             "s": C["split"]["values"], "c": C["country"]["values"]}
    with tempfile.TemporaryDirectory() as tmp:
        seq = Path(tmp) / "outlines.geojsonl"
        with open(seq, "w", encoding="utf-8") as f:
            for i, g in enumerate(geoms):
                p = ",".join(f'"{k}":{v[i]}' for k, v in props.items())
                f.write('{"type":"Feature","properties":{"i":%d,%s},"geometry":%s}\n' % (i, p, shapely.to_geojson(g)))
        # Run inside the temporary folder with relative paths, so that no local path ends up in the
        # archive's metadata (tippecanoe records its command line there).
        cmd = ["tippecanoe", "-o", "outlines.pmtiles", "--force", "--quiet", "-l", "clusters",
               "-n", title, "-N", "Building outlines of the clusters", "-A", attribution,
               "-Z", str(OUTLINE_MINZOOM), "-z", str(OUTLINE_MAXZOOM),
               "--no-feature-limit", "--no-tile-size-limit",
               *[f"--attribute-type={k}:int" for k in ("i", *props)],
               "-P", "outlines.geojsonl"]
        t0 = time.time()
        subprocess.run(cmd, check=True, cwd=tmp, executable=str(Path(tippecanoe).resolve()))
        seconds = round(time.time() - t0, 1)
        shutil.move(str(Path(tmp) / "outlines.pmtiles"), dest)
    expected = set(range(len(ids)))
    counts = {}
    for z in range(OUTLINE_MINZOOM, OUTLINE_MAXZOOM + 1):
        seen = outline_ids_at_zoom(dest, z, tippecanoe)
        if seen != expected:
            raise BuildError(f"outlines.pmtiles at zoom {z}: {len(expected - seen)} clusters missing, "
                             f"{len(seen - expected)} unexpected ids")
        counts[z] = len(seen)
    return {"build_seconds": seconds, "clusters_per_zoom": counts, "tippecanoe": tippecanoe_version(tippecanoe),
            "command": " ".join(cmd)}


def tippecanoe_version(tippecanoe: str) -> str:
    r = subprocess.run([tippecanoe, "--version"], capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()


def outline_ids_at_zoom(path: Path, z: int, tippecanoe: str) -> set[int]:
    decode = str(Path(tippecanoe).with_name("tippecanoe-decode"))
    seen: set[int] = set()
    pat = re.compile(rb'"i": ?([^,}\s]+)')
    with subprocess.Popen([decode, "-Z", str(z), "-z", str(z), str(path)], stdout=subprocess.PIPE) as p:
        for line in p.stdout:
            for m in pat.finditer(line):
                if not re.fullmatch(rb"0|[1-9]\d*", m.group(1)):
                    raise BuildError(f"outlines.pmtiles at zoom {z}: property i = {m.group(1)!r} is not a row number")
                seen.add(int(m.group(1)))
        if p.wait() != 0:
            raise BuildError(f"tippecanoe-decode failed at zoom {z}")
    return seen


# -- meta ------------------------------------------------------------------------------------------

def main_group(x, y, gap: float = 15.0):
    """Mask of a country's main group of clusters: split where longitudes, then latitudes, leave a gap of
    more than ``gap`` degrees and keep the largest part, so that clusters in overseas territories do not
    zoom the country's view out to half the world (``extent`` in meta.json keeps the full box)."""
    keep = np.ones(len(x), dtype=bool)
    for v in (x, y):
        idx = np.flatnonzero(keep)
        order = idx[np.argsort(v[idx], kind="stable")]
        cuts = np.flatnonzero(np.diff(v[order]) > gap) + 1
        best = max(np.split(order, cuts), key=len)
        keep = np.zeros(len(x), dtype=bool)
        keep[best] = True
    return keep


def country_names() -> dict[str, str]:
    with open(COUNTRY_NAMES, encoding="utf-8") as f:
        return {r["iso"]: r["name"] for r in csv.DictReader(f)}


def build_meta(record: dict, readme: str, df: pd.DataFrame, points: dict, version: str, practice: bool,
               code_url: str, paper_url: str | None, paper_title: str | None) -> dict:
    readme_sha256 = hashlib.sha256(readme.encode("utf-8")).hexdigest()
    names = country_names() | (record.get("country_names") or {})
    lon = pd.to_numeric(df["longitude"]); lat = pd.to_numeric(df["latitude"])
    countries = []
    for iso, idx in df.groupby("country").groups.items():
        x, y = lon[idx].to_numpy(), lat[idx].to_numpy()
        keep = main_group(x, y)
        countries.append({"iso": iso, "name": names.get(iso, iso), "clusters": int(len(idx)),
                          "bbox": [round(float(x[keep].min()), 4), round(float(y[keep].min()), 4),
                                   round(float(x[keep].max()), 4), round(float(y[keep].max()), 4)],
                          "extent": [round(float(x.min()), 4), round(float(y.min()), 4),
                                     round(float(x.max()), 4), round(float(y.max()), 4)]})
    countries.sort(key=lambda c: unicodedata.normalize("NFKD", c["name"]).encode("ascii", "ignore").decode().lower())
    unnamed = [c["iso"] for c in countries if c["name"] == c["iso"]]
    if unnamed:
        raise BuildError(f"no country name for {unnamed}: add them to build/country_names.csv")

    F = np.array(points["columns"]["is_farm"]["values"]); P = np.array(points["columns"]["is_poultry"]["values"])
    stats = record.get("stats", {})
    counts = {"clusters": int(len(df)), "countries": int(df["country"].nunique()),
              "with_prediction": int((F >= 0).sum()), "without_prediction": int((F < 0).sum()),
              "is_farm": int((F == 1).sum()), "is_poultry": int((P == 1).sum()),
              "labelled": int((np.array(points["label_group"]) > 0).sum())}
    for k in ("clusters", "with_prediction", "without_prediction"):
        if k in stats and int(stats[k]) != counts[k]:
            raise BuildError(f"{k}: {counts[k]} in clusters.csv, {stats[k]} in the release record")

    citation = [re.sub(r"^- ", "", ln).strip() for ln in generated_block(readme, "citation").splitlines() if ln.strip()]
    licence_line, _, attribution = generated_block(readme, "licence").partition("\n")
    settings = record.get("settings", {})
    title = re.sub(r"^#\s*", "", readme.splitlines()[0]).strip()
    return {
        "version": version,
        "practice": practice,
        "synthetic": is_synthetic(record),
        "built": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "release": {"name": record["name"], "built": record["built"], "code_revision": record.get("code_revision"),
                    "doi": record.get("doi"), "licence": record.get("licence"),
                    "test_licence_decision": is_test_release(record),
                    "files": {k: {"sha256": v["sha256"], "rows": v.get("rows")} for k, v in record["files"].items()},
                    "readme_sha256": readme_sha256},
        "thresholds": thresholds(record),
        "model": {"configuration": settings.get("configuration"), "run": settings.get("run")},
        "title": title,
        "short_title": title.split(":")[0].strip(),
        "paper_title": paper_title,
        "citation": citation,
        "intro": readme.split("<!-- /generated:version -->", 1)[-1].split("\n## ", 1)[0].strip(),
        "columns": markdown_table(generated_block(readme, "columns")),
        "sources": markdown_table(generated_block(readme, "sources")),
        "labels": markdown_table(section(readme, "Label definitions")),
        "label_groups": LABEL_GROUPS,
        "limitations": section(readme, "Known limitations"),
        "splits_text": section(readme, "Countries, splits and evaluation datasets"),
        "sources_text": re.sub(r"<!-- generated:sources -->.*?<!-- /generated:sources -->", "",
                               section(readme, "Label sources"), flags=re.S).strip(),
        "licence_line": licence_line.strip(),
        "attribution": attribution.strip(),
        "counts": counts,
        "countries": countries,
        "links": {"code": code_url, "map_code": MAP_CODE_URL, "paper": paper_url,
                  "dataset": f"https://doi.org/{record['doi']}" if record.get("doi") else None},
    }


def data_readme(meta: dict) -> str:
    plain = lambda s: re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", s).replace("**", "").replace("`", "")  # noqa: E731
    lines = [
        f"{meta['title']}: map files, version {meta['version']}",
        "",
        "These files are a copy of the dataset release in a form a web map can read. They are derived from",
        f"release {meta['release']['name']} and carry its licence and attribution.",
        "",
        "clusters.json     every cluster's point (longitude/latitude x 1e6), release columns (probabilities",
        "                  x 1e6, -1 = none; booleans 1/0/-1; text columns as indexes into 'dict')",
        "outlines.pmtiles  the clusters' building outlines as vector tiles, zoom 10-13, property i = row",
        "",
        "The exact values are in the dataset itself" + (f": {meta['links']['dataset']}" if meta["links"]["dataset"] else "."),
        "",
        plain(meta["licence_line"]),
        "",
        plain(meta["attribution"]),
        "",
    ]
    return "\n".join(lines)


# -- site ------------------------------------------------------------------------------------------

def inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


ROOT_INDEX = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="data:,">
<title>{title}</title>
<script>location.replace("{version}/" + location.search + location.hash);</script>
<meta http-equiv="refresh" content="0; url={version}/">
</head>
<body>
<p><a href="{version}/">{title}: open the map ({version})</a></p>
</body>
</html>
"""


def check_destination(a, record: dict, test: bool) -> Path:
    """Where the version may be written, under the publication rules in the module docstring."""
    vdir = a.out / a.version
    if (a.practice or test) and inside(a.out, REPO) and not (is_synthetic(record) and inside(a.out, SITE_TEST)):
        raise BuildError("a practice or test build is never written inside this repository "
                         "(only the synthetic test release, into site/_test/)")
    if inside(a.out, SITE):
        if is_synthetic(record):
            if not (a.out.resolve() == SITE_TEST.resolve()):
                raise BuildError("the synthetic test release goes only into site/_test/")
        elif a.practice or test:
            raise BuildError("a practice build is never written into this repository's site/ folder "
                             "(only the synthetic test release may go there, into site/_test/)")
        elif a.out.resolve() != SITE.resolve():
            raise BuildError("a published version goes directly into site/<version>/")
        if vdir.exists() and not (is_synthetic(record) and a.replace):
            raise BuildError(f"{vdir} exists: a published version is never changed (publish a new version)")
    elif vdir.exists() and not a.replace:
        raise BuildError(f"{vdir} exists (use --replace for a practice build outside site/)")
    if is_synthetic(record) and a.latest:
        raise BuildError("the synthetic test release never becomes the site's latest version")
    return vdir


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--release", required=True, type=Path, help="release folder (clusters.csv, clusters.parquet, ...)")
    ap.add_argument("--version", required=True, help="folder name of this version, e.g. v1.0")
    ap.add_argument("--out", required=True, type=Path, help="site folder (this repository's site/ for publication)")
    ap.add_argument("--latest", action="store_true", help="also write <out>/index.html forwarding to this version")
    ap.add_argument("--practice", action="store_true",
                    help="allow a release built under a test licence decision (never into this repository's site/)")
    ap.add_argument("--replace", action="store_true",
                    help="replace an existing version folder (practice builds outside site/, and site/_test/)")
    ap.add_argument("--tippecanoe", default=shutil.which("tippecanoe") or "tippecanoe")
    ap.add_argument("--code-url", default=None,
                    help="the pipeline's public code repository (left out of the map when not given)")
    ap.add_argument("--paper-url", default=None)
    ap.add_argument("--paper-title", default="The global reach of industrial food animal production")
    a = ap.parse_args(argv)

    if not re.fullmatch(r"v\d+(\.\d+)*", a.version):
        raise BuildError("--version must look like v1.0")
    record, readme = load_release(a.release)
    test = is_test_release(record)
    if test and not a.practice:
        raise BuildError("this release was built under a test licence decision: not for publication "
                         "(use --practice for a local test build)")
    if not is_synthetic(record) and not test and not record.get("doi"):
        raise BuildError("a published version needs the release's DOI")
    vdir = check_destination(a, record, test)
    current = a.out / "current.json"
    cur = {}
    if a.latest and current.exists():
        try:
            cur = json.loads(current.read_text(encoding="utf-8"))
        except ValueError as e:
            raise BuildError(f"{current} is not valid JSON: {e}")
        if not isinstance(cur, dict):
            raise BuildError(f"{current} must hold a JSON object")
    a.out.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{a.version}.building-", dir=a.out))
    try:
        (stage / "data").mkdir()
        t0 = time.time()
        points, df = encode_points(a.release / "clusters.csv", record)
        (stage / "data" / "clusters.json").write_text(json.dumps(points, separators=(",", ":")), encoding="utf-8")
        verified = verify_points(stage / "data" / "clusters.json", df)
        print(f"points: {points['n']} clusters, every row decoded back and matched "
              f"({verified['probabilities_clipped_to_0_1']} probabilities clipped to [0, 1]; {time.time() - t0:.1f} s)",
              flush=True)
        title = re.sub(r"^#\s*", "", readme.splitlines()[0]).strip()
        outline_info = write_outlines(a.release / "clusters.parquet", df["cluster_id"], points,
                                      stage / "data" / "outlines.pmtiles", a.tippecanoe, title,
                                      "Synthetic test data" if is_synthetic(record) else
                                      f"{title}, {record.get('licence')}, https://doi.org/{record.get('doi')}")
        print(f"outlines: {outline_info['clusters_per_zoom']} ({outline_info['build_seconds']} s)", flush=True)

        meta = build_meta(record, readme, df, points, a.version, a.practice or test, a.code_url, a.paper_url,
                          a.paper_title)
        meta["points_check"] = verified
        meta["outlines"] = outline_info | {"minzoom": OUTLINE_MINZOOM, "maxzoom": OUTLINE_MAXZOOM}
        (stage / "data" / "README.txt").write_text(data_readme(meta), encoding="utf-8")
        meta["data_files"] = {p.name: {"sha256": sha256(p), "bytes": p.stat().st_size}
                              for p in sorted((stage / "data").iterdir())}
        (stage / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        for item in WEB.iterdir():
            if item.is_symlink():
                raise BuildError(f"{item} is a symbolic link")
            dst = stage / item.name
            shutil.copytree(item, dst) if item.is_dir() else shutil.copy2(item, dst)
        page = stage / "index.html"
        viewer_html = page.read_text(encoding="utf-8")
        if meta["practice"] or meta["synthetic"]:           # test pages stay out of search engines
            viewer_html = viewer_html.replace(
                '<meta charset="utf-8">', '<meta charset="utf-8">\n<meta name="robots" content="noindex">', 1)
        if meta["links"]["dataset"]:
            doi_url = html.escape(meta["links"]["dataset"], quote=True)
            viewer_html = viewer_html.replace('data-dataset-url=""', f'data-dataset-url="{doi_url}"', 1)
            viewer_html = viewer_html.replace(
                "<!-- dataset-link -->", f' <a href="{doi_url}">Open the dataset</a>.', 1)
        page.write_text(viewer_html, encoding="utf-8")
        files = sorted(p for p in stage.rglob("*") if p.is_file() and p.name != "SHA256SUMS")
        (stage / "SHA256SUMS").write_text("".join(f"{sha256(p)}  {p.relative_to(stage).as_posix()}\n" for p in files))
        for p in [stage, *stage.rglob("*")]:
            os.chmod(p, 0o755 if p.is_dir() else 0o644)
        replace_ok = a.replace and (not inside(a.out, SITE) or is_synthetic(record))
        if vdir.exists():
            if not replace_ok:
                raise BuildError(f"{vdir} appeared during the build: not replaced")
            shutil.rmtree(vdir)
        try:
            stage.rename(vdir)
        except OSError as e:
            raise BuildError(f"{vdir} could not be installed (another build wrote it?): {e}")
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    if a.latest:                                # each file written whole, then renamed into place
        cur.update({"latest": a.version, "updated": meta["built"]})
        for path, text in ((a.out / "index.html", ROOT_INDEX.format(title=html.escape(meta["short_title"]), version=a.version)),
                           (current, json.dumps(cur, ensure_ascii=False, indent=1) + "\n")):
            tmp = path.with_name(f".{path.name}.new")
            tmp.write_text(text, encoding="utf-8")
            os.chmod(tmp, 0o644)
            os.replace(tmp, path)
    print(f"done: {vdir} ({sum(p.stat().st_size for p in vdir.rglob('*') if p.is_file()) / 1e6:.1f} MB, "
          f"{time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BuildError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)
