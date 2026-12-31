import maplibregl, { type GeoJSONSource, type Map as MLMap, type StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";

export const LEVEL_COLOR: Record<string, string> = {
  high: "#d03b3b", // status: critical
  medium: "#ec835a", // status: serious
  low: "#3b7dbd", // neutral on purpose: "low" means that nothing was seen, not that a place is safe
  unknown: "#898781",
};

const LEVEL_EXPR = ["match", ["get", "level"], "high", LEVEL_COLOR.high, "medium", LEVEL_COLOR.medium, "low",
  LEVEL_COLOR.low, LEVEL_COLOR.unknown] as unknown as maplibregl.ExpressionSpecification;

const STYLE: StyleSpecification = {
  version: 8,
  sources: {
    osm: {
      type: "raster",
      tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
      tileSize: 256,
      maxzoom: 19,
      attribution: "© OpenStreetMap contributors",
    },
    s2: {
      type: "raster",
      tiles: ["https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/{z}/{y}/{x}.jpg"],
      tileSize: 256,
      maxzoom: 15,
      attribution: 'Sentinel-2 cloudless – <a href="https://s2maps.eu">s2maps.eu</a> by EOX (Copernicus data 2016, CC BY 4.0)',
    },
  },
  layers: [
    { id: "bg", type: "background", paint: { "background-color": "#e9e7e1" } },
    { id: "osm", type: "raster", source: "osm" },
    { id: "s2", type: "raster", source: "s2", layout: { visibility: "none" } },
  ],
};

const EMPTY: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };

const ready = new WeakMap<MLMap, boolean>();

/** Run ``fn`` now if the map's sources exist, otherwise as soon as they do. */
export function onReady(map: MLMap, fn: () => void): void {
  if (ready.get(map)) fn();
  else map.once("himsat:ready" as "load", fn);
}

/** Create the map immediately; data can be pushed before it has finished loading. */
export function createMap(container: HTMLElement): MLMap {
  const map = new maplibregl.Map({
    container,
    style: STYLE,
    center: [85.45, 28.25],
    zoom: 9.3,
    attributionControl: { compact: true },
    cooperativeGestures: false,
  });
  map.addControl(new maplibregl.NavigationControl({ visualizePitch: false }), "top-left");
  // keep the canvas in step with its container (layout changes, panel resizes, orientation)
  new ResizeObserver(() => map.resize()).observe(container);
  map.on("moveend", declutter);
  map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
  {
    map.on("load", () => {
      map.addSource("sites", { type: "geojson", data: EMPTY });
      map.addSource("selected-path", { type: "geojson", data: EMPTY });
      map.addSource("exposed", { type: "geojson", data: EMPTY });
      map.addSource("events", { type: "geojson", data: EMPTY });
      map.addSource("slopes", { type: "geojson", data: EMPTY });
      map.addSource("event-point", { type: "geojson", data: EMPTY });

      // experimental slope motion: one hue, darker = closer to the alarm threshold; alarms are outlined
      map.addLayer({ id: "slopes-fill", type: "fill", source: "slopes", layout: { visibility: "none" },
        paint: { "fill-color": "#0b7285", "fill-opacity": ["interpolate", ["linear"], ["get", "level"], 0, 0, 0.3, 0.05, 1, 0.6] } });
      map.addLayer({ id: "slopes-alarm", type: "line", source: "slopes", filter: ["==", ["get", "alarm"], true],
        layout: { visibility: "none" }, paint: { "line-color": "#053b46", "line-width": 2.5 } });
      map.addLayer({ id: "events-fill", type: "fill", source: "events", filter: ["==", ["geometry-type"], "Polygon"],
        layout: { visibility: "none" }, paint: { "fill-color": "#7a4fd0", "fill-opacity": 0.35 } });
      map.addLayer({ id: "events-dot", type: "circle", source: "events", filter: ["==", ["geometry-type"], "Point"],
        layout: { visibility: "none" }, paint: { "circle-color": "#7a4fd0", "circle-radius": 5, "circle-opacity": 0.8,
          "circle-stroke-color": "#ffffff", "circle-stroke-width": 1 } });
      map.addLayer({ id: "site-fill", type: "fill", source: "sites", filter: ["==", ["geometry-type"], "Polygon"],
        paint: { "fill-color": LEVEL_EXPR, "fill-opacity": ["match", ["get", "level"], "high", 0.45, "medium", 0.35, 0.18] } });
      map.addLayer({ id: "site-line", type: "line", source: "sites",
        paint: { "line-color": LEVEL_EXPR, "line-width": ["match", ["get", "level"], "high", 2.5, "medium", 2, 1] } });
      map.addLayer({ id: "path", type: "line", source: "selected-path",
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": "#1b5fb3", "line-width": 3.5, "line-opacity": 0.85, "line-dasharray": [2, 1.2] } });
      // site markers at centroids so small sites are visible at any zoom
      map.addLayer({ id: "site-dot", type: "circle", source: "sites",
        // points only: a circle layer would otherwise draw one dot at every corner of an outline
        filter: ["all", ["==", ["geometry-type"], "Point"],
          ["any", ["==", ["get", "level"], "high"], ["==", ["get", "level"], "medium"], ["==", ["get", "_marker"], true]]],
        paint: { "circle-color": LEVEL_EXPR, "circle-radius": ["match", ["get", "level"], "high", 8, "medium", 6.5, 4.5],
          "circle-stroke-color": "#ffffff", "circle-stroke-width": 2 } });
      map.addLayer({ id: "exposed", type: "circle", source: "exposed",
        paint: { "circle-color": "#ffffff", "circle-radius": 5, "circle-stroke-color": "#1b5fb3", "circle-stroke-width": 2.5 } });
      // event source: a bullseye that reads on both basemaps
      map.addLayer({ id: "event-point-halo", type: "circle", source: "event-point",
        paint: { "circle-radius": 14, "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#ffffff", "circle-stroke-width": 5 } });
      map.addLayer({ id: "event-point", type: "circle", source: "event-point",
        paint: { "circle-radius": 14, "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#0b0b0b", "circle-stroke-width": 2.5 } });
      for (const id of ["site-fill", "site-dot", "slopes-fill"]) {
        map.on("mouseenter", id, () => (map.getCanvas().style.cursor = "pointer"));
        map.on("mouseleave", id, () => (map.getCanvas().style.cursor = ""));
      }
      ready.set(map, true);
      map.fire("himsat:ready");
    });
  }
  return map;
}

let labels: maplibregl.Marker[] = [];

/** Names beside places, drawn by the browser: map fonts lack Devanagari or break its vowel signs. */
export function setLabels(map: MLMap, places: { lon: number; lat: number; text: string }[]): void {
  labels.forEach((m) => m.remove());
  labels = places.map((p) => {
    const el = document.createElement("div");
    el.className = "maplabel";
    el.textContent = p.text;
    return new maplibregl.Marker({ element: el, anchor: "top", offset: [0, 7] }).setLngLat([p.lon, p.lat]).addTo(map);
  });
  declutter();
}

/** Where labels overlap, the earlier one (reached first by a flood) stays. Zooming in brings the others back. */
function declutter(): void {
  const kept: DOMRect[] = [];
  for (const m of labels) {
    const el = m.getElement();
    const r = el.getBoundingClientRect();
    const clash = kept.some((k) => r.left < k.right && r.right > k.left && r.top < k.bottom && r.bottom > k.top);
    el.style.visibility = clash ? "hidden" : "visible";
    if (!clash) kept.push(r);
  }
}

let popup: maplibregl.Popup | null = null;

export function closePopup(): void {
  popup?.remove();
  popup = null;
}

/** Small text box at a clicked place. Values are set as text, never as HTML. */
export function showPopup(map: MLMap, at: maplibregl.LngLatLike, title: string, rows: [string, string][], note: string): void {
  const el = document.createElement("div");
  el.className = "popup";
  const add = (tag: string, text: string, parent: HTMLElement = el): void => {
    const c = document.createElement(tag);
    c.textContent = text;
    parent.appendChild(c);
  };
  add("strong", title);
  const dl = document.createElement("dl");
  for (const [k, v] of rows) {
    add("dt", k, dl);
    add("dd", v, dl);
  }
  el.appendChild(dl);
  add("p", note);
  closePopup();
  popup = new maplibregl.Popup({ maxWidth: "280px" }).setLngLat(at).setDOMContent(el).addTo(map);
}

export function setData(map: MLMap, source: string, data: GeoJSON.FeatureCollection | GeoJSON.Feature): void {
  onReady(map, () => (map.getSource(source) as GeoJSONSource | undefined)?.setData(data));
}

export function setVisible(map: MLMap, layer: string, visible: boolean): void {
  onReady(map, () => map.setLayoutProperty(layer, "visibility", visible ? "visible" : "none"));
}

export function setBasemap(map: MLMap, which: "osm" | "s2"): void {
  setVisible(map, "osm", which === "osm");
  setVisible(map, "s2", which === "s2");
}

export function fitTo(map: MLMap, geoms: (GeoJSON.Geometry | null)[], maxZoom = 12): void {
  const b = new maplibregl.LngLatBounds();
  const add = (c: unknown): void => {
    if (Array.isArray(c) && typeof c[0] === "number") b.extend(c as [number, number]);
    else if (Array.isArray(c)) c.forEach(add);
  };
  for (const g of geoms) if (g && "coordinates" in g) add(g.coordinates);
  if (!b.isEmpty()) onReady(map, () => map.fitBounds(b, { padding: 60, maxZoom, duration: 600 }));
}
