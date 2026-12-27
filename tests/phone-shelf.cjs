// How the phone groups photos, keeps its place, and writes playing time.
const assert = require("node:assert/strict");
const { title, lines, merge, clock } = require("../mobile/shelf");

const now = new Date(2026, 11, 27, 0, 30), at = (...d) => new Date(...d).getTime() / 1000;
assert.equal(title(at(2026, 11, 27, 0, 1), now), "Today");
assert.equal(title(at(2026, 11, 26, 23, 59), now), "Yesterday");
assert.match(title(at(2026, 11, 20), now), /20/);
assert.match(title(at(2026, 10, 27), now), /27/);
assert.doesNotMatch(title(at(2026, 10, 26), now), /\d/);
assert.match(title(at(2024, 4, 3), now), /2024/);
assert.match(title(at(2027, 5, 9), now), /9.*2027|2027.*9/);

const photo = (name, day) => ({ name, at: at(2026, 11, day) });
const list = [photo("a", 9), photo("b", 9), photo("c", 9), photo("d", 9), photo("e", 8)];
const made = lines(list, (r) => String(new Date(r.at * 1000).getDate()));
assert.deepEqual(made.map((r) => r.head || r.cells.map((c) => c.name + c.index).join()), ["9", "a0,b1,c2", "d3", "8", "e4"]);
assert.equal(new Set(made.map((r) => r.key)).size, made.length);
assert.deepEqual(lines([]), []);

// A new photo joins at the top without losing what was already loaded below.
const fresh = [photo("n", 10), { ...photo("a", 9), fav: true }, photo("b", 9)];
const joined = merge(list, fresh);
assert.deepEqual(joined.map((r) => r.name), ["n", "a", "b", "c", "d", "e"]);
assert.equal(joined[1].fav, true);
assert.equal(merge(joined, [photo("n", 10), photo("a", 9)])[1].fav, undefined);
assert.deepEqual(merge(list, [photo("x", 11)]).map((r) => r.name), ["x"]);
assert.deepEqual(merge(list, []), []);
// The family album is in the order things were added, however old the photo is.
const shared = [{ name: "new", at: 5, added: 90 }, { name: "old", at: 80, added: 10 }];
assert.deepEqual(merge(shared, [{ name: "mid", at: 1, added: 50 }, ...shared]).map((r) => r.name), ["new", "mid", "old"]);

assert.deepEqual([0, 999, 61000, 3600000, 36061000, -5].map(clock), ["0:00", "0:00", "1:01", "1:00:00", "10:01:01", "0:00"]);
console.log("Photo layout checks passed");
