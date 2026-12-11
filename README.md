# Map of candidate industrial animal farms

The interactive map of the dataset that accompanies the paper *The global reach of industrial food
animal production* (Mason and Zawadka). It is published at

**https://global-reach.animalfarmingatlas.org**

The site is static: HTML, JavaScript and data files served by GitHub Pages, with no server, login or
database. It is separate from the Animal Farming Atlas web application, so changes there do not
affect it.

## What the map shows

Every building cluster of a dataset release, as a dot at a point inside one of its buildings, coloured
by the final model's farm or poultry probability, by its decisions at the paper's thresholds, or by
the cluster's label. From zoom 10 the buildings' outlines are drawn. A click shows every column of the
release for that cluster. The page address keeps the view and the selected cluster, for example
`…/_test/v0.0/#map=15/-2.5/-0.8&cluster=ZZZ_cluster_7` (a cluster of the synthetic test map).

The map shows the release as it is: the release's `is_farm` and `is_poultry` decisions are not
recomputed, and clusters without a prediction stay without one.

## Addresses stay the same

- Each release has its own folder, `site/v1.0/`, `site/v1.1/`, … Once published, a folder is never
  changed: the Pages workflow tags it `site-vX.Y` before deploying it, refuses any later push in which
  the folder differs from its tag, and a repository ruleset keeps those tags from being moved or deleted.
  A correction is a new version.
- `site/index.html` forwards to the newest version and keeps the `#…` part of the link, so a link to
  the root keeps working and a link to a version keeps showing that version.
- The address is a subdomain of `animalfarmingatlas.org`, not a `github.io` address, so the site can
  move to another host without the link changing.
- Each version folder has a `SHA256SUMS` file. A copy of the version folder can go into the dataset's
  Zenodo record.

## Building a version

Requirements: Python 3.10+ with pandas, pyarrow, shapely and PyYAML, and
[tippecanoe](https://github.com/felt/tippecanoe) 2.x (`tippecanoe` and `tippecanoe-decode` on the path
or given with `--tippecanoe`).

```bash
# the release folder as written by `python -m clusters.release build` in animal-farm-mapping
python build/build_site.py --release ../release_v1.0 --version v1.0 --out site --latest
python build/serve.py site          # preview on http://127.0.0.1:8791/
```

The build:

1. checks the release files against the checksums and row counts in `release_record.yaml`;
2. writes `data/clusters.json` (every cluster's point and columns, about 3 MB when compressed);
3. writes `data/outlines.pmtiles` (the cluster polygons as vector tiles, zoom 10 to 13) and checks with
   `tippecanoe-decode` that every cluster is in the tiles at every zoom;
4. writes `meta.json` (release record, column descriptions, label sources, licence and attribution,
   counts, country names) and `SHA256SUMS`;
5. copies the viewer (`web/`) into the version folder.

A release built under a test licence decision is refused, except with `--practice` for a local test
build, which is never written into `site/`. The only test data in `site/` is `site/_test/`, made by
`build/make_synthetic_release.py`: 400 made-up rectangles in the open sea, used to check the hosting
before real data is published.

Before pushing a production version, have the release owner approve the exact manifest.
The repository variable `APPROVED_VERSIONS` is a JSON object mapping version names to
the SHA-256 digests of their `SHA256SUMS` files. Keep previous entries so that archived
versions can continue to deploy.

```bash
python3 build/approve.py site/v1.0 --existing '{}'
```

Pass the current variable value as `--existing` when adding later versions. The script validates
the version and prints a command for the release owner to run. Check the exact site against the
resulting variable before pushing.

```bash
approvals=$(gh variable get APPROVED_VERSIONS --repo FilipZawadka/global-reach-map)
python3 build/check_site.py site --repo --approved "$approvals"
```

GitHub Actions uses the same approval check before tagging and deployment. The placeholder and
synthetic test map deploy with an empty approval list.

`python -m http.server` cannot preview the site, because the outline tiles are read in byte ranges;
`build/serve.py` supports them, as does GitHub Pages.

## Layout

```
build/build_site.py               release folder -> site/<version>/
build/make_synthetic_release.py   made-up release for testing the hosting
build/serve.py                    local preview with HTTP Range support
build/country_names.csv           country names for ISO 3166-1 alpha-3 codes
web/                              the viewer (index.html, app.js, style.css, vendor/)
site/                             what GitHub Pages publishes
.github/workflows/pages.yml       checks and publishes site/
```

## Background maps

- Map: [OpenFreeMap](https://openfreemap.org) (no key; © OpenMapTiles, data © OpenStreetMap
  contributors). If it cannot be reached, the clusters are shown without it.
- Satellite: [Sentinel-2 cloudless 2023](https://cloudless.eox.at) by EOX IT Services GmbH (contains
  modified Copernicus Sentinel data 2023), CC BY-NC-SA 4.0, for non-commercial use with attribution.
- The details of a cluster link to Google Maps' satellite view and to OpenStreetMap.

## Licences

- Code in this repository: Apache License 2.0 (`LICENSE`).
- Vendored libraries: MapLibre GL JS and PMTiles, BSD-3-Clause (`web/vendor/README.md`).
- The data in each version folder: the dataset's licence, shown in the map's About panel and in the
  release's README (Open Database License 1.0 for the planned v1.0).
