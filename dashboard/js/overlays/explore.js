window.BB = window.BB || {};
BB.overlays = BB.overlays || {};

BB.overlays.explore = {
  enable(ctx) {
    const legend = document.createElement("div");
    legend.innerHTML = `
      <p class="legend-title">DISTRICT</p>
      <div class="legend-districts">
        <span><i class="swatch boston"></i>Boston</span>
        <span><i class="swatch cambridge"></i>Cambridge</span>
        <span><i class="swatch somerville"></i>Somerville</span>
        <span><i class="swatch brookline"></i>Brookline</span>
        <span><i class="swatch everett"></i>Everett</span>
      </div>
      <div class="legend-size"><span class="size-dot small"></span><span class="size-dot large"></span><span>Circle size = dock capacity</span></div>`;
    ctx.setFrame({
      intro: {
        kicker: "STATION INVENTORY",
        title: "Explore the system",
        text: "Historic station locations across the Boston-area network.",
      },
      kicker: "BOSTON AREA",
      title: "Station distribution",
      date: { label: "SNAPSHOT", value: "2017", header: "JUL 2017" },
      legend,
      source: "Source: Hubway station inventory, July 2017",
      note: "This view shows a July 2017 station snapshot, not current station status or ride volume.",
    });

    this.stations = ctx.api.getStations();
    this.layer = L.layerGroup().addTo(ctx.map);
    this.markers = new Map();
    this.selectedId = null;

    ctx.controls.innerHTML = `
      <div class="filter-block">
        <label class="field-label" for="station-search">Find a station</label>
        <input id="station-search" class="text-input" type="search" placeholder="Name or station ID" autocomplete="off">
      </div>
      <div class="filter-block">
        <label class="field-label" for="district-filter">District</label>
        <select id="district-filter" class="select-input">
          <option value="">All districts</option>
        </select>
      </div>
      <label class="check-row" for="public-filter">
        <input id="public-filter" type="checkbox" checked>
        <span>Public stations only</span>
      </label>
      <div class="summary-strip" aria-live="polite">
        <div><strong id="station-count">0</strong><span>STATIONS</span></div>
        <div><strong id="dock-count">0</strong><span>TOTAL DOCKS</span></div>
      </div>
      <div class="station-list-heading">
        <h3>Stations</h3>
        <span id="result-count"></span>
      </div>
      <div id="station-list" class="station-list" aria-label="Filtered stations"></div>
      <section id="station-detail" class="station-detail" aria-live="polite" hidden></section>
    `;

    const districts = [...new Set(this.stations.map((station) => station.district))].sort();
    const districtFilter = ctx.controls.querySelector("#district-filter");
    districts.forEach((district) => {
      const option = document.createElement("option");
      option.value = district;
      option.textContent = district;
      districtFilter.append(option);
    });

    this.stations.forEach((station) => {
      const marker = L.circleMarker([station.lat, station.lng], {
        radius: this.markerRadius(station),
        color: "#fbfcf8",
        weight: 1.5,
        fillColor: this.districtColor(station.district),
        fillOpacity: 0.9,
      });
      const tooltip = document.createElement("span");
      tooltip.textContent = `${station.name} | ${station.district}`;
      marker.bindTooltip(tooltip);
      marker.on("click", () => this.selectStation(station, ctx));
      this.markers.set(station.id, marker);
    });

    const update = () => {
      const query = ctx.controls.querySelector("#station-search").value.trim().toLowerCase();
      const district = districtFilter.value;
      const publicOnly = ctx.controls.querySelector("#public-filter").checked;
      this.filteredStations = this.stations.filter((station) => {
        const matchesQuery = !query || `${station.name} ${station.id} ${station.district}`.toLowerCase().includes(query);
        return matchesQuery
          && (!district || station.district === district)
          && (!publicOnly || station.public);
      });
      this.renderStations(ctx);
    };

    ctx.controls.querySelector("#station-search").addEventListener("input", update);
    districtFilter.addEventListener("change", update);
    ctx.controls.querySelector("#public-filter").addEventListener("change", update);
    update();

    const bounds = L.latLngBounds(this.stations.map((station) => [station.lat, station.lng]));
    if (bounds.isValid()) ctx.map.fitBounds(bounds, { padding: [36, 36] });
  },

  disable(ctx) {
    if (this.layer) ctx.map.removeLayer(this.layer);
    this.markers = new Map();
  },

  markerRadius(station) {
    return 4 + Math.min(station.docks, 36) / 12;
  },

  districtColor(district) {
    return {
      Boston: "#28664f",
      Cambridge: "#d76f45",
      Somerville: "#347e91",
      Brookline: "#b79025",
      Everett: "#a84f5b",
    }[district] || "#596b62";
  },

  renderStations(ctx) {
    this.layer.clearLayers();
    const list = ctx.controls.querySelector("#station-list");
    const fragment = document.createDocumentFragment();
    const docks = this.filteredStations.reduce((total, station) => total + station.docks, 0);

    this.filteredStations.forEach((station) => {
      const marker = this.markers.get(station.id);
      marker.setStyle({
        radius: this.markerRadius(station),
        color: this.selectedId === station.id ? "#152b24" : "#fbfcf8",
        weight: this.selectedId === station.id ? 3 : 1.5,
      });
      this.layer.addLayer(marker);

      const row = document.createElement("button");
      row.type = "button";
      row.className = `station-row${this.selectedId === station.id ? " is-selected" : ""}`;
      row.setAttribute("aria-pressed", String(this.selectedId === station.id));
      row.innerHTML = `<span class="district-pin" style="--pin-color:${this.districtColor(station.district)}"></span><span class="station-copy"><strong></strong><small></small></span><span class="dock-count"></span>`;
      row.querySelector("strong").textContent = station.name;
      row.querySelector("small").textContent = `${station.id} | ${station.district}`;
      row.querySelector(".dock-count").textContent = `${station.docks} docks`;
      row.addEventListener("click", () => this.selectStation(station, ctx));
      fragment.append(row);
    });

    list.replaceChildren(fragment);
    ctx.controls.querySelector("#station-count").textContent = this.filteredStations.length.toLocaleString();
    ctx.controls.querySelector("#dock-count").textContent = docks.toLocaleString();
    ctx.controls.querySelector("#result-count").textContent = `${this.filteredStations.length.toLocaleString()} shown`;
  },

  selectStation(station, ctx) {
    this.selectedId = station.id;
    const detail = ctx.controls.querySelector("#station-detail");
    detail.hidden = false;
    detail.innerHTML = `
      <div class="detail-heading"><span>SELECTED STATION</span><button type="button" class="detail-close" aria-label="Clear station selection">x</button></div>
      <h4></h4>
      <p class="detail-id"></p>
      <div class="detail-metrics"><span><strong class="detail-docks"></strong>DOCKS</span><span><strong class="detail-district"></strong>DISTRICT</span></div>
    `;
    detail.querySelector("h4").textContent = station.name;
    detail.querySelector(".detail-id").textContent = station.id;
    detail.querySelector(".detail-docks").textContent = station.docks;
    detail.querySelector(".detail-district").textContent = station.district;
    detail.querySelector(".detail-close").addEventListener("click", () => {
      this.selectedId = null;
      detail.hidden = true;
      this.renderStations(ctx);
    });
    this.renderStations(ctx);
    ctx.map.panTo([station.lat, station.lng]);
    this.markers.get(station.id).openTooltip();
  },
};
