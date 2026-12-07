window.BB = window.BB || {};

BB.api = {
  getStations() {
    return Array.isArray(window.BB_STATION_SNAPSHOT)
      ? window.BB_STATION_SNAPSHOT
      : [];
  },
};
