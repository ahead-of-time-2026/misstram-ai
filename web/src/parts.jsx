import { useT } from "./i18n.jsx";
/* The range drawn: q10 to q90 as a bar, the forecast as a square, the usual day as a tick. */
export function Range({ q10, q50, q90, usual }) {
  const { t, lang } = useT();
  const lo = Math.min(q10, usual) * 0.92, hi = Math.max(q90, usual) * 1.06, at = (v) => `${((v - lo) / (hi - lo)) * 100}%`;
  const f = new Intl.NumberFormat(lang === "en" ? "en-GB" : "fr-FR"), k = (v) => f.format(Math.round(v));
  return (
    <div className="plage" role="img" aria-label={t(`De ${k(q10)} à ${k(q90)}, prévu ${k(q50)}, habitude ${k(usual)}`, `From ${k(q10)} to ${k(q90)}, forecast ${k(q50)}, usual ${k(usual)}`)}>
      <div className="rail"><span className="zone-q" style={{ left: at(q10), width: `calc(${at(q90)} - ${at(q10)})` }} />
        <span className="hab" style={{ left: at(usual) }} /><span className="med" style={{ left: at(q50) }} /></div>
      <div className="plage-legende"><span>{k(q10)}<em>{t("bas", "low")}</em></span><span className="mil">{k(q50)}<em>{t("prévu", "forecast")}</em></span><span>{k(q90)}<em>{t("haut", "high")}</em></span></div>
      <p className="plage-note"><i className="k-hab" />{t("habitude", "usual")} {k(usual)} · <i className="k-zone" />{t("80 % des cas", "80 % of cases")}</p>
    </div>
  );
}

/* Walking: a pixel walker drawn like the mascot, and how long. */
/* A walker in profile, mid-stride, like road signs: head, leaning body, one arm back, one forward, legs apart.
   Drawn on the mascot's pixel grid. */
const WALKER = [
  ".....kk..",
  ".....kk..",
  ".........",
  "....kkk..",
  "...k.kkk.",
  "..k..kk.k",
  ".....kk..",
  "....k.k..",
  "...k...k.",
  "..k....k.",
  ".k.....k.",
  "k......kk",
];
export function Walk({ minutes, metres }) {
  const { t } = useT();
  const far = metres ? Math.round(metres / 50) * 50 : null;
  return (
    <span className="marche" title={far ? t(`À pied, environ ${far} m`, `On foot, about ${far} m`) : t("À pied", "On foot")}>
      <svg viewBox="0 0 9 12" width="10" height="13" shapeRendering="crispEdges" aria-label={t("À pied", "On foot")} role="img">
        {WALKER.flatMap((r, y) => [...r].map((q, x) => (q === "k" ? <rect key={`${x}-${y}`} x={x} y={y} width="1" height="1" fill="currentColor" /> : null)))}
      </svg>
      {minutes != null ? `${minutes} min` : t("à pied", "walk")}
    </span>
  );
}

/* How full, in five squares: the mascot's pixels used as a gauge. One to three in ink, four in orange, five in red. */
export function Carreaux({ ratio = 1 }) {
  const { t } = useT();
  const n = ratio <= 0.85 ? 1 : ratio <= 1.1 ? 2 : ratio <= 1.25 ? 3 : ratio <= 1.6 ? 4 : 5;
  const tone = n >= 5 ? "rouge" : n === 4 ? "orange" : "encre";
  return <span className={`carreaux ${tone}`} role="img" aria-label={t(`Affluence ${n} sur 5`, `Crowding ${n} out of 5`)}>{[1, 2, 3, 4, 5].map((i) => <i key={i} className={i <= n ? "plein" : ""} />)}</span>;
}

/* Small pieces: a line badge readable on any colour, the 14-day strip, the station chart. */

const lum = (hex) => {
  const v = hex.replace("#", "");
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(v.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};

export function Badge({ line }) {
  const ter = /^TER/.test(line.name || "") || /^TER/.test(line.short || "");
  const train = ter || (line.mode === "TRAIN" && !/^[A-Z]$/.test(line.short || "")); // Transilien lines (H, J, K…) keep their colour
  const bg = train ? "#ffffff" : line.colour || "#888888";
  const ink = train ? "#0c1440" : lum(bg) > 0.38 ? "#0c1440" : "#ffffff";
  const text = train ? (line.short || "").replace(/^TER\s*/, "").slice(0, 6) || "TER" : line.short;
  const shape = line.mode === "METRO" ? "rond" : line.mode === "RER" ? "carre" : line.mode === "TRAMWAY" ? "tram" : "train";
  return <span className={`badge ${shape}`} style={{ background: bg, color: ink }} title={line.name}>{ter ? <><b>TER</b> {text === "TER" ? "" : text}</> : text}</span>;
}

export function DayStrip({ dates, dataEnd, day, setDay, playing, setPlaying, load }) {
  const most = Math.max(1, ...load);
  const long = (d, o) => new Date(d + "T12:00:00").toLocaleDateString("fr-FR", o).replace(/(^|\s)1 /, "$11er ");
  const chosen = long(dates[day], { weekday: "long", day: "numeric", month: "long" });
  return (
    <div className="frise">
      <p className="frise-tete">
        <strong>{chosen[0].toUpperCase() + chosen.slice(1)}</strong>
        <span>Prévisions du {long(dates[0], { day: "numeric", month: "long" })} au {long(dates.at(-1), { day: "numeric", month: "long", year: "numeric" })}</span>
        <span className="frise-donnees">Données réelles jusqu'au {long(dataEnd, { day: "numeric", month: "long", year: "numeric" })}</span>
        <span className="frise-cle"><i />gares au-dessus de +25 %</span>
      </p>
      <button type="button" className="lecture" onClick={() => setPlaying(!playing)} aria-label={playing ? "Arrêter le défilement" : "Faire défiler les jours"}>
        {playing ? <svg viewBox="0 0 12 12"><rect x="2" y="2" width="3" height="8" /><rect x="7" y="2" width="3" height="8" /></svg>
          : <svg viewBox="0 0 12 12"><path d="M3 1.5v9l7-4.5z" /></svg>}
      </button>
      <ol className="jours">
        {dates.map((d, i) => {
          const x = new Date(d + "T12:00:00"), weekend = x.getDay() === 0 || x.getDay() === 6;
          return (
            <li key={d}>
              <button type="button" className={`jour${i === day ? " actif" : ""}${weekend ? " we" : ""}`} onClick={() => setDay(i)} aria-pressed={i === day}
                aria-label={x.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" })}>
                <span className="sem">{x.toLocaleDateString("fr-FR", { weekday: "short" }).replace(".", "")}</span>
                <span className="num">{x.getDate()}</span>
                <span className="jauge" style={{ "--h": load[i] / most }} />
              </button>
            </li>
          );
        })}
      </ol>
      <p className="mois">{new Date(dates[0] + "T12:00:00").toLocaleDateString("fr-FR", { month: "long", year: "numeric" })}</p>
    </div>
  );
}

export function Chart({ station, day, boost, summary }) {
  const { t } = useT();
  const past = station.history.slice(-28), f = station.forecast, k = boost || 1;
  const q10 = f.q10.map((v) => v * k), q50 = f.q50.map((v) => v * k), q90 = f.q90.map((v) => v * k);
  const W = 320, H = 120, L = 34, cols = past.length + q50.length, w = (W - L) / (cols - 1);
  const vals = [...past, ...q90].filter((v) => v != null);
  const max = Math.max(...vals) * 1.08, min = 0;
  const X = (i) => L + i * w, Y = (v) => H - ((v - min) / (max - min)) * H;
  const line = (arr, off) => arr.map((v, i) => (v == null ? "" : `${i === 0 || arr[i - 1] == null ? "M" : "L"}${X(off + i).toFixed(1)},${Y(v).toFixed(1)}`)).join("");
  const p0 = past.length - 1;
  const band = `M${X(p0)},${Y(past[p0] ?? q50[0])}` + q90.map((v, i) => `L${X(p0 + 1 + i)},${Y(v)}`).join("") + q10.slice().reverse().map((v, i) => `L${X(p0 + q10.length - i)},${Y(v)}`).join("") + "Z";
  const ticks = [max * 0.25, max * 0.5, max * 0.75].map((v) => Math.round(v / 1000) * 1000).filter((v, i, a) => v > 0 && a.indexOf(v) === i);
  const today = X(p0 + 1 + day);
  return (
    <figure className="graphe">
      <svg viewBox={`0 0 ${W} ${H + 18}`} role="img" aria-label={t("Entrées des 4 dernières semaines, puis la prévision et sa fourchette", "Entries over the last 4 weeks, then the forecast and its range")}>
        {ticks.map((v) => <g key={v}><line x1={L} x2={W} y1={Y(v)} y2={Y(v)} className="grille" /><text x={L - 4} y={Y(v) + 3} textAnchor="end">{v >= 1000 ? `${v / 1000} k` : v}</text></g>)}
        <line x1={L} x2={W} y1={Y(station.normal)} y2={Y(station.normal)} className="normale" />
        <path d={band} className="fourch" />
        <path d={line(past, 0)} className="reel" />
        <path d={`M${X(p0)},${Y(past[p0] ?? q50[0])}` + q50.map((v, i) => `L${X(p0 + 1 + i)},${Y(v)}`).join("")} className="prevu" />
        <line x1={X(p0 + 0.5)} x2={X(p0 + 0.5)} y1={0} y2={H} className="coupure" />
        <rect x={today - 4} y={Y(q50[day]) - 4} width={8} height={8} className="point" />
        <text x={L} y={H + 14}>{t("4 semaines réelles", "4 real weeks")}</text>
        <text x={W} y={H + 14} textAnchor="end">{t("prévision Timestral", "Timestral forecast")}</text>
      </svg>
      <figcaption>
        <span><i className="k-reel" />{t("Réel", "Actual")}</span><span><i className="k-prevu" />{t("Prévu", "Forecast")}</span><span><i className="k-fourch" />{t("Fourchette q10 à q90", "Range q10 to q90")}</span><span><i className="k-normale" />{t("Habitude", "Usual")}</span>
      </figcaption>
    </figure>
  );
}
