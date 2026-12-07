// App shell: creates the map and switches between overlay tabs.
// Each overlay file registers itself as BB.overlays.<name> with
// enable(ctx) and disable(ctx). Loaded last, after the overlay scripts.

(function () {
  const map = L.map("map").setView([42.36, -71.08], 13);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>',
    subdomains: "abc",
    maxZoom: 19,
  }).addTo(map);

  const ctx = {
    map,
    api: BB.api,
    controls: document.getElementById("controls"),
  };

  let active = null;

  function activate(name) {
    if (active) active.disable(ctx);
    ctx.controls.innerHTML = "";
    active = BB.overlays[name];
    if (!active) return;
    document.querySelectorAll("#overlay-tabs button").forEach((b) =>
      b.setAttribute("aria-selected", String(b.dataset.overlay === name)));
    active.enable(ctx);
  }

  document.querySelectorAll("#overlay-tabs button").forEach((b) =>
    b.addEventListener("click", () => activate(b.dataset.overlay)));

  window.addEventListener("resize", () => map.invalidateSize());
  activate("explore");
})();
