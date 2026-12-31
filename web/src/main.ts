import type { Map as MLMap } from "maplibre-gl";
import { api, type Alert, type FC, type Health, type HindcastReport, type SiteDetail, type SiteProps, type SlopeProps } from "./api";
import { lineChart, type Point } from "./chart";
import { fmtDate, fmtSpan, fmtTime, getLang, kindLabel, levelLabel, num, setLang, t, type Lang } from "./i18n";
import { closePopup, createMap, fitTo, LEVEL_COLOR, onReady, setBasemap, setData, setLabels, setVisible, showPopup } from "./map";
import "./style.css";

type Mode = "live" | "hindcast" | "admin";

interface State {
  mode: Mode;
  sites: FC<SiteProps> | null;
  alerts: Alert[];
  selected: string | null;
  hindcast: HindcastReport | null;
  hcList: { name: string; aoi_name: string; event_time: string | null }[];
  hcName: string | null;
  hcIndex: number; // index into hindcast timeline dates
  showEvents: boolean;
  showSlopes: boolean;
  slopes: FC<SlopeProps> | null;
  query: string;
  hcDates: number[];
  playing: number | null;
  health: Health | "unreachable" | null;
  sendResult: { ok: boolean; text: string } | null;
  base: "osm" | "s2";
}

const S: State = { mode: "live", sites: null, alerts: [], selected: null, hindcast: null, hcList: [], hcName: null,
  showEvents: true, showSlopes: false, slopes: null, query: "", hcIndex: 0, hcDates: [], playing: null, health: null, sendResult: null, base: "osm" };
let map: MLMap;
const REFRESH_MS = 5 * 60_000;

// Every change of view takes a new number. An answer that arrives for an older view is dropped, so that a slow
// link cannot put the August replay under the Live tab or one site's charts on another site's page.
let view = 0;

const $ = <T extends HTMLElement = HTMLElement>(sel: string, root: ParentNode = document) => root.querySelector(sel) as T;
const esc = (s: string | null | undefined) =>
  (s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
const nm = (en: string, ne: string) => (getLang() === "ne" ? ne || en : en || ne);

function levelBadge(level: string): string {
  const icon = level === "high" ? "▲" : level === "medium" ? "◆" : level === "low" ? "●" : "○";
  return `<span class="badge lv-${esc(level)}" style="--lv:${LEVEL_COLOR[level] ?? LEVEL_COLOR.unknown}">${icon} ${esc(levelLabel(level))}</span>`;
}

// ------------------------------------------------------------------------------------------
// shell
// ------------------------------------------------------------------------------------------
function shell(): void {
  $("#app").innerHTML = `
  <header class="top">
    <div class="brand">
      <svg viewBox="0 0 64 64" aria-hidden="true"><path d="M6 50 L24 20 L32 33 L41 16 L58 50 Z" fill="currentColor"/><circle cx="50" cy="12" r="5" fill="#f5a524"/></svg>
      <div><h1 data-i18n="title"></h1><p data-i18n="subtitle"></p></div>
    </div>
    <nav class="modes" role="tablist">
      <button role="tab" aria-controls="panel" data-mode="live" data-i18n="live"></button>
      <button role="tab" aria-controls="panel" data-mode="hindcast" data-i18n="hindcast"></button>
      <button role="tab" aria-controls="panel" data-mode="admin" data-i18n="admin"></button>
    </nav>
    <div class="tools">
      <button class="ghost" id="basemap"></button>
      <button class="ghost" id="lang" lang="ne"></button>
    </div>
  </header>
  <main class="body">
    <div class="mapwrap">
      <div id="map" class="map" role="region" aria-label="map"></div>
      <details class="legend" id="legend" ${window.innerWidth > 820 ? "open" : ""}></details>
    </div>
    <aside class="panel" id="panel" role="tabpanel"></aside>
  </main>
  <footer class="foot"><span data-i18n="disclaimer"></span> · <strong data-i18n="emergency"></strong></footer>`;
  document.querySelectorAll<HTMLButtonElement>("[data-mode]").forEach((b) =>
    b.addEventListener("click", () => setMode(b.dataset.mode as Mode)));
  $("#lang").addEventListener("click", () => {
    setLang(getLang() === "ne" ? "en" : "ne");
    translate();
    render();
  });
  $("#basemap").addEventListener("click", () => {
    S.base = S.base === "osm" ? "s2" : "osm";
    setBasemap(map, S.base);
    $("#basemap").textContent = S.base === "osm" ? t("satellite") : t("map");
  });
  translate();
}

function renderLegend(): void {
  const lv = (l: string) => `<li><span class="sw dot" style="--c:${LEVEL_COLOR[l]}"></span>${levelBadge(l)}</li>`;
  const el = $("#legend");
  const open = el.hasAttribute("open");
  el.innerHTML = `<summary>${t("legend")}</summary>
    <ul>${["high", "medium", "low", "unknown"].map(lv).join("")}
      <li><span class="sw line"></span>${t("flowPath")}</li>
      <li><span class="sw ring"></span>${t("exposedPlace")}</li>
      <li><span class="sw bull"></span>${t("eventSource")}</li>
      <li><label><input type="checkbox" id="tg-events" ${S.showEvents ? "checked" : ""}> <span class="sw dot" style="--c:#7a4fd0"></span>${t("radarChange")}</label></li>
      ${S.slopes ? `<li><label><input type="checkbox" id="tg-slopes" ${S.showSlopes ? "checked" : ""}> <span class="sw dot" style="--c:#0b7285"></span>${t("slopeMotion")}</label></li>` : ""}
    </ul>`;
  if (!open) el.removeAttribute("open");
  $<HTMLInputElement>("#tg-events").addEventListener("change", (e) => {
    S.showEvents = (e.target as HTMLInputElement).checked;
    showEvents();
  });
  document.querySelector<HTMLInputElement>("#tg-slopes")?.addEventListener("change", (e) => {
    S.showSlopes = (e.target as HTMLInputElement).checked;
    showSlopes();
  });
}

function showEvents(): void {
  setVisible(map, "events-dot", S.showEvents);
  setVisible(map, "events-fill", S.showEvents);
}

/** Only large, confident changes are drawn: hundreds of small ones appear in every monsoon. */
const worthDrawing = (kind: string, km2: number, confidence: number): boolean =>
  kind === "mass_movement" && km2 >= 0.25 && confidence >= 0.7;

type SlopeAt = SlopeProps & { threshold: number | null; change_threshold: number | null };

function showSlopes(): void {
  const on = S.showSlopes && S.mode === "live";
  setVisible(map, "slopes-fill", on);
  setVisible(map, "slopes-alarm", on);
}

async function loadSlopes(): Promise<void> {
  const all = await Promise.all((await api.aois()).map((a) => api.slopes(a.id).catch(() => null)));
  const features = all.flatMap((fc) => (fc ? fc.features.map((f) => ({ ...f, properties: { ...f.properties, threshold: fc.properties.threshold ?? null, change_threshold: fc.properties.change_threshold ?? null } })) : []));
  if (S.mode !== "live") return;
  S.slopes = features.length ? { type: "FeatureCollection", features } : null;
  setData(map, "slopes", { type: "FeatureCollection", features } as unknown as GeoJSON.FeatureCollection);
  renderLegend();
  showSlopes();
}

function slopePopup(at: { lng: number; lat: number }, p: SlopeAt): void {
  const n = (v: number | null | undefined, d = 1): string => (v === null || v === undefined ? "–" : v.toFixed(d));
  showPopup(map, at, t(p.slip_alarm ? "slopeAlarm" : p.change_alarm ? "slopeChanged" : "slopeQuiet"), [
    [t("slopeSlip"), `${n(p.slip_m)} ± ${n(p.slip_se_m)} m`],
    [t("slopeScore"), `${n(p.score)} / ${n(p.threshold)}`],
    [t("slopeChangeScore"), `${n(p.change_score)} / ${n(p.change_threshold)}`],
    [t("lastLook"), p.last_look ? fmtDate(Date.parse(p.last_look)) : "–"],
  ], t("slopeNote"));
}

function translate(): void {
  renderLegend();
  document.querySelectorAll<HTMLElement>("[data-i18n]").forEach((e) => (e.textContent = t(e.dataset.i18n as "title")));
  $("#lang").textContent = getLang() === "ne" ? "English" : "नेपाली";
  $("#basemap").textContent = S.base === "osm" ? t("satellite") : t("map");
  document.querySelectorAll<HTMLButtonElement>("[data-mode]").forEach((b) =>
    b.setAttribute("aria-selected", String(b.dataset.mode === S.mode)));
}

function setMode(m: Mode): void {
  if (S.playing) stopPlay();
  S.mode = m;
  closePopup();
  showSlopes();
  S.selected = null;
  location.hash = m === "live" ? "" : m;
  translate();
  clearSelection();
  void load();
}

// ------------------------------------------------------------------------------------------
// data loading
// ------------------------------------------------------------------------------------------
async function load(): Promise<void> {
  const my = ++view;
  const panel = $("#panel");
  panel.innerHTML = `<div class="loading">…</div>`;
  try {
    if (S.mode === "live") {
      await fetchLive(my);
      if (my !== view) return;
      setData(map, "event-point", { type: "FeatureCollection", features: [] });
      loadSlopes().catch(() => undefined);
      if (S.sites?.features.length) fitTo(map, S.sites.features.map((f) => f.geometry), 10);
    } else if (S.mode === "hindcast") {
      await loadHindcastList(my);
      return;
    } else {
      renderAdmin();
      return;
    }
  } catch (e) {
    if (my === view) showError(panel, e, () => void load());
    return;
  }
  render();
}

async function fetchLive(my: number): Promise<void> {
  const [sites, alerts, health] = await Promise.all([api.sites(), api.alerts(true),
    api.health().catch(() => "unreachable" as const)]);
  if (my !== view) return;
  S.sites = sites;
  S.alerts = alerts;
  S.health = health;
  showSites(sites);
  api.events().then((ev) => {
    if (S.mode !== "live") return;
    const features = ev.features.filter((f) => worthDrawing(f.properties.kind, f.properties.area_m2 / 1e6, f.properties.confidence));
    setData(map, "events", { type: "FeatureCollection", features } as unknown as GeoJSON.FeatureCollection);
    showEvents();
  }).catch(() => undefined);
}

/** New alerts must appear on a page that is simply left open. */
async function refreshLive(): Promise<void> {
  if (S.mode !== "live" || document.hidden) return;
  const my = view;
  try {
    await fetchLive(my);
  } catch {
    if (my === view) S.health = "unreachable";
  }
  if (my !== view) return;
  document.querySelector("#banner")?.replaceWith(banner());
  const list = document.querySelector<HTMLElement>("#alertlist");
  if (list) fillAlerts(list);
  if (!S.selected && document.activeElement?.id !== "q") renderLive();
}

/** Says when monitoring last worked. An empty list from a dead system looks exactly like a quiet day. */
function banner(): HTMLElement {
  const el = document.createElement("p");
  el.id = "banner";
  el.setAttribute("role", "status");
  const h = S.health;
  if (h === "unreachable") {
    el.className = "banner bad";
    el.textContent = t("noServer");
  } else if (h) {
    const last = `${t("lastCheck")}: ${h.monitoring.last_finished ? fmtTime(h.monitoring.last_finished) : t("never")}`;
    el.className = h.monitoring.stale ? "banner bad" : "banner";
    const dead = Object.entries(h.monitoring.areas ?? {}).filter(([, a]) => a.stale).map(([name]) => name);
    el.textContent = h.monitoring.stale ? `${t("notRunning")} ${last}${dead.length ? ` (${dead.join(", ")})` : ""}.` : `${last}.`;
  }
  return el;
}

function showError(panel: HTMLElement, e: unknown, retry: () => void, close?: () => void): void {
  panel.innerHTML = `<p class="error"><b>${t("error")}.</b> ${e instanceof TypeError ? t("noServer") : esc(String(e instanceof Error ? e.message : e))}</p>
    <div class="actions"><button class="primary" id="retry">${t("retry")}</button>${close ? `<button class="ghost" id="back">${t("close")}</button>` : ""}</div>`;
  $("#retry").addEventListener("click", retry);
  if (close) $("#back").addEventListener("click", close);
}

function showSites(fc: FC<SiteProps>): void {
  // markers only for sites that are not tiny lakes, to keep the map readable
  const feats = fc.features.map((f) => {
    const marker = f.properties.kind === "slope" || f.properties.kind === "landslide" || f.properties.kind === "barrier_lake";
    return { ...f, properties: { ...f.properties, _marker: marker } };
  });
  const centroids = feats.map((f) => ({ type: "Feature" as const, geometry: { type: "Point" as const, coordinates: [f.properties.lon, f.properties.lat] }, properties: f.properties }));
  setData(map, "sites", { type: "FeatureCollection", features: [...feats, ...centroids] as GeoJSON.Feature[] });
}

function render(): void {
  if (S.mode === "live") return S.selected ? void renderSite(S.selected) : renderLive();
  if (S.mode === "hindcast") return renderHindcast();
  return renderAdmin();
}

// ------------------------------------------------------------------------------------------
// live view
// ------------------------------------------------------------------------------------------
function renderLive(): void {
  const panel = $("#panel");
  const feats = S.sites?.features ?? [];
  const rank: Record<string, number> = { high: 0, medium: 1, low: 2, unknown: 3 };
  const top = [...feats].sort((a, b) => (rank[a.properties.level] ?? 4) - (rank[b.properties.level] ?? 4)
    || (b.properties.score ?? 0) - (a.properties.score ?? 0)).slice(0, 40);
  const counts = { high: 0, medium: 0, low: 0, unknown: 0 } as Record<string, number>;
  feats.forEach((f) => (counts[f.properties.level] = (counts[f.properties.level] ?? 0) + 1));
  panel.innerHTML = `
    <p id="banner"></p>
    <section class="tiles">
      ${(["high", "medium", "low"] as const).map((l) => `<div class="tile">${levelBadge(l)}<b>${num(counts[l])}</b></div>`).join("")}
    </section>
    <p class="note">${t("lowNote")}</p>
    <section>
      <h2>${t("activeAlerts")}</h2>
      <div id="alertlist" aria-live="polite"></div>
    </section>
    <section>
      <h2>${t("sites")} <span class="muted">(${num(feats.length)})</span></h2>
      <input id="q" class="search" type="search" placeholder="${t("searchSites")}" aria-label="${t("searchSites")}" value="${esc(S.query)}">
      <ul class="sitelist" id="sitelist"></ul>
    </section>
    <details class="about"><summary>${t("about")}</summary><p>${t("aboutText")}</p></details>`;
  $("#banner").replaceWith(banner());
  fillAlerts($("#alertlist"));
  const list = $("#sitelist");
  const draw = () => {
    const q = S.query.trim().toLowerCase();
    const shown = q ? [...feats].filter((f) => `${f.properties.name} ${f.properties.name_ne} ${f.properties.code}`
      .toLowerCase().includes(q)).slice(0, 60) : top;
    list.innerHTML = shown.length ? shown.map((f) => siteRow(f.properties)).join("") : `<li class="muted">${t("noMatch")}</li>`;
    list.querySelectorAll<HTMLElement>("[data-site]").forEach((e) => e.addEventListener("click", () => selectSite(e.dataset.site!)));
  };
  draw();
  $<HTMLInputElement>("#q").addEventListener("input", (e) => {
    S.query = (e.target as HTMLInputElement).value;
    draw();
  });
}

function fillAlerts(list: HTMLElement): void {
  list.innerHTML = S.alerts.length ? S.alerts.map(alertCard).join("") : `<p class="muted">${t("noAlerts")}</p>`;
  list.querySelectorAll<HTMLElement>("[data-site]").forEach((e) => e.addEventListener("click", () => selectSite(e.dataset.site!)));
}

function siteRow(p: SiteProps): string {
  return `<li><button class="row" data-site="${esc(p.code)}">${levelBadge(p.level)}
    <span class="grow"><b>${esc(nm(p.name, p.name_ne))}</b><small>${esc(kindLabel(p.kind))} · ${esc(p.code)}</small></span>
    <span class="muted">${p.score !== null ? num(p.score * 100) : "–"}</span></button></li>`;
}

function alertCard(a: Alert): string {
  const ne = getLang() === "ne";
  return `<article class="alert lv-${esc(a.level)}" style="--lv:${LEVEL_COLOR[a.level]}">
    <header>${levelBadge(a.level)}<time>${t("evidence")} ${fmtTime(a.issued_at)}</time></header>
    <h3>${esc(ne ? a.title_ne : a.title_en)}</h3>
    <details><summary>${esc(ne ? a.sms_ne : a.sms_en)}</summary><pre>${esc(ne ? a.body_ne : a.body_en)}</pre></details>
    <button class="link" data-site="${esc(a.site_code)}">${esc(nm(a.site_name, a.site_name_ne))} →</button>
  </article>`;
}

async function selectSite(code: string): Promise<void> {
  S.selected = code;
  closePopup();
  if (S.mode === "hindcast") return renderHindcastSite(code);
  await renderSite(code);
}

function clearSelection(): void {
  setData(map, "selected-path", { type: "FeatureCollection", features: [] });
  setData(map, "exposed", { type: "FeatureCollection", features: [] });
  setLabels(map, []);
}

function showPathAndExposure(path: GeoJSON.LineString | null, exposed: { name: string; name_ne: string; lon?: number; lat?: number; travel_time_min: number }[]): void {
  setData(map, "selected-path", path ? { type: "Feature", geometry: path, properties: {} } : { type: "FeatureCollection", features: [] });
  const places = exposed.filter((e) => e.lon !== undefined && (e.name || e.name_ne)).slice(0, 25);
  setData(map, "exposed", {
    type: "FeatureCollection",
    features: places.map((e) => ({ type: "Feature", geometry: { type: "Point", coordinates: [e.lon!, e.lat!] }, properties: {} })),
  });
  setLabels(map, places.slice(0, 12).map((e) => ({
    lon: e.lon!, lat: e.lat!, text: `${nm(e.name, e.name_ne)} · ${num(e.travel_time_min)} ${t("minutes")}` })));
}

function reasonsHtml(reasons: { text_en: string; text_ne: string }[]): string {
  if (!reasons.length) return `<p class="muted">—</p>`;
  return `<ul class="reasons">${reasons.map((r) => `<li>${esc(getLang() === "ne" ? r.text_ne : r.text_en)}</li>`).join("")}</ul>`;
}

function exposedHtml(ex: { kind: string; name: string; name_ne: string; travel_time_min: number; path_distance_km: number }[]): string {
  const named = ex.filter((e) => e.name || e.name_ne);
  if (!named.length) return `<p class="muted">—</p>`;
  const row = (e: (typeof named)[number]): string => `<tr><td><b>${esc(nm(e.name, e.name_ne))}</b><small>${esc(kindLabel(e.kind))}</small></td>
      <td>${num(e.travel_time_min)} ${t("minutes")}</td><td>${num(e.path_distance_km, 1)}</td></tr>`;
  const table = (list: typeof named, head: boolean): string => `<table class="tbl">${head
    ? `<thead><tr><th></th><th>${t("arrival")}</th><th>${t("km")}</th></tr></thead>` : ""}<tbody>${list.map(row).join("")}</tbody></table>`;
  return table(named.slice(0, 12), true) + (named.length > 12
    ? `<details><summary>+${num(named.length - 12)} ${t("more")}</summary>${table(named.slice(12), false)}</details>` : "");
}

async function renderSite(code: string): Promise<void> {
  const my = ++view;
  const panel = $("#panel");
  panel.innerHTML = `<div class="loading">…</div>`;
  const close = (): void => {
    view += 1;
    S.selected = null;
    clearSelection();
    renderLive();
    document.querySelector<HTMLElement>(`#sitelist [data-site="${CSS.escape(code)}"]`)?.focus();
  };
  let d: SiteDetail;
  try {
    d = await api.site(code);
  } catch (e) {
    if (my === view) showError(panel, e, () => void renderSite(code), close);
    return;
  }
  if (my !== view) return;
  showPathAndExposure(d.flow_path, d.exposed);
  fitTo(map, [d.geometry, d.flow_path ? { type: "LineString", coordinates: d.flow_path.coordinates.slice(0, 400) } : null], 12);
  const r = d.risk;
  panel.innerHTML = `
    <button class="ghost back" id="back">← ${t("close")}</button>
    <h2>${esc(nm(d.name, d.name_ne))}</h2>
    <p class="meta">${levelBadge(d.level)} ${esc(kindLabel(d.kind))} · ${esc(d.code)}
      ${d.elevation_m ? ` · ${t("elevation")} ${num(d.elevation_m)} ${getLang() === "ne" ? "मि." : "m"}` : ""}</p>
    <p id="banner"></p>
    ${r ? `<p class="muted">${t("assessed")}: ${fmtTime(r.assessed_at)} · ${t("risk")} ${num(r.score * 100)}/${num(100)}</p>` : ""}
    ${r?.potentially_dangerous_only && r.level !== "low" ? `<p class="note">${t("potentiallyDangerous")}</p>` : ""}
    <h3>${t("why")}</h3>${reasonsHtml(r?.reasons ?? [])}
    <div id="charts"></div>
    <h3>${t("downstream")}</h3>${exposedHtml(d.exposed)}
    ${d.alerts.length ? `<h3>${t("alerts")}</h3><ul class="plain">${d.alerts.map((a) => `<li>${levelBadge(a.level)} ${fmtTime(a.issued_at)} — ${esc(getLang() === "ne" ? a.title_ne : a.title_en)}</li>`).join("")}</ul>` : ""}`;
  $("#banner").replaceWith(banner());
  $("#back").addEventListener("click", close);
  $("#back").focus();
  const [obs, ras] = await Promise.all([api.observations(code).catch(() => []), api.assessments(code).catch(() => [])]);
  if (my !== view) return;
  const charts = $("#charts");
  drawSiteCharts(charts, d.kind, obs, ras.map((a) => ({ t: Date.parse(a.at), v: a.score * 100, label: levelLabel(a.level) })), null);
}

function drawSiteCharts(root: HTMLElement, kind: string, obs: { at: string; kind: string; sensor: string; quality: number; values: Record<string, number> }[],
                        risk: Point[], eventTime: number | null): void {
  root.innerHTML = "";
  const fmtT = fmtDate;
  const add = () => root.appendChild(document.createElement("div"));
  if (kind === "glacier" || kind === "slope") {
    // aggregate pairs ending at the same time (several baselines / orbits) into one weighted point
    const byT = new Map<number, { v: number; w: number }>();
    for (const o of obs) {
      if (o.kind !== "velocity" || o.values.v_down_median === undefined) continue;
      const tt = Date.parse(o.at);
      const se = o.values.v_down_se || 0.05;
      const w = 1 / (se * se);
      const cur = byT.get(tt) ?? { v: 0, w: 0 };
      cur.v += o.values.v_down_median * w;
      cur.w += w;
      byT.set(tt, cur);
    }
    const pts = [...byT.entries()].map(([tt, a]) => ({ t: tt, v: a.v / a.w, se: 1 / Math.sqrt(a.w) }));
    lineChart(add(), pts, { title: t("velocity"), unit: "m/d", zeroLine: true, eventTime, eventLabel: t("event"), tableLabel: t("dataTable"),
      fmt: (v) => num(v, 2), fmtTick: (v) => num(v, 3), fmtT });
    const ins = obs.filter((o) => o.kind === "insar_los" && o.values.v_los_m_day !== undefined)
      .map((o) => ({ t: Date.parse(o.at), v: o.values.v_los_m_day * 30000, se: (o.values.v_los_se ?? 0) * 30000 }));
    if (ins.length) {
      lineChart(add(), ins, { title: t("insarVelocity"), unit: "mm", zeroLine: true, eventTime, eventLabel: t("event"), tableLabel: t("dataTable"),
        fmt: (v) => num(v, 0), fmtT });
    }
  }
  if (kind === "glacial_lake" || kind === "barrier_lake") {
    // same trust rule as the risk model: radar areas far below the known outline are artefacts
    const pts = obs.filter((o) => o.kind === "lake_area" && o.quality >= 0.8 && o.values.area_m2 !== undefined
      && !(o.sensor === "S1" && o.values.reference_area_m2 && o.values.area_m2 < 0.5 * o.values.reference_area_m2))
      .map((o) => ({ t: Date.parse(o.at), v: o.values.area_m2 / 1e6, label: o.sensor }));
    lineChart(add(), pts, { title: t("lakeArea"), eventTime, eventLabel: t("event"), tableLabel: t("dataTable"), fmt: (v) => num(v, 3), fmtT });
  }
  if (risk.length) lineChart(add(), risk, { title: t("riskHistory"), eventTime, eventLabel: t("event"), tableLabel: t("dataTable"), fmt: (v) => num(v), fmtTick: (v) => num(v, 1), fmtT, step: true });
}

// ------------------------------------------------------------------------------------------
// hindcast view
// ------------------------------------------------------------------------------------------
async function loadHindcastList(my: number): Promise<void> {
  const panel = $("#panel");
  const list = await api.hindcasts();
  if (my !== view) return;
  if (!list.length) {
    panel.innerHTML = `<p class="muted">${t("noHindcasts")}</p>`;
    return;
  }
  S.hcList = list;
  // prefer an explicitly requested report, then the newest one that replays a real event
  const want = new URLSearchParams(location.hash.split("?")[1] ?? "").get("name")
    ?? [...list].reverse().find((h) => h.event_time)?.name ?? list[list.length - 1].name;
  await openHindcast(list.find((h) => h.name === want)?.name ?? list[0].name, my);
}

async function openHindcast(name: string, my: number): Promise<void> {
  const r = await api.hindcast(name);
  if (my !== view) return;
  S.hindcast = r;
  S.hcName = name;
  const dates = new Set<number>();
  r.sites.forEach((s) => s.timeline.forEach((e) => dates.add(Date.parse(e.at))));
  if (r.event_time) dates.add(Date.parse(r.event_time));
  S.hcDates = [...dates].sort((a, b) => a - b);
  const ev = r.event_time ? Date.parse(r.event_time) : null;
  S.hcIndex = ev ? Math.max(0, S.hcDates.findIndex((d) => d >= ev) - 1) : S.hcDates.length - 1;
  if (r.event_lonlat) {
    setData(map, "event-point", { type: "Feature", geometry: { type: "Point", coordinates: r.event_lonlat }, properties: {} });
  }
  showEvents();
  const [w, s, e, n] = r.aoi.bbox;
  onReady(map, () => map.fitBounds([[w, s], [e, n]], { padding: 30, duration: 500 }));
  renderHindcast();
}

function hindcastSitesAt(time: number): FC<SiteProps> {
  const r = S.hindcast!;
  return {
    type: "FeatureCollection",
    // a site found later must not appear before it was found
    features: r.sites.filter((s) => s.timeline.some((e) => Date.parse(e.at) <= time)).map((s) => {
      let cur = { level: "unknown", score: null as number | null, at: null as string | null };
      for (const e of s.timeline) if (Date.parse(e.at) <= time) cur = { level: e.level, score: e.score, at: e.at };
      return { type: "Feature" as const, geometry: s.geometry, properties: {
        code: s.code, kind: s.kind, name: s.name, name_ne: s.name_ne, lon: s.lon, lat: s.lat, elevation_m: s.elevation_m,
        level: cur.level, score: cur.score, assessed_at: cur.at } };
    }),
  };
}

/** Everything that stays the same during the replay. The slider is never rebuilt, so it keeps focus and drag. */
function renderHindcast(): void {
  const r = S.hindcast;
  const panel = $("#panel");
  if (!r) return;
  const ev = r.event_time ? Date.parse(r.event_time) : null;
  const sm = r.summary;
  const firstAfter = ev ? r.alerts.map((a) => Date.parse(a.available_at)).filter((x) => x > ev).sort((a, b) => a - b)[0] : undefined;
  const elsewhere = sm?.pre_event_alerts_elsewhere_by_level;
  panel.innerHTML = `
    ${S.hcList.length > 1 ? `<label class="picker">${t("selectHindcast")}
      <select id="hcpick">${S.hcList.map((h) => `<option value="${esc(h.name)}" ${h.name === S.hcName ? "selected" : ""}>${esc(h.name)}${h.event_time ? " ★" : ""}</option>`).join("")}</select></label>` : ""}
    <h2>${esc(getLang() === "ne" ? r.aoi.name_ne || r.aoi.name : r.aoi.name)}</h2>
    ${ev ? `<p class="meta"><b>${t("event")}:</b> ${fmtTime(r.event_time)}</p>` : ""}
    <div class="timeline">
      <button id="play" class="primary"></button>
      <input id="slider" type="range" min="0" max="${S.hcDates.length - 1}" value="${S.hcIndex}" aria-label="${t("hindcast")}">
      <output id="when" aria-live="polite"></output>
    </div>
    <section class="tiles" id="hctiles"></section>
    ${sm && ev && elsewhere ? `<section class="evaluation"><h3>${t("evaluation")}</h3><ul class="plain">
      <li>${sm.warned_before_event ? `✔ <b>${t("warnedYes")}</b>: ${levelBadge(sm.first_warning_level ?? "medium")} ${num(sm.first_warning_lead_time_h ?? 0, 1)} ${t("hoursBefore")}` : `✖ ${t("warnedNo")}`}</li>
      <li>${t("otherAlerts")}: <b>${num(sm.pre_event_alerts_elsewhere)}</b> (${levelBadge("high")} ${num(elsewhere.high)} · ${levelBadge("medium")} ${num(elsewhere.medium)})${elsewhere.high ? `. ${t("autoSent")}.` : ""}</li>
      ${(sm.post_event_detections ?? []).map((d) => `<li>${t("detectedAfter")} (${d.sensor === "S1" ? "Sentinel-1" : "Sentinel-2"}): ${num(d.hours)} ${t("hoursAfter")}. ${t("earlierPasses")}: ${num(d.earlier_passes_with_detection)}/${num(d.earlier_passes)}</li>`).join("")}
      ${firstAfter ? `<li>${t("firstAlertAfter")}: ${fmtSpan((firstAfter - ev) / 3.6e6)}</li>` : ""}
    </ul></section>` : ""}
    <div id="hcbody"></div>`;
  document.querySelector<HTMLSelectElement>("#hcpick")?.addEventListener("change", (e) => {
    if (S.playing) stopPlay();
    const my = ++view;
    openHindcast((e.target as HTMLSelectElement).value, my).catch((err) => {
      if (my === view) showError(panel, err, () => void load());
    });
  });
  const slider = $<HTMLInputElement>("#slider");
  slider.addEventListener("input", () => {
    if (S.playing) stopPlay();
    S.hcIndex = Number(slider.value);
    renderMoment();
  });
  $("#play").addEventListener("click", () => (S.playing ? stopPlay() : startPlay()));
  renderMoment();
}

/** The part of the replay that depends on the selected time. */
function renderMoment(): void {
  const r = S.hindcast;
  const body = document.querySelector<HTMLElement>("#hcbody");
  if (!r || !body) return;
  const now = S.hcDates[S.hcIndex] ?? Date.now();
  const ev = r.event_time ? Date.parse(r.event_time) : null;
  const fc = hindcastSitesAt(now);
  showSites(fc);
  // detections as they would have appeared up to the selected time; near the source also the small ones
  setData(map, "events", {
    type: "FeatureCollection",
    features: r.change_events.filter((e) => Date.parse(e.at) <= now && (worthDrawing(e.kind, e.area_km2, e.confidence)
      || (ev !== null && Date.parse(e.at) > ev && e.kind === "mass_movement" && e.confidence >= 0.7 && (e.distance_to_event_km ?? 99) <= 5)))
      .map((e) => ({ type: "Feature" as const, geometry: { type: "Point" as const, coordinates: [e.lon, e.lat] },
        properties: { at: e.at, area: e.area_km2 } })),
  });
  const counts: Record<string, number> = {};
  fc.features.forEach((f) => (counts[f.properties.level] = (counts[f.properties.level] ?? 0) + 1));
  const issued = r.alerts.filter((a) => Date.parse(a.available_at) <= now);
  const before = ev ? r.alerts.filter((a) => a.kind === "alert" && Date.parse(a.available_at) < ev) : [];  // updates and all-clears are not new alerts
  const focus = r.focus_sites.map((c) => fc.features.find((f) => f.properties.code === c)?.properties).filter((p) => p !== undefined);
  const lead = (a: HindcastReport["alerts"][number]): string => {
    if (a.lead_time_h === null) return "";
    if (a.lead_time_h < 0) return `${fmtSpan(-a.lead_time_h)} ${t("afterEvent")}`;
    const km = r.sites.find((x) => x.code === a.site)?.distance_to_event_km ?? null;
    const warning = km !== null && km <= 2 && a.lead_time_h <= 720;  // the same rule as in the report
    return `${fmtSpan(a.lead_time_h)} ${t("beforeEvent")}${warning || a.kind === "all_clear" ? "" : `, ${t("elsewhere")}`}`;
  };
  $<HTMLInputElement>("#slider").value = String(S.hcIndex);
  $("#play").textContent = S.playing ? t("pause") : t("play");
  $("#when").innerHTML = `${fmtTime(new Date(now).toISOString())}${ev ? ` <span class="${now < ev ? "pre" : "post"}">${now < ev ? t("beforeEvent") : t("afterEvent")}</span>` : ""}`;
  $("#hctiles").innerHTML = (["high", "medium", "low"] as const).map((l) => `<div class="tile">${levelBadge(l)}<b>${num(counts[l] ?? 0)}</b></div>`).join("");
  body.innerHTML = `
    <p class="muted">${num(r.scenes.S1)} Sentinel-1 · ${num(r.scenes.S2)} Sentinel-2${ev ? ` · ${t("alerts")} ${t("beforeEvent")}: ${num(before.length)}` : ""}</p>
    <section><h2>${t("alerts")}</h2>
      ${issued.length ? issued.slice(-12).reverse().map((a) => `<article class="alert" style="--lv:${LEVEL_COLOR[a.level]}">
        <header>${levelBadge(a.level)}<time>${fmtTime(a.available_at)}</time></header>
        <h3>${esc(getLang() === "ne" ? a.title_ne : a.title_en)}</h3>
        ${a.lead_time_h !== null ? `<p class="muted">${lead(a)}</p>` : ""}
        <details><summary>…</summary><pre>${esc(getLang() === "ne" ? a.body_ne : a.body_en)}</pre></details>
        <button class="link" data-site="${esc(a.site)}">${esc(a.site)} →</button></article>`).join("") : `<p class="muted">${t("noAlerts")}</p>`}
    </section>
    ${focus.length ? `<section><h2>${t("sites")} – ${t("event")}</h2><p class="note">${t("lowNote")}</p><ul class="sitelist">${focus.map(siteRow).join("")}</ul></section>` : ""}`;
  body.querySelectorAll<HTMLElement>("[data-site]").forEach((e) => e.addEventListener("click", () => selectSite(e.dataset.site!)));
}

function startPlay(): void {
  if (S.hcIndex >= S.hcDates.length - 1) S.hcIndex = 0;
  S.playing = window.setInterval(() => {
    if (S.hcIndex >= S.hcDates.length - 1) return stopPlay();
    S.hcIndex += 1;
    renderMoment();
  }, 350);
  renderMoment();
}

function stopPlay(): void {
  if (S.playing) window.clearInterval(S.playing);
  S.playing = null;
  if (S.mode === "hindcast") renderMoment();
}

function renderHindcastSite(code: string): void {
  const r = S.hindcast!;
  const s = r.sites.find((x) => x.code === code);
  if (!s) return;
  if (S.playing) stopPlay();
  const panel = $("#panel");
  const ev = r.event_time ? Date.parse(r.event_time) : null;
  showPathAndExposure(s.flow_path, []);
  fitTo(map, [s.geometry], 12);
  panel.innerHTML = `
    <button class="ghost back" id="back">← ${t("close")}</button>
    <h2>${esc(nm(s.name, s.name_ne))}</h2>
    <p class="meta">${esc(kindLabel(s.kind))} · ${esc(s.code)}${s.distance_to_event_km !== null ? ` · ${num(s.distance_to_event_km, 1)} ${t("km")}` : ""}</p>
    ${s.max_pre_event ? `<h3>${t("why")} (${t("beforeEvent")})</h3><p>${levelBadge(s.max_pre_event.level)} ${fmtTime(s.max_pre_event.at)}</p>${reasonsHtml(s.max_pre_event.reasons)}` : ""}
    <div id="charts"></div>
    <h3>${t("downstream")}</h3>${exposedHtml(s.exposure_top)}`;
  $("#back").addEventListener("click", () => {
    S.selected = null;
    clearSelection();
    renderHindcast();
  });
  drawSiteCharts($("#charts"), s.kind, s.observations, s.timeline.map((e) => ({ t: Date.parse(e.at), v: e.score * 100, label: levelLabel(e.level) })), ev);
}

// ------------------------------------------------------------------------------------------
// admin view
// ------------------------------------------------------------------------------------------
function getKey(): string {
  try {
    return sessionStorage.getItem("himsat.key") ?? "";
  } catch {
    return "";
  }
}

function renderAdmin(): void {
  const panel = $("#panel");
  panel.innerHTML = `
    <h2>${t("admin")}</h2>
    <form id="keyform" class="form"><label>${t("apiKey")}<input id="key" type="password" autocomplete="off" value="${esc(getKey())}"></label>
      <label>${t("officer")}<input id="officer" autocomplete="name"></label><button class="primary">OK</button></form>
    <div id="adm"></div>`;
  $("#keyform").addEventListener("submit", (e) => {
    e.preventDefault();
    try {
      sessionStorage.setItem("himsat.key", $<HTMLInputElement>("#key").value.trim());
    } catch {
      /* ignore */
    }
    void loadAdmin();
  });
  if (getKey()) void loadAdmin();
}

function ranOut(a: { kind: string; expires_at: string | null }): boolean {
  return a.kind !== "all_clear" && a.expires_at !== null && Date.parse(a.expires_at) < Date.now();
}

async function loadAdmin(): Promise<void> {
  const key = getKey();
  const box = $("#adm");
  try {
    const [queue, subs, runs, aois] = await Promise.all([api.admin.queue(key), api.admin.subscribers(key),
      api.admin.runs(key), api.aois()]);
    box.innerHTML = `
      ${S.sendResult ? `<p class="banner ${S.sendResult.ok ? "" : "bad"}" role="status">${esc(S.sendResult.text)}</p>` : ""}
      <section><h3>${t("reviewQueue")} (${num(queue.length)})</h3>
        ${queue.map((a) => `<article class="alert" style="--lv:${LEVEL_COLOR[a.level]}">
          <header>${levelBadge(a.level)}<time>${fmtTime(a.issued_at)}</time><small>${esc(a.generator)}</small></header>
          ${ranOut(a) ? `<p class="banner bad">${t("ranOut")}</p>` : ""}
          <h3>${esc(a.title_ne)}</h3><h4>${esc(a.title_en)}</h4>
          <details><summary>SMS</summary><pre>${esc(a.sms_ne)}\n\n${esc(a.sms_en)}</pre></details>
          <details><summary>…</summary><pre>${esc(a.body_ne)}\n\n${esc(a.body_en)}</pre></details>
          <div class="actions"><button class="primary" data-approve="${a.id}" data-old="${ranOut(a) ? 1 : ""}">${t("approve")}</button>
          <button class="ghost" data-cancel="${a.id}">${t("cancel")}</button></div></article>`).join("") || `<p class="muted">—</p>`}
      </section>
      <section><h3>${t("subscribers")} (${num(subs.length)})</h3>
        <table class="tbl"><tbody>${subs.map((s) => `<tr><td><b>${esc(String(s.name))}</b><small>${esc(String(s.org_type))} · ${esc(String(s.language))}</small></td><td>${esc((s.channels as string[]).join(", "))}</td><td>${esc(String(s.min_level))}</td></tr>`).join("")}</tbody></table>
        <details><summary>${t("addSubscriber")}</summary>
          <form id="subform" class="form">
            <label>${t("fName")}<input name="name" required></label>
            <label>${t("fOrg")}<select name="org_type"><option>municipality</option><option>drr_authority</option><option>hydropower</option><option>police</option><option>community</option><option>other</option></select></label>
            <label>${t("fLang")}<select name="language"><option value="ne">नेपाली</option><option value="en">English</option><option value="both">नेपाली + English</option></select></label>
            <label>${t("fPhone")}<input name="phone" type="tel" placeholder="+977…"></label>
            <label>${t("fEmail")}<input name="email" type="email"></label>
            <label>${t("fHook")}<input name="webhook_url" type="url" placeholder="https://…"></label>
            <label>${t("fLevel")}<select name="min_level"><option value="medium">${t("medium")}</option><option value="high">${t("high")}</option></select></label>
            <button class="primary">${t("save")}</button></form></details>
      </section>
      <section><h3>${t("runs")}</h3>
        <form id="runform" class="form row-form"><select id="runaoi" aria-label="${t("runs")}">${aois.map((a) => `<option value="${esc(a.id)}">${esc(nm(a.name, a.name_ne))}</option>`).join("")}</select>
        <button class="primary">${t("runNow")}</button></form>
        <table class="tbl"><tbody>${runs.slice(0, 8).map((r) => `<tr><td>${esc(String(r.aoi))}</td><td>${esc(String(r.status))}</td><td>${fmtTime(String(r.started_at))}</td></tr>`).join("")}</tbody></table></section>`;
    const officer = () => $<HTMLInputElement>("#officer").value.trim();
    $("#runform").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = (e.target as HTMLFormElement).querySelector("button")!;
      btn.disabled = true;
      await api.admin.run(key, $<HTMLSelectElement>("#runaoi").value).catch((err) => alert(String(err)));
      setTimeout(() => void loadAdmin(), 1500);
    });
    box.querySelectorAll<HTMLButtonElement>("[data-approve]").forEach((b) => b.addEventListener("click", async () => {
      if (!officer()) return alert(t("officer"));
      if (!confirm(t(b.dataset.old ? "approveOld" : "approveSure"))) return;
      b.disabled = true;
      try {
        const r = await api.admin.approve(key, Number(b.dataset.approve), officer(), Boolean(b.dataset.old));
        const parts = `${num(r.sent ?? 0)} ${t("sentOk")}, ${num(r.failed ?? 0)} ${t("sentFailed")}, ${num(r.skipped ?? 0)} ${t("sentSkipped")}, ${num(r.unsure ?? 0)} ${t("sentUnsure")}`;
        S.sendResult = { ok: (r.sent ?? 0) > 0 && !r.failed && !r.unsure, text: r.sent ? parts : `${t("sentNobody")} (${parts})` };
      } catch (e) {
        S.sendResult = { ok: false, text: String(e) };
      }
      void loadAdmin();
    }));
    box.querySelectorAll<HTMLButtonElement>("[data-cancel]").forEach((b) => b.addEventListener("click", async () => {
      if (!officer()) return alert(t("officer"));
      await api.admin.cancel(key, Number(b.dataset.cancel), officer()).catch((e) => alert(String(e)));
      void loadAdmin();
    }));
    $("#subform").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target as HTMLFormElement);
      const body: Record<string, unknown> = Object.fromEntries([...fd.entries()].filter(([, v]) => v !== ""));
      body.channels = [body.phone && "sms", body.email && "email", body.webhook_url && "webhook"].filter(Boolean);
      try {
        await api.admin.addSubscriber(key, body);
      } catch (err) {
        return alert(String(err)); // the form keeps what was typed
      }
      void loadAdmin();
    });
  } catch (e) {
    box.innerHTML = `<p class="error">${esc(String(e))}</p>`;
  }
}

// ------------------------------------------------------------------------------------------
async function main(): Promise<void> {
  setLang(getLang() as Lang);
  shell();
  map = createMap($("#map"));
  map.on("click", "site-fill", (e) => e.features?.[0] && selectSite(e.features[0].properties.code));
  map.on("click", "site-dot", (e) => e.features?.[0] && selectSite(e.features[0].properties.code));
  map.on("click", "slopes-fill", (e) => {
    const above = map.queryRenderedFeatures(e.point, { layers: ["site-fill", "site-dot"] });
    if (e.features?.[0] && !above.length) slopePopup(e.lngLat, e.features[0].properties as SlopeAt);
  });
  const h = location.hash.replace("#", "");
  const site = h.startsWith("site=") ? h.slice(5) : null;
  S.mode = h.startsWith("hindcast") ? "hindcast" : h === "admin" ? "admin" : "live";
  translate();
  window.setInterval(() => void refreshLive(), REFRESH_MS);
  document.addEventListener("visibilitychange", () => void refreshLive());
  await load();
  if (site) void selectSite(site);
}

void main();
