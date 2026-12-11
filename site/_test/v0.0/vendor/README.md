# Vendored libraries

Served from this folder so that the map does not depend on a CDN and each published version keeps
the exact library it was built with.

| File | Package | Source | Licence |
|---|---|---|---|
| `maplibre-gl.js`, `maplibre-gl.css` | maplibre-gl 5.24.1 | npm, `dist/` of `maplibre-gl-5.24.1.tgz` | BSD-3-Clause (`LICENSE.maplibre-gl.txt`) |
| `pmtiles.js` | pmtiles 4.5.0 | npm, `dist/pmtiles.js` of `pmtiles-4.5.0.tgz` | BSD-3-Clause (`LICENSE.pmtiles.txt`) |

MapLibre 5 is used because it ships one browser file; version 6 is ESM-only with separate workers.

sha256:

```
a9c9e2aa36d4d5b63b131f27c1272f1a28883eeecc0eddd1e0dbfae4033bc7c9  maplibre-gl.js
ab1e70d59ec40465bae7e7030da2f3ccf28133fd502e62bd598eefbadfd7a732  maplibre-gl.css
caf981bc46f6327ee7e65d5dc964d89d38a69f60edca2bd4c5c890c21b554c6c  pmtiles.js
```

To update: download the package with `npm pack <package>@<version>`, copy the files from its `dist/`,
and update this table and the checksums. A published version folder keeps its own copy and is never
updated.
