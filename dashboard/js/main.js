// App shell: creates the map and toggles overlays independently.
// Each overlay file registers itself as BB.overlays.<name> with
// enable(ctx) and disable(ctx). Loaded last, after the overlay scripts.

(function () {
  const portInput = document.getElementById("server-port");
  const connectionForm = document.getElementById("server-connection-form");
  const connectionButton = connectionForm.querySelector('button[type="submit"]');
  const serverStatus = document.getElementById("server-status");
  portInput.value = window.location.port || "8000";

  async function connectToServer() {
    const port = Number(portInput.value);
    serverStatus.className = "server-status";
    serverStatus.textContent = "Connecting...";
    connectionButton.disabled = true;
    try {
      await BB.api.connectToServer(port);
      serverStatus.classList.add("is-connected");
      serverStatus.textContent = `Connected to localhost:${port}`;
    } catch (error) {
      console.error("Could not connect to the local data server.", error);
      serverStatus.classList.add("is-error");
      serverStatus.textContent = error.message;
    } finally {
      connectionButton.disabled = false;
    }
  }

  connectionForm.addEventListener("submit", (event) => {
    event.preventDefault();
    connectToServer();
  });
  connectToServer();

  async function start() {
    let apiKey;
    try {
      apiKey = await BB.api.getCartoApiKey();
    } catch (error) {
      console.error("Could not load the CARTO API key.", error);
      alert(
        'Could not load the CARTO API key from "js/CARTO-API-KEY". ' +
          "Make sure the file exists and serve the dashboard over HTTP."
      );
      return;
    }

    const map = L.map("map").setView([42.36, -71.08], 13);
    L.tileLayer(
      `https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png?key=${encodeURIComponent(apiKey)}`,
      {
        attribution:
          '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> &copy; <a href="https://carto.com/">CARTO</a>',
        subdomains: "abcd",
        maxZoom: 19,
      }
    ).addTo(map);

    const baseCtx = {
      map,
      api: BB.api,
    };

    const activeOverlays = new Map();

    function toggleOverlay(button) {
      const name = button.dataset.overlay;
      const controls = document.getElementById(`${name}-menu`);
      const active = activeOverlays.get(name);

      if (active) {
        active.overlay.disable(active.ctx);
        controls.hidden = true;
        controls.replaceChildren();
        activeOverlays.delete(name);
        button.setAttribute("aria-pressed", "false");
        button.setAttribute("aria-expanded", "false");
        return;
      }

      const overlay = BB.overlays[name];
      if (!overlay) {
        throw new Error(`Unknown overlay: ${name}`);
      }

      const ctx = { ...baseCtx, controls };
      controls.hidden = false;
      try {
        overlay.enable(ctx);
      } catch (error) {
        controls.hidden = true;
        controls.replaceChildren();
        throw error;
      }
      activeOverlays.set(name, { overlay, ctx });
      button.setAttribute("aria-pressed", "true");
      button.setAttribute("aria-expanded", "true");
    }

    document.querySelectorAll("#overlay-tabs button").forEach((button) => {
      button.addEventListener("click", () => toggleOverlay(button));
    });

    document.querySelectorAll("#overlay-tabs button").forEach((button) =>
      button.setAttribute("aria-pressed", "false"));

    const defaultOverlay = document.querySelector(
      '#overlay-tabs button[data-overlay="explore"]'
    );
    if (defaultOverlay) {
      toggleOverlay(defaultOverlay);
    }
  }

  start();
})();
