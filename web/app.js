"use strict";

const BASEMAP = "https://tiles.openfreemap.org/styles/liberty";
const TERRAIN_TILES = "https://elevation-tiles-prod.s3.amazonaws.com/terrarium/{z}/{x}/{y}.png";
const IMAGERY = {
  satellite: {
    tiles: ["https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2023_3857/default/g/{z}/{y}/{x}.jpg"],
    maxzoom: 14,
    attribution: 'EOxCloudless <a href="https://cloudless.eox.at">https://cloudless.eox.at</a> by EOX IT Services GmbH '
      + '(Contains modified Copernicus Sentinel data 2023) · <a href="https://cloudless.eox.at/license-non-commercial">CC BY-NC-SA 4.0</a>',
  },
  czechia: {
    tiles: ["https://ags.cuzk.gov.cz/arcgis1/rest/services/ORTOFOTO_WM/MapServer/tile/{z}/{y}/{x}"],
    bounds: [12.08, 48.55, 18.87, 51.06], maxzoom: 19,
    attribution: '<a href="https://geoportal.gov.cz/php/micka/record/basic/CZ-CUZK-WMTS-ORTOFOTO_900913?dlang=eng">© ČÚZK</a>',
  },
  poland: {
    tiles: ["https://mapy.geoportal.gov.pl/wss/service/PZGIK/ORTO/WMS/StandardResolution?SERVICE=WMS&VERSION=1.1.1&REQUEST=GetMap"
      + "&LAYERS=Raster&STYLES=&SRS=EPSG:3857&BBOX={bbox-epsg-3857}&WIDTH=256&HEIGHT=256&FORMAT=image/png&TRANSPARENT=true"],
    bounds: [14.10, 48.99, 24.16, 54.90], maxzoom: 19,
    attribution: '<a href="https://www.geoportal.gov.pl/en/data/orthophotomap-orto/">Orthophotomap © GUGiK</a>',
  },
  france: {
    tiles: ["https://data.geopf.fr/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile&STYLE=normal&FORMAT=image/jpeg"
      + "&LAYER=ORTHOIMAGERY.ORTHOPHOTOS&TILEMATRIXSET=PM&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}"],
    bounds: [-5.25, 41.25, 9.70, 51.15], maxzoom: 19,
    attribution: '<a href="https://cartes.gouv.fr/aide/fr/partenaires/ign/generalites-ign/actualites/2026-09-mises-a-jour/">Orthophotography © IGN</a>',
  },
  usa: {
    tiles: ["https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}"],
    bounds: [-125, 24, -66, 50], maxzoom: 16,
    attribution: '<a href="https://apps.nationalmap.gov/services/">Imagery: USDA and USGS The National Map</a>',
  },
};

async function fetchJSON(url, signal) {
  const response = await fetch(url, { signal });
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
  return response.json();
}

function loadStyle(map, style, signal) {
  return new Promise((resolve, reject) => {
    const finish = (error) => {
      map.off("style.load", onLoad);
      map.off("error", onError);
      signal.removeEventListener("abort", onAbort);
      if (error) reject(error);
      else resolve();
    };
    const onLoad = () => finish();
    const onError = ({ error }) => finish(error);
    const onAbort = () => finish(new Error("Map style timed out"));
    if (signal.aborted) {
      onAbort();
      return;
    }
    map.on("style.load", onLoad);
    map.on("error", onError);
    signal.addEventListener("abort", onAbort);
    try { map.setStyle(style, { diff: false }); }
    catch (error) { finish(error); }
  });
}

async function setBasemap(map) {
  const request = new AbortController();
  const timer = setTimeout(() => request.abort(), 8000);
  try {
    const style = await fetchJSON(BASEMAP, request.signal);
    await loadStyle(map, style, request.signal);
  } catch (error) {
    console.warn("Basemap unavailable", error);
    const fallback = new AbortController();
    const fallbackTimer = setTimeout(() => fallback.abort(), 3000);
    try {
      await loadStyle(map, { version: 8, sources: {}, layers: [
        { id: "background", type: "background", paint: { "background-color": "#e8eef2" } }
      ] }, fallback.signal);
    } finally { clearTimeout(fallbackTimer); }
    return;
  } finally { clearTimeout(timer); }

  map.addSource("terrain-elevation", {
    type: "raster-dem", tiles: [TERRAIN_TILES], encoding: "terrarium", tileSize: 256, maxzoom: 12,
    attribution: '<a href="https://github.com/tilezen/joerd/blob/master/docs/attribution.md">Mapzen Terrain Tiles credits</a>',
  });
  map.addLayer({
    id: "terrain-relief", type: "hillshade", source: "terrain-elevation", minzoom: 4,
    paint: { "hillshade-exaggeration": 0.3 },
  }, map.getLayer("water") ? "water" : map.getStyle().layers.find(layer => layer.type === "symbol")?.id);
}

function addImageryOptions(map) {
  const selector = document.querySelector("#basemap");
  for (const [id, source] of Object.entries(IMAGERY)) {
    map.addSource(id, { type: "raster", tileSize: 256, ...source });
    map.addLayer({
      id, type: "raster", source: id, minzoom: source.bounds ? 10 : 0, layout: { visibility: "none" },
    }, "farms");
  }

  const show = () => {
    for (const id of Object.keys(IMAGERY)) {
      map.setLayoutProperty(id, "visibility", id === selector.value ? "visible" : "none");
    }
  };
  const initial = new URL(location.href).searchParams.get("basemap");
  selector.value = Object.hasOwn(IMAGERY, initial) ? initial : "terrain";
  show();
  selector.addEventListener("change", () => {
    show();
    const url = new URL(location.href);
    if (selector.value === "terrain") url.searchParams.delete("basemap");
    else url.searchParams.set("basemap", selector.value);
    history.replaceState(history.state, "", url);
  });

  const comparison = document.querySelector("#imagery-options");
  document.querySelector("#compare-imagery").addEventListener("click", () => comparison.showModal());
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
  });
  map.touchZoomRotate.disableRotation();
  await setBasemap(map);

  map.addSource("farms", {
    type: "geojson",
    data: {
      type: "FeatureCollection",
      features: data.points.map(([longitude, latitude, type]) => ({
        type: "Feature", geometry: { type: "Point", coordinates: [longitude, latitude] },
        properties: { type },
      })),
    },
  });
  map.addLayer({
    id: "farms", type: "circle", source: "farms",
    paint: {
      "circle-color": ["match", ["get", "type"], ...meta.types.flatMap(({key, color}) => [key, color]), "#666"],
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 1, 1.5, 5, 2.5, 12, 4],
      "circle-stroke-color": "#fff", "circle-stroke-width": 0.4,
    },
  });
  addImageryOptions(map);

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
