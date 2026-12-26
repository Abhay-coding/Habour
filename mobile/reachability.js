// A second vantage point is useful only when it has fresh evidence.
function verdict(sample, now) {
  if (!Number.isInteger(sample?.at) || sample.at * 1000 > now ||
      now - sample.at * 1000 > 150000) return "unknown";
  if (sample.misses === 0) return "route";
  if (sample.misses === 3) return "outage";
  return "unknown";
}

function connectionMessage(result, wifi = false) {
  if (result === "route") return "The monitor can reach Harbor. Check your phone’s private connection.";
  if (result === "outage") return "Both your phone and the monitor lost contact. Check the server and its network.";
  if (wifi) return "Your phone cannot reach the server. It may be off, asleep or offline.";
  return "Your phone cannot reach the server. Check private access.";
}

module.exports = { verdict, connectionMessage };
