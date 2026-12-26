// Picks the address for a server paired over Wi-Fi: home first, then away.
const AWAY = "Away from home Wi-Fi";

function choose({ book, check, find, near, move, now = Date.now }) {
  let current = null, running = null, searched = -Infinity;
  const keep = (url, place, ms) => {
    current = { url, place, until: now() + ms };
    return url;
  };
  // Broadcasting costs battery, so search at most once a minute.
  async function search(home) {
    if (now() - searched < 60000) return null;
    searched = now();
    const where = await find(home);
    if (where) await move(home, where);
    return where;
  }
  async function look() {
    const { home, away } = await book();
    if (await check(home)) return keep("https://" + home, "Home Wi-Fi", 20000);
    if (away) {
      // Answer now, and notice a new home address in the background.
      search(home).then((where) => {
        if (where) keep("https://" + where, "Home Wi-Fi", 20000);
      }).catch(() => {});
      return keep(away, "Away from home", 45000);
    }
    const where = await search(home);
    if (where) return keep("https://" + where, "Home Wi-Fi", 20000);
    current = null;
    throw Error(near(home) ? "Unreachable" : AWAY);
  }
  return {
    url() {
      if (current && now() < current.until) return Promise.resolve(current.url);
      running = running || look().finally(() => { running = null; });
      return running;
    },
    forget() { current = null; },
    place: () => current?.place,
  };
}

module.exports = { choose, AWAY };
