// Loads the page's own script (the inline <script> in index.html, exactly as nginx serves it) into Node, so the unit
// tests call the real functions. The browser objects it touches at start-up (the DOM, matchMedia, localStorage, timers,
// fetch, Leaflet) are replaced by a stand-in that accepts anything and does nothing; the functions tested here don't
// use them. Rendering and clicks are covered by the api's browser tests (src/api/tests/test_system.py).
import { readFileSync } from "node:fs";
import vm from "node:vm";

// What it does: An object that answers every property read, call and `new` with itself, and is empty as text.
const anything = new Proxy(function () {}, {
  get: (_, key) => (key === Symbol.toPrimitive ? () => "" : key === Symbol.iterator ? function* () {} : anything),
  apply: () => anything,
  construct: () => anything,
  set: () => true,
});

// What it does: Runs the page's script in a fresh context and gives back the named top-level functions and constants.
export function loadPage(...names) {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
  const context = vm.createContext({
    document: anything, matchMedia: () => ({ matches: false }), localStorage: anything, fetch: () => new Promise(() => {}),
    setInterval: () => 0, setTimeout: () => 0, clearInterval: () => {}, L: anything, scrollTo: () => {},
    location: { search: "", pathname: "/app" }, history: anything, navigator: anything, URL, URLSearchParams, Blob: anything,
    requestAnimationFrame: () => 0, Intl, Date, Math, JSON, Promise, Set, Map, Object, Array, String, Number,
  });
  vm.runInContext(scripts.at(-1)[1], context, { filename: "index.html" });
  // Top-level const/let live in the script's scope, which later scripts in the same context share.
  return vm.runInContext(`({ ${names.join(", ")} })`, context);
}
