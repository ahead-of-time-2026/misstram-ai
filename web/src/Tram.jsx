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

/* MissTram's head, pixel for pixel the top of the big sprite (cap with its badge, face, eyes, nose, collar),
   shown at the window once aboard, at two screen pixels per sprite pixel. */
const HEAD = ["...nnnnn....", "..nnnwnnn...", ".mmmmmmmmm..", ".lloooooold.", ".llokokoood.", ".loookooood.", "..ccccccc..."];
const HEAD_INK = { n: "#1b2a8a", w: "#ffffff", m: "#0c1440", l: "#ff6d20", o: "#ff8005", d: "#fa5314", c: "#2338d9", k: "#16161f" };

/* The boarding car for the search scene: a door that opens and closes, and a large window where MissTram's head
   shows once aboard. Drawn on a 34 x 12 pixel grid, scaled by the caller's CSS. */
export function Rame({ size = 3 }) {
  const px = (x, y, w, h, fill, cls) => <rect className={cls} x={x} y={y} width={w} height={h} fill={fill} />;
  return (
    <svg className="rame" width={34 * size} height={12 * size} viewBox="0 0 34 12" shapeRendering="crispEdges" aria-hidden="true">
      {px(1, 0, 32, 1, "#0c1440")}
      {px(0, 1, 34, 10, "#2338d9")}
      {px(0, 1, 1, 10, "#0c1440")}{px(33, 1, 1, 10, "#0c1440")}{px(0, 10, 34, 1, "#0c1440")}
      {px(0, 8, 34, 1, "#ff8005")}
      {px(1, 2, 3, 4, "#e9ecff")}{px(23, 2, 4, 4, "#e9ecff")}{px(29, 2, 3, 4, "#e9ecff")}
      {px(12, 2, 9, 6, "#e9ecff")}
      {/* MissTram at the window, drawn like the big sprite: ears beside the controller's cap and its white badge,
          two eyes, the nose between them, the blue collar. */}
      <svg x="12" y="2" width="9" height="6" overflow="hidden">
        <g className="tete-a-bord"><g transform="translate(0.333 0.333) scale(0.6667)">
          {HEAD.flatMap((r, y) => [...r].map((q, x) => (HEAD_INK[q] ? <rect key={`${x}-${y}`} x={x} y={y} width="1" height="1" fill={HEAD_INK[q]} /> : null)))}
        </g></g>
      </svg>
      {px(5, 2, 6, 8, "#0c1440")}
      {px(5, 2, 3, 8, "#9fb0ff", "porte porte-g")}{px(8, 2, 3, 8, "#9fb0ff", "porte porte-d")}
      {px(5, 2, 6, 0.6, "#0c1440")}{px(7, 0.2, 2, 0.6, "#ff8005", "voyant")}
      {px(4, 11, 3, 1, "#060a2c")}{px(27, 11, 3, 1, "#060a2c")}
    </svg>
  );
}
