// App shell: creates the map and switches between overlay tabs.
// Each overlay file registers itself as BB.overlays.<name> with
// enable(ctx) and disable(ctx). Loaded last, after the overlay scripts.

(function () {
  const map = L.map("map", { preferCanvas: true }).setView([42.36, -71.08], 13);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>',
    subdomains: "abc",
    maxZoom: 19,
  }).addTo(map);

  const byId = (id) => document.getElementById(id);

  const ctx = {
    map,
    api: BB.api,
    controls: byId("controls"),
    // Shared between views, e.g. the selected month.
    state: {},
    // Lets each view describe what the map is currently showing.
    setFrame({ intro, kicker, title, date, legend, source, note }) {
      byId("intro-kicker").textContent = intro.kicker;
      byId("intro-title").textContent = intro.title;
      byId("intro-text").textContent = intro.text;
      byId("map-kicker").textContent = kicker;
      byId("map-title").textContent = title;
      byId("map-date").innerHTML = "";
      byId("map-date").append(date.label + " ", Object.assign(document.createElement("strong"), { textContent: date.value }));
      byId("header-date").textContent = date.header || date.value;
      byId("map-legend").replaceChildren(legend);
      byId("map-source").textContent = source;
      byId("data-note").textContent = note;
    },
    setDate(value) {
      byId("map-date").querySelector("strong").textContent = value;
      byId("header-date").textContent = value;
    },
  };

  const tabs = document.querySelectorAll("#overlay-tabs button");
  if (BB.api.hasRideData()) {
    tabs.forEach((b) => {
      b.disabled = false;
      b.removeAttribute("title");
    });
  }

  let active = null;

  function activate(name) {
    const next = BB.overlays[name];
    if (!next) return;
    if (active) active.disable(ctx);
    ctx.controls.innerHTML = "";
    active = next;
    tabs.forEach((b) => b.setAttribute("aria-selected", String(b.dataset.overlay === name)));
    active.enable(ctx);
  }

  tabs.forEach((b) => b.addEventListener("click", () => activate(b.dataset.overlay)));

  window.addEventListener("resize", () => map.invalidateSize());
  activate("explore");
})();
