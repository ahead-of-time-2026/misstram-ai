import { createContext, useContext, useEffect, useState } from "react";
import { setLocale } from "./data.js";

/* French and English. The choice is kept in localStorage, so the operator's screen and the traveler's phone on the
   same machine switch together; ?lang=en in the address forces it (for a shared link before the pitch). */
const KEY = "misstram-lang";
export const LangContext = createContext("fr");

export function useLangState() {
  const first = () => new URLSearchParams(location.search).get("lang") || localStorage.getItem(KEY) || "fr";
  const [lang, setLang] = useState(() => (first() === "en" ? "en" : "fr"));
  setLocale(lang);
  useEffect(() => {
    const on = (e) => { if (e.key === KEY && (e.newValue === "en" || e.newValue === "fr")) setLang(e.newValue); };
    window.addEventListener("storage", on);
    return () => window.removeEventListener("storage", on);
  }, []);
  useEffect(() => { document.documentElement.lang = lang; }, [lang]);
  const set = (l) => { localStorage.setItem(KEY, l); setLang(l); };
  return [lang, set];
}

/* t("Départ", "From"): the French, then the English. */
export function useT() {
  const lang = useContext(LangContext);
  return { lang, t: (fr, en) => (lang === "en" ? en : fr) };
}

export function LangSwitch({ lang, setLang }) {
  return (
    <div className="langue" role="group" aria-label="Langue · Language">
      {["fr", "en"].map((l) => (
        <button key={l} type="button" aria-pressed={lang === l} className={lang === l ? "on" : ""} onClick={() => setLang(l)}>{l.toUpperCase()}</button>
      ))}
    </div>
  );
}

/* What the agents' API writes in English, said in French: the known formulas only. Anything else is kept as sent. */
const FR = [
  [/^Line (\w+) then line (\w+)$/i, "Ligne $1 puis ligne $2"],
  [/^Line (\w+) then RER (\w+)$/i, "Ligne $1 puis RER $2"],
  [/^Line (\w+) direct$/i, "Ligne $1 directe"],
  [/^(\d+) extra trains? on line (\w+), (\d\d):(\d\d)-(\d\d):(\d\d)$/i, "$1 rame(s) en renfort sur la ligne $2, de $3 h $4 à $5 h $6"],
  [/^Advise line (\w+) for the (match|concert) exit at (.+)$/i, (m, l, k, v) => `Conseiller la ligne ${l} pour la sortie du ${k === "match" ? "match" : "concert"} à ${v}`],
  [/^Line (\w+) disrupted \(injected\)$/i, "Ligne $1 interrompue (incident injecté)"],
  [/^Events, weather, calendar for tonight$/i, "Événements, météo et calendrier de ce soir"],
  [/^Crowd quantiles at the stations around (.+)$/i, "Quantiles d'affluence des gares autour de $1"],
  [/^Move line (\w+) load onto nearby lines$/i, "Reporter la charge de la ligne $1 sur les lignes voisines"],
  [/^Traveler routes and operator proposal$/i, "Trajets des voyageurs et proposition à l'opérateur"],
];
export function fromApi(text, lang) {
  if (!text || lang === "en") return text;
  for (const [re, to] of FR) if (re.test(text)) return text.replace(re, to);
  return text;
}
