// Lints the JavaScript inside index.html, helpers.js and the tests (CI: npm ci && npm run lint).
import js from "@eslint/js";
import html from "eslint-plugin-html";
import globals from "globals";

// helpers.js is loaded before the page's script, so the page uses these by name.
const HELPERS = ["fmt", "toMinute", "esc", "boston", "busNumbers", "reliability", "moves", "positionAt", "stopName", "journey"];

export default [
  js.configs.recommended,
  {
    files: ["**/*.html"],
    plugins: { html },
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "script",
      globals: { ...globals.browser, L: "readonly", ...Object.fromEntries(HELPERS.map((n) => [n, "readonly"])) }, // L: Leaflet
    },
  },
  {
    files: ["helpers.js"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "script",
      globals: { ...globals.browser, module: "readonly" }, // module: only defined in Node, for the tests
    },
    rules: { "no-unused-vars": ["error", { varsIgnorePattern: `^(${HELPERS.join("|")})$` }] },
  },
  {
    files: ["tests/**/*.js"],
    languageOptions: { ecmaVersion: "latest", sourceType: "commonjs", globals: globals.node },
  },
];
