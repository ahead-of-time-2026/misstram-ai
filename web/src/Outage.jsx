import { useEffect, useRef, useState } from "react";
import { Badge, Carreaux } from "./parts.jsx";
import { n } from "./data.js";
import { fromApi as said, useT } from "./i18n.jsx";
import "./outage.css";

/* The jury's outage trigger. The scenarios are precomputed from ClickHouse (scripts/export_outages.py writes
   /data/outages.json): a Timestral run's hourly forecast, with the cut line's load moved to the stations within
   600 m. The page works offline from that file; the agents' proposals replace the derived plan when their API answers. */

export function useOutages(wanted) {
  const [data, setData] = useState(null);
  useEffect(() => {
    if (!wanted || data) return;
    fetch("/data/outages.json").then((r) => r.json()).then(setData).catch(() => setData({ scenarios: [], error: true }));
  }, [wanted, data]);
  return data;
}

export const lineLabel = (label, t) => (label.startsWith("METRO ") ? `${t("Ligne", "Line")} ${label.slice(6)}` : label);

/* A derived proposal in the page's language: French by default, English from its `en` block. */
export function localize(p, lang) {
  if (lang !== "en" || !p.en) return p;
  return { ...p, title: p.en.title, details: p.en.details, risk: p.en.risk, options: p.options.map((o) => ({ ...o, action: p.en.options[o.cover] || o.action })) };
}

/* What the map highlights: the cut line, its closed stations, and the receiving stations with their new ratio. */
export function mapOverlay(sc) {
  if (!sc) return null;
  const closed = new Set(), receivers = new Map();
  for (const s of sc.stations) {
    if (!s.web_id) continue;
    if (s.role === "closed") closed.add(s.web_id);
    if (s.role === "receiving") receivers.set(s.web_id, { ratio: s.ratio_q50, ratio90: s.ratio_q90, red50: s.redirected.q50, red90: s.redirected.q90 });
  }
  return { cut: sc.line, closed, receivers };
}

const KIND = (t) => ({ broadcast: t("Annonce aux voyageurs", "Traveler announcement"), extra_trains: t("Rames en renfort", "Extra trains"), staff: t("Agents en gare", "Station staff") });

export default function OutageModal({ outages, active, stationsById, status, agents, queued, onTrigger, onQueue, onReset, onClose }) {
  const { t, lang } = useT();
  const [picking, setPicking] = useState(!active);
  const [choice, setChoice] = useState(active || null);
  const box = useRef(null);
  const sc = outages?.scenarios?.find((s) => s.id === active);
  const showResult = sc && !picking;

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  useEffect(() => { box.current?.querySelector("button")?.focus(); }, [showResult, !!outages]);

  return (
    <div className="panne-fond" onPointerDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="panne-carte" role="dialog" aria-modal="true" aria-labelledby="panne-titre" ref={box}>
        {!outages ? (
          <div className="panne-attente" aria-busy="true"><i /><i /><i /></div>
        ) : !outages.scenarios?.length ? (
          <>
            <p className="phrase-erreur">{t("Les scénarios de panne ne sont pas disponibles.", "The outage scenarios are not available.")}</p>
            <div className="panne-actions"><button type="button" onClick={onClose}>{t("Fermer", "Close")}</button></div>
          </>
        ) : showResult ? (
          <Result sc={sc} outages={outages} stationsById={stationsById} status={status} agents={agents} queued={queued}
            onQueue={onQueue} onChange={() => { setChoice(sc.id); setPicking(true); }} onReset={onReset} onClose={onClose} />
        ) : (
          <Picker outages={outages} stationsById={stationsById} choice={choice} setChoice={setChoice}
            onTrigger={() => { onTrigger(choice); setPicking(false); }} onClose={onClose} />
        )}
      </div>
    </div>
  );
}

function lineBadge(label, stationsById, sc) {
  for (const s of sc.stations) {
    const w = stationsById.get(s.web_id);
    const l = w?.lines.find((x) => x.name === label);
    if (l) return l;
  }
  return { name: label, short: label.split(" ").pop(), mode: label.split(" ")[0], colour: "#5d6585" };
}

function Picker({ outages, stationsById, choice, setChoice, onTrigger, onClose }) {
  const { t } = useT();
  const p = outages.provenance;
  return (
    <>
      <p className="panne-sur">{t("Jury · scénario de panne", "Jury · outage scenario")}</p>
      <h2 id="panne-titre">{t("Déclencher une panne", "Trigger an outage")}</h2>
      <p className="panne-intro">{t(`Choisissez une ligne coupée. Le report de sa charge est calculé sur la soirée du ${dateLong(p.date, "fr")}, de 17 h à minuit.`, `Pick a line to cut. Its load is moved over the evening of ${dateLong(p.date, "en")}, 17:00 to midnight.`)}</p>
      <ul className="panne-lignes" aria-label={t("Ligne coupée", "Line to cut")}>
        {outages.scenarios.map((sc) => {
          const closed = sc.stations.filter((s) => s.role === "closed").length, recv = sc.stations.filter((s) => s.role === "receiving").length;
          return (
            <li key={sc.id}>
              <button type="button" aria-pressed={choice === sc.id} className={choice === sc.id ? "on" : ""} onClick={() => setChoice(sc.id)}>
                <Badge line={lineBadge(sc.line, stationsById, sc)} />
                <span className="pl-nom">{lineLabel(sc.line, t)}<small>{sc.segment ? `${sc.segment.from} – ${sc.segment.to}` : t("Toute la ligne", "Whole line")}</small></span>
                <span className="pl-n">{t(`${closed} fermée${closed > 1 ? "s" : ""} · ${recv} de report`, `${closed} closed · ${recv} receiving`)}</span>
              </button>
            </li>
          );
        })}
      </ul>
      <p className="source">{t(`Seules les lignes dont la coupure déplace des voyageurs dans le run ${p.model} sont proposées.`, `Only lines whose closure moves travelers in the ${p.model} run are offered.`)}</p>
      <div className="panne-actions">
        <button type="button" className="principal" disabled={!choice} onClick={onTrigger}>{t("Déclencher", "Trigger")}</button>
        <button type="button" onClick={onClose}>{t("Annuler", "Cancel")}</button>
      </div>
    </>
  );
}

function Result({ sc, outages, stationsById, status, agents, queued, onQueue, onChange, onReset, onClose }) {
  const { t, lang } = useT();
  const p = outages.provenance, tot = sc.totals;
  const closed = sc.stations.filter((s) => s.role === "closed");
  const receiving = sc.stations.filter((s) => s.role === "receiving").sort((a, b) => (b.ratio_q90 || 0) - (a.ratio_q90 || 0));
  const inter = sc.stations.filter((s) => s.role === "interchange");
  const useAgents = Array.isArray(agents) && agents.length > 0;
  const plan = useAgents ? agents : sc.plan.map((x) => localize(x, lang));
  const ev = p.event;
  return (
    <>
      <p className="panne-sur">{t("Panne déclenchée · bac à sable", "Outage triggered · sandbox")}</p>
      <h2 id="panne-titre"><Badge line={lineBadge(sc.line, stationsById, sc)} /> {lineLabel(sc.line, t)} {t("coupée", "down")}{sc.segment ? <small>{sc.segment.from} – {sc.segment.to}</small> : null}</h2>
      <p className="panne-intro">
        {t(`${cap(dateLong(p.date, "fr"))}, de 17 h à minuit.`, `${dateLong(p.date, "en")}, 17:00 to midnight.`)}
        {ev && t(` ${ev.title} au ${ev.venue}, coup d'envoi à ${hm(ev.start, "fr")}.`, ` ${ev.title} at ${ev.venue}, kick-off ${hm(ev.start, "en")}.`)}
      </p>
      <dl className="test-chiffres panne-chiffres">
        <div><dt>{t("gares fermées", "stations closed")}</dt><dd>{closed.length}</dd></div>
        <div><dt>{t("voyageurs redirigés, médian", "redirected travelers, median")}</dt><dd>{n(tot.redirected_q50)}</dd></div>
        <div><dt>{t("pire probable (q90)", "worst likely (q90)")}</dt><dd>{n(tot.redirected_q90)}</dd></div>
      </dl>

      <section className="panne-bloc" aria-labelledby="panne-plan">
        <h3 id="panne-plan">{t("Plan d'action proposé", "Proposed action plan")} <span>{plan.length}</span></h3>
        <ul className="panne-plan">
          {plan.map((x) => <Proposal key={x.proposal_id} p={x} />)}
        </ul>
        <p className="source">
          {useAgents ? t("Propositions des agents, en direct.", "Proposals from the agents, live.")
            : status === "checking" ? t("Plan dérivé des chiffres ci-dessous. Les agents sont interrogés.", "Plan derived from the numbers below. Asking the agents.")
            : t("Plan dérivé des chiffres ci-dessous par règles fixes : renfort au-delà de 1,6 fois la soirée sans panne (q90), agents au-delà de 1,25. L'API des agents ne répond pas.", "Plan derived from the numbers below by fixed rules: reinforcement above 1.6 times the evening without the outage (q90), staff above 1.25. The agents' API does not answer.")}
        </p>
        {!useAgents && (
          <button type="button" className="panne-file" disabled={queued} onClick={onQueue}>
            {queued ? t("Ajouté au panneau À valider", "Added to the To approve panel") : t("Ajouter au panneau À valider", "Add to the To approve panel")}
          </button>
        )}
      </section>

      <section className="panne-bloc" aria-labelledby="panne-prev">
        <h3 id="panne-prev">{t("Prévisions recalculées", "Recalculated forecasts")} <span className="estime">{t("estimé", "estimate")}</span></h3>
        <p className="panne-note">{t("Entrées de 17 h à minuit, avant et après la coupure : q10 · q50 · q90.", "Entries from 17:00 to midnight, before and after the closure: q10 · q50 · q90.")}</p>
        <table className="panne-table">
          <thead>
            <tr><th scope="col">{t("Gare", "Station")}</th><th scope="col">{t("Avant", "Before")}</th><th scope="col">{t("Après", "After")}</th><th scope="col">{t("Effet", "Effect")}</th></tr>
          </thead>
          <tbody>
            <Group label={t("Gares fermées", "Closed stations")} />
            {closed.map((s) => <Row key={s.station_id} s={s} stationsById={stationsById} cut={sc.line}
              effect={<span className="pt-ferme">{t("fermée", "closed")}</span>} />)}
            {receiving.length > 0 && <Group label={t("Gares de report", "Receiving stations")} />}
            {receiving.map((s) => <Row key={s.station_id} s={s} stationsById={stationsById} cut={sc.line}
              effect={<><Carreaux ratio={s.ratio_q50} /><span className="pt-plus">+{n(s.redirected.q50)}<small>{t(`jusqu'à +${n(s.redirected.q90)}`, `up to +${n(s.redirected.q90)}`)}</small></span></>} />)}
            {inter.length > 0 && <Group label={t("Correspondances, entrées inchangées", "Interchanges, entries unchanged")} />}
            {inter.map((s) => <Row key={s.station_id} s={s} stationsById={stationsById} cut={sc.line} same
              effect={<span className="pt-quai">{t(`≈ ${n(s.transfer_q50)} changent de quai`, `≈ ${n(s.transfer_q50)} change platform`)}</span>} />)}
          </tbody>
        </table>
      </section>

      <p className="source panne-source">
        {t(`Source : ClickHouse, run ${p.run_id.slice(0, 8)}, ${p.model}, prévisions horaires du ${dateShort(p.forecast_start, "fr")} au ${dateShort(p.forecast_end, "fr")}. Méthode : redistribution par règles du volume Timestral dans un rayon de ${p.radius_m} m (sql/004_redistribution.sql), sommes des quantiles horaires. Scénario par règles, pas une prévision Timestral. Généré le ${dateShort(p.generated_at.slice(0, 10), "fr")}.`,
          `Source: ClickHouse, run ${p.run_id.slice(0, 8)}, ${p.model}, hourly forecasts ${dateShort(p.forecast_start, "en")} to ${dateShort(p.forecast_end, "en")}. Method: rule-based redistribution of Timestral volume within ${p.radius_m} m (sql/004_redistribution.sql), sums of hourly quantiles. A rule-based scenario, not a Timestral forecast. Generated ${dateShort(p.generated_at.slice(0, 10), "en")}.`)}
      </p>
      <div className="panne-actions">
        <button type="button" className="principal" onClick={onClose}>{t("Voir sur la carte", "See on the map")}</button>
        <button type="button" onClick={onChange}>{t("Changer de ligne", "Change line")}</button>
        <button type="button" onClick={onReset}>{t("Rétablir le trafic", "Restore service")}</button>
      </div>
    </>
  );
}

function Group({ label }) {
  return <tr className="pt-groupe"><th scope="rowgroup" colSpan={4}>{label}</th></tr>;
}

function Row({ s, stationsById, cut, effect, same }) {
  const w = stationsById.get(s.web_id);
  const badges = (w?.lines || []).filter((l) => l.short && l.name !== cut).slice(0, 4);
  const q = (x) => `${n(x.q10)} · ${n(x.q50)} · ${n(x.q90)}`;
  return (
    <tr className={`pt-${s.role}`}>
      <th scope="row"><span className="pt-nom">{s.name}</span>{badges.length > 0 && <span className="mini-badges">{badges.map((l) => <Badge key={l.name} line={l} />)}</span>}</th>
      <td>{q(s.before)}</td>
      <td className={same ? "pt-meme" : ""}>{q(s.after)}</td>
      <td className="pt-effet">{effect}</td>
    </tr>
  );
}

/* One proposal, the q90 or q50 size chosen in a segmented control, as in the To approve panel. */
function Proposal({ p }) {
  const { t, lang } = useT();
  const [cover, setCover] = useState(p.recommended || p.options?.[0]?.cover);
  const o = p.options?.find((x) => x.cover === cover) || p.options?.[0];
  return (
    <li className="action">
      <p className="genre">{KIND(t)[p.kind] || p.kind}</p>
      <p className="titre">{said(p.title, lang)}</p>
      {p.details && <p className="detail">{said(p.details, lang)}</p>}
      {p.options?.length > 0 && (
        <div className="choix">
          <div className="segment" role="group" aria-label={t("Dimensionner l'action", "Size the action")}>
            {p.options.map((x) => (
              <button key={x.cover} type="button" aria-pressed={x.cover === o.cover} onClick={() => setCover(x.cover)}>
                {x.cover === "q90" ? t("Pire probable · q90", "Worst likely · q90") : t("Cas médian · q50", "Median · q50")}
                {x.cover === p.recommended && <em>{t("conseillé", "advised")}</em>}
              </button>
            ))}
          </div>
          <p className="quoi">{said(o.action, lang)}</p>
          {o.expected_entries != null && <p className="micro">{t(`${n(o.expected_entries)} entrées de 17 h à minuit (${o.cover})`, `${n(o.expected_entries)} entries, 17:00 to midnight (${o.cover})`)}</p>}
        </div>
      )}
      {p.max_redirected != null && <p className="risque"><b>{t("Plafond", "Cap")}</b> {t(`au plus ${n(p.max_redirected)} voyageurs redirigés`, `at most ${n(p.max_redirected)} redirected travelers`)}</p>}
      {p.risk && <p className="risque"><b>{t("Risque", "Risk")}</b> {said(p.risk, lang)}</p>}
    </li>
  );
}

const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const dateLong = (iso, lang) => new Date(iso + "T12:00:00").toLocaleDateString(lang === "en" ? "en-GB" : "fr-FR", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
const dateShort = (iso, lang) => new Date(iso + "T12:00:00").toLocaleDateString(lang === "en" ? "en-GB" : "fr-FR", { day: "numeric", month: "long", year: "numeric" });
const hm = (ts, lang) => { const [h, m] = ts.slice(11, 16).split(":"); return lang === "en" ? `${h}:${m}` : `${Number(h)} h ${m}`; };
