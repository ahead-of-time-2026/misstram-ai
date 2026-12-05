import { useEffect, useRef } from "react";
import { useLook } from "./look.js";

/* MissTram, the app's controller: the team's pixel cat in a navy cap with a white badge.
   She blinks, her tail beats, and she hops when she has something to say. */
const CAP = ["...nnnnn....", "..nnnwnnn...", ".mmmmmmmmm.."];
const FACE = [".lloooooold.", ".looooooood."];
const COLLAR = "..ccccccc...";
const BODY = [".loooyoood..", ".loooooolld.", "dlloooooood.", "looooollloodd", "dollooooooood"];
const TAILS = [
  [[13, 9], [13, 8], [13, 7], [14, 6], [14, 5], [13, 4]],
  [[13, 9], [13, 8], [14, 7], [14, 6], [13, 5], [12, 4]],
];
const BASE = { y: "#ffffff", n: "#1b2a8a", m: "#0c1440", w: "#ffffff", c: "#2338d9" };
/* Three coats, the same cap: the orange tabby, the black cat (yellow eyes), the white cat. */
const COAT = {
  roux: { o: "#ff8005", l: "#ff6d20", d: "#fa5314", k: "#16161f" },
  nuit: { o: "#2b2e3f", l: "#3b3f55", d: "#1b1d29", k: "#f5d547" },
  neige: { o: "#efece3", l: "#ffffff", d: "#cdc8bb", k: "#16161f" },
};

export default function MissTram({ size = 120, talking = 0, coat }) {
  const look = useLook();
  const INK = { ...BASE, ...(COAT[coat || look.coat] || COAT.roux) };
  const ref = useRef(null);
  const state = useRef({ eyes: 1, tail: 0, hop: 0 });

  useEffect(() => {
    const c = ref.current, g = c.getContext("2d"), dpr = Math.min(window.devicePixelRatio || 1, 3);
    const k = size / 15;
    c.width = size * dpr; c.height = size * dpr; g.setTransform(dpr, 0, 0, dpr, 0, 0);
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const draw = () => {
      const s = state.current;
      g.clearRect(0, 0, size, size);
      const sq = (x, y, q) => { if (INK[q]) { g.fillStyle = INK[q]; g.fillRect(Math.round(x * k), Math.round(y * k), Math.ceil(k), Math.ceil(k)); } };
      const rows = (list, y0) => list.forEach((r, y) => [...r].forEach((q, x) => sq(x, y0 + y, q)));
      const top = 1 - s.hop;
      for (const [x, y] of TAILS[s.tail]) sq(x, top + y, "d");
      rows(CAP, top);
      rows(FACE, top + 3);
      rows([".looooooood."], top + 5);
      rows([COLLAR], top + 6);
      rows(BODY, top + 7);
      if (s.eyes) { sq(4, top + 4, "k"); sq(6, top + 4, "k"); } else {
        g.fillStyle = INK.k;
        for (const x of [4, 6]) g.fillRect(x * k, (top + 4.6) * k, k, Math.max(2, k * 0.3));
      }
      sq(5, top + 5, "k");
    };
    draw();
    if (still) return;
    let t = 0;
    const id = setInterval(() => {
      t += 1;
      const s = state.current;
      s.eyes = t % 28 === 0 ? 0 : 1;
      s.tail = Math.floor(t / 3) % 2;
      draw();
    }, 120);
    return () => clearInterval(id);
  }, [size, coat, look.coat]);

  useEffect(() => {
    if (!talking || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const s = state.current;
    let n = 0;
    const id = setInterval(() => { n += 1; s.hop = n % 2; if (n >= 4) { s.hop = 0; clearInterval(id); } }, 110);
    return () => clearInterval(id);
  }, [talking]);

  return <canvas ref={ref} className="mascotte" style={{ width: size, height: size }} aria-hidden="true" />;
}
