import { StrictMode, lazy, Suspense } from "react";
import { createRoot } from "react-dom/client";

/* One URL per side of the app: / for the traveler (a phone), /operator for the operator (a desk).
   /v1 keeps the first dark version, untouched. Each loads only its own stylesheet. */
const path = window.location.pathname;
const View = path.startsWith("/v1")
  ? lazy(() => import("./v1/styles.css").then(() => import("./v1/App.jsx")))
  : path.startsWith("/operator")
    ? lazy(() => import("./minimal.css").then(() => Promise.all([import("./map.css"), import("./operator.css")])).then(() => import("./Operator.jsx")))
    : lazy(() => import("./minimal.css").then(() => import("./traveler.css")).then(() => import("./Traveler.jsx")));

createRoot(document.getElementById("root")).render(
  <StrictMode><Suspense fallback={null}><View /></Suspense></StrictMode>,
);
