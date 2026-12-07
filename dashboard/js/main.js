// App shell: creates the map and switches between overlay tabs.
// Each overlay file registers itself as BB.overlays.<name> with
// enable(ctx) and disable(ctx). Loaded last, after the overlay scripts.

(function () {
  const map = L.map("map", { preferCanvas: true, zoomControl: false, maxZoom: 16 })
    .setView([42.36, -71.08], 13);
  // Zoom buttons sit top right, below the date badge, clear of the heading card.
  L.control.zoom({ position: "topright" }).addTo(map);

  // A neutral gray basemap so the only color on the map is the data encoding.
  // Labels come from a separate, muted layer: place names only, no shields.
  // Labels sit above the base tiles but below the data layers (z-index 400).
  map.createPane("labels").style.zIndex = 250;
  map.getPane("labels").style.pointerEvents = "none";
  const esri = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas";
  const attribution = "Basemap &copy; Esri, HERE, Garmin, &copy; OpenStreetMap contributors";
  L.tileLayer(`${esri}/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}`, {
    attribution,
    maxZoom: 16,
  }).addTo(map);
  L.tileLayer(`${esri}/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}`, {
    maxZoom: 16,
    opacity: 0.55,
    pane: "labels",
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
