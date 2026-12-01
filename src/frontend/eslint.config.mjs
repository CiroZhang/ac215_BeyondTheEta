// Lints the JavaScript inside index.html (CI: npm ci && npm run lint).
import js from "@eslint/js";
import html from "eslint-plugin-html";
import globals from "globals";

export default [
  js.configs.recommended,
  {
    files: ["**/*.html"],
    plugins: { html },
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "script",
      globals: { ...globals.browser, L: "readonly" }, // L: Leaflet, loaded from unpkg
    },
  },
];
