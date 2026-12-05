import { useEffect, useMemo, useState } from "react";

/* Everything the two views share: the data, the scenario (kept in localStorage so the operator's screen and the
   traveler's phone on the same machine follow each other), and the crowd of every station under that scenario. */

/* Numbers and dates follow the chosen language (i18n.js calls setLocale on every render of a view). */
let LOC = "fr-FR";
export const setLocale = (lang) => { LOC = lang === "en" ? "en-GB" : "fr-FR"; };
export const n = (v) => (v == null || !Number.isFinite(v) ? "–" : new Intl.NumberFormat(LOC).format(Math.round(v)));
export const pct = (v) => `${v >= 0 ? "+" : "−"}${Math.abs(Math.round(v * 100))}${LOC === "fr-FR" ? " %" : "%"}`;
export const times = (v) => `${(v ?? 1).toLocaleString(LOC, { maximumFractionDigits: 1 })}×`;
export const dayName = (iso, opt = { weekday: "long", day: "numeric", month: "long" }) => {
  const s = new Date(iso + "T12:00:00").toLocaleDateString(LOC, opt);
  return LOC === "fr-FR" ? s.replace(/(^|\s)1 /, "$11er ") : s;
};
export const metres = (a, b) => {
  const k = Math.PI / 180, x = (b.lon - a.lon) * k * Math.cos(((a.lat + b.lat) / 2) * k), y = (b.lat - a.lat) * k;
  return Math.sqrt(x * x + y * y) * 6371000;
};
export const NEAR = 1500;
const KEY = "misstram-scenario";

export function useData() {
  const [data, setData] = useState(null);
  useEffect(() => {
    Promise.all(["stations", "lines", "summary"].map((f) => fetch(`/data/${f}.json`).then((r) => r.json())))
      .then(([stations, lines, summary]) => setData({ stations, lines, summary }));
  }, []);
  return data;
}

export function useScenario(defaultDay) {
  const read = () => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch { return {}; } };
  const [sc, setSc] = useState(() => ({ day: defaultDay, venue: null, outage: null, weather: {}, ...read() }));
  useEffect(() => {
    const on = (e) => { if (e.key === KEY) setSc((s) => ({ ...s, ...read() })); };
    window.addEventListener("storage", on);
    return () => window.removeEventListener("storage", on);
  }, []);
  const set = (patch) => setSc((s) => { const next = { ...s, ...patch }; localStorage.setItem(KEY, JSON.stringify(next)); return next; });
  return [sc, set];
}

/* A Wednesday is compared with a normal Wednesday: the median of the same weekday over the last 8 weeks. */
export function usual(station, dates, date) {
  const dow = new Date(date + "T12:00:00").getDay();
  const same = station.history.filter((v, i) => v != null && new Date(dates[i] + "T12:00:00").getDay() === dow).sort((a, b) => a - b);
  return same.length ? same[Math.floor(same.length / 2)] : station.normal;
}

/* The crowd of every station under the scenario. Every factor is a ratio measured on the year of real data;
   a disrupted line moves its load to the other stations within 600 m and widens their range. */
export function useCrowd(data, sc) {
  return useMemo(() => {
    if (!data) return null;
    const { stations, summary } = data, day = sc.day ?? 0, date = summary.forecast_dates[day];
    /* The event: one of the big venues, or any station the operator names ("st:<id>"), with its kind. */
    let v = summary.venues.find((x) => x.id === sc.venue);
    if (!v && String(sc.venue || "").startsWith("st:")) {
      const at = stations.find((x) => String(x.id) === sc.venue.slice(3));
      if (at) v = { id: sc.venue, name: pretty(at.name), lat: at.lat, lon: at.lon };
    }
    if (v) v = { ...v, kind: sc.kind || KIND_OF[v.id] || "evenement" };
    const rows = new Map(), byName = new Map();
    for (const s of stations) {
      const u = usual(s, summary.history_dates, date);
      const near = v ? metres(s, v) <= NEAR : false;
      const boost = near && s.peak.days >= 3 ? s.peak.ratio : 1;
      const eff = (id) => (sc.weather?.[id] && s.effects?.[id] ? s.effects[id].ratio : 1);
      const k = boost * eff("pluie") * eff("chaleur") * eff("ferie");
      const down = !!sc.outage && s.lines.some((l) => l.short === sc.outage);
      const f = s.forecast;
      const r = { s, u, near, boost, down, extra: 0, widen: 1, base: f.q50[day], q10: f.q10[day] * k, q50: f.q50[day] * k, q90: f.q90[day] * k };
      rows.set(s.id, r);
      byName.set(s.name.toLowerCase(), r);
    }
    /* A station incident: closed, all its travellers move; reduced access, half of them. Same spread as a line cut. */
    const shut = sc.closed ? rows.get(sc.closed.id) || [...rows.values()].find((r) => String(r.s.id) === String(sc.closed.id)) : null;
    if (shut) { shut.down = true; shut.closed = sc.closed.kind || "fermee"; }
    if (sc.outage || shut) {
      const cut = [...rows.values()].filter((r) => r.down);
      for (const c of cut) {
        const lines = c.s.lines.filter((l) => l.short && l.short !== sc.outage).length;
        const moved = c.closed ? c.q50 * (c.closed === "fermee" ? 1 : 0.5) : c.q50 * (lines ? 0.35 : 0.6); // the share of the station's travellers who must go elsewhere
        const around = [...rows.values()].filter((r) => !r.down && metres(r.s, c.s) <= 600);
        const total = around.reduce((a, r) => a + r.s.normal, 0) || 1;
        for (const r of around) { r.extra += (moved * r.s.normal) / total; r.widen = 1.15; }
      }
      for (const r of rows.values()) if (r.extra) { r.q50 += r.extra; r.q10 += r.extra * 0.6; r.q90 = (r.q90 + r.extra) * r.widen; }
    }
    for (const r of rows.values()) r.ratio = r.q50 / r.u;
    return { date, day, venue: v, rows, byName };
  }, [data, sc]);
}

export const trusted = (r) => r.s.test.error / Math.max(r.s.normal, 1) <= 0.5 && r.ratio < 4;

export async function api(path, init) {
  const r = await fetch(path, { ...init, headers: { "Content-Type": "application/json", ...(init?.headers || {}) } });
  if (!r.ok) throw new Error(String(r.status));
  return r.json();
}

/* One way to write station names everywhere: "Gare De Lyon" becomes "Gare de Lyon", "Gare D'Austerlitz" becomes
   "Gare d'Austerlitz", and the accents the data dropped come back (Châtelet, Défense…). */
const PARTICULES = new Set(["de", "du", "des", "en", "sur", "sous", "et", "sans", "la", "le", "les"]);
const ELISIONS = new Set(["d", "l", "j", "qu", "n", "s", "m", "t"]);
const ACCENTS = { chatelet: "Châtelet", defense: "Défense", etoile: "Étoile", opera: "Opéra", republique: "République", odeon: "Odéon", elysees: "Élysées", gaite: "Gaîté" };
const majuscule = (m) => ACCENTS[m] || m.charAt(0).toUpperCase() + m.slice(1);
/* IDFM abbreviations written out, as a traveler reads them. */
const ABREGES = [[/\bStras\.\s*St-/gi, "Strasbourg-Saint-"], [/\bVal Sei\b/gi, "Val de Seine"], [/\bPte\b\.?/gi, "Porte"], [/\bPicq\.?(?=\s|$)/gi, "Picquet"], [/\bPref\.?(?=\s|$)/gi, "Préfecture"], [/\bSt\b\.?/gi, "Saint"], [/\bSte\b\.?/gi, "Sainte"]];
export function pretty(nom = "") {
  return pretty0(ABREGES.reduce((x, [re, to]) => x.replace(re, to), String(nom)));
}
function pretty0(nom = "") {
  return String(nom).trim().toLowerCase().split(/\s+/).map((mot, i) => {
    if (i > 0 && PARTICULES.has(mot)) return mot;
    return mot.split("-").map((seg, j) => {
      const m = seg.match(/['’]/);
      if (!m) return majuscule(seg);
      const a = seg.slice(0, m.index), reste = seg.slice(m.index + 1);
      return (ELISIONS.has(a) && (i > 0 || j > 0) ? a : majuscule(a)) + m[0] + majuscule(reste);
    }).join("-");
  }).join(" ");
}

/* Kinds of event the operator can declare. The effect is the same estimate whatever the kind (each station's own
   past peak days); the kind only names it. */
const KIND_OF = { bercy: "concert", lda: "concert", pdp: "match", sdf: "match" };
export const KINDS = [["concert", "Concert", "Concert"], ["match", "Match", "Match"], ["manif", "Manifestation", "Demonstration"], ["salon", "Salon", "Trade fair"], ["evenement", "Événement", "Event"]];
export const eventName = (v, lang) => { const k = KINDS.find(([id]) => id === v?.kind) || KINDS[4]; return lang === "en" ? k[2] : k[1]; };
