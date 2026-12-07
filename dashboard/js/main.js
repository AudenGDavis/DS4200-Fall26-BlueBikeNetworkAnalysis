// App shell: creates the map and switches between overlay tabs.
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
      document.querySelectorAll("#overlay-tabs button").forEach((b) =>
        b.setAttribute("aria-selected", String(b.dataset.overlay === name)));
      active.enable(ctx);
    }

    document.querySelectorAll("#overlay-tabs button").forEach((b) =>
      b.addEventListener("click", () => activate(b.dataset.overlay)));

    activate("explore");
  }

  start();
})();
