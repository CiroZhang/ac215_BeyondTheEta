// Unit tests for the page's own JavaScript (src/frontend/index.html): times, escaping, route text, the weather line and
// the moving dots. Run: npm test (node --test, no extra packages). CI runs them in the Lint job.
import assert from "node:assert/strict";
import { test } from "node:test";
import { loadPage } from "./load_page.mjs";

const page = loadPage("fmt", "toMinute", "esc", "boston", "busNumbers", "reliability", "basis", "stopName", "journey",
  "weatherSay", "sky", "moves", "positionAt", "HEAVY_SNOW_CM_H");
// Objects made by the page's script belong to its own context, so they are compared as plain JSON.
const same = (actual, expected) => assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected);

// A route as the api sends it: walk to the stop, wait, Bus 66, walk to the door (SEC -> Widener at 8:00).
const BUS_66 = {
  name: "Bus 66", med: 18, p90: 25, level: "Medium", departures: ["08:05"],
  path: [[42.3634, -71.1255], [42.3651, -71.1264], [42.3683, -71.1238], [42.3734, -71.1189], [42.3735, -71.1167]],
  bus: [[1, 3]],
  legs: [
    { label: "Walk to N Harvard St @ Western Ave", med: 5, p90: 6 },
    { label: "Wait for Bus 66", med: 0, p90: 0 },
    { label: "Bus 66 to Harvard", med: 8, p90: 15 },
    { label: "Walk to Widener Library", med: 5, p90: 6 },
  ],
};

// Clock times as riders read them, including after midnight and half-minutes from the model.
test("fmt writes minutes after midnight as a 12-hour clock time", () => {
  assert.equal(page.fmt(0), "12:00 AM");
  assert.equal(page.fmt(8 * 60 + 5), "8:05 AM");
  assert.equal(page.fmt(13 * 60 + 5), "1:05 PM");
  assert.equal(page.fmt(24 * 60 + 30), "12:30 AM");  // the next day's 00:30, as the api writes late-night trips
  assert.equal(page.fmt(8 * 60 + 4.6), "8:05 AM");
});

test("toMinute reads the api's HH:MM times", () => {
  assert.equal(page.toMinute("08:15"), 495);
  assert.equal(page.toMinute("24:10"), 1450);
});

// Text from the api and Gemini goes into the page as HTML, so it must be escaped first.
test("esc escapes HTML so a reply can't inject markup", () => {
  assert.equal(page.esc('<img src="x" onerror=alert(1)> & co'), "&lt;img src=&quot;x&quot; onerror=alert(1)&gt; &amp; co");
});

// The page works out Boston's date and time itself, whatever the visitor's time zone, with daylight saving.
test("boston gives the date and minute in Boston, summer and winter", () => {
  same(page.boston(new Date("2026-07-01T12:30:00Z")), { ymd: "20260701", minute: 8 * 60 + 30 });  // EDT
  same(page.boston(new Date("2026-12-14T13:30:00Z")), { ymd: "20261214", minute: 8 * 60 + 30 });  // EST
  same(page.boston(new Date("2026-12-14T03:00:00Z")), { ymd: "20261213", minute: 22 * 60 });      // still the 13th
});

test("route names give their bus numbers, reliability and basis", () => {
  same(page.busNumbers("Bus 66 → Bus 1"), ["66", "1"]);
  same(page.busNumbers("Walk"), []);
  assert.equal(page.reliability({ level: "High" }), "High reliability");
  assert.equal(page.reliability({ level: null }), "Timetable only");  // the model didn't answer
  assert.equal(page.basis({ bus: null }), "Walking time is steady");
  assert.match(page.basis({ bus: [[0, 1]], level: null }), /timetable only/);
});

test("stopName keeps only the place from a step's label", () => {
  assert.equal(page.stopName("Bus 66 to Harvard"), "Harvard");
  assert.equal(page.stopName("Walk to Widener Library"), "Widener Library");
  assert.equal(page.stopName("Walk to Harvard (Inbound)"), "Harvard");
});

// The assistant's line for a route is built from its steps: walk, catch the bus, ride, get off, walk.
test("journey describes a bus route step by step", () => {
  assert.equal(page.journey(BUS_66),
    "about 5 min on foot to the stop at N Harvard St @ Western Ave, no wait, catch the 8:05 AM bus, ride about 8 min "
    + "(up to 15) and get off at Harvard, then about 5 min on foot to Widener Library");
});

test("journey mentions a tight connection on a two-bus trip", () => {
  const route = { ...BUS_66, name: "Bus 66 → Bus 1", legs: [
    { label: "Walk to N Harvard St @ Western Ave", med: 0, p90: 0 },
    { label: "Bus 66 to Harvard", med: 8, p90: 15 },
    { label: "Wait for Bus 1 (a late first bus can miss it)", med: 3, p90: 3 },
    { label: "Bus 1 to Massachusetts Ave @ Holyoke St", med: 4, p90: 6 },
    { label: "Walk to Widener Library", med: 0, p90: 0 },
  ] };
  const line = page.journey(route);
  assert.match(line, /^board right at N Harvard St @ Western Ave, catch the 8:05 AM bus/);
  assert.match(line, /a 3 min wait, and a late first bus can miss it, change buses, ride about 4 min \(up to 6\)/);
  assert.match(line, /and you're right at Widener Library$/);
});

// The weather line picks the most important warning: heavy snow (which made buses late) before anything else.
test("weatherSay warns about heavy snow first and adapts to the chosen route", () => {
  const snow = page.weatherSay({ code: 73, temp: 28, snow: page.HEAVY_SNOW_CM_H, rain: 0 });
  assert.match(snow, /^Heavy snow right now/);
  const rain = { code: 61, temp: 50, snow: 0, rain: 80 };
  assert.match(page.weatherSay(rain, { leave: 480, best: { bus: null } }), /around 8:00 AM.*hop on the bus/);
  assert.match(page.weatherSay(rain, { leave: 480, best: { bus: [[1, 3]] } }), /umbrella for the walk to the stop/);
  assert.match(page.weatherSay({ code: 0, temp: 20, snow: 0, rain: 0 }), /Brr, 20°F/);
});

test("sky picks the night icon after dark and copes with unknown codes", () => {
  same(page.sky(0, 1), { text: "Clear", icon: "☀️" });
  same(page.sky(0, 0), { text: "Clear", icon: "🌙" });
  same(page.sky(1234), { text: "", icon: "🌡️" });
});

// The "race" animation: each route's dot starts at the origin and reaches the destination at the trip's end; the
// ghost dot (latest time) takes longer, so it is behind the usual dot halfway through.
test("moves and positionAt place a route's dot along its path", () => {
  const usual = page.moves(BUS_66, false), latest = page.moves(BUS_66, true);
  const total = (plan) => plan.reduce((s, m) => s + m.minutes, 0);
  assert.equal(total(usual), BUS_66.med);
  assert.ok(Math.abs(total(latest) - BUS_66.p90) < 1e-9);
  same(page.positionAt(usual, 0), BUS_66.path[0]);
  same(page.positionAt(usual, BUS_66.med), BUS_66.path.at(-1));
  const lat = (plan) => page.positionAt(plan, 9)[0];
  assert.ok(lat(latest) < lat(usual), "the latest-time dot should be behind the usual one");
});
