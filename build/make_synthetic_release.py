#!/usr/bin/env python3
"""Write a small, made-up release with the real release's layout, to test the site and its hosting.

Every value is invented: 400 rectangles on a grid in the open sea near 0° N 0° E (no land, no real
buildings), random probabilities, a few labels, country code ZZZ. It lets the hosting (paths, HTTP
Range for the outline tiles, the custom domain) be checked before any real data is published.

    python build/make_synthetic_release.py --out /tmp/synthetic_release
    python build/build_site.py --release /tmp/synthetic_release --version v0.0 --out site/_test --practice
"""
from __future__ import annotations

import argparse
import hashlib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
import shapely.affinity
import yaml

FARM_T, POULTRY_T = 0.216, 0.095
LABELS = ["Farm: Poultry: Meat Chickens", "Farm: Pigs", "Farm: Cattle", "Farm: Unknown", "NotFarm", "Ambiguous"]
COLUMNS = ["cluster_id", "country", "SMOD_L2", "standardized_label", "visual_label", "final_label",
           "original_label_source", "random_sample", "split", "country_status", "notfarm_probability",
           "poultry_probability", "pigs_probability", "cattle_probability", "farm_probability", "is_farm",
           "is_poultry", "longitude", "latitude"]
DESCRIPTIONS = {c: "Synthetic test value." for c in COLUMNS}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--n", type=int, default=400)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(0)
    n = a.n
    side = int(np.ceil(np.sqrt(n)))
    lon = np.array([-2.0 + 4.0 * (i % side) / side for i in range(n)])
    lat = np.array([-2.5 + 4.0 * (i // side) / side for i in range(n)])
    probs = rng.dirichlet([1.2, 1.0, 0.6, 0.4], size=n)          # notfarm, poultry, pigs, cattle
    nopred = rng.random(n) < 0.03
    labelled = rng.random(n) < 0.2
    farm = 1 - probs[:, 0]
    df = pd.DataFrame({
        "cluster_id": [f"ZZZ_cluster_{i + 1}" for i in range(n)],
        "country": "ZZZ",
        "SMOD_L2": rng.choice([11, 12, 13, 21], size=n),
        "standardized_label": [rng.choice(LABELS) if lab else None for lab in labelled],
        "visual_label": None,
        "final_label": None,
        "original_label_source": [("Synthetic" if lab else None) for lab in labelled],
        "random_sample": rng.random(n) < 0.1,
        "split": rng.choice(["train", "val", "test", "eval", "predict"], size=n, p=[.1, .05, .05, .05, .75]),
        "country_status": "inference",
        "notfarm_probability": probs[:, 0], "poultry_probability": probs[:, 1],
        "pigs_probability": probs[:, 2], "cattle_probability": probs[:, 3], "farm_probability": farm,
        "is_farm": farm >= FARM_T, "is_poultry": probs[:, 1] >= POULTRY_T,
        "longitude": lon.round(6), "latitude": lat.round(6),
    })
    df["final_label"] = df["standardized_label"]
    df["visual_label"] = df["standardized_label"]
    for c in ["notfarm_probability", "poultry_probability", "pigs_probability", "cattle_probability", "farm_probability"]:
        df[c] = df[c].astype("float64").where(~nopred)
    df["is_farm"] = df["is_farm"].astype("object").where(~nopred)
    df["is_poultry"] = df["is_poultry"].astype("object").where(~nopred)
    df = df[COLUMNS]
    df.to_csv(a.out / "clusters.csv", index=False)

    # Rectangles of about 110 m x 22 m around each point, rotated at random.
    polys = []
    for x, y in zip(lon, lat):
        r = shapely.box(x - 0.0005, y - 0.0001, x + 0.0005, y + 0.0001)
        polys.append(shapely.affinity.rotate(r, float(rng.uniform(0, 180)), origin=(x, y)))
    nulls = lambda col: [None if pd.isna(v) else v for v in df[col].tolist()]   # noqa: E731
    table = pa.table({**{c: nulls(c) for c in COLUMNS if c not in ("longitude", "latitude")},
                      "geometry": shapely.to_wkb(np.array(polys)).tolist()})
    pq.write_table(table, a.out / "clusters.parquet")

    readme = "\n".join([
        "# Synthetic test release: not real data",
        "", "<!-- generated:version -->", "Synthetic test release.", "<!-- /generated:version -->", "",
        "Every value in this release is made up, to test the map and its hosting. The rectangles lie in the open sea.",
        "", "## Citation", "", "<!-- generated:citation -->", "- Synthetic test data, no citation.", "<!-- /generated:citation -->",
        "", "## Columns", "", "<!-- generated:columns -->", "| Column | Type | Description |", "|---|---|---|",
        *[f"| `{c}` | - | {DESCRIPTIONS[c]} |" for c in COLUMNS], "<!-- /generated:columns -->",
        "", "## Label definitions", "", "| Label | Meaning |", "|---|---|", *[f"| `{lab}` | Synthetic. |" for lab in LABELS],
        "", "## Label sources", "", "<!-- generated:sources -->", "| Source | Clusters | Attribution |", "|---|---|---|",
        f"| Synthetic | {int(labelled.sum())} | None: made up. |", "<!-- /generated:sources -->",
        "", "## Known limitations", "", "- None of this is real.",
        "", "## Licence and attribution", "", "<!-- generated:licence -->", "Licence: synthetic test data, no rights claimed.",
        "", "Nothing to attribute.", "<!-- /generated:licence -->", "",
    ])
    (a.out / "README.md").write_text(readme, encoding="utf-8")

    files = {}
    for name in ("clusters.csv", "clusters.parquet"):
        files[name] = {"sha256": sha256(a.out / name), "rows": n,
                       "columns": COLUMNS if name == "clusters.csv" else [c for c in COLUMNS if c not in ("longitude", "latitude")] + ["geometry"]}
    with_pred = int((~nopred).sum())
    record = {
        "name": "synthetic-test", "synthetic": True,
        "built": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "code_revision": None, "doi": None,
        "licence": "synthetic", "licence_decision": {"test_file": True},
        "country_names": {"ZZZ": "Synthetic test area"},
        "settings": {"configuration": "synthetic", "run": "synthetic", "farm_threshold": FARM_T, "poultry_threshold": POULTRY_T},
        "files": files,
        "stats": {"clusters": n, "with_prediction": with_pred, "without_prediction": n - with_pred},
    }
    (a.out / "release_record.yaml").write_text(yaml.safe_dump(record, sort_keys=False), encoding="utf-8")
    print(f"synthetic release: {n} clusters, {with_pred} with a prediction -> {a.out}")


if __name__ == "__main__":
    main()
