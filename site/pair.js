// The code stays behind the # in the address. Browsers never send that part.
const code = location.hash.match(/^#pair\/([0-9.]+:[0-9]+\/[\w-]{20,64}\/[\w-]{43}\/[^/]*)$/)?.[1];
const agent = navigator.userAgent;
const show = (id) => { document.getElementById(id).hidden = false; };

// Scanning again may only change the part after the #.
addEventListener("hashchange", () => location.reload());

if (/iPhone|iPad|iPod/.test(agent)) show("iphone");
else if (!code) show("stale");
else if (!/Android/.test(agent)) show("computer");
else {
  show("android");
  if (location.search === "?missing") show("missing");
  const back = location.origin + location.pathname + "?missing#pair/" + code;
  // Naming the package keeps another app from answering in Harbor's place.
  document.getElementById("finish").href =
    "intent://pair?wifi=" + encodeURIComponent(code) +
    "#Intent;scheme=harbor;package=io.github.abhaycoding.harbor;S.browser_fallback_url=" +
    encodeURIComponent(back) + ";end";
}
