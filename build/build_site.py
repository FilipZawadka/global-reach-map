#!/usr/bin/env python3
"""Build a static point map from a validated dataset release."""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yaml

REPO = Path(__file__).resolve().parents[1]
WEB = REPO / "web"
SITE = REPO / "site"
SITE_TEST = SITE / "_test"
POINT_FORMAT = "global-reach-farms/1"
FARM_TYPES = (
    ("poultry_probability", "poultry", "Poultry", "#0072B2"),
    ("pigs_probability", "pigs", "Pigs", "#D55E00"),
    ("cattle_probability", "cattle", "Cattle", "#009E73"),
)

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


def farm_points(path: Path, record: dict) -> tuple[dict, float]:
    """Keep the saved Farm decision and pick the highest scoring farm class."""
    threshold = record.get("settings", {}).get("farm_threshold")
    if type(threshold) not in (int, float) or not math.isfinite(threshold) or not 0 < threshold < 1:
        raise BuildError("the release must record its Farm threshold")
    frame = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""], low_memory=False)
    spec = record["files"]["clusters.csv"]
    if list(frame.columns) != spec["columns"] or len(frame) != spec["rows"]:
        raise BuildError("clusters.csv differs from the release schema or row count")
    probabilities = [kind[0] for kind in FARM_TYPES]
    required = {"cluster_id", "longitude", "latitude", "farm_probability", "is_farm", *probabilities}
    if missing := required - set(frame):
        raise BuildError(f"clusters.csv is missing {sorted(missing)}")
    if frame["cluster_id"].isna().any() or frame["cluster_id"].duplicated().any():
        raise BuildError("missing or duplicate cluster IDs")

    fields = ["farm_probability", *probabilities, "is_farm"]
    has_prediction = frame[fields].notna()
    if (has_prediction.any(axis=1) != has_prediction.all(axis=1)).any():
        raise BuildError("some clusters have incomplete predictions")
    scored = frame.loc[has_prediction.all(axis=1)]
    if not scored["is_farm"].isin(["True", "False"]).all():
        raise BuildError("invalid is_farm decision")
    scores = scored[["farm_probability", *probabilities]].apply(lambda column: column.map(float))
    if not ((scores >= 0) & (scores <= 1)).all().all():
        raise BuildError("prediction probabilities must be between zero and one")
    flagged = scored["is_farm"] == "True"
    if not flagged.eq(scores["farm_probability"] >= threshold).all():
        raise BuildError("the saved Farm decisions differ from the recorded Farm threshold")

    counts = record.get("stats") or {}
    for name, value in (("clusters", len(frame)), ("with_prediction", len(scored)),
                        ("without_prediction", len(frame) - len(scored))):
        if name in counts and counts[name] != value:
            raise BuildError(f"{name} differs from the release record")
    selected = scored.loc[flagged, ["longitude", "latitude"]].apply(pd.to_numeric)
    if not ((selected["longitude"].abs() <= 180) & (selected["latitude"].abs() <= 90)).all():
        raise BuildError("missing or invalid coordinates for a Farm candidate")
    # Use full-precision values. idxmax breaks ties in FARM_TYPES order.
    types = {column: key for column, key, _, _ in FARM_TYPES}
    predicted_type = scores.loc[flagged, probabilities].idxmax(axis=1).map(types)
    rows = [[lon, lat, kind] for (lon, lat), kind in zip(selected.itertuples(index=False, name=None), predicted_type)]
    return {"format": POINT_FORMAT, "points": rows}, threshold


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--release", required=True, type=Path)
    ap.add_argument("--version", required=True, help="folder name, e.g. v1.0")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--latest", action="store_true", help="forward the root to this version")
    ap.add_argument("--practice", action="store_true", help="allow a local build from a test release")
    ap.add_argument("--publish-point-subset", metavar="CSV_SHA256",
                    help="build the approved map-only subset from this exact test release CSV")
    ap.add_argument("--replace", action="store_true", help="replace a practice build or the synthetic demo")
    a = ap.parse_args(argv)
    if not re.fullmatch(r"v\d+(\.\d+)*", a.version):
        raise BuildError("--version must look like v1.0")

    record, readme = load_release(a.release)
    test = is_test_release(record)
    synthetic = is_synthetic(record)
    publish_subset = a.publish_point_subset is not None
    csv_digest = record["files"]["clusters.csv"]["sha256"]
    if publish_subset and (not test or synthetic or a.practice or a.publish_point_subset != csv_digest):
        raise BuildError("--publish-point-subset requires the matching CSV hash of a real test release, without --practice")
    if test and not (a.practice or publish_subset):
        raise BuildError("a test release needs --practice or an approved --publish-point-subset")
    if (publish_subset or not (synthetic or test)) and not re.fullmatch(r"10\.\d{4,9}/\S+", record.get("doi") or ""):
        raise BuildError("a published version needs the release's DOI")
    vdir = check_destination(a, record, test and not publish_subset)
    current = a.out / "current.json"
    cur = json.loads(current.read_text(encoding="utf-8")) if a.latest and current.exists() else {}
    if not isinstance(cur, dict):
        raise BuildError(f"{current} must hold a JSON object")

    data, threshold = farm_points(a.release / "clusters.csv", record)
    title = "The global reach of industrial food animal production"
    built = datetime.now(timezone.utc).isoformat(timespec="seconds")
    meta = {
        "format": POINT_FORMAT, "version": a.version, "built": built,
        "practice": a.practice, "synthetic": synthetic, "farm_threshold": threshold,
        "count": len(data["points"]),
        "types": [{"key": key, "label": label, "color": color} for _, key, label, color in FARM_TYPES],
        "release": {
            "doi": record.get("doi"), "licence": record.get("licence"), "test_licence_decision": test,
            "csv_sha256": csv_digest,
        },
    }
    if publish_subset:
        meta["release"]["publication_scope"] = "farm-points"
    licence = generated_block(readme, "licence")
    attribution = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", licence).replace("**", "").replace("`", "")
    a.out.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{a.version}.building-", dir=a.out))
    try:
        (stage / "data").mkdir()
        (stage / "vendor").mkdir()
        for name in ("app.js", "style.css"):
            shutil.copy2(WEB / name, stage / name)
        for name in ("maplibre-gl.js", "maplibre-gl.css", "LICENSE.maplibre-gl.txt"):
            shutil.copy2(WEB / "vendor" / name, stage / "vendor" / name)
        page = (WEB / "index.html").read_text(encoding="utf-8")
        if meta["practice"] or synthetic:
            page = page.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n<meta name="robots" content="noindex">')
        (stage / "index.html").write_text(page, encoding="utf-8")
        (stage / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        (stage / "data" / "clusters.json").write_text(json.dumps(data, separators=(",", ":"), allow_nan=False), encoding="utf-8")
        doi = record.get("doi")
        dataset_reference = f"Dataset: https://doi.org/{doi}\n" if doi else ""
        if publish_subset:
            dataset_reference = f"Reserved dataset DOI: {doi}\n"
        (stage / "data" / "README.txt").write_text(
            f"{title}\nRelease {record['name']}\n"
            f"Farm candidates at the release's threshold ({threshold}). "
            "Each row holds longitude, latitude and the highest scoring farm class.\n"
            + ("Publication approval covers this map subset of the review release.\n" if publish_subset else "")
            + dataset_reference
            + f"\n{attribution}\n", encoding="utf-8")
        files = sorted(path for path in stage.rglob("*") if path.is_file())
        (stage / "SHA256SUMS").write_text(
            "".join(f"{sha256(path)}  {path.relative_to(stage).as_posix()}\n" for path in files), encoding="utf-8")
        stage.chmod(0o755)
        if vdir.exists():
            if not (a.replace and (not inside(a.out, SITE) or synthetic)):
                raise BuildError(f"{vdir} appeared during the build")
            shutil.rmtree(vdir)
        stage.rename(vdir)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    if a.latest:
        cur.update({"latest": a.version, "updated": built})
        for path, content in (
            (a.out / "index.html", ROOT_INDEX.format(title=html.escape(title), version=a.version)),
            (current, json.dumps(cur, indent=1) + "\n"),
        ):
            tmp = path.with_name(f".{path.name}.new")
            tmp.write_text(content, encoding="utf-8")
            os.replace(tmp, path)
    print(f"{vdir}: {len(data['points']):,} Farm candidates")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (BuildError, ValueError) as exc:
        sys.exit(f"error: {exc}")
