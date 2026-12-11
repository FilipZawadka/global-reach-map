Synthetic test release: not real data: map files, version v0.0

These files are a copy of the dataset release in a form a web map can read. They are derived from
release synthetic-test and carry its licence and attribution.

clusters.json     every cluster's point (longitude/latitude x 1e6), release columns (probabilities
                  x 1e6, -1 = none; booleans 1/0/-1; text columns as indexes into 'dict')
outlines.pmtiles  the clusters' building outlines as vector tiles, zoom 10-13, property i = row

The exact values are in the dataset itself.

Licence: synthetic test data, no rights claimed.

Nothing to attribute.
