window.BB = window.BB || {};

const cartoApiKeyUrl = new URL("CARTO-API-KEY", document.currentScript.src);
let serverOrigin = `http://127.0.0.1:${window.location.port || "8000"}`;

BB.api = {
  async getCartoApiKey() {
    const response = await fetch(cartoApiKeyUrl);
    if (!response.ok) {
      throw new Error(`Key file request failed with status ${response.status}`);
    }

    const apiKey = (await response.text()).trim();
    if (!apiKey) {
      throw new Error("Key file is empty");
    }
    return apiKey;
  },

  async connectToServer(port) {
    if (!Number.isInteger(port) || port < 1 || port > 65535) {
      throw new Error("Enter a port between 1 and 65535.");
    }

    const origin = `http://127.0.0.1:${port}`;
    const response = await fetch(`${origin}/api/health`);
    const result = await response.json();
    if (!response.ok) {
      throw new Error(result.error || `Server returned status ${response.status}`);
    }
    if (result.status !== "ok") {
      throw new Error("The local server did not report a healthy database.");
    }

    serverOrigin = origin;
    return result;
  },

  async getStations() {
    return this.getJson("/api/stations");
  },

  async getNetwork(limit = 20000) {
    return this.getJson(`/api/network?limit=${encodeURIComponent(limit)}`);
  },

  async getJson(path) {
    const response = await fetch(`${serverOrigin}${path}`);
    const result = await response.json();
    if (!response.ok) {
      throw new Error(result.error || `Server returned status ${response.status}`);
    }
    return result;
  },
};
