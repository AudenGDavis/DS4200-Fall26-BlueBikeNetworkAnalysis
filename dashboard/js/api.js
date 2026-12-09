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

  async getStations(filters = {}) {
    return this.getJson(this.buildQuery("/api/stations", filters));
  },

  async getStationCounts(filters = {}) {
    return this.getJson(this.buildQuery("/api/station-counts", filters));
  },

  async getPlaybackBins(filters = {}) {
    return this.getJson(this.buildQuery("/api/playback-bins", filters));
  },

  async getRides(filters = {}) {
    return this.getJson(this.buildQuery("/api/rides", filters));
  },

  async getConnections(filters = {}) {
    return this.getJson(
      this.buildQuery("/api/connections", { limit: 1000, ...filters })
    );
  },

  async getNetwork(filters = {}, extraFilters = {}) {
    const options =
      typeof filters === "number"
        ? { limit: filters, ...extraFilters }
        : { limit: 10000, ...filters };
    return this.getJson(this.buildQuery("/api/network", options));
  },

  buildQuery(path, filters) {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined && value !== null && value !== "") {
        query.set(key, String(value));
      }
    }
    const serialized = query.toString();
    return serialized ? `${path}?${serialized}` : path;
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
