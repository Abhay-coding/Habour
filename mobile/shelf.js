// How photos are laid out: recent ones by day, older ones by month, three in a row.
const DAY = 864e5;
const start = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();

function title(at, now = new Date()) {
  const d = new Date(at * 1000), ago = Math.round((start(now) - start(d)) / DAY);
  if (ago === 0) return "Today";
  if (ago === 1) return "Yesterday";
  const year = d.getFullYear() !== now.getFullYear() && { year: "numeric" };
  // A clock that was set wrong can put a photo in the future. It keeps its date.
  if (ago < 31) return d.toLocaleDateString(undefined, { day: "numeric", month: "long", ...year });
  const month = d.toLocaleDateString(undefined, { month: "long", ...year });
  return month[0].toUpperCase() + month.slice(1);
}

// One flat list, so a phone only has to draw what is on the screen.
function lines(photos, name = (r) => title(r.at)) {
  const out = [];
  let head = null, cells;
  for (const [i, photo] of photos.entries()) {
    const next = name(photo);
    if (next !== head) {
      out.push({ key: "h" + photo.name, head: (head = next) });
      cells = null;
    }
    if (!cells || cells.length === 3) out.push({ key: "r" + photo.name, cells: (cells = []) });
    cells.push({ ...photo, index: i });
  }
  return out;
}

// New photos join the list where they belong. The rest stays where it is while someone scrolls.
function merge(now, fresh) {
  const have = new Map(fresh.map((r) => [r.name, r]));
  if (!now.some((r) => have.has(r.name))) return fresh;
  const old = now.map((r) => { const f = have.get(r.name); have.delete(r.name); return f ? { ...r, ...f, fav: f.fav } : r; });
  return have.size ? [...old, ...have.values()].sort((a, b) => (b.added ?? b.at) - (a.added ?? a.at) || (a.name < b.name ? -1 : 1)) : old;
}

const clock = (ms) => {
  const s = Math.max(0, Math.floor(ms / 1000)), two = (n) => String(n).padStart(2, "0");
  return (s >= 3600 ? Math.floor(s / 3600) + ":" + two(Math.floor((s % 3600) / 60)) : Math.floor(s / 60)) + ":" + two(s % 60);
};

module.exports = { title, lines, merge, clock };
