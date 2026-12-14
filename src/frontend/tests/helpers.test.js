// Unit tests for helpers.js, run with Node's built-in test runner: npm test (no browser, no extra packages).
const test = require("node:test");
const assert = require("node:assert/strict");
const h = require("../helpers.js");

// A route as the api sends it: walk to the stop, wait, ride Bus 66, walk to the end. Path points are [lat, lon].
const ROUTE = {
  name: "Bus 66", med: 20, p90: 30, departures: ["08:05"],
  path: [[0, 0], [0, 1], [0, 2], [0, 3], [0, 4]],
  bus: [[1, 3]],
  legs: [
    { label: "Walk to Brighton Ave (Stop 1)", med: 4, p90: 4 },
    { label: "Wait for Bus 66", med: 2, p90: 5 },
    { label: "Bus 66 to Harvard (Stop 2168)", med: 10, p90: 17 },
    { label: "Walk to Harvard Square", med: 4, p90: 4 },
  ],
};

test("fmt turns minutes since midnight into a 12-hour clock time", () => {
  // What it checks: morning, noon, midnight, a trip past midnight, and rounding of fractional minutes.
  // Why it matters: every arrival time on the page goes through fmt; "0:05 PM" or "13:00" would confuse riders.
  assert.equal(h.fmt(9 * 60 + 5), "9:05 AM");
  assert.equal(h.fmt(12 * 60), "12:00 PM");
  assert.equal(h.fmt(0), "12:00 AM");
  assert.equal(h.fmt(24 * 60 + 30), "12:30 AM");
  assert.equal(h.fmt(8 * 60 + 5.4), "8:05 AM");
});

test("toMinute reads the api's HH:MM times", () => {
  // What it checks: "08:05" -> 485 and round trips through fmt.
  // Why it matters: the next-bus time in each route line comes from toMinute(departures[0]).
  assert.equal(h.toMinute("08:05"), 485);
  assert.equal(h.fmt(h.toMinute("17:45")), "5:45 PM");
});

test("esc makes text safe to put in the page's HTML", () => {
  // What it checks: <, >, & and " are escaped and other text is left alone.
  // Why it matters: place names and Gemini's reply are shown as HTML; without escaping a message could inject a script.
  assert.equal(h.esc('<img src=x onerror="a&b">'), "&lt;img src=x onerror=&quot;a&amp;b&quot;&gt;");
  assert.equal(h.esc("Harvard Square"), "Harvard Square");
});

test("boston gives Boston's date and time whatever the computer's time zone", () => {
  // What it checks: 14:30 UTC in December is 9:30 in Boston (EST), and 03:00 UTC is still the previous day there.
  // Why it matters: the calendar file and the forecast hour use Boston time, also for visitors from elsewhere.
  assert.deepEqual(h.boston(new Date("2026-12-14T14:30:00Z")), { ymd: "20261214", minute: 9 * 60 + 30 });
  assert.deepEqual(h.boston(new Date("2026-12-15T03:00:00Z")), { ymd: "20261214", minute: 22 * 60 });
});

test("busNumbers and reliability read a route's name and level", () => {
  // What it checks: one bus, a change of bus, a walk; a level and a missing level.
  // Why it matters: these decide the route signs and the reliability badge on every route card.
  assert.deepEqual(h.busNumbers("Bus 66"), ["66"]);
  assert.deepEqual(h.busNumbers("Bus 66 → Bus 70"), ["66", "70"]);
  assert.deepEqual(h.busNumbers("Walk"), []);
  assert.equal(h.reliability({ level: "High" }), "High reliability");
  assert.equal(h.reliability({ level: null }), "Timetable only");
});

test("stopName strips the step's verb and stop id", () => {
  // What it checks: walk, bus and wait labels.
  // Why it matters: route lines say "get off at Harvard", not "get off at Bus 66 to Harvard (Stop 2168)".
  assert.equal(h.stopName("Bus 66 to Harvard (Stop 2168)"), "Harvard");
  assert.equal(h.stopName("Walk to Harvard Square"), "Harvard Square");
  assert.equal(h.stopName("Walk"), "");
});

test("journey describes a route in order", () => {
  // What it checks: the sentence for a walk, wait, ride and walk, with the next bus time and the slow-day ride time.
  // Why it matters: this is the line shown under each route; a wrong order or time would mislead the rider.
  assert.equal(h.journey(ROUTE),
    "about 4 min on foot to the stop at Brighton Ave, a 2 min wait, catch the 8:05 AM bus, ride about 10 min (up to 17) "
    + "and get off at Harvard, then about 4 min on foot to Harvard Square");
});

test("moves splits the route's path into walk, wait and bus pieces", () => {
  // What it checks: the pieces follow the path (bus from point 1 to 3), and their usual minutes add up to the route's.
  // Why it matters: the race animation moves each dot along these pieces.
  const plan = h.moves(ROUTE, false);
  assert.deepEqual(plan.map((m) => m.points), [[[0, 0], [0, 1]], [[0, 1]], [[0, 1], [0, 2], [0, 3]], [[0, 3], [0, 4]]]);
  assert.equal(plan.reduce((s, m) => s + m.minutes, 0), 20);
});

test("moves with latest=true stretches the trip to the route's latest time", () => {
  // What it checks: the slow ("ghost") dot's pieces add up to p90 = 30 minutes.
  // Why it matters: the ghost dot should arrive exactly at the latest arrival the card shows.
  const total = h.moves(ROUTE, true).reduce((s, m) => s + m.minutes, 0);
  assert.ok(Math.abs(total - 30) < 1e-9);
});

test("positionAt places the dot along the path by time", () => {
  // What it checks: the start, halfway through the first walk, during the wait, and past the end.
  // Why it matters: a dot that jumps or leaves the path would make the race look broken.
  const plan = h.moves(ROUTE, false);
  assert.deepEqual(h.positionAt(plan, 0), [0, 0]);
  assert.deepEqual(h.positionAt(plan, 2), [0, 0.5]);
  assert.deepEqual(h.positionAt(plan, 5), [0, 1]);
  assert.deepEqual(h.positionAt(plan, 99), [0, 4]);
});
