// The page's helpers that need no page: times, text, and where a route's dot is on the map. index.html loads this
// file first, so its script uses them by name. In Node (npm test) the same functions are exported for the tests.

const fmt = (min) => {
  const h = Math.floor(min / 60) % 24, m = ((Math.round(min) % 60) + 60) % 60;
  return `${h % 12 || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`;
};
const toMinute = (t) => { const [h, m] = t.split(":").map(Number); return h * 60 + m; };

const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

// The date and minutes since midnight in Boston right now, whatever time zone the visitor's computer is in.
function boston(date = new Date()) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", year: "numeric", month: "2-digit",
    day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(date).map((p) => [p.type, p.value]));
  return { ymd: `${parts.year}${parts.month}${parts.day}`, minute: Number(parts.hour) * 60 + Number(parts.minute) };
}

const busNumbers = (name) => [...name.matchAll(/Bus (\d+)/g)].map((m) => m[1]);

// A bus without a prediction has no reliability level (level is null).
const reliability = (r) => r.level ? `${r.level} reliability` : "Timetable only";

// A route becomes a list of moves, one per step: walk or ride along a piece of its path, or wait at a stop. Bus steps
// follow the bus parts of the path (route.bus); walks fill the gaps. With latest=true each step's time is stretched
// so the whole trip takes the route's latest time instead of its usual time (the faint "ghost" dot).
function moves(r, latest) {
  const path = r.path, buses = r.bus ?? [];
  const spread = r.legs.reduce((s, l) => s + (l.p90 - l.med), 0);
  const k = latest && spread ? (r.p90 - r.med) / spread : 0;
  const out = [];
  let at = 0, next = 0;
  for (const leg of r.legs) {
    const minutes = leg.med + (leg.p90 - leg.med) * k;
    if (leg.label.startsWith("Wait")) { out.push({ points: [path[at]], minutes }); continue; }
    let end;
    if (leg.label.startsWith("Bus ") && next < buses.length) {
      const [first, last] = buses[next++];
      if (first > at) out.push({ points: path.slice(at, first + 1), minutes: 0 });
      at = first; end = last;
    } else {
      end = next < buses.length ? buses[next][0] : path.length - 1;
    }
    out.push({ points: path.slice(at, Math.max(at, end) + 1), minutes });
    at = Math.max(at, end);
  }
  return out.map((m) => {  // distances along each piece, to place a dot by the share of the piece covered
    const lengths = [0];
    for (let i = 1; i < m.points.length; i++) {
      const [a, b] = [m.points[i - 1], m.points[i]];
      lengths.push(lengths[i - 1] + Math.hypot(a[0] - b[0], (a[1] - b[1]) * 0.74));
    }
    return { ...m, lengths };
  });
}

// Where a route's dot is after `minutes` of its trip.
function positionAt(plan, minutes) {
  let t = minutes;
  for (const m of plan) {
    if (t <= m.minutes || m === plan.at(-1)) {
      const share = m.minutes ? Math.min(t / m.minutes, 1) : 1, total = m.lengths.at(-1);
      if (!total) return m.points.at(-1);
      const goal = share * total;
      const i = Math.max(1, m.lengths.findIndex((d) => d >= goal));
      const [a, b] = [m.points[i - 1], m.points[i]], piece = m.lengths[i] - m.lengths[i - 1] || 1;
      const f = (goal - m.lengths[i - 1]) / piece;
      return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f];
    }
    t -= m.minutes;
  }
  return plan.at(-1).points.at(-1);
}

// A stop's name from a step label, e.g. "Bus 66 to Harvard (Stop 2168)" -> "Harvard".
const stopName = (label) => label.replace(/^(Walk|Bus \d+|Wait for Bus \d+) ?(to )?/, "").replace(/ \(.*\)$/, "");
// The steps of one route as a sentence: wait, catch the bus, ride, get off, walk.
function journey(r) {
  const parts = [];
  let rides = 0;
  r.legs.forEach((l, i) => {
    const last = i === r.legs.length - 1;
    if (l.label.startsWith("Wait")) {
      parts.push(`${l.med ? `a ${l.med} min wait` : "no wait"}${l.label.includes("can miss") ? ", and a late first bus can miss it" : ""}`);
    } else if (l.label.startsWith("Bus ")) {
      rides += 1;
      const dep = rides === 1 && r.departures.length ? `catch the ${fmt(toMinute(r.departures[0]))} bus, ` : rides > 1 ? "change buses, " : "";
      parts.push(`${dep}ride about ${l.med} min${l.p90 > l.med ? ` (up to ${l.p90})` : ""} and get off at ${stopName(l.label)}`);
    } else {
      if (!l.med) parts.push(last ? `and you're right at ${stopName(l.label)}` : `board right at ${stopName(l.label)}`);
      else parts.push(`${last ? "then " : ""}about ${l.med} min on foot ${last ? "to" : "to the stop at"} ${stopName(l.label)}`);
    }
  });
  return parts.join(", ");
}

if (typeof module === "object") {
  module.exports = { fmt, toMinute, esc, boston, busNumbers, reliability, moves, positionAt, stopName, journey };
}
