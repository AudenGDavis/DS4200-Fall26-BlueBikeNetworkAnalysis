// Coverage overlay: a Voronoi cell around every station active in the
// selected month - the area closer to that station than to any other.
// Cells are clipped to an 800 m radius (roughly a 10-minute walk) so stations
// on the edge of the network do not claim empty land, and shaded by the
// month's ride starts.

window.BB = window.BB || {};
BB.overlays = BB.overlays || {};

BB.overlays.voronoi = {
  walkRadius: 800,
  ramp: ["#e3efd9", "#b9d7a8", "#86b98a", "#4f936d", "#245c46", "#12382a"],

  enable(ctx) {
    this.layer = L.layerGroup().addTo(ctx.map);
    this.metric = "starts";

    this.legend = document.createElement("div");
    ctx.setFrame({
      intro: {
        kicker: "SERVICE AREA",
        title: "Station coverage",
        text: "Each cell is the area closer to one station than to any other station open that month.",
      },
      kicker: "VORONOI COVERAGE",
      title: "Who serves where",
      date: { label: "MONTH", value: "" },
      legend: this.legend,
      source: "Source: Bluebikes trip data; station locations averaged from ride records",
      note: "",
    });

    BB.ui.monthControl(ctx, (index) => this.render(ctx, index));

    const options = document.createElement("div");
    options.innerHTML = `
      <div class="filter-block">
        <label class="field-label" for="coverage-metric">Shade cells by</label>
        <select id="coverage-metric" class="select-input">
          <option value="starts">Rides starting at the station</option>
          <option value="ends">Rides ending at the station</option>
          <option value="density">Ride starts per km² of cell</option>
        </select>
      </div>
      <div class="summary-strip" aria-live="polite">
        <div><strong id="coverage-stations">0</strong><span>ACTIVE STATIONS</span></div>
        <div><strong id="coverage-area">0</strong><span>MEDIAN CELL, KM²</span></div>
      </div>
      <div class="station-list-heading"><h3 id="coverage-list-title">Highest values</h3><span id="coverage-list-unit"></span></div>
      <div id="coverage-list" class="station-list"></div>`;
    ctx.controls.append(options);
    options.querySelector("#coverage-metric").addEventListener("change", (event) => {
      this.metric = event.target.value;
      this.render(ctx, ctx.state.monthIndex);
    });
    this.render(ctx, ctx.state.monthIndex);
    if (this.bounds && this.bounds.isValid()) ctx.map.fitBounds(this.bounds, { padding: [20, 20] });
  },

  disable(ctx) {
    if (this.layer) ctx.map.removeLayer(this.layer);
    this.layer = null;
  },

  render(ctx, monthIndex) {
    if (!this.layer || !ctx.controls.querySelector("#coverage-list")) return;
    const month = ctx.api.rides().months[monthIndex];
    ctx.setDate(BB.format.month(month.key).toUpperCase());

    const crs = L.CRS.EPSG3857;
    const stations = ctx.api.stationsForMonth(monthIndex).map((s) => {
      const p = crs.project(L.latLng(s.lat, s.lng));
      return { ...s, x: p.x, y: p.y };
    });
    this.layer.clearLayers();
    if (stations.length < 3) {
      this.renderSidebar(ctx, [], month, () => 0);
      return;
    }

    const pad = this.walkRadius * 2;
    const xs = stations.map((s) => s.x);
    const ys = stations.map((s) => s.y);
    const bounds = [Math.min(...xs) - pad, Math.min(...ys) - pad, Math.max(...xs) + pad, Math.max(...ys) + pad];
    const voronoi = d3.Delaunay.from(stations, (s) => s.x, (s) => s.y).voronoi(bounds);
    // Web Mercator stretches distances by 1/cos(latitude); scale the walking
    // radius and the reported area to ground units.
    const stretch = 1 / Math.cos((42.36 * Math.PI) / 180);

    const cells = [];
    stations.forEach((s, i) => {
      const polygon = voronoi.cellPolygon(i);
      if (!polygon) return;
      const clipped = this.clipToCircle(polygon.slice(0, -1), s.x, s.y, this.walkRadius * stretch);
      if (clipped.length < 3) return;
      const areaKm2 = Math.abs(d3.polygonArea(clipped)) / (stretch * stretch) / 1e6;
      cells.push({ station: s, polygon: clipped, areaKm2, density: areaKm2 ? s.starts / areaKm2 : 0 });
    });

    const value = (c) => (this.metric === "density" ? c.density : c.station[this.metric]);
    const values = cells.map(value).sort(d3.ascending);
    // Quantile classes keep the skewed ride counts readable: each shade holds
    // about the same number of stations.
    const color = d3.scaleQuantile().domain(values).range(this.ramp);

    cells.forEach((c) => {
      const latlngs = c.polygon.map(([x, y]) => crs.unproject(L.point(x, y)));
      const fill = color(value(c));
      const shape = L.polygon(latlngs, {
        color: "#fbfcf8",
        weight: 1,
        fillColor: fill,
        fillOpacity: 0.62,
      });
      const tip = document.createElement("div");
      tip.className = "flow-tip";
      const strong = document.createElement("strong");
      strong.textContent = this.metric === "density"
        ? `${BB.format.number(Math.round(c.density))} starts per km²`
        : `${BB.format.number(c.station[this.metric])} ${this.metric}`;
      const name = document.createElement("span");
      name.textContent = c.station.name;
      const detail = document.createElement("small");
      detail.textContent = `${BB.format.number(c.station.starts)} starts · ${BB.format.number(c.station.ends)} ends · ${c.areaKm2.toFixed(2)} km² cell`;
      tip.append(strong, name, detail);
      shape.bindTooltip(tip, { sticky: true });
      shape.on("mouseover", () => shape.setStyle({ color: "#d76f45", weight: 2.5 }));
      shape.on("mouseout", () => shape.setStyle({ color: "#fbfcf8", weight: 1 }));
      this.layer.addLayer(shape);
      this.layer.addLayer(L.circleMarker([c.station.lat, c.station.lng], {
        radius: 2,
        stroke: false,
        fillColor: "#1c3028",
        fillOpacity: 0.85,
        interactive: false,
      }));
    });

    // Frame the central 90% of stations; a few far-flung ones (e.g. Salem)
    // would otherwise zoom the map out past the core of the network.
    const lats = cells.map((c) => c.station.lat).sort(d3.ascending);
    const lngs = cells.map((c) => c.station.lng).sort(d3.ascending);
    this.bounds = L.latLngBounds(
      [d3.quantileSorted(lats, 0.05), d3.quantileSorted(lngs, 0.05)],
      [d3.quantileSorted(lats, 0.95), d3.quantileSorted(lngs, 0.95)],
    );
    this.renderLegend(color);
    this.renderSidebar(ctx, cells, month, value);
  },

  renderLegend(color) {
    const labels = {
      starts: "RIDE STARTS PER STATION",
      ends: "RIDE ENDS PER STATION",
      density: "RIDE STARTS PER KM²",
    };
    const breaks = color.quantiles();
    const fmt = (v) => BB.format.number(Math.round(v));
    this.legend.innerHTML = `<p class="legend-title"></p><div class="legend-ramp"></div><div class="legend-ramp-labels"><span></span><span></span></div>
      <div class="legend-size"><span>Cells clipped to 800 m (≈10-minute walk) from each station</span></div>`;
    this.legend.querySelector(".legend-title").textContent = `${labels[this.metric]} · EQUAL-COUNT CLASSES`;
    const ramp = this.legend.querySelector(".legend-ramp");
    this.ramp.forEach((shade) => {
      const swatch = document.createElement("i");
      swatch.style.background = shade;
      ramp.append(swatch);
    });
    const [low, high] = this.legend.querySelectorAll(".legend-ramp-labels span");
    low.textContent = breaks.length ? `< ${fmt(breaks[0])}` : "";
    high.textContent = breaks.length ? `≥ ${fmt(breaks[breaks.length - 1])}` : "";
  },

  renderSidebar(ctx, cells, month, value) {
    const areas = cells.map((c) => c.areaKm2).sort(d3.ascending);
    ctx.controls.querySelector("#coverage-stations").textContent = BB.format.number(cells.length);
    ctx.controls.querySelector("#coverage-area").textContent = areas.length ? d3.median(areas).toFixed(2) : "–";

    const list = ctx.controls.querySelector("#coverage-list");
    const fragment = document.createDocumentFragment();
    const heading = {
      starts: ["Busiest starting stations", "STARTS"],
      ends: ["Busiest ending stations", "ENDS"],
      density: ["Densest demand", "STARTS / KM²"],
    }[this.metric];
    ctx.controls.querySelector("#coverage-list-title").textContent = heading[0];
    ctx.controls.querySelector("#coverage-list-unit").textContent = heading[1];
    [...cells].sort((a, b) => value(b) - value(a)).slice(0, 12).forEach((c) => {
      const row = document.createElement("button");
      row.type = "button";
      row.className = "station-row flow-row";
      row.innerHTML = `<span class="station-copy"><strong></strong><small></small></span><span class="dock-count"></span>`;
      row.querySelector("strong").textContent = c.station.name;
      row.querySelector("small").textContent = `${c.areaKm2.toFixed(2)} km² cell · ${BB.format.number(c.station.starts)} starts · ${BB.format.number(c.station.ends)} ends`;
      row.querySelector(".dock-count").textContent = BB.format.number(Math.round(value(c)));
      row.addEventListener("click", () => ctx.map.setView([c.station.lat, c.station.lng], 15));
      fragment.append(row);
    });
    list.replaceChildren(fragment);

    document.getElementById("data-note").textContent = cells.length
      ? `${BB.format.number(cells.length)} stations had rides in ${BB.format.month(month.key)}. A station is counted as open when any ride started or ended there that month. Locations are averages of the coordinates recorded on rides.`
      : "Not enough mapped stations this month to draw coverage cells.";
  },

  // Sutherland-Hodgman clip of a convex cell against a 32-sided circle.
  clipToCircle(polygon, cx, cy, r) {
    const sides = 32;
    const circle = d3.range(sides).map((i) => {
      const a = (i / sides) * 2 * Math.PI;
      return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
    });
    // The circle runs counter-clockwise, so "inside" is left of each edge.
    let output = polygon;
    for (let i = 0; i < sides && output.length; i += 1) {
      const [ax, ay] = circle[i];
      const [bx, by] = circle[(i + 1) % sides];
      const side = ([px, py]) => (bx - ax) * (py - ay) - (by - ay) * (px - ax);
      const inside = (p) => side(p) >= 0;
      const intersect = (p, [qx, qy]) => {
        const [px, py] = p;
        const s = side(p) / ((by - ay) * (qx - px) - (bx - ax) * (qy - py));
        return [px + s * (qx - px), py + s * (qy - py)];
      };
      const input = output;
      output = [];
      input.forEach((current, j) => {
        const previous = input[(j + input.length - 1) % input.length];
        if (inside(current)) {
          if (!inside(previous)) output.push(intersect(previous, current));
          output.push(current);
        } else if (inside(previous)) {
          output.push(intersect(previous, current));
        }
      });
    }
    return output;
  },
};
