import { useMemo, useRef, useState } from "react";
import { Badge } from "./parts.jsx";
import { n, pct, pretty } from "./data.js";
import { useT } from "./i18n.jsx";

export { pretty };

/* The network drawn by us, not a tile server: official line colours, stations as squares.
   A square grows and warms up with the forecast crowd compared with a usual day of the same kind.
   Orange only where a station fills up, red beyond; blue where it empties; ink points for the rest. */
const LAT0 = 48.86, KX = Math.cos((LAT0 * Math.PI) / 180), SCALE = 4000;
export const px = (lon, lat) => [(lon - 2.35) * KX * SCALE, -(lat - LAT0) * SCALE];
const START = { x: -440, y: -300, w: 880, h: 600 };

/* Couleurs de la carte, en valeurs fixes : la charte réserve le rouge au seul débordement. */
export const COULEUR = { calme: "#6f7fe8", charge: "#ff8005", deborde: "#b3300a", texteCharge: "#b44d00" }; // same values as --calme, --charge, --deborde in minimal.css

/* Niveau d'une gare : calme (on se vide), habituel, chargé (+25 % à +60 %), débordé (+60 % et plus). */
export function niveau(ratio) {
  if (ratio == null || !Number.isFinite(ratio)) return "habituel";
  if (ratio >= 1.6) return "deborde";
  if (ratio >= 1.25) return "charge";
  if (ratio < 0.85) return "calme";
  return "habituel";
}

export function heat(ratio) {
  const n = niveau(ratio);
  if (n === "deborde") return COULEUR.deborde;
  if (n === "charge") return COULEUR.charge;
  if (n === "calme") return COULEUR.calme;
  return "var(--encre)";
}

/* `overlay` (the jury's outage scenario, optional): { cut: "METRO 9", closed: Set of ids, receivers: Map id -> { ratio, red50, red90 } }.
   While it is on, only its stations carry a state: the closed ones as hollow squares, the receiving ones by their ratio. */
export default function MapView({ stations, lines, venues, rows, selected, onSelect, focus, venue, near, outage, overlay }) {
  const { t } = useT();
  const [view, setView] = useState(START);
  const [tip, setTip] = useState(null); // what the pointer is on, and where
  const drag = useRef(null);
  const svg = useRef(null);
  const paths = useMemo(() => lines.map((l, i) => ({
    key: i, colour: l.colour, mode: l.mode, line: l.line,
    d: "M" + l.pts.map(([lon, lat]) => px(lon, lat).map((v) => v.toFixed(1)).join(",")).join("L"),
  })), [lines]);

  const items = useMemo(() => stations.flatMap((st) => {
    const r0 = rows.get(st.id);
    if (!r0 || !Number.isFinite(r0.ratio)) return [];
    const [x, y] = px(st.lon, st.lat);
    if (overlay) {
      const rec = overlay.receivers.get(st.id);
      if (overlay.closed.has(st.id)) return [{ st, r: { ...r0, down: true, closed: true }, x, y, n: "coupee" }];
      if (rec) { const r = { ...r0, ratio: rec.ratio, jury: rec }; return [{ st, r, x, y, n: niveau(rec.ratio) }]; }
      return [{ st, r: r0, x, y, n: "habituel" }];
    }
    return [{ st, r: r0, x, y, n: r0.down ? "coupee" : niveau(r0.ratio) }];
  }), [stations, rows, overlay]);

  // La gare qui porte l'anneau et l'étiquette : la gare sélectionnée, sinon la plus chargée.
  const phare = useMemo(() => {
    if (selected && rows.has(selected)) return selected;
    let best = null;
    for (const it of items) {
      if ((it.n === "charge" || it.n === "deborde") && (!best || it.r.ratio > best.r.ratio)) best = it;
    }
    return best ? best.st.id : null;
  }, [items, rows, selected]);

  // Lignes touchées par le scénario : celles des gares chargées, et la ligne en panne.
  const concernees = useMemo(() => {
    const set = new Set(outage ? [outage] : []);
    if (overlay) set.add(overlay.cut.split(" ").pop());
    for (const it of items) {
      if (it.n === "charge" || it.n === "deborde") for (const l of it.st.lines) if (l.short) set.add(l.short);
    }
    return set;
  }, [items, outage, overlay]);
  const scenario = Boolean(venue || outage || overlay);
  const estLigneConcernee = (line) => [...concernees].some((s) => line === s || line?.endsWith(" " + s));

  const zoom = (factor, cx, cy) => setView((v) => {
    const w = Math.min(4000, Math.max(120, v.w * factor)), h = (w * v.h) / v.w;
    return { x: cx - ((cx - v.x) * w) / v.w, y: cy - ((cy - v.y) * h) / v.h, w, h };
  });
  const toMap = (e) => {
    const r = svg.current.getBoundingClientRect();
    return [view.x + ((e.clientX - r.left) / r.width) * view.w, view.y + ((e.clientY - r.top) / r.height) * view.h];
  };
  const unit = view.w / 880;
  const [vx, vy] = venue ? px(venue.lon, venue.lat) : [0, 0];
  const radius = venue ? (near / 1000) * (SCALE / 111) : 0;
  const isDown = (name) => (overlay ? name === overlay.cut : outage && new RegExp(`(^| )${outage}$`).test(name || ""));

  // Demi-côté d'un carré : fonction du ratio pour les gares chargées, point fixe sinon.
  const demi = (it) => (it.n === "charge" || it.n === "deborde") ? (3.4 + 2.2 * Math.min(it.r.ratio - 1, 1)) * unit : 1.6 * unit;
  const estompe = (it) => (focus && !focus(it.r) ? " estompe" : "");

  const show = (e, what) => { if (!drag.current?.moved) setTip({ ...what, x: e.clientX, y: e.clientY }); };
  const hide = () => setTip(null);

  const alertes = items.filter((it) => it.n === "charge" || it.n === "deborde");
  const points = items.filter((it) => it.n === "habituel" || it.n === "calme");
  const coupees = items.filter((it) => it.n === "coupee");
  const ph = items.find((it) => it.st.id === phare) || null;
  const ringS = ph ? Math.max(demi(ph), 3.4 * unit) : 0;
  const labelMasque = ph && venue && Math.hypot(ph.x - vx, ph.y - vy) < 60 * unit;

  return (
    <>
    <svg
      ref={svg} className="carte" viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`} preserveAspectRatio="xMidYMid slice"
      onWheel={(e) => { const [cx, cy] = toMap(e); zoom(e.deltaY > 0 ? 1.15 : 1 / 1.15, cx, cy); }}
      onPointerDown={(e) => { drag.current = { x: e.clientX, y: e.clientY, v: view, moved: false }; }}
      onPointerMove={(e) => {
        const d = drag.current;
        if (!d) return;
        const r = svg.current.getBoundingClientRect();
        const dx = ((e.clientX - d.x) / r.width) * d.v.w, dy = ((e.clientY - d.y) / r.height) * d.v.h;
        if (Math.abs(dx) + Math.abs(dy) > 3 * unit) d.moved = true;
        if (d.moved) setView({ ...d.v, x: d.v.x - dx, y: d.v.y - dy });
      }}
      onPointerUp={() => { setTimeout(() => { drag.current = null; }, 0); }}
      onPointerLeave={() => { drag.current = null; }}
      role="img" aria-label={t("Carte des gares d'Île-de-France et de leur affluence prévue", "Map of Île-de-France stations and their forecast crowding")}
    >
      {venue && <circle cx={vx} cy={vy} r={radius} className="zone" strokeWidth={1 * unit} />}
      <g className="lignes" strokeWidth={1.1 * unit}>
        {paths.map((p) => {
          const coupee = isDown(p.line);
          const ecartee = scenario && !coupee && concernees.size > 0 && !estLigneConcernee(p.line);
          const cls = [p.mode === "METRO" ? "metro" : "", coupee ? "coupee" : "", ecartee ? "ecartee" : "",
            tip?.kind === "line" && tip.line === p.line ? "survol" : ""].filter(Boolean).join(" ");
          return (
            <path key={p.key} d={p.d} stroke={p.colour} className={cls}
              onPointerEnter={(e) => show(e, { kind: "line", line: p.line, colour: p.colour, mode: p.mode })}
              onPointerMove={(e) => tip?.kind === "line" && show(e, tip)} onPointerLeave={hide} />
          );
        })}
      </g>
      {venues.map((v) => {
        const [x, y] = px(v.lon, v.lat), s = 8 * unit, on = venue?.id === v.id;
        const fs = 12 * unit, w = v.name.length * fs * 0.6, ty = -s - 6 * unit;
        return (
          <g key={v.id} className={on ? "salle on" : "salle"} transform={`translate(${x},${y})`} onPointerEnter={(e) => show(e, { kind: "venue", v })} onPointerLeave={hide}>
            <rect className="cadre" x={-s} y={-s} width={2 * s} height={2 * s} strokeWidth={1.4 * unit} />
            <rect className="coeur" x={-s / 3} y={-s / 3} width={(2 * s) / 3} height={(2 * s) / 3} />
            <rect className="pastille" x={-w / 2 - 3 * unit} y={ty - 0.85 * fs - 3 * unit} width={w + 6 * unit} height={1.05 * fs + 6 * unit} />
            <text className="lieu" x={0} y={ty} fontSize={fs}>{v.name}</text>
          </g>
        );
      })}
      <g className="gares">
        {/* Points : habituel (encre à 35 %) et calme (bleu). */}
        {points.map((it) => (
          <circle key={`p${it.st.id}`} cx={it.x} cy={it.y} r={1.6 * unit}
            fill={it.n === "calme" ? COULEUR.calme : "var(--encre)"} opacity={it.n === "calme" ? 1 : 0.35}
            className={`point ${it.n}${estompe(it)}`} />
        ))}
        {/* Halos sous les gares chargées ou débordées. */}
        {alertes.map((it) => (
          <circle key={`h${it.st.id}`} cx={it.x} cy={it.y} r={demi(it) * 2.4}
            fill={it.n === "deborde" ? "rgb(179 48 10 / .14)" : "rgb(255 128 5 / .16)"} className={`halo${estompe(it)}`} />
        ))}
        {/* Carrés pleins : chargé (orange) puis débordé (rouge), dessinés au-dessus des points. */}
        {alertes.map((it) => {
          const s = demi(it);
          return (
            <rect key={`a${it.st.id}`} x={it.x - s} y={it.y - s} width={2 * s} height={2 * s}
              fill={it.n === "deborde" ? COULEUR.deborde : COULEUR.charge} stroke="var(--papier)" strokeWidth={1.2 * unit}
              className={`alerte ${it.n}${estompe(it)}`} />
          );
        })}
        {/* Lignes coupées : carré creux, encre, plein. */}
        {coupees.map((it) => {
          const s = demi(it);
          return (
            <rect key={`c${it.st.id}`} x={it.x - s} y={it.y - s} width={2 * s} height={2 * s}
              fill="var(--papier)" stroke="var(--encre)" strokeWidth={1 * unit} className="coupe" />
          );
        })}
        {/* Anneau unique et étiquette unique : la gare phare. */}
        {ph && <rect className="onde" x={ph.x - ringS} y={ph.y - ringS} width={2 * ringS} height={2 * ringS} strokeWidth={1 * unit} />}
        {ph && !labelMasque && (
          <text x={ph.x} y={ph.y - ringS - 5 * unit} textAnchor="middle" fontSize={11 * unit} strokeWidth={3 * unit} className="nom-gare">
            {pretty(ph.st.name)}
          </text>
        )}
        {/* Zones de survol et de clic, au-dessus de tout. */}
        {items.map((it) => {
          const h = Math.max(demi(it), 3.5 * unit);
          return (
            <rect key={`k${it.st.id}`} className="cible" x={it.x - h} y={it.y - h} width={2 * h} height={2 * h} fill="transparent"
              onClick={() => { if (!drag.current?.moved) onSelect(it.st.id); }}
              onPointerEnter={(e) => show(e, { kind: "station", r: it.r })} onPointerLeave={hide} />
          );
        })}
      </g>
    </svg>
    <div className="cle-bande" aria-label={t("Légende de la carte", "Map legend")}>
      <span><svg className="marque" viewBox="0 0 10 10" aria-hidden="true"><circle cx="5" cy="5" r="4" fill={COULEUR.calme} /></svg>{t("calme", "quieter")}</span>
      <span><svg className="marque" viewBox="0 0 10 10" aria-hidden="true"><circle cx="5" cy="5" r="3.2" fill="var(--encre)" opacity=".35" /></svg>{t("habituel", "usual")}</span>
      <span><svg className="marque" viewBox="0 0 10 10" aria-hidden="true"><rect x="1.5" y="1.5" width="7" height="7" fill={COULEUR.charge} /></svg>{pct(0.25)}</span>
      <span><svg className="marque" viewBox="0 0 10 10" aria-hidden="true"><rect x="1.5" y="1.5" width="7" height="7" fill={COULEUR.deborde} /></svg>{pct(0.6)}</span>
      <span className="cle-pied">{t("Île-de-France, gares du réseau IDFM", "Île-de-France, IDFM rail stations")}</span>
    </div>
    {tip && <Tip tip={tip} />}
    </>
  );
}

function Marque({ ratio }) {
  const n = niveau(ratio);
  if (n === "charge" || n === "deborde") return <svg className="marque" viewBox="0 0 10 10" aria-hidden="true"><rect x="0" y="0" width="10" height="10" fill={heat(ratio)} /></svg>;
  if (n === "calme") return <svg className="marque" viewBox="0 0 10 10" aria-hidden="true"><circle cx="5" cy="5" r="4" fill={COULEUR.calme} /></svg>;
  return <svg className="marque" viewBox="0 0 10 10" aria-hidden="true"><circle cx="5" cy="5" r="3.2" fill="var(--encre)" opacity=".35" /></svg>;
}

function Tip({ tip }) {
  const { t } = useT();
  const left = Math.min(tip.x + 16, window.innerWidth - 260), top = Math.max(12, tip.y - 12);
  if (tip.kind === "line") {
    const name = tip.line?.replace(/^METRO /, t("Ligne ", "Line ")).replace(/^TRAM /, "Tram ") || t("Ligne", "Line");
    return <div className="info" style={{ left, top }}><p className="info-titre"><span className="trait" style={{ background: tip.colour }} />{name}</p></div>;
  }
  if (tip.kind === "venue") return <div className="info" style={{ left, top }}><p className="etiquette">{t("Salle", "Venue")}</p><p className="info-titre">{tip.v.name}</p><p className="info-sous">{t("Annoncez un événement dans la barre des facteurs", "Announce an event in the factors bar")}</p></div>;
  const { r } = tip, s = r.s;
  const texte = niveau(r.ratio) === "charge" || niveau(r.ratio) === "deborde" ? COULEUR.texteCharge : "var(--gris)";
  return (
    <div className="info" style={{ left, top }}>
      <p className="info-badges">{s.lines.filter((l) => l.short).slice(0, 6).map((l) => <Badge key={l.name} line={l} />)}</p>
      <p className="info-titre">{pretty(s.name)}</p>
      <p className="info-sous">{s.district || s.town}</p>
      {r.closed && <p className="info-chiffre"><b>{t("Gare fermée", "Station closed")}</b> {t("par la panne simulée", "by the simulated outage")}</p>}
      {r.closed ? null : r.jury ? (
        <p className="info-chiffre"><b>+{n(r.jury.red50)}</b> {t("voyageurs redirigés, 17 h – minuit", "redirected travelers, 17:00 – midnight")} <span className="estime">{t("estimé", "estimate")}</span></p>
      ) : (
        <p className="info-chiffre"><b>{n(r.q50)}</b> {t("entrées prévues", "forecast entries")} <span className="estime">{t("estimé", "estimate")}</span></p>
      )}
      {r.closed ? null : r.jury ? <p className="info-sous" style={{ color: texte }}><Marque ratio={r.ratio} /> {pct(r.ratio - 1)} {t("par rapport à la soirée sans panne", "vs the evening without the outage")}</p> :
      <p className="info-sous" style={{ color: texte }}><Marque ratio={r.ratio} /> {pct(r.ratio - 1)} {t("par rapport à l'habitude", "vs a usual day")}{r.near && r.boost > 1 ? t(" · effet de l'événement inclus", " · event effect included") : ""}{r.down ? t(" · ligne en panne", " · line down") : ""}</p>}
    </div>
  );
}
