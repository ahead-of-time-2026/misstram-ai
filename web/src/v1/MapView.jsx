import { useMemo, useRef, useState } from "react";
import { Badge } from "./parts.jsx";

const fmt = new Intl.NumberFormat("fr-FR");
const pct = (v) => `${v >= 0 ? "+" : "−"}${Math.abs(Math.round(v * 100))} %`;

/* The network drawn by us, not a tile server: official line colours, stations as squares.
   A square grows and warms up with the forecast crowd compared with a usual day of the same kind. */
const LAT0 = 48.86, KX = Math.cos((LAT0 * Math.PI) / 180), SCALE = 4000;
export const px = (lon, lat) => [(lon - 2.35) * KX * SCALE, -(lat - LAT0) * SCALE];
const START = { x: -440, y: -300, w: 880, h: 600 };

export function heat(ratio) {
  if (ratio == null || !Number.isFinite(ratio)) return "var(--eteint)";
  if (ratio >= 1.6) return "var(--deborde)";
  if (ratio >= 1.25) return "var(--charge)";
  if (ratio >= 0.85) return "var(--normal)";
  return "var(--calme)";
}

export default function MapView({ stations, lines, venues, rows, selected, onSelect, alertIds, focus, venue, near, outage }) {
  const named = new Set(venue ? [...rows.values()].filter((r) => r.near && r.s.normal >= 8000).sort((a, b) => b.q50 - a.q50).slice(0, 3).map((r) => r.s.id) : []);
  const [view, setView] = useState(START);
  const [tip, setTip] = useState(null); // what the pointer is on, and where
  const drag = useRef(null);
  const svg = useRef(null);
  const paths = useMemo(() => lines.map((l, i) => ({
    key: i, colour: l.colour, mode: l.mode, line: l.line,
    d: "M" + l.pts.map(([lon, lat]) => px(lon, lat).map((v) => v.toFixed(1)).join(",")).join("L"),
  })), [lines]);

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
  const isDown = (name) => outage && new RegExp(`(^| )${outage}$`).test(name || "");

  const show = (e, what) => { if (!drag.current?.moved) setTip({ ...what, x: e.clientX, y: e.clientY }); };
  const hide = () => setTip(null);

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
      role="img" aria-label="Carte des gares d'Île-de-France et de leur affluence prévue"
    >
      {venue && <circle cx={vx} cy={vy} r={radius} className="zone" />}
      <g className="lignes" strokeWidth={1.7 * unit}>
        {paths.map((p) => <path key={p.key} d={p.d} stroke={p.colour} className={`${p.mode === "METRO" ? "metro" : ""}${isDown(p.line) ? " coupee" : ""}${tip?.kind === "line" && tip.line === p.line ? " survol" : ""}`}
          onPointerEnter={(e) => show(e, { kind: "line", line: p.line, colour: p.colour, mode: p.mode })} onPointerMove={(e) => tip?.kind === "line" && show(e, tip)} onPointerLeave={hide} />)}
      </g>
      {venues.map((v) => {
        const [x, y] = px(v.lon, v.lat), s = 8 * unit, on = venue?.id === v.id;
        return (
          <g key={v.id} className={on ? "salle on" : "salle"} transform={`translate(${x},${y})`} onPointerEnter={(e) => show(e, { kind: "venue", v })} onPointerLeave={hide}>
            <rect x={-s} y={-s} width={2 * s} height={2 * s} strokeWidth={1.4 * unit} />
            <rect x={-s / 3} y={-s / 3} width={(2 * s) / 3} height={(2 * s) / 3} className="coeur" />
            <text y={-s - 6 * unit} fontSize={12 * unit} strokeWidth={4 * unit}>{v.name}</text>
          </g>
        );
      })}
      <g className="gares">
        {stations.map((st) => {
          const r = rows.get(st.id);
          if (!r) return null;
          const [x, y] = px(st.lon, st.lat);
          const s = (2.4 + 3.4 * Math.sqrt(st.normal / 60000) + (r.ratio >= 1.25 ? 2.2 : 0)) * unit;
          const on = selected === st.id, dim = (focus && !focus(r)) || r.down;
          return (
            <g key={st.id} transform={`translate(${x},${y})`} className={dim ? "estompe" : ""}>
              {alertIds.has(st.id) && <rect className="onde" x={-s} y={-s} width={2 * s} height={2 * s} strokeWidth={1.5 * unit} />}
              <rect
                x={-s} y={-s} width={2 * s} height={2 * s} fill={r.down ? "var(--eteint)" : heat(r.ratio)}
                className={on ? "gare choisie" : "gare"} strokeWidth={(on ? 2.6 : 0.9) * unit}
                onClick={() => { if (!drag.current?.moved) onSelect(st.id); }}
                onPointerEnter={(e) => show(e, { kind: "station", r })} onPointerLeave={hide}
              />
              {(on || named.has(st.id)) && (() => {
                const k = [...named].indexOf(st.id), below = k === 1, side = k === 2;
                return <text x={side ? s + 4 * unit : 0} y={below ? s + 13 * unit : side ? 4 * unit : -s - 5 * unit} textAnchor={side ? "start" : "middle"}
                  fontSize={(on ? 12 : 10.5) * unit} strokeWidth={4 * unit} className="nom-gare">{st.name}</text>;
              })()}
            </g>
          );
        })}
      </g>
    </svg>
    {tip && <Tip tip={tip} />}
    </>
  );
}

function Tip({ tip }) {
  const left = Math.min(tip.x + 16, window.innerWidth - 260), top = Math.max(12, tip.y - 12);
  if (tip.kind === "line") {
    const name = tip.line?.replace(/^METRO /, "Ligne ").replace(/^TRAM /, "Tram ") || "Ligne";
    return <div className="info" style={{ left, top }}><p className="info-titre"><span className="trait" style={{ background: tip.colour }} />{name}</p></div>;
  }
  if (tip.kind === "venue") return <div className="info" style={{ left, top }}><p className="etiquette">Salle</p><p className="info-titre">{tip.v.name}</p><p className="info-sous">Touchez « Ce soir » pour annoncer un événement</p></div>;
  const { r } = tip, s = r.s;
  return (
    <div className="info" style={{ left, top }}>
      <p className="info-badges">{s.lines.filter((l) => l.short).slice(0, 6).map((l) => <Badge key={l.name} line={l} />)}</p>
      <p className="info-titre">{s.name}</p>
      <p className="info-sous">{s.district || s.town}</p>
      <p className="info-chiffre"><b>{fmt.format(Math.round(r.q50))}</b> entrées prévues</p>
      <p className="info-sous"><span style={{ color: heat(r.ratio) }}>■</span> {pct(r.ratio - 1)} par rapport à l'habitude{r.near && r.boost > 1 ? " · effet du concert inclus" : ""}{r.down ? " · ligne en panne" : ""}</p>
    </div>
  );
}
