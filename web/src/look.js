import { useEffect, useState } from "react";

/* The owner's personalisation: which coat MissTram wears and which theme the app uses. Kept in localStorage and
   shared by every screen on the machine; a change made on the phone shows on the operator's desk at once. */
const KEY = "misstram-look";
const DEFAULT = { coat: "roux", theme: "papier" };
export const COATS = ["roux", "nuit", "neige"];
export const THEMES = ["papier", "nuit"];

const read = () => { try { return { ...DEFAULT, ...JSON.parse(localStorage.getItem(KEY)) }; } catch { return DEFAULT; } };
export function setLook(patch) {
  localStorage.setItem(KEY, JSON.stringify({ ...read(), ...patch }));
  window.dispatchEvent(new Event("misstram-look"));
}
export function useLook() {
  const [look, set] = useState(read);
  useEffect(() => {
    const on = () => set(read());
    window.addEventListener("misstram-look", on);
    window.addEventListener("storage", on);
    return () => { window.removeEventListener("misstram-look", on); window.removeEventListener("storage", on); };
  }, []);
  useEffect(() => { document.documentElement.dataset.theme = look.theme; }, [look.theme]);
  return look;
}
