const featureStatus = document.getElementById("feature-status");
const mapStatus = document.getElementById("map-status");
const featureControls = document.getElementById("feature-controls");
const networkControls = document.getElementById("network-controls");
const voronoiControls = document.getElementById("voronoi-controls");
const playbackControls = document.getElementById("playback-controls");
const featureButtons = document.querySelectorAll(".feature-button");
const activeViews = new Map();
const views = {
  explore: { overlay: BB.overlays.explore, controls: featureControls },
  network: { overlay: BB.overlays.network, controls: networkControls },
  voronoi: { overlay: BB.overlays.voronoi, controls: voronoiControls },
  playback: { overlay: BB.overlays.playback, controls: playbackControls },
};
let map;

function setFeatureStatus(message) {
  featureStatus.textContent = message;
  featureStatus.hidden = !message;
}

function toggleFeature(button) {
  const feature = button.dataset.feature;
  if (activeViews.has(feature)) {
    const activeView = activeViews.get(feature);
    activeView.disable();
    activeViews.delete(feature);
    activeView.controls.hidden = true;
    button.setAttribute("aria-pressed", "false");
    if (activeViews.size === 0) {
      setFeatureStatus("Choose one or more features to explore the map.");
    } else {
      setFeatureStatus("");
    }
    return;
  }

  if (!map) {
    setFeatureStatus(`${button.textContent} is unavailable until the map loads.`);
    return;
  }

  const selectedView = views[feature];
  if (!selectedView) {
    setFeatureStatus(`${button.textContent} is being rebuilt.`);
    return;
  }

  selectedView.controls.hidden = false;
  try {
    const view = selectedView.overlay.enable({
      map,
      api: BB.api,
      controls: selectedView.controls,
    });
    activeViews.set(feature, {
      disable: view.disable,
      controls: selectedView.controls,
    });
    button.setAttribute("aria-pressed", "true");
    setFeatureStatus("");
  } catch (error) {
    console.error(`Could not enable the ${feature} overlay.`, error);
    selectedView.controls.hidden = true;
    selectedView.controls.replaceChildren();
    setFeatureStatus(`Could not enable ${button.textContent}: ${error.message}`);
  }
}

featureButtons.forEach((button) => {
  button.addEventListener("click", () => toggleFeature(button));
});

async function startMap() {
  let apiKey;
  try {
    apiKey = await BB.api.getCartoApiKey();
  } catch (error) {
    console.error("Could not load the CARTO API key.", error);
    mapStatus.classList.add("is-error");
    mapStatus.textContent =
      'CARTO API key required. Add your key to "js/CARTO-API-KEY" and reload.';
    return;
  }

  map = L.map("map").setView([42.36, -71.08], 13);
  const tileLayer = L.tileLayer(
    `https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png?key=${encodeURIComponent(apiKey)}`,
    {
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>',
      subdomains: "abcd",
      maxZoom: 19,
    }
  );
  let tileFailed = false;
  tileLayer.on("load", () => {
    if (!tileFailed) {
      mapStatus.hidden = true;
    }
  });
  tileLayer.on("tileerror", () => {
    tileFailed = true;
    mapStatus.hidden = false;
    mapStatus.classList.add("is-error");
    mapStatus.textContent =
      "CARTO tiles could not load. Check that the API key is valid.";
  });
  tileLayer.addTo(map);
}

startMap();
