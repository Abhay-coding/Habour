// The overview and the detail view must agree on when controls become stale.
function current(result, now = Date.now()) {
  return Boolean(result?.m && !result.error && now >= result.time && now - result.time < 35000);
}

function status(result, now = Date.now()) {
  if (result?.error) return { rank: 1, label: result.error };
  if (!result?.m) return { rank: 3, label: "Checking…" };
  if (!current(result, now)) return { rank: 1, label: "Last reading is stale" };

  const { services, disk, attention } = result.m;
  const failed = services.find(item => item.status !== "Online" && item.status !== "Awaiting check");
  if (failed) return { rank: 0, label: failed.name + " · " + failed.status };
  if (disk >= 90) return { rank: 0, label: "Low disk space" };
  if (attention?.alerts) return { rank: 2, label: attention.alerts === 1 ? "1 open alert" : attention.alerts + " open alerts" };
  if (attention?.pending) return { rank: 2, label: "Waiting for your review" };
  if (services.some(item => item.status === "Awaiting check"))
    return { rank: 3, label: "Checking apps…" };
  return { rank: 4, label: "Online" };
}

function ordered(profiles, results, now = Date.now()) {
  return profiles.map(profile => ({
    profile, ...status(results[profile.id], now),
  })).sort((a, b) => a.rank - b.rank);
}

module.exports = { current, ordered, status };
