# Map of candidate industrial animal farms

The interactive map of the dataset that accompanies the paper *The global reach of industrial food
animal production* (Mason and Zawadka). It is published at

**https://global-reach.animalfarmingatlas.org**

The site is static: HTML, JavaScript and data files served by GitHub Pages, with no server, login or
database. It is separate from the Animal Farming Atlas web application, so changes there do not
affect it.

## What the map shows

One point per building cluster that meets the Farm threshold recorded in the release.
For each point, colour indicates the highest scoring farm class: poultry, pigs or cattle.
Type is chosen using the original scores before any rounding. The viewer shows a legend,
allows pan and zoom, and saves the map view in the URL hash.

Map data contains only longitude, latitude and predicted type for qualifying points.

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

Requirements: Python 3.10+ with pandas and PyYAML. The synthetic release generator also uses
PyArrow and Shapely.

```bash
# the release folder as written by `python -m clusters.release build` in animal-farm-mapping
python build/build_site.py --release ../release_v1.0 --version v1.0 --out site --latest
python build/serve.py site          # preview on http://127.0.0.1:8791/
```

The build:

1. checks the release files against the hashes and expected CSV shape in `release_record.yaml`;
2. checks the saved Farm decisions against the exact release threshold;
3. exports coordinates and type for the matching rows to `data/clusters.json`;
4. copies the viewer and writes `meta.json`, data credits and `SHA256SUMS`.

A release built under a test licence decision requires `--practice` for a local build outside the
repository. If the release owner explicitly clears the point-only subset for public display, use
`--publish-point-subset CSV_SHA256` with the exact source CSV hash. The build records the limited
publication scope and retains the source's test-licence flag. The same manifest approval applies.
The synthetic hosting demo in `site/_test/` comes from `build/make_synthetic_release.py`.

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

GitHub Actions uses the same approval check before tagging and deployment. The synthetic demo deploys with an empty approval list and opens directly from the homepage
while the initial production release is pending.

The point map also works with a plain local HTTP server.

## Layout

```
build/build_site.py               release folder -> site/<version>/
build/make_synthetic_release.py   made-up release for testing the hosting
build/serve.py                    local preview with HTTP Range support
web/                              the viewer (index.html, app.js, style.css, vendor/)
site/                             what GitHub Pages publishes
.github/workflows/pages.yml       checks and publishes site/
```

## Basemap

[OpenFreeMap Liberty](https://openfreemap.org/quick_start/) provides roads, land cover and building
footprints (© OpenMapTiles, data © OpenStreetMap contributors). Shaded relief uses
[Mapzen Terrain Tiles](https://registry.opendata.aws/terrain-tiles/), with credits to
[the elevation data providers](https://github.com/tilezen/joerd/blob/master/docs/attribution.md).
The **Basemap** selector offers the [EOxCloudless Sentinel-2 mosaic from 2023](https://cloudless.eox.at/)
and aerial imagery for Czechia, Poland, mainland France and the contiguous US. EOX licenses its mosaic
for noncommercial use under [CC BY-NC-SA 4.0](https://cloudless.eox.at/license-non-commercial).
**Compare imagery & pricing** contains sample locations and links to global provider previews and pricing.
The URL preserves the selected basemap and camera. Terrain stays underneath the imagery where tiles are
missing. The browser can still render the points if the basemaps are unavailable.

## Licences

- Code in this repository: Apache License 2.0 (`LICENSE`).
- Vendored libraries: MapLibre GL JS and PMTiles, BSD-3-Clause (`web/vendor/README.md`).
- Point data in each version folder: the release's licence and attribution are in `data/README.txt`.
