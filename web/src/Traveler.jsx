import { useEffect, useMemo, useRef, useState } from "react";
import MissTram from "./MissTram.jsx";
import Tram, { Rame } from "./Tram.jsx";
import { Badge, Carreaux, Causes, Walk } from "./parts.jsx";
import { api, dayName, metres, pct, pretty, useCrowd, useData, useScenario } from "./data.js";
import { LangContext, LangSwitch, fromApi, useLangState, useT } from "./i18n.jsx";
import routeMock from "../mocks/route.json";

/* Venue exits: [from, to, venue name, scenario id]. Parc des Princes matches the team's mock (Porte d'Auteuil to Bastille). */
const PRESETS = [["Bercy", "Chatelet", "Accor Arena", "bercy"], ["Pte D'Auteuil", "Bastille", "Parc des Princes", "pdp"], ["Stade De France", "Gare Du Nord", "Stade de France", "sdf"]];
const RAIL = new Set(["METRO", "RER", "TRAMWAY", "TRAIN", "VAL"]);
const lineKey = (l) => `${l.mode}:${l.short}`;
/* Station names compared without case, accents, punctuation, and with "porte" read as "pte" (IDFM's spelling). */
const norm = (s) => String(s || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/\bporte\b/g, "pte").replace(/[^a-z0-9]+/g, " ").trim();

/* Ways from A to B with the lines each station is on: direct, or with one change where the detour is smallest.
   Used only while the agents' itinerary tool (Navitia through PRIM) does not answer; durations are then estimates. */
function candidates(stations, a, b) {
  const own = (s) => new Map(s.lines.filter((l) => l.short && l.short.length <= 4 && RAIL.has(l.mode)).map((l) => [lineKey(l), l])); // metro, RER, tram, Transilien; not regional TER
  const la = own(a), lb = own(b), out = [];
  const minutes = (km, changes) => Math.round(km * 2.2 + 4 + changes * 5);
  const km = metres(a, b) / 1000;
  for (const [k, l] of la) if (lb.has(k)) out.push({ legs: [{ line: l, from: a, to: b }], detour: km, changes: 0 });
  const best = new Map();
  for (const t of stations) {
    if (t.id === a.id || t.id === b.id) continue;
    const lt = own(t);
    for (const [k1, l1] of la) if (lt.has(k1)) for (const [k2, l2] of lb) if (k2 !== k1 && lt.has(k2)) {
      const detour = (metres(a, t) + metres(t, b)) / 1000, key = `${k1}>${k2}`;
      if (!best.has(key) || best.get(key).detour > detour) best.set(key, { legs: [{ line: l1, from: a, to: t }, { line: l2, from: t, to: b }], detour, changes: 1 });
    }
  }
  out.push(...[...best.values()].filter((c) => c.detour < km * 1.8 + 1.5).sort((x, y) => x.detour - y.detour));
  return out.slice(0, 4).map((c) => ({ ...c, minutes: minutes(c.detour, c.changes) }));
}

export default function Traveler() {
  const [lang, setLang] = useLangState();
  return <LangContext.Provider value={lang}><Phone lang={lang} setLang={setLang} /></LangContext.Provider>;
}

function Phone({ lang, setLang }) {
  const { t } = useT();
  const data = useData();
  const [sc] = useScenario(3);
  const crowd = useCrowd(data, sc);
  const [trip, setTrip] = useState({ from: "Bercy", to: "Chatelet" });
  const [when, setWhen] = useState({ mode: "partir", hhmm: "22:50" }); // "partir" (leave at) | "arriver" (arrive by)
  const [picking, setPicking] = useState(null); // "from" | "to"
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(0);
  const [followed, setFollowed] = useState(null);
  const [tracking, setTracking] = useState(false);
  const [notice, setNotice] = useState(null); // MissTram's alert while a route is followed
  const [log, setLog] = useState([]);
  const sceneKey = JSON.stringify([sc.venue, sc.outage, sc.weather?.pluie, sc.weather?.ferie]);
  const lastScene = useRef(sceneKey);
  const [apiRoute, setApiRoute] = useState(null);
  const [pref, setPref] = useState(null); // null until chosen: "calme" | "rapide"
  const [ask, setAsk] = useState("");
  const [tab, setTab] = useState("trajet");
  const [msgs, setMsgs] = useState([]); // {who, fr, en, best?}
  const [askedPref, setAskedPref] = useState(false);
  const [stubs, setStubs] = useState(true);
  useEffect(() => { api("/api/health").then((h) => setStubs(h?.stubs !== false)).catch(() => setStubs(true)); }, []);
  const [favs, setFavsState] = useState(readFavs);
  const [assign, setAssign] = useState(null); // "maison" | "travail" while the traveler picks that place
  const setFavs = (f) => { setFavsState(f); localStorage.setItem(FAVS, JSON.stringify(f)); };
  const isFav = (name) => favs.lieux.some((x) => norm(x) === norm(name));
  const toggleFav = (name) => setFavs({ ...favs, lieux: isFav(name) ? favs.lieux.filter((x) => norm(x) !== norm(name)) : [...favs.lieux, name].slice(-6) });
  const [hello] = useState(() => ({ from: "Bercy", to: "Chatelet" })); // the greeting keeps the trip it was written for

  const st = (name) => data?.stations.find((s) => norm(s.name) === norm(name));
  const a = st(trip.from), b = st(trip.to);
  const date = crowd?.date;
  useEffect(() => {
    setApiRoute(null); setOpen(0); setFollowed(null);
    if (!a || !b || !date) return;
    const body = { from: { lat: a.lat, lon: a.lon }, to: { lat: b.lat, lon: b.lon }, depart_at: `${date}T${when.hhmm}` };
    /* Kept only if it answers this trip: in stub mode the API returns the team's sample whatever is asked. */
    api("/api/route", { method: "POST", body: JSON.stringify(body) }).then((r) => {
      const legs = (Array.isArray(r?.itineraries) && r.itineraries[0]?.legs) || [];
      setApiRoute(legs.length && norm(legs[0].from) === norm(trip.from) && norm(legs.at(-1).to) === norm(trip.to) ? r : null);
    }).catch(() => setApiRoute(null));
  }, [trip.from, trip.to, !!data, date, when.mode, when.hhmm]);

  /* Every new search plays a short check: MissTram, the inspector, rides the tram while the crowd gauge fills. */
  const searchKey = `${trip.from}|${trip.to}|${pref}|${when.mode}|${when.hhmm}|${sc.outage}|${sc.venue}`;
  const [searching, setSearching] = useState(true);
  const [runs, setRuns] = useState(0);
  useEffect(() => {
    setSearching(true); setRuns((x) => x + 1);
    const calm = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const id = setTimeout(() => setSearching(false), calm ? 300 : 2100);
    return () => clearTimeout(id);
  }, [searchKey]);

  const mockLegs = routeMock.itineraries?.[0]?.legs || [];
  const mockFits = !!mockLegs.length && norm(mockLegs[0].from) === norm(trip.from) && norm(mockLegs.at(-1).to) === norm(trip.to);
  const source = apiRoute ? (stubs ? "exemple" : "live") : mockFits ? "exemple" : "estime";

  const options = useMemo(() => {
    if (!crowd || !a || !b) return [];
    const load = (s) => { const r = crowd.rows.get(s.id); return r ? r.q90 / r.u : 1; };
    const shut = (code) => !!sc.outage && code === sc.outage;
    const start = minutesOf(when.hhmm);
    let list;
    const src = apiRoute || (mockFits ? routeMock : null);
    if (src) {
      const t0 = apiRoute ? start : minutesOf("22:50"); // the team's sample is timed for a 22:50 exit
      list = src.itineraries.map((it) => {
        const arrival = it.arrival_scheduled || it.arrival?.q50;
        let d = minutesOf(arrival) - t0; if (d < 0) d += 1440; // an arrival after midnight
        const english = fromApi(it.explanation, lang) === it.explanation && lang === "fr";
        return {
          title: it.summary, explanation: english ? null : fromApi(it.explanation, lang), estimate: false,
          minutes: Math.max(1, d),
          legs: (it.legs || []).map((l) => {
            const from = st(l.from) || { name: l.from }, to = st(l.to) || { name: l.to };
            const colour = data.stations.flatMap((s) => s.lines).find((x) => x.short === l.line)?.colour;
            return { line: l.line ? { short: l.line, mode: l.mode === "rer" ? "RER" : "METRO", colour } : null, from, to, load: from.id ? load(from) : l.crowd_ratio_q90 };
          }),
        };
      });
    } else {
      list = candidates(data.stations, a, b).map((c) => ({
        title: c.legs.map((l) => `${l.line.mode === "RER" ? "RER" : l.line.mode === "TRAMWAY" ? "Tram" : t("Ligne", "Line")} ${l.line.short}`).join(t(" puis ", " then ")),
        estimate: true, minutes: c.minutes,
        explanation: c.changes ? t(`Correspondance à ${pretty(c.legs[0].to.name)}.`, `Change at ${pretty(c.legs[0].to.name)}.`) : t("Sans correspondance.", "No change."),
        legs: c.legs.map((l) => ({ ...l, load: load(l.from) })),
      }));
    }
    return list.map((o) => {
      const blocked = o.legs.some((l) => l.line && shut(l.line.short));
      const worst = Math.max(...o.legs.filter((l) => l.line).map((l) => l.load || 0), 0);
      /* Leave at: arrival = start + duration. Arrive by: departure = target - duration. */
      const leave = when.mode === "partir" ? start : start - o.minutes, arrive = leave + o.minutes;
      return { ...o, blocked, worst, leave, arrive };
    }).sort((x, y) => (x.blocked - y.blocked) || (pref === "rapide" ? x.minutes - y.minutes : x.worst - y.worst)).slice(0, 3);
  }, [crowd, apiRoute, trip.from, trip.to, sc.outage, pref, when.mode, when.hhmm, lang]);

  /* The agents ask "fastest or least crowded?" only when the two best ways are close in crowd but not in time. */
  const open2 = options.filter((o) => !o.blocked);
  const close = !pref && open2.length > 1 && Math.abs(open2[0].worst - open2[1].worst) < 0.25 && open2[0].minutes !== open2[1].minutes;
  const question = apiRoute?.uncertain ? fromApi(apiRoute.question, lang) : close ? t("Le plus rapide, ou le moins bondé ?", "Fastest, or least crowded?") : null;

  /* Following a route: when the scene changes (an incident, an event, rain), MissTram says whether this route is hit
     and, if so, which way to take instead. The scene is shared with the operator's screen, so an incident injected
     there reaches this phone at once. In-app only: no push notification is sent. */
  useEffect(() => {
    if (lastScene.current === sceneKey) return;
    lastScene.current = sceneKey;
    if (followed == null || !options.length) return;
    const mine = options.find((o) => o.title === followed) || options[0];
    const hit = sc.outage && mine.legs.some((l) => l.line?.short === sc.outage);
    const alt = options.find((o) => !o.blocked && o.title !== mine.title);
    const what = sc.outage ? { fr: `${sc.outage === "A" ? "RER A" : `Ligne ${sc.outage}`} interrompue`, en: `${sc.outage === "A" ? "RER A" : `Line ${sc.outage}`} down` }
      : sc.venue ? { fr: "Événement annoncé près de votre trajet", en: "Event announced near your route" } : { fr: "La situation a changé", en: "The situation has changed" };
    const n = hit && alt
      ? { fr: `${what.fr}. Votre trajet l'utilise : prenez plutôt ${alt.title}.`, en: `${what.en}. Your route uses it: take ${alt.title} instead.`, alt: alt.title, tone: "alerte" }
      : { fr: `${what.fr}. Votre trajet n'est pas touché, l'affluence est recalculée.`, en: `${what.en}. Your route is not affected; the crowd is recomputed.`, tone: "" };
    setNotice({ ...n, id: Date.now() }); setLog((l) => [{ ...n, at: new Date() }, ...l].slice(0, 5));
  }, [sceneKey, options]);
  useEffect(() => { if (!notice) return; const id = setTimeout(() => setNotice(null), 9000); return () => clearTimeout(id); }, [notice?.id]);

  if (!data || !crowd) return <div className="telephone"><div className="ecran attente"><MissTram size={72} /></div></div>;
  const lineName = (id) => (id === "A" ? "RER A" : t(`Ligne ${id}`, `Line ${id}`));
  const venueNow = crowd.venue;
  const drivers = [venueNow && t(`${venueNow.id === "bercy" ? "Concert" : "Match"} à ${venueNow.name}`, `${venueNow.id === "bercy" ? "Concert" : "Match"} at ${venueNow.name}`),
    sc.outage && t(`${lineName(sc.outage)} interrompue`, `${lineName(sc.outage)} down`), sc.weather?.pluie && t("Pluie", "Rain"), sc.weather?.ferie && t("Jour férié", "Bank holiday")].filter(Boolean);
  const found = query.length > 1 ? data.stations.filter((s) => norm(s.name).includes(norm(query))).slice(0, 7) : [];
  const choose = (s) => {
    if (assign) { setFavs({ ...favs, [assign]: s.name }); setAssign(null); setQuery(""); return; }
    setTrip((x) => ({ ...x, [picking]: s.name })); setPicking(null); setQuery(""); setPref(null);
  };
  const places = [favs.maison && ["maison", t("Maison", "Home"), favs.maison], favs.travail && ["travail", t("Travail", "Work"), favs.travail], ...favs.lieux.map((x) => ["lieu", pretty(x), x])].filter(Boolean);
  const goTo = (name) => { setTrip((x) => (norm(x.from) === norm(name) ? { from: x.to, to: name } : { ...x, to: name })); setPref(null); };
  const best = options.find((o) => !o.blocked);
  const go = (patch) => { setTrip(patch); setPref(null); setTab("trajet"); };
  const today = cap(dayName(crowd.date, { weekday: "long", day: "numeric", month: "long" }));
  const say = (who, fr, en, extra = {}) => ({ who, fr, en, ...extra });

  /* What the traveler writes to MissTram: a station, and whether they want speed or room. Understood on the device
     until the agents answer; the reply points to the best way for what was understood, then asks the one question left. */
  const understand = (text) => {
    const q = norm(text);
    if (!q) return;
    const out = [say("moi", text, text)];
    const hit = data.stations.filter((s) => s.name.length > 3 && q.includes(norm(s.name))).sort((x, y) => y.name.length - x.name.length);
    const fast = /rapide|vite|press|urgent|fast|quick|hurry/.test(q), calm = /calme|foule|bond|monde|tranquille|place|crowd|quiet|calm|room/.test(q);
    const exit = /concert|sors|sortie|match|salle|leave|leaving|exit|gig|game/.test(q) && venueNow;
    const fr = [], en = [];
    let next = trip;
    if (hit.length >= 2 && /\bde\b|\bdepuis\b|\bfrom\b/.test(q)) {
      const [x, y] = [...hit].sort((p, r) => q.indexOf(norm(p.name)) - q.indexOf(norm(r.name)));
      next = { from: x.name, to: y.name }; fr.push(`de ${pretty(x.name)} à ${pretty(y.name)}`); en.push(`from ${pretty(x.name)} to ${pretty(y.name)}`);
    } else if (hit[0]) { next = { ...trip, to: hit[0].name }; fr.push(`vers ${pretty(hit[0].name)}`); en.push(`to ${pretty(hit[0].name)}`); }
    if (exit && !hit.length) { const p = PRESETS.find(([, , , id]) => id === venueNow.id); if (p) { next = { from: p[0], to: p[1] }; fr.push(`depuis la sortie de ${venueNow.name}`); en.push(`from the ${venueNow.name} exit`); } }
    if (fast) { setPref("rapide"); fr.push("le plus rapide"); en.push("the fastest"); } else if (calm) { setPref("calme"); fr.push("le moins bondé"); en.push("the least crowded"); }
    if (next !== trip) setTrip(next);
    if (fr.length) {
      out.push(say("mt", `C'est noté : ${fr.join(", ")}.`, `Got it: ${en.join(", ")}.`, { best: true }));
      if (!fast && !calm && !askedPref) { setAskedPref(true); out.push(say("mt", "Le plus rapide, ou le moins bondé ?", "Fastest, or least crowded?", { pref: true })); }
    } else out.push(say("mt", "Je n'ai pas compris. Dites-moi une gare, et si vous préférez aller vite ou éviter la foule.", "I did not get that. Tell me a station, and whether you want speed or room."));
    setMsgs((m) => [...m, ...out]);
    setAsk("");
  };
  const choosePref = (p) => {
    setPref(p);
    setMsgs((m) => [...m, say("moi", p === "rapide" ? "Le plus rapide" : "Le moins bondé", p === "rapide" ? "Fastest" : "Least crowded"),
      say("mt", `C'est noté : ${p === "rapide" ? "le plus rapide" : "le moins bondé"}.`, `Got it: ${p === "rapide" ? "the fastest" : "the least crowded"}.`, { best: true })]);
  };
  const sayLang = (m) => (lang === "en" ? m.en : m.fr);
  const suggestions = msgs.some((m) => m.who === "moi")
    ? (pref || msgs.some((m) => m.pref) ? [[t("Vers Bastille", "To Bastille")], [t("Vers Nation", "To Nation")]] : [[t("Le plus rapide", "Fastest"), "rapide"], [t("Éviter la foule", "Avoid the crowd"), "calme"]])
    : [...(venueNow ? [[t(`Je sors de ${venueNow.name}`, `Leaving ${venueNow.name}`)]] : []), [t("Vers Gare du Nord", "To Gare du Nord")], [t("Vers Bastille", "To Bastille")]];
  const clock = (m) => { const x = ((m % 1440) + 1440) % 1440; return `${String(Math.floor(x / 60)).padStart(2, "0")}:${String(x % 60).padStart(2, "0")}`; };

  return (
    <div className="telephone">
      <div className="ecran">
        <header className="v-tete">
          <button type="button" className="chat-bouton" onClick={() => setTab("misstram")} aria-label={t("Parler à MissTram", "Talk to MissTram")}><MissTram size={40} talking={drivers.length + open + msgs.length} /></button>
          <div><p className="v-bonsoir">{tab === "misstram" ? "MissTram" : tab === "soir" ? t("Ce soir", "Tonight") : t("Bonsoir.", "Good evening.")}</p><p className="v-quand">{today}</p></div>
          <LangSwitch lang={lang} setLang={setLang} />
        </header>

        {notice && (
          <div className={`alerte-mt ${notice.tone}`} role="alert" key={notice.id}>
            <MissTram size={28} talking={1} />
            <p><b>MissTram</b>{lang === "en" ? notice.en : notice.fr}</p>
            <div>
              {notice.alt && <button type="button" onClick={() => { setFollowed(notice.alt); setTracking(true); setTab("trajet"); setNotice(null); }}>{t("Suivre ce trajet", "Follow it")}</button>}
              <button type="button" aria-label={t("Fermer", "Close")} onClick={() => setNotice(null)}>{t("OK", "OK")}</button>
            </div>
          </div>
        )}
        {tracking && followed != null && options.find((x) => x.title === followed) ? <Suivi o={options.find((x) => x.title === followed)} crowd={crowd} sc={sc} clock={clock} drivers={drivers} log={log} lang={lang} onClose={() => setTracking(false)} /> : (
        <div className="v-corps">
          {tab === "trajet" && (
            <>
              <section className="ab">
                <button type="button" className="champ" onClick={() => setPicking("from")}><i className="pt depart" /><span><small>{t("Départ", "From")}</small>{pretty(trip.from)}</span></button>
                <button type="button" className="champ" onClick={() => setPicking("to")}><i className="pt arrivee" /><span><small>{t("Arrivée", "To")}</small>{pretty(trip.to)}</span></button>
                <button type="button" className="inverser" aria-label={t("Inverser départ et arrivée", "Swap from and to")} onClick={() => setTrip((x) => ({ from: x.to, to: x.from }))}><Grille rows={FLECHES} width={14} height={22} /></button>
              </section>
              <div className="quand" role="group" aria-label={t("Heure", "Time")}>
                <div className="segment-v">
                  {[["partir", t("Partir à", "Leave at")], ["arriver", t("Arriver avant", "Arrive by")]].map(([id, label]) => (
                    <button key={id} type="button" aria-pressed={when.mode === id} onClick={() => setWhen((w) => ({ ...w, mode: id }))}>{label}</button>
                  ))}
                </div>
                <input type="time" value={when.hhmm} step={300} aria-label={when.mode === "partir" ? t("Heure de départ", "Departure time") : t("Heure d'arrivée", "Arrival time")} onChange={(e) => e.target.value && setWhen((w) => ({ ...w, hhmm: e.target.value }))} />
              </div>
              {places.length > 0 && (
                <div className="favoris" role="group" aria-label={t("Lieux favoris", "Saved places")}>
                  {places.map(([kind, label, name]) => (
                    <button key={kind + name} type="button" aria-pressed={norm(trip.to) === norm(name)} onClick={() => goTo(name)}>
                      <Grille rows={kind === "maison" ? MAISON : kind === "travail" ? MALETTE : ETOILE} width={12} height={12} />{label}
                    </button>
                  ))}
                </div>
              )}
              {drivers.length > 0 && <button type="button" className="v-contexte" onClick={() => setTab("soir")}><i className="carre" aria-hidden="true" />{drivers.join(" · ")}</button>}
              {question && (
                <div className="question">
                  <p><span className="q-label">{t("MissTram demande", "MissTram asks")}</span>{question}</p>
                  <div><button type="button" onClick={() => setPref("rapide")}>{t("Le plus rapide", "Fastest")}</button><button type="button" onClick={() => setPref("calme")}>{t("Le moins bondé", "Least crowded")}</button></div>
                </div>
              )}
              {searching ? (
                <div className="cherche" role="status" aria-live="polite">
                  {/* The tram pulls in, doors open, MissTram hops in, his head shows at the window, the tram leaves with him. */}
                  <div className="quai" key={runs} aria-hidden="true">
                    <span className="voyageur-chat"><span className="saut"><MissTram size={36} /></span></span>
                    <span className="convoi"><Rame size={3} /></span>
                  </div>
                  <p>{t("MissTram contrôle l'affluence de chaque gare…", "MissTram is checking the crowd at every station…")}</p>
                  <span className="cherche-jauge" aria-hidden="true">{[0, 1, 2, 3, 4].map((i) => <i key={i} style={{ animationDelay: `${i * 160}ms` }} />)}</span>
                </div>
              ) : <>
              <Tram run={drivers.length + open + (pref ? 1 : 0)} size={2} />
              <ol className="v-options">
                {options.map((o, i) => {
                  const isOpen = open === i;
                  return (
                    <li key={o.title + i} className={`v-option${o.blocked ? " ferme" : ""}${isOpen ? " ouvert" : ""}`} style={{ animationDelay: `${i * 60}ms` }}>
                      <button type="button" className="v-ligne" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? -1 : i)}>
                        <span className={`rang${i === 0 && !o.blocked ? " plein" : ""}`}>{o.blocked ? <Grille rows={CROIX} width={10} height={10} /> : i + 1}</span>
                        <span className="v-lignes">{o.legs.map((l, j) => l.line ? <Badge key={j} line={l.line} /> : <Walk key={j} {...walk(l)} />)}</span>
                        <span className="v-heure">
                          {o.blocked ? t("fermé", "closed") : clock(o.arrive)}
                          {!o.blocked && <small>{when.mode === "arriver" ? t(`départ ${clock(o.leave)}`, `leave ${clock(o.leave)}`) : t(`${o.minutes} min`, `${o.minutes} min`)}{o.estimate && <Estime />}</small>}
                        </span>
                      </button>
                      <div className="v-charge"><Carreaux ratio={o.worst} /><span>{o.blocked ? t("ligne interrompue", "line down") : t(`cas haut (q90) : ${pct(o.worst - 1)}`, `high case (q90): ${pct(o.worst - 1)}`)}</span></div>
                      {isOpen && (
                        <div className="v-detail">
                          <ol className="etapes-v">
                            {o.legs.map((l, j) => (
                              <li key={j}>
                                <span className="pastille">{l.line ? <Badge line={l.line} /> : <Walk {...walk(l)} />}</span>
                                <span className="de-a"><b>{pretty(l.from.name)}</b> <Fleche /> {pretty(l.to.name)}{!l.line && walk(l).metres ? <em className="dist">{environ(walk(l).metres, t)}</em> : null}</span>
                                {l.line && <span className="mini"><Carreaux ratio={l.load} /></span>}
                              </li>
                            ))}
                          </ol>
                          <Pourquoi o={o} crowd={crowd} sc={sc} />
                          {(o.blocked || o.explanation) && <p className="v-pourquoi">{o.blocked ? t("Ce trajet utilise une ligne interrompue.", "This route uses a line that is down.") : o.explanation}</p>}
                          {!o.blocked && <button type="button" className="suivre" onClick={() => { setFollowed(o.title); setTracking(true); document.querySelector(".ecran")?.scrollTo(0, 0); }}>{followed === o.title ? t("Revoir le suivi", "Back to the route") : t("Suivre ce trajet", "Follow this route")}</button>}
                        </div>
                      )}
                    </li>
                  );
                })}
                {options.length === 0 && <li className="vide">{t("Aucun trajet trouvé entre ces deux gares.", "No route found between these two stations.")}</li>}
              </ol>
              </>}
              <p className="v-pied">
                <span className="source-tag">{source === "live" ? t("En direct · agents", "Live · agents") : source === "exemple" ? t("Exemple de l'équipe", "Team sample") : t("Durées estimées", "Estimated durations")}</span>
                {t(" Affluence prévue par Timestral, gare par gare.", " Crowd forecast by Timestral, station by station.")}
              </p>
            </>
          )}

          {tab === "misstram" && (
            <section className="chat">
              <ol className="bulles">
                <li className="bulle mt"><p>{t(`Bonsoir. Vous allez de ${pretty(hello.from)} à ${pretty(hello.to)} ? Dites-moi une autre gare, ou ce que vous préférez : je regarde l'affluence de chaque gare.`, `Good evening. Going from ${pretty(hello.from)} to ${pretty(hello.to)}? Tell me another station, or what you prefer: I check the crowd at every station.`)}</p></li>
                {msgs.map((m, i) => (
                  <li key={i} className={m.who === "moi" ? "bulle moi" : "bulle mt"}>
                    <p>{sayLang(m)}</p>
                    {m.pref && !pref && (
                      <div className="choix-bulle"><button type="button" onClick={() => choosePref("rapide")}>{t("Le plus rapide", "Fastest")}</button><button type="button" onClick={() => choosePref("calme")}>{t("Le moins bondé", "Least crowded")}</button></div>
                    )}
                    {m.best && best && i === msgs.findLastIndex((x) => x.best) && (
                      <button type="button" className="carte-trajet" onClick={() => setTab("trajet")}>
                        <span className="v-lignes">{best.legs.map((l, j) => l.line ? <Badge key={j} line={l.line} /> : <Walk key={j} {...walk(l)} />)}</span>
                        <span><b>{clock(best.arrive)}</b> · {best.minutes} min{best.estimate && <Estime />} · <Carreaux ratio={best.worst} /></span>
                        <span className="voir">{t("Voir le trajet", "See the route")} <Fleche /></span>
                      </button>
                    )}
                  </li>
                ))}
              </ol>
              {suggestions.length > 0 && (
                <div className="suggestions" role="group" aria-label={t("Suggestions", "Suggestions")}>
                  {suggestions.map(([label, p]) => <button key={label} type="button" onClick={() => (p ? choosePref(p) : understand(label))}>{label}</button>)}
                </div>
              )}
              <form className="demander" onSubmit={(e) => { e.preventDefault(); understand(ask); }}>
                <input value={ask} onChange={(e) => setAsk(e.target.value)} placeholder={t("Écrire à MissTram", "Message MissTram")} aria-label={t("Écrire à MissTram", "Message MissTram")} />
                <button type="submit" aria-label={t("Envoyer", "Send")}><Fleche /></button>
              </form>
            </section>
          )}

          {tab === "soir" && (
            <section className="soir">
              <h2>{t("Événements", "Events")}</h2>
              <ul className="liste-soir">
                {PRESETS.map(([f, to, label, id]) => {
                  const on = venueNow?.id === id, r = crowd.byName.get(String(f).toLowerCase());
                  return (
                    <li key={label} className={on ? "evt on" : "evt"}>
                      <div><p className="evt-titre">{label}</p><p className="evt-sous">{on ? t(`${id === "bercy" ? "Concert" : "Match"} ce soir · sortie estimée vers 22 h 45`, `${id === "bercy" ? "Concert" : "Match"} tonight · exit estimated around 10:45 pm`) : t("Rien d'annoncé", "Nothing announced")}</p></div>
                      {r && <Carreaux ratio={r.q90 / r.u} />}
                      <button type="button" onClick={() => go({ from: f, to })}>{t("Itinéraire depuis la sortie", "Route from the exit")}</button>
                    </li>
                  );
                })}
              </ul>
              <h2>{t("Perturbations", "Disruptions")}</h2>
              <ul className="liste-soir">
                {sc.outage ? <li className="evt alerte"><div><p className="evt-titre">{t(`${lineName(sc.outage)} interrompue`, `${lineName(sc.outage)} down`)}</p><p className="evt-sous">{t("Les trajets qui l'utilisent sont écartés.", "Routes using it are set aside.")}</p></div></li>
                  : <li className="evt"><div><p className="evt-titre">{t("Trafic normal", "Normal service")}</p><p className="evt-sous">{t("Aucune perturbation annoncée.", "No disruption announced.")}</p></div></li>}
                {sc.weather?.pluie && <li className="evt"><div><p className="evt-titre">{t("Pluie", "Rain")}</p><p className="evt-sous">{t("Effet mesuré sur l'année : presque nul sur le réseau.", "Effect measured over the year: almost none on the network.")}</p></div></li>}
                {sc.weather?.ferie && <li className="evt"><div><p className="evt-titre">{t("Jour férié", "Bank holiday")}</p><p className="evt-sous">{t("Le réseau est bien plus calme qu'un jour ordinaire.", "The network is much quieter than on an ordinary day.")}</p></div></li>}
              </ul>
            </section>
          )}
        </div>
        )}

        <nav className="onglets-bas" aria-label={t("Sections", "Sections")}>
          {[["trajet", t("Trajet", "Route")], ["misstram", "MissTram"], ["soir", t("Ce soir", "Tonight")]].map(([id, label]) => (
            <button key={id} type="button" className={tab === id ? "on" : ""} aria-current={tab === id ? "page" : undefined} onClick={() => setTab(id)}>
              <span className="ico" aria-hidden="true"><TabIco id={id} /></span>{label}
              {id === "soir" && drivers.length > 0 && <b className="pastille-n">{drivers.length}</b>}
            </button>
          ))}
        </nav>

        {picking && (
          <div className="feuille" role="dialog" aria-label={picking === "from" ? t("Choisir le départ", "Choose the start") : t("Choisir l'arrivée", "Choose the destination")}>
            <div className="feuille-tete">
              <p>{assign ? (assign === "maison" ? t("Choisir votre maison", "Choose your home") : t("Choisir votre travail", "Choose your work")) : picking === "from" ? t("D'où partez-vous ?", "Where from?") : t("Où allez-vous ?", "Where to?")}</p>
              <button type="button" onClick={() => { setPicking(null); setQuery(""); setAssign(null); }}>{t("Fermer", "Close")}</button>
            </div>
            <input autoFocus value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("Une gare, par exemple Nation", "A station, for example Nation")} />
            {!found.length && !assign && (
              <div className="favoris-liste">
                <p className="micro">{t("Vos lieux", "Your places")}</p>
                {[["maison", t("Maison", "Home"), MAISON], ["travail", t("Travail", "Work"), MALETTE]].map(([k, label, ico]) => (
                  <div key={k} className="fav-ligne">
                    <button type="button" disabled={!favs[k]} onClick={() => { const s = st(favs[k]); if (s) choose(s); }}>
                      <Grille rows={ico} width={12} height={12} /><span>{label}<small>{favs[k] ? pretty(favs[k]) : t("Non défini", "Not set")}</small></span>
                    </button>
                    <button type="button" className="changer" onClick={() => setAssign(k)}>{favs[k] ? t("Changer", "Change") : t("Définir", "Set")}</button>
                  </div>
                ))}
                {favs.lieux.map((x) => (
                  <div key={x} className="fav-ligne">
                    <button type="button" onClick={() => { const s = st(x); if (s) choose(s); }}><Grille rows={ETOILE} width={12} height={12} /><span>{pretty(x)}</span></button>
                    <button type="button" className="changer" onClick={() => toggleFav(x)}>{t("Retirer", "Remove")}</button>
                  </div>
                ))}
                {!favs.lieux.length && <p className="fav-vide">{t("Cherchez une gare, puis marquez-la comme favorite.", "Search a station, then mark it as a favourite.")}</p>}
              </div>
            )}
            <ul>
              {found.map((s) => (
                <li key={s.id} className="res">
                  <button type="button" onClick={() => choose(s)}>
                    <span>{pretty(s.name)}<small>{s.district || s.town}</small></span>
                    <span className="mini-badges">{s.lines.filter((l) => l.short && RAIL.has(l.mode)).slice(0, 4).map((l) => <Badge key={lineKey(l)} line={l} />)}</span>
                  </button>
                  {!assign && <button type="button" className={`etoile${isFav(s.name) ? " on" : ""}`} aria-pressed={isFav(s.name)} aria-label={isFav(s.name) ? t("Retirer des favoris", "Remove from saved places") : t("Ajouter aux favoris", "Save this place")} onClick={() => toggleFav(s.name)}><Grille rows={ETOILE} width={14} height={14} /></button>}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}

/* Following a route: every stop and every leg on one vertical line, with its time and its crowd, MissTram riding
   along it. Times split the route's duration in proportion to each leg's distance (an estimate the planner replaces);
   nothing is sent: the screen says what MissTram watches. */
function Suivi({ o, crowd, sc, clock, onClose, drivers, log = [], lang }) {
  const { t } = useT();
  const legs = o.legs.map((l) => {
    const d = l.from?.lat && l.to?.lat ? metres(l.from, l.to) * (l.line ? 1 : 1.3) : 0;
    return { ...l, d };
  });
  const walkMin = legs.filter((l) => !l.line).map((l) => walk(l).minutes || 0).reduce((a, b) => a + b, 0);
  const rideD = legs.filter((l) => l.line).reduce((a, l) => a + l.d, 0) || 1;
  const ride = Math.max(1, o.minutes - walkMin);
  let at = o.leave;
  const steps = legs.map((l) => {
    const min = l.line ? Math.max(1, Math.round((ride * l.d) / rideD)) : (walk(l).minutes || 1);
    const s = { ...l, start: at, min };
    at += min;
    return s;
  });
  const stop = (s) => crowd.rows.get(s?.id);
  const watch = [...drivers, ...(o.blocked ? [t("Ce trajet utilise une ligne interrompue", "This route uses a line that is down")] : [])];
  return (
    <div className="suivi-page" role="dialog" aria-label={t("Trajet suivi", "Route followed")}>
      <header className="suivi-tete">
        <button type="button" className="retour-suivi" onClick={onClose}>{t("Retour", "Back")}</button>
        <div>
          <p className="micro">{t("Trajet suivi", "Route followed")}</p>
          <h2>{pretty(o.legs.at(-1).to.name)}</h2>
          <p className="suivi-heure"><b>{clock(o.arrive)}</b> {t("arrivée", "arrival")} · {o.minutes} min{o.estimate && <Estime />}</p>
        </div>
      </header>
      <ol className="frise">
        {steps.map((l, i) => (
          <li key={i} className="frise-etape" style={{ animationDelay: `${i * 90}ms` }}>
            <div className="gare-ligne">
              <span className="heure">{clock(l.start)}</span>
              <span className="noeud" aria-hidden="true" />
              <span className="nom"><b>{pretty(l.from.name)}</b>{stop(l.from) && <Carreaux ratio={stop(l.from).q90 / stop(l.from).u} />}</span>
            </div>
            <div className="troncon" style={{ "--c": l.line?.colour || "var(--pale)" }}>
              <span className="heure" />
              <span className={`trait${l.line ? "" : " pied"}`} aria-hidden="true">{i === 0 && <span className="mt-roule"><MissTram size={22} /></span>}</span>
              <span className="quoi">{l.line ? <><Badge line={l.line} /> {t(`direction ${pretty(l.to.name)}`, `towards ${pretty(l.to.name)}`)}</> : <Walk {...walk(l)} />}<small>{l.min} min</small></span>
            </div>
          </li>
        ))}
        <li className="frise-etape fin" style={{ animationDelay: `${steps.length * 90}ms` }}>
          <div className="gare-ligne">
            <span className="heure">{clock(o.arrive)}</span>
            <span className="noeud plein" aria-hidden="true" />
            <span className="nom"><b>{pretty(o.legs.at(-1).to.name)}</b>{stop(o.legs.at(-1).to) && <Carreaux ratio={stop(o.legs.at(-1).to).q90 / stop(o.legs.at(-1).to).u} />}</span>
          </div>
        </li>
      </ol>
      <section className="veille">
        <p className="micro">{t("MissTram surveille", "MissTram watches")}</p>
        {watch.length ? <ul>{watch.map((w) => <li key={w}><i aria-hidden="true" />{w}</li>)}</ul> : <p>{t("Rien d'annoncé sur ce trajet.", "Nothing announced on this route.")}</p>}
        {log.length > 0 && <ul className="journal">{log.map((x, k) => <li key={k} className={x.tone}><small>{x.at.toLocaleTimeString(lang === "en" ? "en-GB" : "fr-FR", { hour: "2-digit", minute: "2-digit" })}</small>{lang === "en" ? x.en : x.fr}</li>)}</ul>}
        <p className="source">{t("MissTram vous prévient ici dès que la situation change : incident, événement, météo. Heures de passage estimées d'après la distance. Démo : alerte dans l'app, pas de notification push.", "MissTram tells you here as soon as things change: incident, event, weather. Passing times estimated from distance. Demo: in-app alert, no push notification.")}</p>
      </section>
      <button type="button" className="arreter" onClick={onClose}>{t("Arrêter le suivi", "Stop following")}</button>
    </div>
  );
}

const cap = (s) => s[0].toUpperCase() + s.slice(1);

/* The route's stations, the busiest first selected: why each is as crowded as it is. */
function Pourquoi({ o, crowd, sc }) {
  const stops = [...new Map(o.legs.flatMap((l) => [l.from, l.to]).filter((s) => s?.id && crowd.rows.get(s.id)).map((s) => [s.id, s])).values()];
  const worst = stops.reduce((a, s) => (!a || crowd.rows.get(s.id).q90 / crowd.rows.get(s.id).u > crowd.rows.get(a.id).q90 / crowd.rows.get(a.id).u ? s : a), null);
  const [pick, setPick] = useState(null);
  const at = stops.find((s) => s.id === pick) || worst;
  if (!at) return null;
  return (
    <div className="pourquoi">
      {stops.length > 1 && (
        <div className="pq-gares" role="group">
          {stops.map((s) => <button key={s.id} type="button" aria-pressed={s.id === at.id} onClick={() => setPick(s.id)}>{pretty(s.name)}</button>)}
        </div>
      )}
      <Causes r={crowd.rows.get(at.id)} sc={sc} venue={crowd.venue} />
    </div>
  );
}
/* A walking leg between two stations: the straight line plus 30 %, at 80 m a minute. An estimate the planner replaces. */
const walk = (l) => {
  if (!l.from?.lat || !l.to?.lat) return { minutes: null, metres: null };
  const m = metres(l.from, l.to) * 1.3;
  return { minutes: Math.max(1, Math.round(m / 80)), metres: m };
};
const minutesOf = (hhmm) => { const [h, m] = String(hhmm || "0:0").slice(-5).split(":").map(Number); return (h || 0) * 60 + (m || 0); };

/* One distance for the whole screen: rounded to 100 m. */
const environ = (m, t) => {
  const r = Math.max(100, Math.round(m / 100) * 100);
  if (r < 1000) return t(`environ ${r} m`, `about ${r} m`);
  const km = r / 1000;
  return t(`environ ${Number.isInteger(km) ? km : km.toFixed(1).replace(".", ",")} km`, `about ${Number.isInteger(km) ? km : km.toFixed(1)} km`);
};

/* Pixel drawings from character grids: "k" is ink, anything else is empty. Square-edged, no antialiasing. */
function Grille({ rows, width, height }) {
  return (
    <svg width={width} height={height} viewBox={`0 0 ${rows[0].length} ${rows.length}`} shapeRendering="crispEdges" aria-hidden="true" focusable="false">
      {rows.flatMap((r, y) => [...r].map((q, x) => (q === "k" ? <rect key={`${x}-${y}`} x={x} y={y} width="1" height="1" fill="currentColor" /> : null)))}
    </svg>
  );
}
/* Saved places, on this device only: home, work, and up to six favourite stations. A first sample for the demo. */
const FAVS = "misstram-favoris";
const readFavs = () => { try { return { maison: "Nation", travail: "La Defense", lieux: ["Bastille"], ...JSON.parse(localStorage.getItem(FAVS)) }; } catch { return { maison: "Nation", travail: "La Defense", lieux: ["Bastille"] }; } };
const MAISON = ["....kkkk....", "...kkkkkk...", "..kkkkkkkk..", ".kkkkkkkkkk.", "kkkkkkkkkkkk", ".kk......kk.", ".kk......kk.", ".kk..kk..kk.", ".kk..kk..kk.", ".kk..kk..kk.", ".kkkkkkkkkk.", "............"];
const MALETTE = ["............", "....kkkk....", "....k..k....", "kkkkkkkkkkkk", "k..........k", "k..........k", "kkkkkkkkkkkk", "k....kk....k", "k..........k", "k..........k", "kkkkkkkkkkkk", "............"];
const ETOILE = [".....kk.....", ".....kk.....", "....kkkk....", "kkkkkkkkkkkk", ".kkkkkkkkkk.", "..kkkkkkkk..", "...kkkkkk...", "...kkkkkk...", "..kkk..kkk..", "..kk....kk..", ".kk......kk.", "............"];
const FLECHE = ["....k..", ".....k.", "kkkkkkk", ".....k.", "....k.."];
const FLECHES = ["...k...", "..kkk..", ".kkkkk.", "...k...", "...k...", ".......", "...k...", "...k...", ".kkkkk.", "..kkk..", "...k..."];
const CROIX = ["k...k", ".k.k.", "..k..", ".k.k.", "k...k"];

const Fleche = () => <span className="fleche"><Grille rows={FLECHE} width={14} height={10} /></span>;
function Estime() { const { t } = useT(); return <span className="estime">{t("estimé", "estimate")}</span>; }

/* The three tab icons on a 16 px grid: a route (two stops and a path), a speech bubble, a bell. */
const ICONS = {
  trajet: ["kkk.............", "kkk.............", "kkk.............", ".k..............", ".k..............", ".kkkkkkkkkk.....", "..........k.....", "..........k.....", "..........k.....", "..........k.....", ".....kkkkkk.....", ".....k..........", ".....k......kkk.", ".....kkkkkkkkkk.", "............kkk.", "................"],
  misstram: ["................", ".kkkkkkkkkkkkkk.", ".k............k.", ".k............k.", ".k..kk.kk.kk..k.", ".k..kk.kk.kk..k.", ".k............k.", ".k............k.", ".kkkkkkkkkkkkkk.", "...kk...........", "...k............", "..k.............", "................", "................", "................", "................"],
  soir: [".......kk.......", ".....kkkkkk.....", "....kkkkkkkk....", "....kkkkkkkk....", "....kkkkkkkk....", "....kkkkkkkk....", "...kkkkkkkkkk...", "...kkkkkkkkkk...", "..kkkkkkkkkkkk..", "..kkkkkkkkkkkk..", "................", "......kkkk......", ".......kk.......", "................", "................", "................"],
};
function TabIco({ id }) { return <Grille rows={ICONS[id]} width={16} height={16} />; }
