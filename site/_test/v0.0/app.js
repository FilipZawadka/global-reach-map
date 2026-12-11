/* Map of one dataset release: points for every cluster, outlines from zoom 10.
 * Data: meta.json and data/clusters.json written by build/build_site.py; data/outlines.pmtiles.
 * Plain browser JavaScript, no build step; MapLibre GL JS and pmtiles are vendored (vendor/).
 *
 * The page address keeps the view: #map=zoom/lat/lon (MapLibre), cluster=ID, color=, show=, split=,
 * country= (ISO code) and bg=, so a copied link shows the same thing.
 */
(function () {
  "use strict";

  const INITIAL_HASH = location.hash;   // read before MapLibre writes its own map= into the address
  const OFM_STYLE = "https://tiles.openfreemap.org/styles/positron";
  const EOX_TILES = "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2023_3857/default/g/{z}/{y}/{x}.jpg";
  // EOX's prescribed attribution for the 2023 mosaic, with its two links (cloudless.eox.at/license-non-commercial), plus the licence link.
  const EOX_ATTR = 'EOxCloudless <a href="https://cloudless.eox.at" target="_blank" rel="noopener">https://cloudless.eox.at</a> ' +
    'by <a href="https://eox.at" target="_blank" rel="noopener">EOX IT Services GmbH</a> (Contains modified Copernicus Sentinel data 2023), ' +
    '<a href="https://creativecommons.org/licenses/by-nc-sa/4.0/" target="_blank" rel="noopener">CC BY-NC-SA 4.0</a>';
  const ODBL_URL = "https://opendatacommons.org/licenses/odbl/1-0/";
  const NO_PRED = "#9aa3ad";
  const RAMP = [[0, "#0d0887"], [0.25, "#7e03a8"], [0.5, "#cc4778"], [0.75, "#f89540"], [1, "#f0f921"]];
  const DECISION = [
    { key: "fp", label: "Reaches the Farm and the Poultry threshold", color: "#c0392b" },
    { key: "f", label: "Reaches the Farm threshold only", color: "#f39c12" },
    { key: "p", label: "Reaches the Poultry threshold only", color: "#8e7cc3" },
    { key: "n", label: "Reaches neither threshold", color: "#2e86c1" },
    { key: "x", label: "No prediction", color: NO_PRED },
  ];
  const LABEL_COLORS = { 1: "#c0392b", 2: "#e84393", 3: "#8d6e63", 4: "#f39c12", 5: "#2e86c1", 6: "#b0b7c0" };
  const MODES = ["farm", "poultry", "decision", "label"];
  const SHOWS = ["all", "farm", "poultry", "labelled", "nopred"];
  const BASEMAPS = ["map", "eox", "none"];
  const SMOD = { 10: "Water", 11: "Very low density rural", 12: "Low density rural", 13: "Rural cluster",
    21: "Suburban or peri-urban", 22: "Semi-dense urban cluster", 23: "Dense urban cluster", 30: "Urban centre" };

  const $ = (s) => document.querySelector(s);
  const statusEl = $("#status");
  const say = (msg, error) => { statusEl.hidden = !msg; statusEl.innerHTML = msg || ""; statusEl.classList.toggle("error", !!error); };
  const fmt = (n) => n.toLocaleString("en-US");
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const isPhone = () => window.matchMedia("(max-width: 700px)").matches;
  const normaliseId = (q) => q.trim().toUpperCase().replace("_CLUSTER_", "_cluster_");
  const TWO_TASKS = "The Farm and the Poultry decisions are two separate tasks with their own thresholds (the paper's " +
    "Farm vs NotFarm and Poultry vs Other), so a cluster can reach the Poultry threshold without reaching the Farm threshold, " +
    "or while another class is more probable.";
  const CANDIDATE = "A cluster the model scores above the Farm threshold is a candidate, not a confirmed farm; " +
    "how often the model is right varies by country (see Known limitations under About).";
  let META = null;

  // Only http(s) links are ever written into the page.
  function safeUrl(u) {
    if (typeof u !== "string" || !u.trim()) return null;
    try { const x = new URL(u, location.href); return x.protocol === "https:" || x.protocol === "http:" ? x.href : null; }
    catch (e) { return null; }
  }
  function link(u, text) {
    const href = safeUrl(u);
    return href ? `<a href="${esc(href)}" target="_blank" rel="noopener">${esc(text || u)}</a>` : esc(text || "");
  }

  // A small Markdown subset for the release's own texts: paragraphs, lists, **bold**, *italic*, `code`,
  // [links](url) and bare URLs. Code and links become tokens first, so later rules cannot rewrite them.
  function md(text) {
    const inline = (s) => {
      const tokens = [];
      const keep = (h) => { tokens.push(h); return `\u0000${tokens.length - 1}\u0000`; };
      let t = s
        .replace(/`([^`]+)`/g, (_, c) => keep(`<code>${esc(c)}</code>`))
        .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, txt, url) => keep(link(url, txt)))
        .replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, (_, pre, url) => {
          const tail = (url.match(/[.,;:]+$/) || [""])[0];
          url = url.slice(0, url.length - tail.length);
          return pre + keep(link(url, url)) + tail;
        });
      t = esc(t).replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>").replace(/\*([^*]+)\*/g, "<em>$1</em>");
      return t.replace(/\u0000(\d+)\u0000/g, (_, k) => tokens[+k]);
    };
    return String(text || "").split(/\n\s*\n/).map((block) => {
      const lines = block.split("\n");
      if (lines.every((l) => /^\s*- /.test(l) || /^\s{2,}\S/.test(l))) {
        const items = [];
        lines.forEach((l) => { if (/^\s*- /.test(l)) items.push(l.replace(/^\s*- /, "")); else items[items.length - 1] += " " + l.trim(); });
        return "<ul>" + items.map((i) => "<li>" + inline(i) + "</li>").join("") + "</ul>";
      }
      if (lines[0].startsWith("|")) return "";   // tables are rendered from meta.json instead
      return "<p>" + inline(lines.join(" ")) + "</p>";
    }).join("");
  }
  const mdInline = (s) => md(s).replace(/^<p>|<\/p>$/g, "");

  function hashParams(h) {
    const out = {};
    h.replace(/^#/, "").split("&").forEach((p) => {
      const k = p.indexOf("=");
      if (k > 0) { try { out[decodeURIComponent(p.slice(0, k))] = decodeURIComponent(p.slice(k + 1)); } catch (e) { /* ignore */ } }
    });
    return out;
  }
  function setHashParams(updates) {
    const keys = Object.keys(updates);
    const parts = location.hash.replace(/^#/, "").split("&").filter((p) => p && !keys.includes(p.split("=")[0]));
    keys.forEach((k) => { if (updates[k] != null && updates[k] !== "") parts.push(`${k}=${encodeURIComponent(updates[k])}`); });
    parts.sort((a, b) => (b.startsWith("map=") ? 1 : 0) - (a.startsWith("map=") ? 1 : 0));
    history.replaceState(null, "", parts.length ? "#" + parts.join("&") : location.pathname + location.search);
  }

  async function getJSON(url) {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
    return r.json();
  }

  async function main() {
    say("Loading the map data…");
    const meta = await getJSON("meta.json");
    META = meta;
    document.title = `${meta.short_title}: map ${meta.version}`;
    $("#title").textContent = meta.short_title;
    $("#subtitle").innerHTML = (meta.paper_title ? `Map of the data of <em>${esc(meta.paper_title)}</em>. ` : "") +
      `Map ${esc(meta.version)} of dataset release ${esc(meta.release.name)}: ${fmt(meta.counts.clusters)} clusters in ${meta.counts.countries} countries.`;
    if (meta.synthetic) { $("#practice").textContent = "Synthetic test data: these are not real clusters"; $("#practice").hidden = false; }
    else if (meta.practice) $("#practice").hidden = false;
    document.body.classList.toggle("banner", !$("#practice").hidden);
    setupAbout(meta);
    showCurrent(meta);

    say(`Loading ${fmt(meta.counts.clusters)} clusters…`);
    const pts = await getJSON("data/clusters.json");
    if (pts.format !== "global-reach-points/2") throw new Error("unknown data format " + pts.format);
    const data = decode(pts);

    const map = await makeMap(meta, data);
    window.__map = map;   // for tests and the browser console
    setupUI(map, meta, data);
    say("");
  }

  function versionCmp(a, b) {
    const x = a.slice(1).split(".").map(Number), y = b.slice(1).split(".").map(Number);
    for (let k = 0; k < Math.max(x.length, y.length); k++) { const d = (x[k] || 0) - (y[k] || 0); if (d) return d; }
    return 0;
  }

  // The site root's current.json (optional) names the newest map version and may carry a short notice,
  // so that a frozen version can point to a newer one or to the published paper.
  async function showCurrent(meta) {
    try {
      const r = await fetch("../current.json", { cache: "no-cache" });
      if (!r.ok) return;
      const cur = await r.json();
      const parts = [];
      if (cur.latest && cur.latest !== meta.version && /^v\d+(\.\d+)*$/.test(cur.latest)) {
        const word = versionCmp(cur.latest, meta.version) > 0 ? "A newer version of this map" : "The current version of this map";
        parts.push(`${word}: <a href="../${cur.latest}/">${esc(cur.latest)}</a>.`);
      }
      if (cur.notice) parts.push(esc(cur.notice));
      if (cur.paper) parts.push(link(cur.paper, "The paper"));
      if (parts.length) { $("#notice").innerHTML = parts.join(" "); $("#notice").hidden = false; }
    } catch (e) { /* no notice */ }
  }

  // -- data ------------------------------------------------------------------------------------------

  function decode(pts) {
    const C = pts.columns, n = pts.n;
    const cat = (name) => ({ dict: C[name].dict, v: Int32Array.from(C[name].values) });
    const num = (name) => Int32Array.from(C[name].values);
    const d = {
      n, x: pts.x, y: pts.y, num: pts.num, cols: C, scale: pts.prob_scale, coordScale: pts.coord_scale,
      country: cat("country"), split: cat("split"),
      f: num("farm_probability"), p: num("poultry_probability"), F: num("is_farm"), P: num("is_poultry"),
      L: Int8Array.from(pts.label_group),
    };
    d.id = (i) => `${d.country.dict[d.country.v[i]]}_cluster_${d.num[i]}`;
    // GeoJSON for MapLibre: only what styling and filtering need; details are read from the arrays.
    // Probabilities are scaled to 0-10000 for colouring (the details show the stored values).
    const k = 10000 / pts.prob_scale;
    const features = new Array(n);
    for (let i = 0; i < n; i++) {
      features[i] = {
        type: "Feature", id: i,
        geometry: { type: "Point", coordinates: [d.x[i] / d.coordScale, d.y[i] / d.coordScale] },
        properties: { f: d.f[i] < 0 ? -1 : Math.round(d.f[i] * k), p: d.p[i] < 0 ? -1 : Math.round(d.p[i] * k),
          F: d.F[i], P: d.P[i], L: d.L[i], s: d.split.v[i], c: d.country.v[i] },
      };
    }
    d.geojson = { type: "FeatureCollection", features };
    d.byId = null;
    return d;
  }

  // -- map -------------------------------------------------------------------------------------------

  function withBackground(style) {
    // A plain background first, then the satellite layer (hidden), then the vector base map.
    return {
      ...style,
      sources: { ...style.sources,
        eox: { type: "raster", tiles: [EOX_TILES], tileSize: 256, maxzoom: 15, attribution: EOX_ATTR } },
      layers: [
        { id: "bg", type: "background", paint: { "background-color": "#e9edf1" } },
        { id: "eox", type: "raster", source: "eox", layout: { visibility: "none" } },
        ...style.layers.filter((l) => l.type !== "background"),
      ],
    };
  }

  function setStyleAndWait(map, style, signal) {
    const timeoutError = () => signal.reason || new Error("Background style loading timed out");
    if (signal.aborted) return Promise.reject(timeoutError());
    return new Promise((resolve, reject) => {
      function finish(error) {
        map.off("style.load", onLoad);
        map.off("error", onError);
        signal.removeEventListener("abort", onAbort);
        if (error) reject(error);
        else resolve();
      }
      const onLoad = () => finish();
      const onError = (event) => finish(event.error);
      const onAbort = () => finish(timeoutError());
      map.on("style.load", onLoad);
      map.on("error", onError);
      signal.addEventListener("abort", onAbort);
      try { map.setStyle(style, { diff: false }); }
      catch (e) { finish(e); }
    });
  }

  async function withStyleDeadline(load) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 10000);
    try { return await load(controller.signal); }
    finally { clearTimeout(timer); }
  }

  async function loadBackground(map) {
    try {
      return await withStyleDeadline(async (signal) => {
        const response = await fetch(OFM_STYLE, { signal });
        if (!response.ok) throw new Error("HTTP " + response.status);
        const base = await response.json();
        if (!base || !Array.isArray(base.layers) || !base.sources ||
            typeof base.sources !== "object" || Array.isArray(base.sources)) throw new Error("not a map style");
        const style = withBackground(base);
        await setStyleAndWait(map, style, signal);
        return style.layers.slice(2).map((layer) => layer.id);
      });
    } catch (e) {
      console.warn("OpenFreeMap style not available:", e);
      const notice = $("#basemap-msg");
      notice.textContent = "The OpenFreeMap background could not be loaded. The clusters are shown without it.";
      notice.hidden = false;
      const fallback = withBackground({ version: 8, sources: {}, layers: [] });
      await withStyleDeadline((signal) => setStyleAndWait(map, fallback, signal));
      return [];
    }
  }

  async function makeMap(meta, data) {
    const protocol = new pmtiles.Protocol();
    maplibregl.addProtocol("pmtiles", protocol.tile);

    const map = new maplibregl.Map({
      container: "map", hash: "map", center: [10, 20], zoom: 1.6, maxZoom: 19,
      attributionControl: false, dragRotate: false, pitchWithRotate: false,
    });
    map.touchZoomRotate.disableRotation();
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
    map.addControl(new maplibregl.ScaleControl(), "bottom-left");
    // Never collapsed: the credits must stay legible next to the imagery.
    map.addControl(new maplibregl.AttributionControl({ compact: false }), "bottom-right");
    const baseLayers = await loadBackground(map);

    const doi = safeUrl(meta.links.dataset || "");
    const licence = meta.release.licence === "ODbL-1.0" ? `<a href="${ODBL_URL}" target="_blank" rel="noopener">ODbL 1.0</a>` : esc(meta.release.licence || "");
    map.addSource("clusters", {
      type: "geojson", data: data.geojson, maxzoom: 12, buffer: 16, tolerance: 0,
      attribution: meta.synthetic ? "Clusters: synthetic test data" :
        `Clusters: ${doi ? `<a href="${esc(doi)}" target="_blank" rel="noopener">` : ""}${esc(meta.short_title)} ${esc(meta.version)}${doi ? "</a>" : ""} ` +
        `(${licence}); contains information from Open Buildings (VIDA, ODbL), © OpenStreetMap contributors, ` +
        "modified Copernicus Sentinel data 2023; more under About",
    });
    map.addSource("outlines", { type: "vector", url: "pmtiles://" + new URL("data/outlines.pmtiles", location.href).href });
    const mz = meta.outlines.minzoom;
    map.addLayer({ id: "outline-fill", type: "fill", source: "outlines", "source-layer": "clusters", minzoom: mz,
      paint: { "fill-color": "#ffd400", "fill-opacity": 0.12 } });
    map.addLayer({ id: "outline-line", type: "line", source: "outlines", "source-layer": "clusters", minzoom: mz,
      paint: { "line-color": "#3a3a3a", "line-width": ["interpolate", ["linear"], ["zoom"], 10, 0.4, 15, 1.4] } });
    map.addLayer({ id: "outline-sel", type: "line", source: "outlines", "source-layer": "clusters", minzoom: mz,
      filter: ["==", ["get", "i"], -1], paint: { "line-color": "#00e5ff", "line-width": 3 } });
    map.addLayer({ id: "pts", type: "circle", source: "clusters", paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 1, 1.1, 4, 1.7, 8, 3, 12, 5, 16, 7],
      "circle-opacity": 0.92,
      "circle-stroke-color": "rgba(0,0,0,0.5)",
      "circle-stroke-width": ["interpolate", ["linear"], ["zoom"], 5, 0, 8, 0.6],
    } });
    map.addLayer({ id: "pts-sel", type: "circle", source: "clusters", filter: ["==", ["id"], -1], paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 1, 6, 12, 10, 16, 13],
      "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#00e5ff", "circle-stroke-width": 3,
    } });
    map._baseLayers = baseLayers;
    return map;
  }

  // -- styling and filters ---------------------------------------------------------------------------

  function rampExpr(prop) {
    const stops = [];
    RAMP.forEach(([t, c]) => stops.push(Math.round(t * 10000), c));
    return ["case", ["<", ["get", prop], 0], NO_PRED, ["interpolate", ["linear"], ["get", prop], ...stops]];
  }
  function decisionExpr() {
    return ["case",
      ["<", ["get", "F"], 0], NO_PRED,
      ["all", ["==", ["get", "F"], 1], ["==", ["get", "P"], 1]], DECISION[0].color,
      ["==", ["get", "F"], 1], DECISION[1].color,
      ["==", ["get", "P"], 1], DECISION[2].color,
      DECISION[3].color];
  }
  function labelExpr() {
    const m = ["match", ["get", "L"]];
    Object.keys(LABEL_COLORS).forEach((k) => m.push(+k, LABEL_COLORS[k]));
    m.push(NO_PRED);
    return m;
  }

  function setupUI(map, meta, data) {
    const state = { mode: "farm", show: "all", split: "all", country: "all", basemap: "map", sel: -1 };
    const t = meta.thresholds;
    const thr = (v) => v.toFixed(6);
    const groups = meta.label_groups;

    data.split.dict.forEach((s, i) => $("#split").add(new Option(s, String(i))));
    meta.countries.forEach((c) => {
      const code = data.country.dict.indexOf(c.iso);
      $("#country").add(new Option(`${c.name} (${fmt(c.clusters)})`, String(code)));
    });

    // Initial state from the link.
    const hp = hashParams(INITIAL_HASH);
    if (MODES.includes(hp.color)) state.mode = hp.color;
    if (SHOWS.includes(hp.show)) state.show = hp.show;
    if (hp.split && data.split.dict.includes(hp.split)) state.split = String(data.split.dict.indexOf(hp.split));
    if (hp.country && data.country.dict.includes(hp.country)) state.country = String(data.country.dict.indexOf(hp.country));
    if (BASEMAPS.includes(hp.bg)) state.basemap = hp.bg;
    $("#mode").value = state.mode; $("#show").value = state.show; $("#split").value = state.split; $("#country").value = state.country;
    document.querySelectorAll("#basemap input").forEach((el) => { el.checked = el.value === state.basemap; });

    function matches(i) {
      const s = state.split === "all" ? -1 : +state.split, c = state.country === "all" ? -1 : +state.country;
      return (s < 0 || data.split.v[i] === s) && (c < 0 || data.country.v[i] === c) &&
        (state.show === "all" || (state.show === "farm" && data.F[i] === 1) || (state.show === "poultry" && data.P[i] === 1) ||
         (state.show === "labelled" && data.L[i] > 0) || (state.show === "nopred" && data.F[i] < 0)) &&
        (state.mode !== "label" || data.L[i] > 0);
    }
    function filterExpr() {
      const f = ["all"];
      if (state.split !== "all") f.push(["==", ["get", "s"], +state.split]);
      if (state.country !== "all") f.push(["==", ["get", "c"], +state.country]);
      if (state.show === "farm") f.push(["==", ["get", "F"], 1]);
      if (state.show === "poultry") f.push(["==", ["get", "P"], 1]);
      if (state.show === "labelled" || state.mode === "label") f.push([">", ["get", "L"], 0]);
      if (state.show === "nopred") f.push(["<", ["get", "F"], 0]);
      return f;
    }

    let totals = null;
    function count() {
      let shown = 0;
      const byDecision = { fp: 0, f: 0, p: 0, n: 0, x: 0 }, byLabel = {};
      for (let i = 0; i < data.n; i++) {
        if (!matches(i)) continue;
        shown++;
        const F = data.F[i], P = data.P[i];
        byDecision[F < 0 ? "x" : F === 1 && P === 1 ? "fp" : F === 1 ? "f" : P === 1 ? "p" : "n"]++;
        byLabel[data.L[i]] = (byLabel[data.L[i]] || 0) + 1;
      }
      return { shown, byDecision, byLabel };
    }

    function apply() {
      const color = state.mode === "farm" ? rampExpr("f") : state.mode === "poultry" ? rampExpr("p")
        : state.mode === "decision" ? decisionExpr() : labelExpr();
      const sortKey = state.mode === "farm" ? ["get", "f"] : state.mode === "poultry" ? ["get", "p"]
        : state.mode === "decision" ? ["+", ["*", ["get", "F"], 2], ["get", "P"]] : ["get", "L"];
      map.setPaintProperty("pts", "circle-color", color);
      map.setLayoutProperty("pts", "circle-sort-key", sortKey);
      const f = filterExpr();
      ["pts", "outline-fill", "outline-line"].forEach((l) => map.setFilter(l, f));
      totals = count();
      renderLegend();
      setHashParams({ color: state.mode === "farm" ? null : state.mode, show: state.show === "all" ? null : state.show,
        split: state.split === "all" ? null : data.split.dict[+state.split],
        country: state.country === "all" ? null : data.country.dict[+state.country],
        bg: state.basemap === "map" ? null : state.basemap });
      if (state.sel >= 0) renderDetails(state.sel);
    }

    function renderLegend() {
      const { shown, byDecision, byLabel } = totals;
      let h = "";
      if (state.mode === "farm" || state.mode === "poultry") {
        const name = state.mode === "farm" ? "Farm" : "Poultry";
        const tv = state.mode === "farm" ? t.farm : t.poultry;
        const flag = state.mode === "farm" ? "is_farm" : "is_poultry";
        const grad = RAMP.map(([s, c]) => `${c} ${s * 100}%`).join(", ");
        h += `<div><strong>${name} probability</strong></div>` +
          `<div class="ramp" style="background: linear-gradient(to right, ${grad})"><span class="tick" style="left: ${tv * 100}%" title="threshold"></span></div>` +
          `<div class="scale"><span>0</span><span>1</span></div>` +
          `<div class="threshold"><span>threshold ${thr(tv)} (rounded)</span></div>` +
          `<div class="item"><span class="dot" style="background:${NO_PRED}"></span>No prediction (no usable model-input image)<span class="n">${fmt(byDecision.x)}</span></div>` +
          `<p class="hint">${fmt(name === "Farm" ? byDecision.fp + byDecision.f : byDecision.fp + byDecision.p)} of the matching clusters reach ` +
          `the threshold (<code>${flag}</code> = true). ${esc(name === "Farm" ? CANDIDATE : TWO_TASKS)}</p>`;
      } else if (state.mode === "decision") {
        h += `<div><strong>Model decision</strong> (Farm ≥ ${thr(t.farm)}, Poultry ≥ ${thr(t.poultry)}; thresholds rounded to 6 decimals)</div>`;
        DECISION.forEach((c) => {
          h += `<div class="item"><span class="dot" style="background:${c.color}"></span>${c.label}<span class="n">${fmt(byDecision[c.key])}</span></div>`;
        });
        h += `<p class="hint">Decisions of the model, not labels. ${esc(TWO_TASKS)} ${esc(CANDIDATE)}</p>`;
      } else {
        h += "<div><strong>Final label</strong></div>";
        groups.forEach((g) => {
          h += `<div class="item"><span class="dot" style="background:${LABEL_COLORS[g.code] || NO_PRED}"></span>${esc(g.name)}<span class="n">${fmt(byLabel[g.code] || 0)}</span></div>`;
        });
        h += '<p class="hint">Unlabelled clusters are hidden in this view.</p>';
      }
      $("#legend").innerHTML = h;
      positionThreshold();
      renderCount();
    }
    function positionThreshold() {
      const caption = $("#legend .threshold span");
      if (!caption || !caption.offsetWidth) return;
      const ramp = $("#legend .ramp").getBoundingClientRect();
      const tick = $("#legend .tick").getBoundingClientRect();
      const width = caption.getBoundingClientRect().width;
      const left = tick.left + tick.width / 2 - ramp.left - width / 2;
      caption.style.left = Math.max(0, Math.min(left, ramp.width - width)) + "px";
    }
    if (window.ResizeObserver) new ResizeObserver(positionThreshold).observe($("#legend"));
    function renderCount() {
      $("#count").textContent = `${fmt(totals.shown)} of ${fmt(data.n)} clusters match the filters (on and off screen).` +
        (map.getZoom() < meta.outlines.minzoom ? ` Zoom in to ${meta.outlines.minzoom} or more to see the building outlines.` : "");
    }

    // -- selection and details --

    function row(label, value, col) {
      const desc = (meta.columns.find((c) => c.Column === "`" + col + "`") || {}).Description;
      return `<tr><td${desc ? ` title="${esc(desc)}"` : ""}>${esc(label)}</td><td>${value}</td></tr>`;
    }
    function value(col, i) {
      const c = data.cols[col];
      if (!c) return null;
      if (c.kind === "category") return c.values[i] < 0 ? null : c.dict[c.values[i]];
      if (c.kind === "boolean") return c.values[i] < 0 ? null : c.values[i] === 1;
      return c.values[i] < 0 ? null : c.values[i] / data.scale;
    }
    function prob(col, i, threshold, decided) {
      const v = value(col, i);
      if (v == null) return "–";
      const shown = v.toFixed(6);
      const close = threshold != null && !decided && shown === thr(threshold) ? " (just below the threshold)" : "";
      return shown + close;
    }
    function renderDetails(i) {
      const id = data.id(i);
      const lon = data.x[i] / data.coordScale, lat = data.y[i] / data.coordScale;
      const cIso = data.country.dict[data.country.v[i]];
      const cName = (meta.countries.find((c) => c.iso === cIso) || {}).name || cIso;
      const hasPred = data.F[i] >= 0;
      const yesNo = (b) => (b ? '<span class="yes">yes</span>' : "no");
      const smod = value("SMOD_L2", i);
      let h = `<h2>${esc(id)}</h2><div class="hint">${esc(cName)} · ${lat.toFixed(6)}, ${lon.toFixed(6)}</div>`;
      if (!matches(i)) h += '<p class="note">This cluster is hidden by the current filters.</p>';
      h += "<h3>Model</h3><table>";
      if (!hasPred) {
        h += '<tr><td colspan="2">No prediction: no usable satellite image was available as model input for this cluster.</td></tr>';
      } else {
        h += row(`Reaches the Farm threshold ${thr(t.farm)} (is_farm)`, yesNo(data.F[i] === 1), "is_farm");
        h += row(`Reaches the Poultry threshold ${thr(t.poultry)} (is_poultry)`, yesNo(data.P[i] === 1), "is_poultry");
        h += row("Farm probability", prob("farm_probability", i, t.farm, data.F[i] === 1), "farm_probability");
        h += row("Poultry probability", prob("poultry_probability", i, t.poultry, data.P[i] === 1), "poultry_probability");
        h += row("Pigs probability", prob("pigs_probability", i), "pigs_probability");
        h += row("Cattle probability", prob("cattle_probability", i), "cattle_probability");
        h += row("NotFarm probability", prob("notfarm_probability", i), "notfarm_probability");
      }
      h += "</table><h3>Labels</h3><table>";
      const lab = (col, name) => { const v = value(col, i); return row(name, v == null ? "–" : esc(v), col); };
      h += lab("final_label", "Final label") + lab("visual_label", "Visual label") + lab("standardized_label", "Standardized label") +
        lab("original_label_source", "Label source");
      const rs = value("random_sample", i);
      h += row("Random sample", rs == null ? "–" : rs ? "yes" : "no", "random_sample");
      h += "</table><h3>Study design</h3><table>";
      h += lab("split", "Split") + lab("country_status", "Country status");
      h += row("Settlement class (GHSL)", smod == null ? "–" : esc(`${smod}${SMOD[smod] ? " – " + SMOD[smod] : ""}`), "SMOD_L2");
      // Any further release columns, so that a later release with new columns is shown in full.
      const shownCols = new Set(["country", "farm_probability", "poultry_probability", "pigs_probability", "cattle_probability",
        "notfarm_probability", "is_farm", "is_poultry", "final_label", "visual_label", "standardized_label", "original_label_source",
        "random_sample", "split", "country_status", "SMOD_L2"]);
      Object.keys(data.cols).filter((c) => !shownCols.has(c)).forEach((c) => {
        const v = value(c, i);
        h += row(c, v == null ? "–" : esc(typeof v === "number" ? v.toFixed(6) : v), c);
      });
      h += "</table>";
      const gm = `https://www.google.com/maps/@?api=1&map_action=map&center=${lat},${lon}&zoom=18&basemap=satellite`;
      const osm = `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=17/${lat}/${lon}`;
      h += `<div class="links">${link(gm, "Satellite view (Google Maps)")}${link(osm, "OpenStreetMap")}` +
        '<button type="button" id="copy-link">Copy link to this view</button></div>' +
        '<p class="hint">Probabilities to 6 decimals; the yes/no decisions are the dataset\'s own columns. ' +
        "The dataset holds the exact values.</p>";
      $("#details-body").innerHTML = h;
      $("#details").hidden = false;
      placeDetails();
      $("#copy-link").onclick = () => {
        const url = location.href;
        (navigator.clipboard ? navigator.clipboard.writeText(url) : Promise.reject()).then(
          () => { $("#copy-link").textContent = "Link copied"; },
          () => { $("#copy-link").replaceWith(Object.assign(document.createElement("input"), { value: url, readOnly: true, className: "copy" })); });
      };
    }
    function placeDetails() {
      const el = $("#details");
      if (isPhone()) {
        const ctrl = document.querySelector(".maplibregl-ctrl-bottom-right");
        el.style.bottom = (ctrl ? ctrl.offsetHeight : 0) + "px";
      } else {
        el.style.bottom = "";
      }
    }
    function keepSelectionVisible(coords) {
      const mapBounds = map.getContainer().getBoundingClientRect();
      const panel = $("#panel").getBoundingClientRect();
      const details = $("#details").getBoundingClientRect();
      const margin = 16;
      const [lon, lat] = coords;
      const wrapped = lon + 360 * Math.round((map.getCenter().lng - lon) / 360);
      const point = map.project([wrapped, lat]);
      const clamp = (v, min, max) => Math.max(min, Math.min(v, max));
      let x = clamp(point.x, margin, mapBounds.width - margin);
      let y = clamp(point.y, margin, mapBounds.height - margin);
      if (isPhone()) {
        const top = panel.bottom - mapBounds.top;
        const bottom = details.top - mapBounds.top;
        y = bottom - top < 2 * margin ? (top + bottom) / 2 : clamp(y, top + margin, bottom - margin);
      } else {
        if (y + mapBounds.top < panel.bottom + margin && x + mapBounds.left < panel.right + margin) {
          x = panel.right - mapBounds.left + margin;
        }
        if (y + mapBounds.top < details.bottom + margin && x + mapBounds.left > details.left - margin) {
          x = details.left - mapBounds.left - margin;
        }
      }
      if (x !== point.x || y !== point.y) map.panBy([point.x - x, point.y - y], { duration: 0 });
    }
    function select(i, fly) {
      state.sel = i;
      map.setFilter("pts-sel", ["==", ["id"], i]);
      map.setFilter("outline-sel", ["==", ["get", "i"], i]);
      setHashParams({ cluster: i >= 0 ? data.id(i) : null });
      if (i < 0) { $("#details").hidden = true; return; }
      if (isPhone() && !$("#panel").classList.contains("collapsed")) $("#panel-toggle").click();
      renderDetails(i);
      const coords = data.geojson.features[i].geometry.coordinates;
      if (fly) {
        const r = $("#details").getBoundingClientRect();
        const panel = $("#panel").getBoundingClientRect();
        const offset = isPhone() ? [0, (panel.bottom + r.top - window.innerHeight) / 2]
          : [(panel.right + r.left - window.innerWidth) / 2, 0];
        map.flyTo({ center: coords, zoom: Math.max(map.getZoom(), 15), speed: 1.6, offset });
      } else {
        keepSelectionVisible(coords);
      }
    }
    function findIndex(id) {
      if (!data.byId) { data.byId = new Map(); for (let i = 0; i < data.n; i++) data.byId.set(data.id(i), i); }
      return data.byId.has(id) ? data.byId.get(id) : -1;
    }

    map.on("click", (e) => {
      const r = 6;
      const box = [[e.point.x - r, e.point.y - r], [e.point.x + r, e.point.y + r]];
      const hits = map.queryRenderedFeatures(box, { layers: ["pts"] });
      if (hits.length) {
        let best = hits[0], bd = Infinity;
        hits.forEach((h) => { const p = map.project(h.geometry.coordinates); const dd = (p.x - e.point.x) ** 2 + (p.y - e.point.y) ** 2; if (dd < bd) { bd = dd; best = h; } });
        return select(best.id, false);
      }
      const polys = map.getZoom() >= meta.outlines.minzoom ? map.queryRenderedFeatures(e.point, { layers: ["outline-fill"] }) : [];
      if (polys.length) return select(polys[0].properties.i, false);
      select(-1);
    });
    map.on("mouseenter", "pts", () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", "pts", () => { map.getCanvas().style.cursor = ""; });
    map.on("zoomend", () => renderCount());
    function repositionDetails() {
      if (state.sel < 0) return;
      placeDetails();
      if (!map.isMoving()) keepSelectionVisible(data.geojson.features[state.sel].geometry.coordinates);
    }
    window.addEventListener("resize", repositionDetails);
    // The credits fill in (and change with the background) after the map starts: keep the phone sheet above them.
    const ctrlBox = document.querySelector(".maplibregl-ctrl-bottom-right");
    if (ctrlBox && window.ResizeObserver) new ResizeObserver(repositionDetails).observe(ctrlBox);

    // -- controls --
    $("#mode").onchange = (e) => { state.mode = e.target.value; apply(); };
    $("#show").onchange = (e) => { state.show = e.target.value; apply(); };
    $("#split").onchange = (e) => { state.split = e.target.value; apply(); };
    function fitCountry() {
      const c = meta.countries.find((cc) => cc.iso === data.country.dict[+state.country]);
      if (c) map.fitBounds([[c.bbox[0], c.bbox[1]], [c.bbox[2], c.bbox[3]]], { padding: 40, maxZoom: 12 });
    }
    $("#country").onchange = (e) => { state.country = e.target.value; apply(); if (state.country !== "all") fitCountry(); };
    $("#search").onsubmit = (e) => {
      e.preventDefault();
      const q = $("#search-id").value.trim();
      const i = findIndex(normaliseId(q));
      $("#search-msg").textContent = i < 0 ? `No cluster ${q} in this release.` : "";
      if (i >= 0) select(i, true);
    };
    $("#details-close").onclick = () => select(-1);
    document.querySelectorAll("#basemap input").forEach((el) => { el.onchange = () => { setBasemap(el.value); apply(); }; });
    function setBasemap(which) {
      state.basemap = which;
      map._baseLayers.forEach((id) => map.getLayer(id) && map.setLayoutProperty(id, "visibility", which === "map" ? "visible" : "none"));
      map.setLayoutProperty("eox", "visibility", which === "eox" ? "visible" : "none");
      map.setPaintProperty("outline-line", "line-color", which === "eox" ? "#ffffff" : "#3a3a3a");
    }
    $("#panel-toggle").onclick = () => {
      const p = $("#panel"); const collapsed = p.classList.toggle("collapsed");
      $("#controls").hidden = collapsed;
      $("#panel-toggle").textContent = collapsed ? "Show controls" : "Hide controls";
      $("#panel-toggle").setAttribute("aria-expanded", String(!collapsed));
    };
    if (isPhone()) $("#panel-toggle").click();

    setBasemap(state.basemap);
    apply();
    const m = INITIAL_HASH.match(/(?:^#|&)cluster=([A-Za-z0-9_]+)/);
    const hasView = /(?:^#|&)map=/.test(INITIAL_HASH);
    if (m) {
      const i = findIndex(normaliseId(m[1]));
      if (i >= 0) select(i, !hasView);
      else { $("#search-msg").textContent = `No cluster ${m[1]} in this release.`; setHashParams({ cluster: null }); }
    } else if (!hasView && state.country !== "all") {
      fitCountry();
    }
  }

  // -- about -----------------------------------------------------------------------------------------

  function setupAbout(meta) {
    const dlg = $("#about");
    $("#about-open").onclick = () => { renderAbout(meta); dlg.showModal(); $("#about-close").focus(); };
    $("#about-close").onclick = () => dlg.close();
    dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });   // a click on the backdrop
    dlg.addEventListener("close", () => $("#about-open").focus());
  }

  function renderAbout(meta) {
    if ($("#about-body").dataset.done) return;
    const c = meta.counts, t = meta.thresholds, L = meta.links;
    let h = `<h2 id="about-title">${esc(meta.title)}</h2>`;
    if (meta.synthetic) h += '<p class="yes">Synthetic test data, made up to test the hosting: these are not real clusters.</p>';
    else if (meta.practice) h += '<p class="yes">Practice build from a test release: not for publication.</p>';
    h += md(meta.intro || "");
    h += "<h3>How to read the map</h3><ul>" +
      `<li>Each dot is one cluster of large, elongated buildings (${fmt(c.clusters)} in ${c.countries} countries), drawn at a point inside one of its buildings. From zoom ${meta.outlines.minzoom} the buildings' outlines are drawn as well.</li>` +
      `<li>The colours show the final model's probabilities, its decisions at the paper's thresholds (Farm ${t.farm.toFixed(6)}, Poultry ${t.poultry.toFixed(6)}; the columns <code>is_farm</code> and <code>is_poultry</code>), or the clusters' labels. ` +
      `${fmt(c.is_farm)} clusters reach the Farm threshold and ${fmt(c.is_poultry)} the Poultry threshold. ${esc(TWO_TASKS)}</li>` +
      `<li>The model's decisions are not labels. ${esc(CANDIDATE)}</li>` +
      `<li>${fmt(c.without_prediction)} clusters have no prediction because no usable satellite image was available as model input; they are grey. The background imagery of this map is a different product.</li>` +
      "<li>Click a cluster for all its values. The page address keeps the view, the filters and the selected cluster, so it can be shared. " +
      `To cite a cluster, use a link that starts with <code>…/${esc(meta.version)}/</code>, which always shows this release.</li></ul>`;
    h += "<h3>Citation and data</h3><ul>" + meta.citation.map((x) => `<li>${mdInline(x)}</li>`).join("") + "</ul>";
    h += "<p>" + [L.dataset && `Dataset: ${link(L.dataset)}`, L.code && `Code: ${link(L.code)}`, L.map_code && `Code of this map: ${link(L.map_code)}`, L.paper && `Paper: ${link(L.paper)}`]
      .filter(Boolean).join(" · ") + "</p>";
    h += `<p class="hint">Release ${esc(meta.release.name)} (built ${esc(meta.release.built)}, code ${esc(meta.release.code_revision || "–")}); ` +
      `model run ${esc(meta.model.run || "")}. This map version ${esc(meta.version)} was built ${esc(meta.built)}. ` +
      'Its files: <a href="data/clusters.json">clusters.json</a>, <a href="data/outlines.pmtiles">outlines.pmtiles</a>, ' +
      '<a href="data/README.txt">README.txt</a> (licence and attribution of the files), <a href="meta.json">meta.json</a>, ' +
      '<a href="SHA256SUMS">SHA256SUMS</a>.</p>';
    if (meta.limitations) h += "<h3>Known limitations</h3>" + md(meta.limitations);
    if (meta.splits_text) h += "<h3>Countries, splits and evaluation datasets</h3>" + md(meta.splits_text);
    h += "<h3>Columns</h3><table><tr><th>Column</th><th>Description</th></tr>" +
      meta.columns.map((col) => `<tr><td>${mdInline(col.Column || "")}</td><td>${mdInline(col.Description || "")}</td></tr>`).join("") + "</table>" +
      `<p class="hint">The outlines are drawn from the release's polygons, simplified for the map.</p>`;
    h += "<h3>Licence and attribution</h3>" + md(meta.licence_line) + md(meta.attribution);
    h += `<p>Background maps: ${link("https://openfreemap.org", "OpenFreeMap")} © OpenMapTiles, data © OpenStreetMap contributors; ` +
      EOX_ATTR + ". The satellite view links open Google Maps.</p>";
    h += "<h3>Label sources</h3>" + md(meta.sources_text || "") + "<table><tr><th>Source</th><th>Clusters</th><th>Attribution</th></tr>" +
      meta.sources.map((s) => `<tr><td>${esc(s.Source)}</td><td>${esc(s.Clusters)}</td><td>${mdInline(s.Attribution || "")}</td></tr>`).join("") + "</table>";
    h += "<h3>Label definitions</h3><table><tr><th>Label</th><th>Meaning</th></tr>" +
      meta.labels.map((s) => `<tr><td>${mdInline(s.Label)}</td><td>${esc(s.Meaning)}</td></tr>`).join("") + "</table>";
    $("#about-body").innerHTML = h;
    $("#about-body").dataset.done = "1";
  }

  main().catch((e) => {
    console.error(e);
    const ds = safeUrl(statusEl.dataset.datasetUrl) || safeUrl(META?.links?.dataset);
    say("The map could not be loaded: " + esc(e.message) + (ds ? `. The dataset itself: ${link(ds)}` : ""), true);
  });
})();
