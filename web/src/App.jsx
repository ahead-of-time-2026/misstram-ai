import { useEffect, useMemo, useState } from "react";
import MapView, { heat } from "./MapView.jsx";
import MissTram from "./MissTram.jsx";
import Tram from "./Tram.jsx";
import { Badge, Chart, DayStrip, Range } from "./parts.jsx";

const fmt = new Intl.NumberFormat("fr-FR");
export const n = (v) => (v == null ? "–" : fmt.format(Math.round(v)));
export const pct = (v) => `${v >= 0 ? "+" : "−"}${Math.abs(Math.round(v * 100))} %`;
export const dayName = (iso, opt = { weekday: "long", day: "numeric", month: "long" }) => new Date(iso + "T12:00:00").toLocaleDateString("fr-FR", opt);
const weekday = (iso) => dayName(iso, { weekday: "long" });
const metres = (a, b) => {
  const k = Math.PI / 180, x = (b.lon - a.lon) * k * Math.cos(((a.lat + b.lat) / 2) * k), y = (b.lat - a.lat) * k;
  return Math.sqrt(x * x + y * y) * 6371000;
};
const NEAR = 1500; // stations within 1.5 km of a venue feel the event

/* A Wednesday is compared with a normal Wednesday: the median of the same weekday over the last 8 weeks. */
export function usual(station, dates, date) {
  const dow = new Date(date + "T12:00:00").getDay();
  const same = station.history.filter((v, i) => v != null && new Date(dates[i] + "T12:00:00").getDay() === dow).sort((a, b) => a - b);
  return same.length ? same[Math.floor(same.length / 2)] : station.normal;
}

/* Three ways home after the concert, by line. Hard-coded as the team's plan allows until the PRIM token arrives;
   how crowded each is comes from the forecast. */
const ROUTES = [
  { id: "14", label: "Ligne 14 directe", steps: [["14", "Bercy"], ["14", "Gare De Lyon"], ["14", "Chatelet"]] },
  { id: "6a", label: "Ligne 6, puis RER A", steps: [["6", "Bercy"], ["6", "Nation"], ["A", "Chatelet-Les Halles"]] },
  { id: "1", label: "À pied, puis ligne 1", steps: [["1", "Gare De Lyon"], ["1", "Bastille"], ["1", "Chatelet"]] },
];

export default function App() {
  const [data, setData] = useState(null);
  const [day, setDay] = useState(3);
  const [mode, setMode] = useState("operateur");
  const [selected, setSelected] = useState(null);
  const [focus, setFocus] = useState(null); // { kind: "line" | "town" | "postcode", value, label }
  const [query, setQuery] = useState("");
  const [venue, setVenue] = useState(null);
  const [outage, setOutage] = useState(null);
  const [weather, setWeather] = useState({});
  const [decisions, setDecisions] = useState({});
  const [playing, setPlaying] = useState(false);
  const [demo, setDemo] = useState(-1);
  const [intro, setIntro] = useState(true);
  const [toast, setToast] = useState(null);
  const say = (text, tone = "info") => {
    const id = Date.now();
    setToast({ text, tone, id });
    setTimeout(() => setToast((t) => (t?.id === id ? null : t)), 3400);
  };

  useEffect(() => {
    Promise.all(["stations", "lines", "summary"].map((f) => fetch(`/data/${f}.json`).then((r) => r.json())))
      .then(([stations, lines, summary]) => setData({ stations, lines, summary }));
  }, []);
  useEffect(() => {
    if (!playing || !data) return;
    const id = setInterval(() => setDay((d) => (d + 1) % data.summary.forecast_dates.length), 1200);
    return () => clearInterval(id);
  }, [playing, data]);
  useEffect(() => setDecisions({}), [day, venue, outage, weather]);

  const view = useMemo(() => {
    if (!data) return null;
    const { stations, summary } = data, date = summary.forecast_dates[day];
    const v = summary.venues.find((x) => x.id === venue);
    const byId = new Map(), byName = new Map();
    for (const s of stations) {
      const u = usual(s, summary.history_dates, date);
      const near = v ? metres(s, v) <= NEAR : false;
      const boost = near && s.peak.days >= 3 ? s.peak.ratio : 1; // only an effect measured on past exceptional days
      const down = outage && s.lines.some((l) => l.short === outage);
      const eff = (id) => (weather[id] && s.effects?.[id] ? s.effects[id].ratio : 1);
      const f = s.forecast, k = boost * eff("pluie") * eff("chaleur") * eff("ferie");
      const row = { s, u, near, boost, down, q10: f.q10[day] * k, q50: f.q50[day] * k, q90: f.q90[day] * k };
      row.ratio = row.q50 / u;
      byId.set(s.id, row);
      byName.set(s.name.toLowerCase(), row);
    }
    return { date, v, byId, byName };
  }, [data, day, venue, outage, weather]);

  const steps = data ? demoSteps(data.summary) : [];
  const go = (i) => {
    if (i < 0 || i >= steps.length) { setDemo(-1); return; }
    const st = steps[i].set;
    if ("day" in st) setDay(st.day);
    if ("venue" in st) setVenue(st.venue);
    if ("outage" in st) setOutage(st.outage);
    if ("weather" in st) setWeather(st.weather);
    if ("mode" in st) setMode(st.mode);
    setSelected(null); setFocus(null); setPlaying(false); setDemo(i); setIntro(false);
  };
  const talk = day + (venue ? 7 : 0) + (outage ? 13 : 0) + (demo + 1) * 17;

  if (!data) return <div className="chargement"><MissTram size={96} /><p>MissTram prend son service…</p></div>;
  const { stations, lines, summary } = data;
  const rows = [...view.byId.values()];
  const inFocus = (r) => !focus || (focus.kind === "line" ? r.s.lines.some((l) => l.short === focus.value)
    : focus.kind === "town" ? r.s.town === focus.value : r.s.postcodes.includes(focus.value));
  const trusted = (r) => r.s.test.error / Math.max(r.s.normal, 1) <= 0.5 && r.ratio < 4; // a station whose own test failed is never put first
  const ranked = rows.filter((r) => inFocus(r) && r.s.normal >= 1500 && Number.isFinite(r.ratio) && trusted(r)).sort((a, b) => b.ratio - a.ratio);
  const alerts = new Set(ranked.filter((r) => r.ratio >= 1.25).slice(0, 14).map((r) => r.s.id));
  const station = selected && view.byId.get(selected);
  const results = search(query, stations);
  const top = ranked[0];

  return (
    <div className="app">
      <MapView stations={stations} lines={lines} venues={summary.venues} rows={view.byId} selected={selected} onSelect={setSelected}
        alertIds={alerts} focus={focus ? (r) => inFocus(r) : null} venue={view.v} near={NEAR} outage={outage} />

      <aside className="gauche">
        <div className="tete">
        <header className="logo">
          <MissTram size={72} talking={talk} />
          <div><h1>MissTram</h1><p>L'affluence de chaque gare, avant qu'il soit trop tard.</p></div>
          <button type="button" className="demo-bouton" onClick={() => go(demo < 0 ? 0 : -1)}>{demo < 0 ? "Démo" : "Quitter"}</button>
        </header>
        <Tram run={talk} />

        <div className="onglets" role="tablist">
          {[["operateur", "Opérateur"], ["voyageur", "Voyageur"]].map(([id, label]) => (
            <button key={id} role="tab" aria-selected={mode === id} className={mode === id ? "actif" : ""} onClick={() => setMode(id)}>{label}</button>
          ))}
        </div>

        <label className="chercher">
          <span className="visuellement-cache">Gare, ville, code postal ou ligne</span>
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Gare, ville, code postal, ligne…" />
        </label>
        </div>
        {results.length > 0 && (
          <ul className="resultats">
            {results.map((r) => (
              <li key={r.key}>
                <button type="button" onClick={() => { setQuery(""); if (r.kind === "station") { setSelected(r.value); setFocus(null); } else { setFocus(r); setSelected(null); } }}>
                  {r.badge}<span className="quoi">{r.label}</span><span className="type">{r.type}</span>
                </button>
              </li>
            ))}
          </ul>
        )}

        {focus && (
          <section className="selection">
            <header><p className="etiquette">{focus.type}</p><h2>{focus.label}</h2><button type="button" className="fermer" onClick={() => setFocus(null)} aria-label="Retirer le filtre">×</button></header>
            <p className="resume">{ranked.length} gares · {n(ranked.reduce((a, r) => a + r.q50, 0))} entrées prévues {dayName(view.date, { weekday: "long" })}</p>
            <ol className="classement">
              {ranked.slice(0, 7).map((r) => (
                <li key={r.s.id}><button type="button" onClick={() => setSelected(r.s.id)}>
                  <i style={{ background: heat(r.ratio) }} /><span className="nom">{r.s.name}</span><span className="val">{pct(r.ratio - 1)}</span>
                </button></li>
              ))}
            </ol>
          </section>
        )}

        <section className="scenario">
          <p className="etiquette">Ce qui change la journée</p>
          <div className="famille">
            <p className="famille-nom">Météo</p>
            <div className="puces">
              {[["pluie", "Pluie"], ["chaleur", "Canicule"]].map(([id, label]) => (
                <button key={id} type="button" className={weather[id] ? "puce on" : "puce"} aria-pressed={!!weather[id]}
                  onClick={() => { const on = !weather[id]; setWeather((w) => ({ ...w, [id]: on })); const f = summary.factors[id]; say(on ? `${label} : ${pct(f.network - 1)} sur le réseau, mesuré sur ${f.days} jours réels` : `${label} retirée`); }}>{label}</button>
              ))}
            </div>
          </div>
          <div className="famille">
            <p className="famille-nom">Calendrier</p>
            <div className="puces">
              <button type="button" className={weather.ferie ? "puce on" : "puce"} aria-pressed={!!weather.ferie}
                onClick={() => { const on = !weather.ferie; setWeather((w) => ({ ...w, ferie: on })); const f = summary.factors.ferie; say(on ? `Jour férié : ${pct(f.network - 1)} sur le réseau, mesuré sur ${f.days} fériés réels` : "Jour ordinaire"); }}>Jour férié</button>
            </div>
          </div>
          <div className="famille">
            <p className="famille-nom">Événement</p>
            <div className="puces">
              {summary.venues.map((v) => (
                <button key={v.id} type="button" className={venue === v.id ? "puce on" : "puce"} aria-pressed={venue === v.id} onClick={() => { const on = venue !== v.id; setVenue(on ? v.id : null); say(on ? `Événement annoncé à ${v.name}` : "Événement retiré"); }}>{v.name}</button>
              ))}
            </div>
          </div>
          <div className="famille">
            <p className="famille-nom">Panne</p>
            <div className="puces">
              {["13", "14", "A"].map((l) => (
                <button key={l} type="button" className={outage === l ? "puce panne on" : "puce panne"} aria-pressed={outage === l} onClick={() => { const on = outage !== l; setOutage(on ? l : null); say(on ? `${/\d/.test(l) ? "Ligne" : "RER"} ${l} en panne : les propositions l'évitent` : "Trafic rétabli", on ? "alerte" : "info"); }}>
                  {/\d/.test(l) ? `Ligne ${l}` : `RER ${l}`}
                </button>
              ))}
            </div>
          </div>
        </section>
      </aside>

      <aside className="droite">
        {station ? (
          <StationCard r={station} summary={summary} day={day} date={view.date} onClose={() => setSelected(null)} />
        ) : mode === "operateur" ? (
          <Operator say={say} weather={weather} top={top} ranked={ranked} view={view} venue={view.v} outage={outage} decisions={decisions} setDecisions={setDecisions} />
        ) : (
          <Traveler view={view} venue={view.v} outage={outage} />
        )}
      </aside>

      <div className="annonces" aria-live="polite">
        {demo >= 0 && (
          <div className="demo" role="status">
            <MissTram size={44} talking={demo + 1} />
            <p><span className="etiquette">Démo · {demo + 1} sur {steps.length}</span>{steps[demo].say}</p>
            <button type="button" className="oui" onClick={() => go(demo + 1)}>{demo + 1 < steps.length ? "Suivant" : "Terminer"}</button>
          </div>
        )}
        {toast && <p key={toast.id} className={`toast ${toast.tone}`}>{toast.text}</p>}
      </div>

      {intro && (
        <div className="accueil" role="dialog" aria-modal="true" aria-labelledby="accueil-titre">
          <div className="carte-accueil">
            <MissTram size={132} talking={1} />
            <Tram run={1} size={4} />
            <h2 id="accueil-titre">Samedi soir, 23 h. Vingt mille personnes sortent de l'Accor Arena.</h2>
            <p>Les quais de Bercy vont déborder. Personne ne l'a vu venir.</p>
            <p><strong>MissTram, si.</strong> Elle prévoit l'affluence de chaque gare d'Île-de-France une semaine avant, propose quoi faire, et attend toujours le feu vert d'un humain.</p>
            <div className="choix">
              <button type="button" className="oui" onClick={() => go(0)}>Lancer la démo</button>
              <button type="button" className="non" onClick={() => setIntro(false)}>Explorer la carte</button>
            </div>
            <p className="petit">{n(summary.data.rows)} validations réelles · {summary.data.stations} gares · prévisions Timestral</p>
          </div>
        </div>
      )}

      <footer className="bas">
        <DayStrip dates={summary.forecast_dates} dataEnd={summary.data.to} day={day} setDay={(i) => { setDay(i); setPlaying(false); }} playing={playing} setPlaying={setPlaying}
          load={summary.forecast_dates.map((d, i) => rows.filter((r) => r.s.normal >= 1500 && (r.s.forecast.q50[i] * r.boost) / usual(r.s, summary.history_dates, d) >= 1.25).length)} />
        <p className="preuve">
          <strong>{n(summary.data.rows)}</strong> validations réelles (Île-de-France Mobilités) · <strong>{summary.data.stations}</strong> gares · prévisions Timestral ·
          {" "}testé sur 14 jours cachés : <strong>{Math.round(summary.test.gain * 100)} %</strong> plus juste que la semaine d'avant, vrai chiffre dans la fourchette <strong>{Math.round(summary.test.inside_80 * 100)} %</strong> du temps
        </p>
      </footer>

      <ul className="legende" aria-label="Légende">
        <li><i style={{ background: "var(--calme)" }} />Plus calme</li>
        <li><i style={{ background: "var(--normal)" }} />Comme d'habitude</li>
        <li><i style={{ background: "var(--charge)" }} />+25 %</li>
        <li><i style={{ background: "var(--deborde)" }} />+60 %</li>
      </ul>
    </div>
  );
}

function demoSteps(summary) {
  const sat = Math.max(0, summary.forecast_dates.findIndex((d) => new Date(d + "T12:00:00").getDay() === 6));
  const when = dayName(summary.forecast_dates[sat]);
  return [
    { say: `${when[0].toUpperCase() + when.slice(1)}. Je prévois l'affluence des ${summary.data.stations} gares, chacune avec sa fourchette.`, set: { day: sat, venue: null, outage: null, weather: {}, mode: "operateur" } },
    { say: "Concert ce soir à l'Accor Arena. Les gares autour s'allument, avec l'effet mesuré sur leurs soirs exceptionnels passés.", set: { venue: "bercy" } },
    { say: "Le jury annonce la ligne 14 en panne. Mes propositions l'évitent, et attendent votre validation.", set: { outage: "14" } },
    { say: "Côté voyageur : les trajets se reclassent, du moins bondé au plus bondé.", set: { mode: "voyageur" } },
  ];
}

function search(q, stations) {
  q = q.trim().toLowerCase();
  if (q.length < 1) return [];
  const out = [], seen = new Set();
  const add = (r) => { if (!seen.has(r.key) && out.length < 8) { seen.add(r.key); out.push(r); } };
  const lineQ = q.replace(/^(ligne|metro|métro|rer|tram|ter)\s*/, "");
  for (const s of stations) for (const l of s.lines) {
    if (l.short && l.short.toLowerCase() === lineQ) {
      const name = l.mode === "RER" ? `RER ${l.short}` : l.mode === "METRO" ? `Ligne ${l.short}` : l.mode === "TRAMWAY" ? `Tram ${l.short}` : l.name;
      add({ key: `l${l.mode}${l.short}`, kind: "line", value: l.short, label: name, type: "Ligne", badge: <Badge line={l} /> });
    }
  }
  if (/^\d{2,5}$/.test(q)) for (const s of stations) for (const c of s.postcodes) if (c.startsWith(q)) add({ key: `p${c}`, kind: "postcode", value: c, label: c, type: "Code postal", badge: <span className="pastille-vide">CP</span> });
  for (const s of stations) if (s.town && s.town.toLowerCase().startsWith(q)) add({ key: `t${s.town}`, kind: "town", value: s.town, label: s.town, type: "Ville", badge: <span className="pastille-vide">◼</span> });
  for (const s of stations) if (s.name.toLowerCase().includes(q)) add({ key: `s${s.id}`, kind: "station", value: s.id, label: s.name, type: s.town, badge: <span className="pastille-vide">●</span> });
  return out;
}

function Operator({ top, ranked, view, venue, outage, decisions, setDecisions, say, weather }) {
  const factors = [weather.pluie && "pluie", weather.chaleur && "canicule", weather.ferie && "jour férié"].filter(Boolean);
  const near = ranked.filter((r) => r.near).sort((a, b) => b.q90 - b.u - (a.q90 - a.u));
  const hot = venue ? near[0] : top;
  const steps = [
    ["Orchestrateur", "Mistral Large 4", venue ? `Concert à ${venue.name} ${weekday(view.date)} : je lance les agents.` : "Lecture du réseau pour la journée."],
    ["Contexte", "Mistral Small", [venue && `concert : ${near.length} gares à moins de 1,5 km`, factors.length && `${factors.join(", ")} : effet mesuré gare par gare sur l'année`].filter(Boolean).join(" · ") || "Journée ordinaire, rien d'annoncé."],
    ["Prévision", "Timestral", `${ranked.length} gares prévues, avec leur fourchette.`],
    ["Critique", "Mistral Large 4", outage ? `Ligne ${outage} en panne : aucune proposition ne l'utilise.` : "Fourchettes vérifiées avant d'agir."],
    ["Rédacteur", "Mistral Small", "Propositions prêtes, en attente d'un humain."],
  ];
  const actions = hot ? [
    { id: "annonce", title: `Annoncer un itinéraire bis à ${hot.s.name}`, detail: outage ? `Éviter la ligne ${outage}, interrompue.` : "Sur les écrans des 3 gares voisines et dans l'app, de 22 h 30 à 23 h 30." },
    { id: "agents", title: `Renforcer l'accueil à ${hot.s.name}`, detail: "Agents en gare pour orienter les flux à la sortie." },
    ...(venue ? [{ id: "trains", title: "Demander des rames supplémentaires", detail: "Sur la ligne la plus proche de la salle, de 22 h 45 à 23 h 15." }] : []),
  ] : [];
  return (
    <div className="operateur">
      <div className="bulle">
        <p className="etiquette">MissTram, contrôleuse</p>
        {hot ? <p className="dit"><strong>{hot.s.name}</strong> : {n(hot.q50)} entrées prévues {weekday(view.date)}, <strong>{pct(hot.ratio - 1)}</strong> par rapport à un {weekday(view.date)} normal.</p>
          : <p className="dit">Journée calme sur le réseau.</p>}
        {hot && <Range q10={hot.q10} q50={hot.q50} q90={hot.q90} usual={hot.u} />}
      </div>
      <ol className="etapes" aria-label="Ce que font les agents">
        {steps.map(([who, model, what], i) => (
          <li key={who} style={{ "--i": i }}><span className="qui">{who}<em>{model}</em></span><span>{what}</span></li>
        ))}
      </ol>
      <ul className="actions">
        {actions.map((a) => (
          <li key={a.id} className={decisions[a.id] ? `action ${decisions[a.id]}` : "action"}>
            <p className="titre">{a.title}</p>
            <p className="detail">{a.detail}</p>
            {decisions[a.id] ? (
              <p className="decide">{decisions[a.id] === "oui" ? "Validé · envoyé au bac à sable, rien n'est diffusé pour de vrai" : decisions[a.id] === "modif" ? "À modifier · renvoyé au rédacteur" : "Refusé · rien n'est envoyé"}</p>
            ) : (
              <div className="boutons">
                <button type="button" className="oui" onClick={() => { setDecisions((d) => ({ ...d, [a.id]: "oui" })); say("Validé · envoyé au bac à sable, rien n'est diffusé pour de vrai", "ok"); }}>Valider</button>
                <button type="button" className="non" onClick={() => { setDecisions((d) => ({ ...d, [a.id]: "modif" })); say("Renvoyé au rédacteur pour modification"); }}>Modifier</button>
                <button type="button" className="non" onClick={() => { setDecisions((d) => ({ ...d, [a.id]: "non" })); say("Refusé · rien n'est envoyé"); }}>Refuser</button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Traveler({ view, venue, outage }) {
  const options = ROUTES.map((r) => {
    const rows = r.steps.map(([, name]) => view.byName.get(name.toLowerCase())).filter(Boolean);
    const worst = rows.reduce((m, x) => (x.ratio > m.ratio ? x : m), rows[0] || { ratio: 1 });
    const blocked = outage && r.steps.some(([l]) => l === outage);
    return { ...r, rows, worst, blocked };
  }).sort((a, b) => (a.blocked - b.blocked) || (a.worst.ratio - b.worst.ratio));
  return (
    <div className="voyageur">
      <div className="bulle">
        <p className="etiquette">MissTram, contrôleuse</p>
        <p className="dit">{venue ? `Après le concert à ${venue.name}, pour rejoindre Châtelet :` : "De Bercy à Châtelet, ce soir :"}</p>
        <p className="fourchette">Classés du moins bondé au plus bondé, selon la prévision de chaque gare traversée.</p>
      </div>
      <ol className="trajets">
        {options.map((o, i) => (
          <li key={o.id} className={o.blocked ? "trajet bloque" : i === 0 ? "trajet meilleur" : "trajet"}>
            <p className="rang">{o.blocked ? "×" : i + 1}</p>
            <div>
              <p className="titre">{o.label}</p>
              <p className="lignes-du-trajet">{o.steps.map(([l, s], j) => <span key={j}>{s.replace(/-/g, " ")}{j < o.steps.length - 1 ? " → " : ""}</span>)}</p>
              <p className="detail">{o.blocked ? `Ligne ${outage} en panne : trajet écarté.` : `Point le plus chargé : ${o.worst.s?.name ?? "–"}, ${pct((o.worst.ratio ?? 1) - 1)}.`}</p>
            </div>
          </li>
        ))}
      </ol>
      <p className="note">Trajets fixés pour la démo, en attendant le calculateur d'itinéraires de PRIM.</p>
    </div>
  );
}

function StationCard({ r, summary, day, date, onClose }) {
  const s = r.s, t = s.test;
  return (
    <section className="fiche" aria-label={s.name}>
      <button type="button" className="fermer" onClick={onClose} aria-label="Fermer">×</button>
      <p className="lignes-badges">{s.lines.filter((l) => l.short).slice(0, 8).map((l) => <Badge key={l.name} line={l} />)}</p>
      <h2>{s.name}</h2>
      <p className="ou">{s.district || s.town} · {s.postcodes[0]}</p>
      <p className="quand">{dayName(date)}</p>
      <p className="chiffre"><i style={{ background: heat(r.ratio) }} />{n(r.q50)}<small>entrées prévues</small></p>
      <p className="entre"><strong>{pct(r.ratio - 1)}</strong> par rapport à un {weekday(date)} normal</p>
      <Range q10={r.q10} q50={r.q50} q90={r.q90} usual={r.u} />
      {r.near && r.boost > 1 && <p className="evenement">Concert : ×{r.boost.toLocaleString("fr-FR")} mesuré sur ses {s.peak.days} jours exceptionnels de l'année.</p>}
      <Chart station={s} day={day} boost={r.boost} summary={summary} />
      <p className="test">Testé sur 14 jours cachés : erreur moyenne de {n(t.error)} entrées, contre {n(t.naive_error)} en recopiant la semaine d'avant. Le vrai chiffre était dans la fourchette {Math.round(t.inside_80 * 100)} % du temps.</p>
    </section>
  );
}
