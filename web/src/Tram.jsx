/* A pixel tram in the app's colours: it crosses its rail whenever MissTram has something new to say.
   Same squares as the mascot; nothing moves when the system asks for less motion. */
const ROWS = [
  "....kkkkkkkkkkkkkkkkkkkk....",
  "...kbbbbbbbbbbbbbbbbbbbbbk..",
  "..kbwwbbwwbbwwbbwwbbwwbbbbk.",
  "..kbwwbbwwbbwwbbwwbbwwbbwbk.",
  "..kbbbbbbbbbbbbbbbbbbbbbbbbk",
  "..koooooooooooooooooooooooook",
  "..kbbbbbbbbbbbbbbbbbbbbbbbbk",
  "...kkddkkkkkkkkkkkkkkkkddkk.",
  "....dd..............dd......",
];
const INK = { k: "#0c1440", b: "#2338d9", w: "#e9ecff", o: "#ff8005", d: "#060a2c" };

export default function Tram({ run = 0, size = 3, bare = false }) {
  const w = ROWS[0].length * size, h = ROWS.length * size;
  if (bare) return (
    <svg className="tram-nu" width={w} height={h} viewBox={`0 0 ${ROWS[0].length} ${ROWS.length}`} shapeRendering="crispEdges" aria-hidden="true">
      {ROWS.flatMap((r, y) => [...r].map((q, x) => (INK[q] ? <rect key={`${x}-${y}`} x={x} y={y} width="1" height="1" fill={INK[q]} /> : null)))}
      <rect className="passager" x="8" y="2" width="2" height="2" fill="#ff8005" />
    </svg>
  );
  return (
    <div className="voie" aria-hidden="true">
      <svg key={run} className="tram" width={w} height={h} viewBox={`0 0 ${ROWS[0].length} ${ROWS.length}`} shapeRendering="crispEdges">
        {ROWS.flatMap((r, y) => [...r].map((q, x) => (INK[q] ? <rect key={`${x}-${y}`} x={x} y={y} width="1" height="1" fill={INK[q]} /> : null)))}
      </svg>
    </div>
  );
}
