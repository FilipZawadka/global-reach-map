"use strict";

const SATELLITE_TILES = "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2023_3857/default/g/{z}/{y}/{x}.jpg";
const SATELLITE_CREDIT = 'EOxCloudless <a href="https://cloudless.eox.at">https://cloudless.eox.at</a> by EOX IT Services GmbH '
  + '(Contains modified Copernicus Sentinel data 2023) · <a href="https://cloudless.eox.at/license-non-commercial">CC BY-NC-SA 4.0</a>';

async function fetchJSON(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
  return response.json();
}

async function main() {
  const [meta, data] = await Promise.all([fetchJSON("meta.json"), fetchJSON("data/clusters.json")]);
  if (meta.format !== "global-reach-farms/1" || data.format !== meta.format || data.points.length !== meta.count) {
    throw new Error("Map data does not match its version");
  }

  const credits = meta.synthetic ? undefined :
    'Farm points: <a href="data/README.txt">licence and attribution</a>';
  const map = new maplibregl.Map({
    container: "map", hash: "map", renderWorldCopies: false,
    center: meta.synthetic ? [0, 0] : [10, 20], zoom: meta.synthetic ? 4 : 1.6,
    dragRotate: false, pitchWithRotate: false,
    attributionControl: { compact: false, customAttribution: credits },
    style: {
      version: 8,
      sources: {
        satellite: { type: "raster", tiles: [SATELLITE_TILES], tileSize: 256, maxzoom: 14, attribution: SATELLITE_CREDIT },
        farms: {
          type: "geojson",
          data: {
            type: "FeatureCollection",
            features: data.points.map(([longitude, latitude, type]) => ({
              type: "Feature", geometry: { type: "Point", coordinates: [longitude, latitude] },
              properties: { type },
            })),
          },
        },
      },
      layers: [
        { id: "background", type: "background", paint: { "background-color": "#e8eef2" } },
        { id: "satellite", type: "raster", source: "satellite" },
        {
          id: "farms", type: "circle", source: "farms",
          paint: {
            "circle-color": ["match", ["get", "type"], ...meta.types.flatMap(({key, color}) => [key, color]), "#666"],
            "circle-radius": ["interpolate", ["linear"], ["zoom"], 1, 1.5, 5, 2.5, 12, 4],
            "circle-stroke-color": "#18232f",
            "circle-stroke-width": ["interpolate", ["linear"], ["zoom"], 2, 0.25, 6, 0.4, 12, 0.8],
          },
        },
      ],
    },
  });
  map.touchZoomRotate.disableRotation();

  for (const {label, color} of meta.types) {
    const row = document.createElement("li");
    const swatch = document.createElement("span");
    swatch.className = "swatch";
    swatch.style.backgroundColor = color;
    swatch.setAttribute("aria-hidden", "true");
    row.append(swatch, label);
    document.querySelector("#types").append(row);
  }
  if (meta.synthetic || meta.practice) {
    const preview = document.querySelector("#preview");
    preview.textContent = meta.synthetic ? "Demo · simulated data" : "Private preview";
    preview.hidden = false;
  }
  document.querySelector("#legend").hidden = false;
  document.querySelector("#status").hidden = true;
}

main().catch((error) => {
  console.error(error);
  document.querySelector("#status").textContent = "The map could not load. Refresh to try again.";
});
