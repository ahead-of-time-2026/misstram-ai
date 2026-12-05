import { useEffect, useMemo, useRef, useState } from "react";
import MapView from "./MapView.jsx";
import MissTram from "./MissTram.jsx";
import OutageModal, { lineLabel, localize, mapOverlay, useOutages } from "./Outage.jsx";
import Tram from "./Tram.jsx";
import { Badge, Causes, Chart, Range } from "./parts.jsx";
import { KINDS, api, dayName, eventName, n, pct, pretty, trusted, usual, useCrowd, useData, useScenario } from "./data.js";
import { LangContext, LangSwitch, fromApi as said, useLangState, useT } from "./i18n.jsx";

const VENUES = [["bercy", "Accor Arena", "concert"], ["pdp", "Parc des Princes", "match"], ["sdf", "Stade de France", "match"], ["lda", "La Défense Arena", "concert"]];
const OUTAGES = ["9", "13", "14", "A"];
const lineName = (id, t) => (id === "A" ? "RER A" : `${t("Ligne", "Line")} ${id}`);

export default function Operator() {
  const [lang, setLang] = useLangState();
  return <LangContext.Provider value={lang}><Desk lang={lang} setLang={setLang} /></LangContext.Provider>;
}

/* The operator's desk: the map, what changes the day, and what the agents prepared, waiting for a person. */
function Desk({ lang, setLang }) {
  const { t } = useT();
  const data = useData();
  const [sc, set] = useScenario(3);
  const crowd = useCrowd(data, sc);
  const [selected, setSelected] = useState(null);
  const [decided, setDecided] = useState({});
  const [toast, setToast] = useState(null);
  const [live, setLive] = useState({ proposals: null, crowd: null, run: null });
  const [trace, setTrace] = useState(true);
  const [picked, setPicked] = useState({}); // proposal_id -> "q90" | "q50"
  const [editing, setEditing] = useState(null); // proposal_id being countered
  const [inbox, setInbox] = useState([]); // notifications, newest first
  const [bell, setBell] = useState(false);
  const [fresh, setFresh] = useState(() => new Set());
  const [demo, setDemo] = useState(-1);
  /* The jury's outage trigger: /operator?jury=1 opens it at once (and skips the welcome card). */
  const juryLink = useMemo(() => new URLSearchParams(location.search).get("jury") === "1", []);
  const [jury, setJury] = useState({ open: juryLink, id: null, status: null, agents: null, queued: false });
  const outages = useOutages(jury.open || !!jury.id);
  const outage = outages?.scenarios?.find((x) => x.id === jury.id) || null;
  const [intro, setIntro] = useState(() => !juryLink && !sessionStorage.getItem("misstram-intro"));
  const seen = useRef(null);
  const [focus, setFocus] = useState(null);
  const [addEvt, setAddEvt] = useState(false); // the "declare an event anywhere" panel
  const [addInc, setAddInc] = useState(false); // the "incident at a station" panel // a station the operator prepares ahead of its peak
  const notify = (text, tone = "") => setInbox((x) => [{ id: Date.now() + Math.random(), text, tone, at: new Date(), read: false }, ...x].slice(0, 20));

  /* First visit: the team's demo scenario (concert at Accor Arena on the Saturday) so the map tells a story at once. */
  useEffect(() => { if (data && !localStorage.getItem("misstram-scenario")) set({ venue: "bercy" }); }, [!!data]);

  useEffect(() => {
    setDecided({}); setPicked({}); setEditing(null);
    if (!data) return;
    const at = `${data.summary.forecast_dates[sc.day ?? 0]}T22:45`;
    /* In stub mode the API answers the team's PSG sample whatever the scene: it is then shown only on the
       Parc des Princes scene, labelled as a sample, and never mixed into the real forecasts of the map. */
    Promise.allSettled([api("/api/health"), api("/api/operator/proposals"), api(`/api/stations/crowd?at=${at}`)]).then(([h, p, c]) => {
      const stubs = h.status !== "fulfilled" || h.value?.stubs !== false;
      const fits = !stubs || sc.venue === "pdp";
      const proposals = fits && p.status === "fulfilled" && Array.isArray(p.value) && p.value.length ? p.value : null;
      const byId = !stubs && c.status === "fulfilled" && Array.isArray(c.value) ? new Map(c.value.map((x) => [String(x.station_id), x])) : null;
      setLive({ proposals, crowd: byId, run: null, stubs: h.status === "fulfilled" && stubs });
      /* Proposals already decided on the server keep their decision: no second approval, no duplicate sandbox message. */
      if (proposals) setDecided(Object.fromEntries(proposals.filter((x) => x.status && x.status !== "pending").map((x) => [x.proposal_id, { d: x.status }])));
      const id = proposals?.[0]?.run_id;
      if (id) api(`/api/runs/${id}`).then((run) => Array.isArray(run?.plan) && setLive((l) => ({ ...l, run }))).catch(() => {});
    });
  }, [sc, !!data]);
  /* The backtest shown is the one stored in ClickHouse (the README numbers), never a figure computed on this screen. */
  const [bt, setBt] = useState(null);
  useEffect(() => { api("/api/backtest").then((b) => b?.wape != null && setBt(b)).catch(() => {}); }, []);
  const say = (text, tone = "") => { const id = Date.now(); setToast({ text, tone, id }); setTimeout(() => setToast((x) => (x?.id === id ? null : x)), 3400); };

  /* The agents' numbers when their API answers (ratio_to_normal, from Timestral); this screen's own otherwise. */
  const rows = useMemo(() => {
    if (!crowd) return null;
    if (!live.crowd) return crowd.rows;
    const out = new Map();
    for (const [id, r] of crowd.rows) {
      const x = live.crowd.get(id);
      const q = x?.ratio_to_normal, ok = q && [q.q10, q.q50, q.q90].every(Number.isFinite);
      out.set(id, ok ? { ...r, ratio: x.ratio_to_normal.q50, q10: r.u * x.ratio_to_normal.q10, q50: r.u * x.ratio_to_normal.q50, q90: r.u * x.ratio_to_normal.q90, drivers: x.drivers, live: true } : r);
    }
    return out;
  }, [crowd, live.crowd]);
  const ranked = useMemo(() => rows ? [...rows.values()].filter((r) => r.s.normal >= 1500 && Number.isFinite(r.ratio) && trusted(r)).sort((a, b) => b.ratio - a.ratio) : [], [rows]);
  const hot = useMemo(() => {
    if (!crowd) return null;
    if (focus && rows?.get(focus)) return rows.get(focus);
    const big = ranked.filter((r) => r.s.normal >= 15000); // the sentence speaks of a station people know
    return crowd.venue ? ranked.filter((r) => r.near).sort((a, b) => b.q90 - b.u - (a.q90 - a.u))[0] : (big[0] || ranked[0]);
  }, [crowd, ranked, focus, rows]);
  const proposals = useMemo(() => {
    if (!crowd) return [];
    const base = live.proposals || localProposals(hot, crowd, sc, t);
    /* The outage plan the operator added from the jury's popup comes first, until service is restored. */
    return outage && jury.queued && !jury.agents ? [...outage.plan.map((p) => localize(p, lang)), ...base] : base;
  }, [crowd, hot, live.proposals, sc, lang, outage, jury.queued, jury.agents]);
  const overlay = useMemo(() => mapOverlay(outage), [outage]);
  const ids = proposals.map((p) => p.proposal_id).join("|");

  /* Notifications: every proposal the agents add after a change of scenario is announced, marked new, and counted. */
  useEffect(() => {
    if (!crowd) return;
    const now = new Set(proposals.map((p) => p.proposal_id));
    if (seen.current) {
      const added = proposals.filter((p) => !seen.current.has(p.proposal_id));
      if (added.length) {
        setFresh(new Set(added.map((p) => p.proposal_id)));
        notify(added.length === 1 ? t(`Nouvelle proposition : ${said(added[0].title, "fr")}`, `New proposal: ${said(added[0].title, "en")}`)
          : t(`${added.length} nouvelles propositions à valider`, `${added.length} new proposals to approve`), "nouveau");
      }
    }
    seen.current = now;
  }, [ids]);

  /* Ahead of time: the peaks Timestral already sees in the next 14 days, with no event or disruption declared.
     One line per station (its highest day), median above +15 % of a usual same weekday, big enough to matter. */
  const peaks = useMemo(() => {
    if (!data) return [];
    const { stations, summary } = data, best = new Map();
    for (const s of stations) {
      if (s.normal < 3000 || !s.forecast) continue;
      summary.forecast_dates.forEach((d, i) => {
        const u = usual(s, summary.history_dates, d), extra = s.forecast.q50[i] - u, r = s.forecast.q50[i] / u;
        const noise = s.test?.error ? s.test.error / s.normal : 0.1; // the model's own error at this station
        if (r >= 1.1 && r - 1 > 2 * noise && (!best.has(s.id) || best.get(s.id).extra < extra)) best.set(s.id, { s, day: i, date: d, u, r, extra, r90: s.forecast.q90[i] / u, q50: s.forecast.q50[i], q90: s.forecast.q90[i] });
      });
    }
    return [...best.values()].sort((x, y) => y.extra - x.extra).slice(0, 5).sort((x, y) => x.day - y.day || y.extra - x.extra);
  }, [!!data]);
  const told = useRef(false);
  useEffect(() => {
    if (peaks.length && !told.current && (told.current = true)) notify(t(`${peaks.length} pics prévus dans les 14 prochains jours, sans événement déclaré`, `${peaks.length} peaks forecast in the next 14 days, with no event declared`), "nouveau");
  }, [peaks.length]);

  if (!data || !crowd || !rows) return <div className="attente"><MissTram size={72} /></div>;

  const { summary, stations, lines } = data;
  const run = live.run || localRun(sc, crowd, summary, t);
  const station = selected && rows.get(selected);

  const decide = async (p, d, counter = null) => {
    const cover = picked[p.proposal_id] || p.recommended, option = p.options?.find((o) => o.cover === cover);
    const details = counter ? `${counter.text} (${t("couvre", "covers")} ${n(counter.entries)} ${t("entrées", "entries")})` : option?.action;
    const done = (extra) => {
      setDecided((x) => ({ ...x, [p.proposal_id]: { d, counter, ...extra } })); setEditing(null);
      const msg = d === "approved" ? t(`Validé : ${said(p.title, "fr")} · bac à sable`, `Approved: ${said(p.title, "en")} · sandbox`)
        : d === "edited" ? t(`Contre-proposition envoyée à l'agent : ${n(counter.entries)} entrées couvertes`, `Counter-proposal sent to the agent: ${n(counter.entries)} entries covered`)
        : t(`Refusé : ${said(p.title, "fr")}`, `Rejected: ${said(p.title, "en")}`);
      notify(msg + (extra.demo ? t(" (mode démo, non enregistré)", " (demo mode, not recorded)") : ""), d);
    };
    try {
      const res = await api(`/api/operator/proposals/${p.proposal_id}/decision`, { method: "POST", body: JSON.stringify({ decision: d, ...(d === "edited" ? { edited_details: details } : {}) }) });
      done({ sandbox: res?.sandbox_message_id });
      say(d === "approved" ? t("Validé · envoyé au bac à sable, rien ne part pour de vrai", "Approved · sent to the sandbox, nothing goes out for real")
        : d === "edited" ? t("Contre-proposition envoyée · l'agent recalcule", "Counter-proposal sent · the agent recomputes") : t("Refusé · rien n'est envoyé", "Rejected · nothing is sent"), d === "approved" ? "ok" : "");
    } catch {
      done({ demo: true });
      say(t("Mode démo : l'API des agents ne répond pas, rien n'est enregistré", "Demo mode: the agents' API does not answer, nothing is recorded"));
    }
  };
  const steps = demoSteps(summary, t);
  const play = (i) => {
    if (i < 0 || i >= steps.length) { setDemo(-1); return; }
    setDemo(i); setSelected(null);
    if (steps[i].set) set(steps[i].set);
    if (steps[i].trace) setTrace(true);
    if (steps[i].scroll) setTimeout(() => document.querySelector(steps[i].scroll)?.scrollIntoView({ behavior: "smooth", block: "start" }), 120);
  };
  const closeIntro = (go) => { sessionStorage.setItem("misstram-intro", "1"); setIntro(false); if (go) play(0); };
  const unread = inbox.filter((x) => !x.read).length;
  const toggle = (patch, msg) => { setFocus(null); set(patch); say(msg); };
  /* The team's agents, for real: inject the incident, then run the operator agent on the evening of the day shown.
     Their proposals replace this screen's drafts unless the API is in stub mode (then the sample stays on its scene). */
  const runAgents = async (reason, date, line) => {
    try {
      if (line) await api("/api/demo/incident", { method: "POST", body: JSON.stringify({ line: line === "A" ? "RER A" : line }) });
      const out = await api("/api/operator/trigger", { method: "POST", body: JSON.stringify({ start: `${date}T20:00:00`, end: `${date}T23:59:00`, reason }) });
      if (Array.isArray(out) && out.length && !live.stubs) {
        setLive((l) => ({ ...l, proposals: out }));
        notify(t(`Les agents ont rendu ${out.length} proposition${out.length > 1 ? "s" : ""}`, `The agents returned ${out.length} proposal${out.length > 1 ? "s" : ""}`), "nouveau");
        if (out[0].run_id) api(`/api/runs/${out[0].run_id}`).then((run) => Array.isArray(run?.plan) && setLive((l) => ({ ...l, run }))).catch(() => {});
      }
    } catch { /* agents' API unreachable: this screen's drafts stay, labelled as such */ }
  };
  /* The jury cuts a line: the popup shows the precomputed scenario at once; when the agents' API answers for real
     (health ok, not stubs), the incident is injected and the operator agent runs on the same evening. */
  const triggerOutage = async (id) => {
    const o = outages?.scenarios?.find((x) => x.id === id);
    if (!o) return;
    setJury((j) => ({ ...j, id, status: "checking", agents: null, queued: false }));
    setSelected(null); setFocus(null);
    notify(t(`Panne déclenchée : ${lineLabel(o.line, t)}, ${n(o.totals.redirected_q50)} voyageurs redirigés (médian)`, `Outage triggered: ${lineLabel(o.line, t)}, ${n(o.totals.redirected_q50)} redirected travelers (median)`), "nouveau");
    const done = (patch) => setJury((j) => (j.id === id ? { ...j, ...patch } : j));
    try {
      const h = await api("/api/health");
      if (!h?.ok || h.stubs !== false) return done({ status: "offline" });
      /* The live agents run on tonight's evening: the injected incident is stamped now, and the agents only see incidents active at the time they plan for. */
      const now = new Date();
      const date = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
      await api("/api/demo/incident", { method: "POST", body: JSON.stringify({ line: o.mode === "METRO" ? o.short : o.line, from_station: o.segment?.from || "", to_station: o.segment?.to || "" }) });
      const out = await api("/api/operator/trigger", { method: "POST", body: JSON.stringify({ start: `${date}T17:00:00`, end: `${date}T23:59:00`, reason: `Line ${o.short} disrupted` }) });
      if (!Array.isArray(out) || !out.length) return done({ status: "offline" });
      done({ status: "live", agents: out });
      setLive((l) => ({ ...l, proposals: out }));
      notify(t(`Les agents ont rendu ${out.length} proposition${out.length > 1 ? "s" : ""}`, `The agents returned ${out.length} proposal${out.length > 1 ? "s" : ""}`), "nouveau");
      if (out[0].run_id) api(`/api/runs/${out[0].run_id}`).then((run) => Array.isArray(run?.plan) && setLive((l) => ({ ...l, run }))).catch(() => {});
    } catch { done({ status: "offline" }); }
  };
  const restore = () => { setJury({ open: false, id: null, status: null, agents: null, queued: false }); say(t("Trafic rétabli", "Service restored")); };
  const stationsById = new Map(stations.map((x) => [x.id, x]));
  const kind = { broadcast: t("Annonce aux voyageurs", "Traveler announcement"), extra_trains: t("Rames en renfort", "Extra trains"), staff: t("Agents en gare", "Station staff") };
  const agent = { context: t("Contexte", "Context"), forecast: t("Prévision", "Forecast"), disruption: t("Perturbation", "Disruption"), critic: t("Critique", "Critic"), drafter: t("Rédacteur", "Drafter"), orchestrator: t("Orchestrateur", "Orchestrator"), itinerary: t("Itinéraires", "Itineraries") };

  return (
    <div className="bureau">
      <header className="barre">
        <a className="marque" href="/operator"><MissTram size={34} talking={sc.day + (sc.venue ? 7 : 0) + (sc.outage ? 13 : 0)} /><span>MissTram</span><em>{t("Opérateur", "Operator")}</em></a>
        <nav className="jours" aria-label={t("Jour", "Day")}>
          {summary.forecast_dates.map((d, i) => (
            <button key={d} type="button" aria-pressed={i === sc.day} className={i === sc.day ? "on" : ""} onClick={() => set({ day: i })}>
              <small>{dayName(d, { weekday: "short" }).replace(".", "")}</small>{new Date(d + "T12:00:00").getDate()}
            </button>
          ))}
        </nav>
        <button type="button" className="demo-bouton panne-bouton" aria-haspopup="dialog" onClick={() => setJury((j) => ({ ...j, open: true }))}>{t("Déclencher une panne", "Trigger an outage")}</button>
        <button type="button" className="demo-bouton" onClick={() => play(demo < 0 ? 0 : -1)}>{demo < 0 ? t("Démo", "Demo") : t("Quitter", "Exit")}</button>
        <div className="cloche-zone">
          <button type="button" className="cloche" aria-expanded={bell} aria-label={t(`Notifications, ${unread} non lues`, `Notifications, ${unread} unread`)} onClick={() => { setBell(!bell); setInbox((x) => x.map((y) => ({ ...y, read: true }))); }}>
            <Cloche />{unread > 0 && <b>{unread}</b>}
          </button>
          {bell && (
            <div className="fil" role="dialog" aria-label={t("Notifications", "Notifications")}>
              <p className="fil-titre">{t("Notifications", "Notifications")}</p>
              {inbox.length ? <ul>{inbox.map((x) => (
                <li key={x.id} className={x.tone}><i aria-hidden="true" /><span>{x.text}<small>{x.at.toLocaleTimeString(lang === "en" ? "en-GB" : "fr-FR", { hour: "2-digit", minute: "2-digit" })}</small></span></li>
              ))}</ul> : <p className="fil-vide">{t("Rien de nouveau. MissTram vous prévient dès qu'une proposition arrive.", "Nothing new. MissTram tells you as soon as a proposal arrives.")}</p>}
            </div>
          )}
        </div>
        <LangSwitch lang={lang} setLang={setLang} />
        <a className="lien" href="/">{t("Vue voyageur", "Traveler view")}</a>
      </header>

      <div className="facteurs" role="group" aria-label={t("Ce qui change la journée", "What changes the day")}>
        {VENUES.map(([id, name, what]) => (
          <Chip key={id} on={sc.venue === id} onClick={() => toggle({ venue: sc.venue === id ? null : id, kind: null }, sc.venue === id ? t("Événement retiré", "Event removed") : t(`${what === "match" ? "Match" : "Concert"} annoncé : ${name}`, `${what === "match" ? "Match" : "Concert"} announced: ${name}`))}>{name}</Chip>
        ))}
        {String(sc.venue || "").startsWith("st:") && crowd.venue && (
          <Chip on onClick={() => toggle({ venue: null, kind: null }, t("Événement retiré", "Event removed"))}>{eventName(crowd.venue, lang)} · {crowd.venue.name}</Chip>
        )}
        <button type="button" className="puce autre" aria-expanded={addEvt} onClick={() => setAddEvt(!addEvt)}>{t("+ Autre événement", "+ Other event")}</button>
        <span className="sep" />
        <Chip on={!!sc.weather?.pluie} onClick={() => toggle({ weather: { ...sc.weather, pluie: !sc.weather?.pluie } }, t(`Pluie : ${pct(summary.factors.pluie.network - 1)} sur le réseau, mesuré sur ${summary.factors.pluie.days} jours`, `Rain: ${pct(summary.factors.pluie.network - 1)} on the network, measured on ${summary.factors.pluie.days} days`))}>{t("Pluie", "Rain")}</Chip>
        <Chip on={!!sc.weather?.ferie} onClick={() => toggle({ weather: { ...sc.weather, ferie: !sc.weather?.ferie } }, t(`Jour férié : ${pct(summary.factors.ferie.network - 1)} sur le réseau, mesuré sur ${summary.factors.ferie.days} fériés`, `Bank holiday: ${pct(summary.factors.ferie.network - 1)} on the network, measured on ${summary.factors.ferie.days} holidays`))}>{t("Férié", "Holiday")}</Chip>
        <span className="sep" />
        {sc.closed && <Chip on alert onClick={() => toggle({ closed: null }, t("Incident levé", "Incident cleared"))}>{sc.closed.kind === "fermee" ? t("Fermée", "Closed") : t("Accès réduit", "Reduced access")} · {sc.closed.name}</Chip>}
        <button type="button" className="puce autre" aria-expanded={addInc} onClick={() => { setAddInc(!addInc); setAddEvt(false); }}>{t("+ Incident en gare", "+ Station incident")}</button>
        <span className="titre-facteurs petit">{t("Panne", "Disruption")}</span>
        {OUTAGES.map((id) => (
          <Chip key={id} on={sc.outage === id} alert onClick={() => { if (sc.outage !== id) runAgents(`Line ${id} disrupted`, crowd.date, id); toggle({ outage: sc.outage === id ? null : id }, sc.outage === id ? t("Trafic rétabli", "Service restored") : t(`${lineName(id, t)} interrompue : sa charge passe sur les lignes voisines`, `${lineName(id, t)} down: its load moves to nearby lines`)); }}>{id === "A" ? "RER A" : id}</Chip>
        ))}
      </div>

      {addEvt && <NouvelEvenement stations={stations} onCancel={() => setAddEvt(false)} onPick={(st, kind) => {
        setAddEvt(false); setFocus(null);
        toggle({ venue: `st:${st.id}`, kind }, t(`Événement déclaré : ${eventName({ kind }, "fr").toLowerCase()} à ${pretty(st.name)}. Les gares à moins de 1,5 km sont recalculées`, `${eventName({ kind }, "en")} declared at ${pretty(st.name)}: stations within 1.5 km are recomputed`));
        runAgents(`${eventName({ kind }, "en")} at ${st.name}`, crowd.date);
      }} />}
      {addInc && <IncidentGare stations={stations} onCancel={() => setAddInc(false)} onPick={(st, kind) => {
        setAddInc(false); setFocus(null);
        toggle({ closed: { id: st.id, name: pretty(st.name), kind } }, kind === "fermee" ? t(`${pretty(st.name)} fermée : ses voyageurs se reportent sur les gares voisines`, `${pretty(st.name)} closed: its travelers move to nearby stations`) : t(`Accès réduit à ${pretty(st.name)} : la moitié de ses voyageurs se reporte`, `Reduced access at ${pretty(st.name)}: half of its travelers move`));
        runAgents(`Station incident at ${st.name}`, crowd.date);
      }} />}
      <main className="plan">
        <MapView stations={stations} lines={lines} venues={summary.venues} rows={rows} selected={selected} onSelect={setSelected}
          focus={null} venue={crowd.venue} near={1500} outage={sc.outage} overlay={overlay} />
        {toast && demo < 0 && <p key={toast.id} className={`toast ${toast.tone}`} role="status">{toast.text}</p>}
        {demo >= 0 && (
          <div className="demo" role="status">
            <MissTram size={44} talking={demo + 1} />
            <p><span className="etiquette">{t("Démo", "Demo")} · {demo + 1}/{steps.length}</span>{steps[demo].say}</p>
            <button type="button" className="principal" onClick={() => play(demo + 1)}>{demo + 1 < steps.length ? t("Suivant", "Next") : t("Terminer", "Finish")}</button>
          </div>
        )}
      </main>
      {jury.open && (
        <OutageModal outages={outages} active={jury.id} stationsById={stationsById} status={jury.status} agents={jury.agents} queued={jury.queued}
          onTrigger={triggerOutage} onReset={restore} onClose={() => setJury((j) => ({ ...j, open: false }))}
          onQueue={() => { setJury((j) => ({ ...j, queued: true })); say(t("Plan ajouté au panneau À valider", "Plan added to the To approve panel")); }} />
      )}
      {intro && (
        <div className="intro" role="dialog" aria-label="MissTram">
          <div className="intro-carte">
            <MissTram size={150} talking={1} />
            <Tram run={1} size={3} />
            <h1>{t("Samedi soir, 23 h. Vingt mille personnes sortent de l'Accor Arena.", "Saturday night, 11 pm. Twenty thousand people leave Accor Arena.")}</h1>
            <p>{t("Les quais de Bercy vont déborder. Personne ne l'a vu venir.", "The platforms at Bercy are about to overflow. Nobody saw it coming.")}</p>
            <p><b>{t("MissTram, si.", "MissTram did.")}</b> {t("Elle prévoit l'affluence de chaque gare d'Île-de-France une semaine avant, propose quoi faire, et attend toujours le feu vert d'un humain.", "She forecasts the crowd at every station in Île-de-France a week ahead, proposes what to do, and always waits for a human to say yes.")}</p>
            <div className="intro-boutons">
              <button type="button" className="principal" onClick={() => closeIntro(true)}>{t("Lancer la démo", "Start the demo")}</button>
              <button type="button" onClick={() => closeIntro(false)}>{t("Explorer la carte", "Explore the map")}</button>
            </div>
            <p className="intro-pied">{n(summary.data.rows)} {t("lignes de validations IDFM", "rows of IDFM validations")} · {n(summary.data.stations)} {t("gares", "stations")} · {t("prévisions", "forecasts")} {summary.model.replace("mistralai/", "")}</p>
          </div>
        </div>
      )}

      <aside className="colonne">
        {station ? (
          <StationDetail r={station} summary={summary} day={sc.day} date={crowd.date} sc={sc} venue={crowd.venue} onBack={() => setSelected(null)} />
        ) : (
          <>
            <section className="resume">
              <Tram run={sc.day + (sc.venue ? 7 : 0) + (sc.outage ? 13 : 0)} size={2} />
              <p className="source-ligne"><Source live={!!live.crowd} scene={!!(sc.venue || sc.outage || sc.weather?.pluie || sc.weather?.ferie)} t={t} /></p>
              {hot ? (
                <>
                  <p className="phrase">
                    <button type="button" className="gare-lien" onClick={() => setSelected(hot.s.id)}>{pretty(hot.s.name)}</button>
                    {t(" attend ", " expects ")}<b>{pct(hot.ratio - 1)}</b>{t(` de voyageurs par rapport à un ${dayName(crowd.date, { weekday: "long" })} habituel.`, ` travelers compared with a usual ${dayName(crowd.date, { weekday: "long" })}.`)}
                  </p>
                  <Range q10={hot.q10} q50={hot.q50} q90={hot.q90} usual={hot.u} />
                </>
              ) : <p className="phrase">{t("Journée calme sur le réseau.", "A quiet day on the network.")}</p>}
            </section>

            <section className="horizon" aria-label={t("Pics à venir", "Peaks ahead")}>
              <h2>{t("Pics à venir · 14 jours", "Peaks ahead · 14 days")}</h2>
              <ol>
                {peaks.map((k) => {
                  /* Lead time counted from the last day of real data, the forecast's "today". Extra trains need a week. */
                  const lead = k.day + 1, act = k.r90 >= 1.5 || k.extra >= 10000;
                  const by = new Date(new Date(k.date + "T12:00:00").getTime() - (act ? 7 : 1) * 864e5), now = by <= new Date(summary.forecast_dates[0] + "T00:00:00");
                  return (
                    <li key={k.s.id} className={focus === k.s.id ? "on" : ""}>
                      <button type="button" onClick={() => { setFocus(k.s.id); set({ day: k.day, venue: null, outage: null }); runAgents(`Forecast peak at ${k.s.name}`, k.date); say(t(`Préparation de ${pretty(k.s.name)}, ${dayName(k.date)}`, `Preparing ${pretty(k.s.name)}, ${dayName(k.date)}`)); }}>
                        <span className="h-date"><b>{new Date(k.date + "T12:00:00").getDate()}</b><small>{dayName(k.date, { weekday: "short" }).replace(".", "")}</small></span>
                        <span className="h-quoi"><b>{pretty(k.s.name)}</b> <em>{pct(k.r - 1)}</em> <span className="h-n">{t(`+${n(k.extra)} voyageurs`, `+${n(k.extra)} travelers`)}</span>
                          <small>{act ? t("Rames en renfort et annonce", "Extra trains and announcement") : t("Annonce aux voyageurs", "Traveler announcement")} · {now ? t("à décider maintenant", "decide now") : `${t("à décider avant le", "decide by")} ${by.toLocaleDateString(lang === "en" ? "en-GB" : "fr-FR", { day: "numeric", month: "short" })}`}</small></span>
                        <span className="h-dans">{t(`J-${lead}`, `D-${lead}`)}</span>
                      </button>
                    </li>
                  );
                })}
              </ol>
              <p className="source">{peaks.length ? t("Prévisions Timestral seules : médiane au-dessus du même jour habituel, au-delà de deux fois l'erreur du modèle sur cette gare. Délais de décision indicatifs. Choisir un pic prépare ses propositions.", "Timestral forecasts alone: median above a usual same weekday, beyond twice the model's error at that station. Decision lead times are indicative. Pick a peak to draft its proposals.") : t("Aucun pic net au-delà de l'incertitude du modèle sur 14 jours. Les événements déclarés s'ajoutent au-dessus.", "No clear peak beyond the model's uncertainty over 14 days. Declared events add on top.")}</p>
            </section>

            <section className="a-valider">
              <h2>{t("À valider", "To approve")} <span>{proposals.filter((p) => !decided[p.proposal_id]).length}</span></h2>
              {proposals[0]?.forecast && <p className="prevision-tete">{pretty(proposals[0].forecast.station)} · {times(proposals[0].forecast.ratio_q50)} {String(proposals[0].proposal_id).startsWith("outage-") ? t("la soirée sans panne (médian)", "the evening without the outage (median)") : t("l'habitude (médian)", "usual (median)")}, {times(proposals[0].forecast.ratio_q90)} (q90)</p>}
              <ul>
                {proposals.map((p) => {
                  const dd = decided[p.proposal_id], range = rangeOf(p, rows);
                  return (
                    <li key={p.proposal_id} id={`p-${p.proposal_id}`} className={`action${dd ? ` ${dd.d}` : ""}${fresh.has(p.proposal_id) && !dd ? " nouveau" : ""}`}>
                      <p className="genre">{kind[p.kind] || p.kind}{fresh.has(p.proposal_id) && !dd && <em className="neuf">{t("Nouveau", "New")}</em>}</p>
                      <p className="titre">{said(p.title, lang)}</p>
                      {p.details && <p className="detail">{said(p.details, lang)}</p>}
                      {p.options && !dd && editing !== p.proposal_id && <Choix p={p} cover={picked[p.proposal_id] || p.recommended} onPick={(c) => setPicked((x) => ({ ...x, [p.proposal_id]: c }))} />}
                      {editing === p.proposal_id && <Contre p={p} range={range} start={(p.options?.find((o) => o.cover === (picked[p.proposal_id] || p.recommended)) || p.options?.[0])} onCancel={() => setEditing(null)} onSend={(c) => decide(p, "edited", c)} />}
                      {p.risk && editing !== p.proposal_id && <p className="risque"><b>{t("Risque", "Risk")}</b> {said(p.risk, lang)}</p>}
                      {p.max_redirected != null && <p className="risque"><b>{t("Plafond", "Cap")}</b> {t(`au plus ${n(p.max_redirected)} voyageurs redirigés`, `at most ${n(p.max_redirected)} redirected travelers`)}</p>}
                      {dd ? (
                        <p className="statut">{dd.demo ? t("Mode démo · non enregistré", "Demo mode · not recorded")
                          : dd.d === "approved" ? `${t("Validé · bac à sable", "Approved · sandbox")}${dd.sandbox ? ` · ${String(dd.sandbox).slice(0, 8)}` : ""}`
                          : dd.d === "edited" && !dd.counter ? t("Contre-proposition envoyée", "Counter-proposal sent") : dd.d === "edited" ? t(`Contre-proposition · ${n(dd.counter.entries)} entrées, ${Math.round(dd.counter.p * 100)} % des cas couverts · l'agent recalcule`, `Counter-proposal · ${n(dd.counter.entries)} entries, ${Math.round(dd.counter.p * 100)} % of cases covered · the agent recomputes`) : t("Refusé", "Rejected")}</p>
                      ) : editing === p.proposal_id ? null : (
                        <div className="boutons">
                          <button type="button" className="principal" onClick={() => decide(p, "approved")}>{t("Valider", "Approve")}</button>
                          <button type="button" onClick={() => setEditing(p.proposal_id)}>{t("Contre-proposer", "Counter")}</button>
                          <button type="button" onClick={() => decide(p, "rejected")}>{t("Refuser", "Reject")}</button>
                        </div>
                      )}
                    </li>
                  );
                })}
              </ul>
              <p className="source">{live.proposals ? (live.stubs ? t("Exemple de l'équipe, servi par l'API en mode maquette.", "Team sample, served by the API in stub mode.") : t("Propositions des agents, en direct.", "Proposals from the agents, live.")) : t("Propositions préparées sur cet écran à partir des prévisions, en attendant l'API des agents.", "Proposals drafted on this screen from the forecasts, until the agents' API answers.")}</p>
            </section>

            {bt && (
            <section className="preuve-test" aria-label={t("Test sur des jours cachés", "Backtest on hidden days")}>
              <h2>{t("Test sur des jours cachés", "Backtest on hidden days")}</h2>
              <p className="test-dates">{dayName(bt.start, { day: "numeric", month: "long" })} – {dayName(bt.end, { day: "numeric", month: "long", year: "numeric" })} · {bt.model}</p>
              <dl className="test-chiffres">
                <div><dt>{t("erreur moyenne", "mean error")}</dt><dd>{bt.wape.toFixed(1)} %</dd></div>
                <div><dt>{t("avec la semaine d'avant", "with last week's value")}</dt><dd>{bt.naive_wape.toFixed(1)} %</dd></div>
                <div><dt>{t("vrai chiffre dans la fourchette", "actual value inside the range")}</dt><dd>{Math.round(bt.coverage_q10_q90)} %</dd></div>
              </dl>
              <p className="source">{t(`${n(bt.n)} jours-gares jamais vus par le modèle, ratés compris.`, `${n(bt.n)} station-days the model never saw, misses included.`)}</p>
            </section>
            )}

            <section className="trace">
              <button type="button" className="deplier" aria-expanded={trace} onClick={() => setTrace(!trace)}>{t("Comment c'est décidé", "How it was decided")} {trace ? "−" : "+"}</button>
              {trace && (
                <div className="run">
                  <p className="declencheur">{said(run.trigger, lang)}</p>
                  {!live.run && <p className="source">{t("Aperçu du déroulé, en attendant l'orchestrateur.", "Preview of the run, until the orchestrator answers.")}</p>}
                  <ol>{(run.plan || []).map((st) => <li key={st.step}><b>{agent[st.agent] || st.agent}</b>{said(st.goal, lang)}</li>)}</ol>
                  {run.steps?.length > 0 && (
                    <details className="requete" key={demo >= 0 && steps[demo]?.trace ? "ouvert" : "ferme"} open={demo >= 0 && !!steps[demo]?.trace}>
                      <summary>{t("Requête et appel Timestral", "Query and Timestral call")}</summary>
                      {run.steps.map((st, i) => (
                        <div key={i} className="appel">
                          <p><b>{agent[st.agent] || st.agent}</b> · {st.tool}{st.args?.model ? ` · ${st.args.model}` : ""}{st.duration_ms != null ? ` · ${n(st.duration_ms)} ms` : ""}</p>
                          {st.sql && <code>{st.sql}</code>}
                          {st.timestral_call && <code>{st.timestral_call}</code>}
                        </div>
                      ))}
                    </details>
                  )}
                  <p className="metriques">
                    <span>{t("Coût", "Cost")} <b>{run.cost_usd != null ? `${run.cost_usd.toLocaleString(lang === "en" ? "en-GB" : "fr-FR")} $` : "–"}</b></span>
                    <span>{t("Temps", "Time")} <b>{run.latency_ms != null ? `${(run.latency_ms / 1000).toLocaleString(lang === "en" ? "en-GB" : "fr-FR")} s` : "–"}</b></span>
                    {run.langfuse_trace_url ? <a href={run.langfuse_trace_url} target="_blank" rel="noreferrer">{t("Trace Langfuse", "Langfuse trace")}</a> : <span>{t("Trace Langfuse : à venir", "Langfuse trace: to come")}</span>}
                  </p>
                </div>
              )}
            </section>
          </>
        )}
      </aside>

      <footer className="pied">
        {n(summary.data.rows)} {t("lignes de validations IDFM", "rows of IDFM validations")} · {n(summary.data.stations)} {t("gares", "stations")} · {t("prévisions", "forecasts")} {summary.model.replace("mistralai/", "")}
      </footer>
    </div>
  );
}

const cap = (s) => s[0].toUpperCase() + s.slice(1);
const times = (v) => `${(v ?? 1).toLocaleString(document.documentElement.lang === "en" ? "en-GB" : "fr-FR", { maximumFractionDigits: 1 })}×`;

function Source({ live, scene, t }) {
  return <span className={live ? "source-tag direct" : "source-tag"}>{live ? t("En direct · agents", "Live · agents") : scene ? t("Timestral × effet estimé de la scène", "Timestral × estimated scene effect") : t("Prévisions Timestral · données réelles", "Timestral forecasts · real data")}</span>;
}

function Chip({ on, alert, onClick, children }) {
  return <button type="button" className={`puce${on ? " on" : ""}${alert ? " alerte" : ""}`} aria-pressed={!!on} onClick={onClick}>{children}</button>;
}

/* Two cover levels, one segmented control: the worst probable case, or the median case. */
function Choix({ p, cover, onPick }) {
  const { t, lang } = useT();
  const o = p.options.find((x) => x.cover === cover) || p.options[0];
  return (
    <div className="choix">
      <div className="segment" role="group" aria-label={t("Dimensionner l'action", "Size the action")}>
        {p.options.map((x) => (
          <button key={x.cover} type="button" aria-pressed={x.cover === o.cover} onClick={() => onPick(x.cover)}>
            {x.cover === "q90" ? t("Pire probable · q90", "Worst likely · q90") : t("Cas médian · q50", "Median · q50")}
            {x.cover === p.recommended && <em>{t("conseillé", "advised")}</em>}
          </button>
        ))}
      </div>
      <p className="quoi">{said(o.action, lang)}</p>
      {o.expected_entries != null && <p className="micro">{t(`${n(o.expected_entries)} voyageurs attendus sur la journée (${o.cover})`, `${n(o.expected_entries)} travelers expected over the day (${o.cover})`)}</p>}
    </div>
  );
}

/* The forecast range of a proposal, in entries: the station's own q10, q50, q90 on screen; otherwise read back
   from the two options the agents sized (q50 and q90), with q10 mirrored around the median. */
function rangeOf(p, rows) {
  const name = String(p.forecast?.station || "").toLowerCase();
  const r = rows && [...rows.values()].find((x) => x.s.name.toLowerCase() === name);
  if (r) return { q10: r.q10, q50: r.q50, q90: r.q90 };
  const o50 = p.options?.find((o) => o.cover === "q50")?.expected_entries, o90 = p.options?.find((o) => o.cover === "q90")?.expected_entries;
  return o50 && o90 ? { q10: Math.max(0, 2 * o50 - o90), q50: o50, q90: o90 } : null;
}

/* Share of forecast cases a capacity covers, reading the Timestral range (q10 to q90) as a normal distribution:
   an approximation, labelled as such on screen. */
function coverage(c, { q10, q50, q90 }) {
  const sd = (c >= q50 ? q90 - q50 : q50 - q10) / 1.2816; // one spread per side: the ranges are not symmetric
  if (!(sd > 0)) return c >= q50 ? 1 : 0;
  const z = (c - q50) / sd / Math.SQRT2, t = 1 / (1 + 0.3275911 * Math.abs(z));
  const erf = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-z * z);
  return 0.5 * (1 + Math.sign(z) * erf);
}

/* The operator's counter-proposal: the wording of the action and the number of entries it must absorb.
   The system recomputes at once what share of the forecast cases that covers, and what is left uncovered at q90. */
function Contre({ p, range, start, onCancel, onSend }) {
  const { t, lang } = useT();
  const [text, setText] = useState(said(start?.action || p.title, lang));
  const lo = range ? Math.round(range.q10 / 100) * 100 : 0, hi = range ? Math.round(range.q90 * 1.15 / 100) * 100 : 0;
  const [entries, setEntries] = useState(Math.round((start?.expected_entries || range?.q90 || 0) / 100) * 100);
  const share = range ? coverage(entries, range) : null, left = range ? Math.max(0, range.q90 - entries) : 0;
  return (
    <div className="contre">
      <label className="micro" htmlFor={`c-${p.proposal_id}`}>{t("Votre version de l'action", "Your version of the action")}</label>
      <textarea id={`c-${p.proposal_id}`} rows={2} value={text} onChange={(e) => setText(e.target.value)} />
      {range && (
        <>
          <label className="micro" htmlFor={`r-${p.proposal_id}`}>{t("Entrées à absorber", "Entries to absorb")} <b>{n(entries)}</b></label>
          <input id={`r-${p.proposal_id}`} type="range" min={lo} max={hi} step={100} value={entries} onChange={(e) => setEntries(Number(e.target.value))} />
          <div className="echelle"><span>q10 {n(range.q10)}</span><span>q50 {n(range.q50)}</span><span>q90 {n(range.q90)}</span></div>
          <p className="recalcul">
            <b>{Math.min(99, Math.round(share * 100))} %</b> {t("des cas prévus couverts", "of forecast cases covered")} <span className="estime">{t("estimé", "estimate")}</span>
            <br />{left > 0 ? t(`Il manque ${n(left)} entrées pour couvrir le pire probable (q90).`, `${n(left)} entries short of the worst likely case (q90).`) : t("Le pire probable (q90) est couvert.", "The worst likely case (q90) is covered.")}
          </p>
        </>
      )}
      <div className="boutons">
        <button type="button" className="principal" disabled={!text.trim()} onClick={() => onSend({ text: text.trim(), entries, p: share ?? 0 })}>{t("Envoyer à l'agent", "Send to the agent")}</button>
        <button type="button" onClick={onCancel}>{t("Annuler", "Cancel")}</button>
      </div>
    </div>
  );
}

/* The guided demo, in the order the jury asks for: trigger, plan, query and forecast call, decision with its range, trace. */
function demoSteps(summary, t) {
  const sat = Math.max(0, summary.forecast_dates.findIndex((d) => new Date(d + "T12:00:00").getDay() === 6));
  return [
    { say: t(`Samedi. Je prévois l'affluence des ${summary.data.stations} gares, chacune avec sa fourchette, à partir de ${n(summary.data.rows)} lignes de validations IDFM.`, `Saturday. I forecast the crowd at all ${summary.data.stations} stations, each with its range, from ${n(summary.data.rows)} rows of IDFM validations.`), set: { day: sat, venue: null, outage: null, weather: {} } },
    { say: t("Concert ce soir à l'Accor Arena. Les gares autour se remplissent : l'effet est estimé d'après leurs jours de forte affluence passés.", "Concert tonight at Accor Arena. The stations around it fill up: the effect is estimated from their past peak days."), set: { venue: "bercy" } },
    { say: t("Incident : la ligne 14, qui dessert Bercy et Gare de Lyon, est coupée. Sa charge passe sur les gares voisines et je prépare de nouvelles propositions, sans elle.", "Incident: line 14, serving Bercy and Gare de Lyon, is down. Its load moves to nearby stations and I draft new proposals that avoid it."), set: { outage: "14" } },
    { say: t("Chaque action a deux tailles : le pire probable (q90) ou le cas médian. Vous validez, refusez, ou contre-proposez : je recalcule. Tout part au bac à sable.", "Every action comes in two sizes: the worst likely case (q90) or the median. You approve, reject, or counter: I recompute. Everything goes to the sandbox."), scroll: ".a-valider" },
    { say: t("Et la preuve : testé sur des jours cachés, ratés compris.", "And the proof: tested on hidden days, misses included."), scroll: ".preuve-test" },
    { say: t("Voici comment c'est décidé : le plan des agents, la requête ClickHouse, l'appel Timestral, le coût et la trace Langfuse.", "Here is how it was decided: the agents' plan, the ClickHouse query, the Timestral call, the cost and the Langfuse trace."), trace: true, scroll: ".trace" },
  ];
}

/* Declare an event anywhere: its kind, then the station it is next to. The effect is each nearby station's own
   past peak days (an estimate), whatever the kind. */
function NouvelEvenement({ stations, onPick, onCancel }) {
  const { t, lang } = useT();
  const [kind, setKind] = useState("manif");
  const [q, setQ] = useState("");
  const norm = (x) => String(x).toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const found = q.trim().length > 1 ? stations.filter((s) => norm(s.name).includes(norm(q.trim()))).sort((a, b) => b.normal - a.normal).slice(0, 6) : [];
  return (
    <div className="nouvel-evt" role="dialog" aria-label={t("Déclarer un événement", "Declare an event")}>
      <p className="micro">{t("Déclarer un événement", "Declare an event")}</p>
      <div className="segment-evt" role="group">
        {KINDS.slice(0, 4).map(([id, fr, en]) => <button key={id} type="button" aria-pressed={kind === id} onClick={() => setKind(id)}>{lang === "en" ? en : fr}</button>)}
      </div>
      <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Près de quelle gare ? Par exemple République", "Near which station? For example République")} />
      <ul>{found.map((s) => <li key={s.id}><button type="button" onClick={() => onPick(s, kind)}><b>{pretty(s.name)}</b><small>{s.district || s.town} · {n(s.normal)} {t("entrées par jour", "entries a day")}</small></button></li>)}</ul>
      <p className="source">{t("L'effet est estimé gare par gare d'après leurs jours de forte affluence passés, dans un rayon de 1,5 km.", "The effect is estimated station by station from their past peak days, within 1.5 km.")}</p>
      <button type="button" className="annuler" onClick={onCancel}>{t("Annuler", "Cancel")}</button>
    </div>
  );
}

/* An incident at one station: closed, or reduced access. Its travelers move to the stations within 600 m. */
function IncidentGare({ stations, onPick, onCancel }) {
  const { t } = useT();
  const [kind, setKind] = useState("fermee");
  const [q, setQ] = useState("");
  const norm = (x) => String(x).toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const found = q.trim().length > 1 ? stations.filter((s) => norm(s.name).includes(norm(q.trim()))).sort((a, b) => b.normal - a.normal).slice(0, 6) : [];
  return (
    <div className="nouvel-evt" role="dialog" aria-label={t("Incident en gare", "Station incident")}>
      <p className="micro">{t("Incident en gare", "Station incident")}</p>
      <div className="segment-evt deux" role="group">
        <button type="button" aria-pressed={kind === "fermee"} onClick={() => setKind("fermee")}>{t("Gare fermée", "Station closed")}</button>
        <button type="button" aria-pressed={kind === "reduit"} onClick={() => setKind("reduit")}>{t("Accès réduit", "Reduced access")}</button>
      </div>
      <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Quelle gare ? Par exemple Châtelet", "Which station? For example Châtelet")} />
      <ul>{found.map((s) => <li key={s.id}><button type="button" onClick={() => onPick(s, kind)}><b>{pretty(s.name)}</b><small>{s.district || s.town} · {n(s.normal)} {t("entrées par jour", "entries a day")}</small></button></li>)}</ul>
      <p className="source">{t("Gare fermée : tous ses voyageurs se reportent sur les gares à moins de 600 m ; accès réduit : la moitié. Estimation.", "Closed: all its travelers move to stations within 600 m; reduced access: half. An estimate.")}</p>
      <button type="button" className="annuler" onClick={onCancel}>{t("Annuler", "Cancel")}</button>
    </div>
  );
}

function Cloche() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" shapeRendering="crispEdges" aria-hidden="true" focusable="false" fill="currentColor">
      <rect x="7" y="1" width="2" height="2" /><rect x="5" y="3" width="6" height="2" /><rect x="4" y="5" width="8" height="5" />
      <rect x="3" y="10" width="10" height="2" /><rect x="6" y="13" width="4" height="2" />
    </svg>
  );
}

/* Until the agents' API answers: the three kinds of action from the contract, sized on this screen's forecast.
   No invented quantity: each option says how many entries it must absorb (q90 or median), not how many trains. */
function localProposals(hot, crowd, sc, t) {
  if (!hot) return [];
  const name = pretty(hot.s.name);
  const f = { station: hot.s.name, ratio_q50: hot.q50 / hot.u, ratio_q90: hot.q90 / hot.u };
  const avoid = sc.outage ? t(` Sans la ${lineName(sc.outage, t).toLowerCase()}, interrompue.`, ` Avoiding ${lineName(sc.outage, t)}, which is down.`) : "";
  const tag = `${hot.s.id}-${sc.outage || "ok"}`;
  const two = (a90, a50) => [{ cover: "q90", action: a90, expected_entries: hot.q90 }, { cover: "q50", action: a50, expected_entries: hot.q50 }];
  const list = [
    { proposal_id: `b-${tag}`, kind: "broadcast", title: t(`Itinéraire bis à ${name}`, `Alternative route at ${name}`), details: t(`Écrans et application.${avoid}`, `Screens and app.${avoid}`), forecast: f,
      options: two(t("Écrans des gares voisines et application, toute la soirée", "Screens at nearby stations and the app, all evening"), t("Écrans de la gare seule, au pic", "Screens at this station only, at the peak")), recommended: "q90",
      risk: t("Les voyageurs redirigés chargent la ligne conseillée : la surveiller.", "Redirected travelers load the advised line: watch it.") },
    { proposal_id: `s-${tag}`, kind: "staff", title: t(`Agents aux sorties de ${name}`, `Staff at the ${name} exits`), details: t("Pour répartir les flux entre les lignes.", "To split the flows between lines."), forecast: f,
      options: two(t("Renfort dimensionné pour le pire probable", "Staff sized for the worst likely case"), t("Renfort dimensionné pour le cas médian", "Staff sized for the median case")), recommended: "q50",
      risk: t("Agents pris sur d'autres gares pendant le pic.", "Staff taken from other stations during the peak.") },
  ];
  if (crowd.venue) list.splice(1, 0, { proposal_id: `t-${tag}`, kind: "extra_trains", title: t(`Rames en renfort près de ${crowd.venue.name}`, `Extra trains near ${crowd.venue.name}`), details: t("Sur la ligne la plus proche de la salle, à la sortie.", "On the line closest to the venue, at the exit."), forecast: f,
    options: two(t("Renfort de rames pour le pire probable", "Extra trains for the worst likely case"), t("Renfort de rames pour le cas médian", "Extra trains for the median case")), recommended: "q90",
    risk: t("Un conducteur doit être d'astreinte.", "A driver must be on standby.") });
  return list;
}

/* The run as the contract shapes it, built from the scenario on screen while the orchestrator does not answer. */
function localRun(sc, crowd, summary, t) {
  const v = crowd.venue;
  const trigger = [v && t(`${eventName(v, "fr")} à ${v.name}`, `${eventName(v, "en")} at ${v.name}`),
    sc.weather?.pluie && t("pluie", "rain"), sc.weather?.ferie && t("jour férié", "bank holiday"),
    sc.outage && t(`${lineName(sc.outage, t)} interrompue`, `${lineName(sc.outage, t)} down`), sc.closed && t(`Incident à ${sc.closed.name}`, `Incident at ${sc.closed.name}`)].filter(Boolean).join(" · ") || t("Journée ordinaire", "Ordinary day");
  const plan = [
    { step: 1, agent: "context", goal: t("Événements, météo et calendrier du jour", "Events, weather and calendar for the day") },
    { step: 2, agent: "forecast", goal: t(`Entrées des ${summary.data.stations} gares, avec leur fourchette`, `Entries at the ${summary.data.stations} stations, with their range`) },
    ...(sc.outage ? [{ step: 3, agent: "disruption", goal: t("Reporter la charge de la ligne coupée sur les gares à moins de 600 m", "Move the closed line's load to stations within 600 m") }] : []),
    { step: 4, agent: "critic", goal: t("Écarter les fourchettes trop larges et les lignes en panne", "Reject ranges too wide and disrupted lines") },
    { step: 5, agent: "drafter", goal: t("Préparer les actions pour l'opérateur", "Draft the actions for the operator") },
  ];
  const steps = [{ agent: "forecast", tool: "forecast_station_days", args: { model: summary.model.replace("mistralai/", "") },
    sql: "-- requête type, pas celle de ce run\nSELECT station_id, day, sum(nb_vald) AS entries FROM ridership_daily GROUP BY station_id, day",
    timestral_call: `forecaster.forecast(context, prediction_length=${summary.horizon_days})` }];
  return { trigger, plan, steps, cost_usd: null, latency_ms: null, langfuse_trace_url: null };
}

function StationDetail({ r, summary, day, date, onBack, sc, venue }) {
  const { t } = useT();
  const s = r.s, ts = s.test, days = summary.test_dates.length;
  return (
    <section className="detail-gare">
      <button type="button" className="retour" onClick={onBack}>{t("Retour", "Back")}</button>
      <p className="badges">{s.lines.filter((l) => l.short).slice(0, 8).map((l) => <Badge key={l.name} line={l} />)}</p>
      <h2>{pretty(s.name)}</h2>
      <p className="lieu">{s.district || s.town} · {s.postcodes[0]}</p>
      <p className="grand">{n(r.q50)} <small>{t("entrées prévues", "forecast entries")}, {dayName(date)}</small></p>
      <p className="ecart"><b>{pct(r.ratio - 1)}</b> {t(`par rapport à un ${dayName(date, { weekday: "long" })} habituel`, `vs a usual ${dayName(date, { weekday: "long" })}`)}{r.extra ? <>{t(` · dont ${n(r.extra)} venus de la ligne en panne`, ` · incl. ${n(r.extra)} from the line that is down`)} <span className="estime">{t("estimé", "estimate")}</span></> : ""}</p>
      <Range q10={r.q10} q50={r.q50} q90={r.q90} usual={r.u} />
      <Causes r={r} sc={sc} venue={venue} />
      <Chart station={s} day={day} boost={r.q50 / s.forecast.q50[day]} summary={summary} />
      <p className="note-test">{t(`Testé sur ${days} jours cachés : ${n(ts.error)} entrées d'erreur moyenne, contre ${n(ts.naive_error)} en recopiant la semaine d'avant.`, `Tested on ${days} hidden days: mean error ${n(ts.error)} entries, against ${n(ts.naive_error)} when copying last week.`)}</p>
    </section>
  );
}
