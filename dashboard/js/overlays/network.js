// Connections overlay: the busiest station-to-station connections in a month.
// Each direction of travel is its own arc, bent to the right of travel, so
// A -> B and B -> A sit side by side and each is sized by its own ride count.

window.BB = window.BB || {};
BB.overlays = BB.overlays || {};

BB.overlays.network = {
  enable(ctx) {
    this.layer = L.layerGroup().addTo(ctx.map);
    this.focusId = null;
    this.limit = 150;

    const legend = document.createElement("div");
    legend.innerHTML = `
      <p class="legend-title">CONNECTIONS</p>
      <div class="legend-flow">
        <svg viewBox="0 0 120 34" aria-hidden="true">
          <path d="M8 26 Q60 -6 112 26" class="legend-arc"></path>
          <path d="M112 30 Q60 46 8 30" class="legend-arc thin"></path>
          <circle cx="8" cy="28" r="4" class="legend-node"></circle>
          <circle cx="112" cy="28" r="4" class="legend-node"></circle>
        </svg>
        <span>One arc per direction, bending to the right of travel. Thicker arc = more rides.</span>
      </div>
      <div class="legend-size"><span class="size-dot small"></span><span class="size-dot large"></span><span>Circle size = rides starting or ending at the station</span></div>`;
    ctx.setFrame({
      intro: {
        kicker: "RIDE FLOWS",
        title: "Station connections",
        text: "The busiest station-to-station connections for the selected month. Click a station to see only its connections.",
      },
      kicker: "DIRECTED TRAFFIC",
      title: "Busiest connections",
      date: { label: "MONTH", value: "" },
      legend,
      source: "Source: Bluebikes trip data",
      note: "",
    });

    BB.ui.monthControl(ctx, (index) => this.render(ctx, index));

    const options = document.createElement("div");
    options.innerHTML = `
      <div class="filter-block">
        <label class="field-label" for="flow-limit">Connections shown <span class="field-value" id="flow-limit-value"></span></label>
        <input id="flow-limit" class="plain-range" type="range" min="25" max="500" step="25" value="${this.limit}">
      </div>
      <div id="flow-focus" class="focus-chip" hidden></div>
      <div class="station-list-heading"><h3>Top connections</h3><span>BOTH DIRECTIONS</span></div>
      <div id="flow-list" class="station-list flow-list"></div>`;
    ctx.controls.append(options);
    const limitInput = options.querySelector("#flow-limit");
    limitInput.addEventListener("input", () => {
      this.limit = Number(limitInput.value);
      this.render(ctx, ctx.state.monthIndex);
    });
    this.render(ctx, ctx.state.monthIndex);
    if (this.bounds && this.bounds.isValid()) ctx.map.fitBounds(this.bounds, { padding: [40, 40] });
  },

  disable(ctx) {
    if (this.layer) ctx.map.removeLayer(this.layer);
    this.layer = null;
  },

  render(ctx, monthIndex) {
    if (!this.layer || !ctx.controls.querySelector("#flow-list")) return;
    const rides = ctx.api.rides();
    const month = rides.months[monthIndex];
    ctx.setDate(BB.format.month(month.key).toUpperCase());

    const stations = new Map(ctx.api.stationsForMonth(monthIndex).map((s) => [s.id, s]));
    const allFlows = rides.flowsByMonth[monthIndex];
    const exported = new Map(allFlows.map((f) => [`${f.from}>${f.to}`, f.count]));
    const minExported = allFlows.length ? Math.min(...allFlows.map((f) => f.count)) : 0;
    const truncated = allFlows.length >= rides.meta.edgeLimitPerMonth;

    let flows = allFlows.filter((f) => f.from !== f.to && stations.has(f.from) && stations.has(f.to));
    if (this.focusId) flows = flows.filter((f) => f.from === this.focusId || f.to === this.focusId);
    flows = flows.slice(0, this.limit);

    const maxCount = d3.max(flows, (f) => f.count) || 1;
    const width = d3.scaleSqrt().domain([0, maxCount]).range([0.6, 9]);
    const maxActivity = d3.max([...stations.values()], (s) => s.starts + s.ends) || 1;
    const radius = d3.scaleSqrt().domain([0, maxActivity]).range([1.5, 6]);

    this.layer.clearLayers();
    const reverseText = (f) => {
      const count = exported.get(`${f.to}>${f.from}`);
      if (count != null) return `${BB.format.number(count)} rides`;
      return truncated ? `fewer than ${BB.format.number(minExported)} rides` : "no rides";
    };

    // Thin arcs first so heavy ones draw on top.
    [...flows].sort((a, b) => a.count - b.count).forEach((f) => {
      const from = stations.get(f.from);
      const to = stations.get(f.to);
      const arc = L.polyline(this.arcPoints(from, to), {
        color: "#245c46",
        weight: width(f.count),
        opacity: 0.55,
        lineCap: "round",
      });
      const tip = document.createElement("div");
      tip.className = "flow-tip";
      const strong = document.createElement("strong");
      strong.textContent = `${BB.format.number(f.count)} rides`;
      const route = document.createElement("span");
      route.textContent = `${from.name} → ${to.name}`;
      const back = document.createElement("small");
      back.textContent = `Reverse direction: ${reverseText(f)}`;
      tip.append(strong, route, back);
      arc.bindTooltip(tip, { sticky: true });
      arc.on("mouseover", () => arc.setStyle({ color: "#d76f45", opacity: 0.95 }));
      arc.on("mouseout", () => arc.setStyle({ color: "#245c46", opacity: 0.55 }));
      this.layer.addLayer(arc);
    });

    stations.forEach((s) => {
      const focused = s.id === this.focusId;
      const dot = L.circleMarker([s.lat, s.lng], {
        radius: focused ? Math.max(6, radius(s.starts + s.ends)) : radius(s.starts + s.ends),
        color: focused ? "#d76f45" : "#fbfcf8",
        weight: focused ? 3 : 0.8,
        fillColor: "#7c8a82",
        fillOpacity: focused ? 0.9 : 0.55,
      });
      const tip = document.createElement("span");
      tip.textContent = `${s.name} · ${BB.format.number(s.starts)} starts, ${BB.format.number(s.ends)} ends`;
      dot.bindTooltip(tip);
      dot.on("click", () => this.setFocus(ctx, focused ? null : s.id));
      this.layer.addLayer(dot);
    });

    this.bounds = L.latLngBounds(flows.flatMap((f) => [stations.get(f.from), stations.get(f.to)]).map((s) => [s.lat, s.lng]));
    this.renderList(ctx, flows, stations, exported);

    const roundTrips = allFlows.filter((f) => f.from === f.to).reduce((sum, f) => sum + f.count, 0);
    const shownRides = flows.reduce((sum, f) => sum + f.count, 0);
    document.getElementById("data-note").textContent =
      `${flows.length} directed connections shown, covering ${BB.format.number(shownRides)} of ${BB.format.number(month.rides)} rides this month. `
      + `The export keeps the top ${rides.meta.edgeLimitPerMonth} connections per month`
      + (roundTrips ? `; ${BB.format.number(roundTrips)} round trips (same start and end station) among them are not drawn.` : ".");
  },

  renderList(ctx, flows, stations, exported) {
    // Pair up both directions so each pair appears once.
    const pairs = new Map();
    flows.forEach((f) => {
      const key = [f.from, f.to].sort().join("|");
      if (pairs.has(key)) return;
      const [a, b] = [f.from, f.to];
      pairs.set(key, { a, b, ab: exported.get(`${a}>${b}`) || 0, ba: exported.get(`${b}>${a}`) || 0 });
    });
    const top = [...pairs.values()].sort((p, q) => (q.ab + q.ba) - (p.ab + p.ba)).slice(0, 12);

    const list = ctx.controls.querySelector("#flow-list");
    const fragment = document.createDocumentFragment();
    top.forEach((p) => {
      const row = document.createElement("button");
      row.type = "button";
      row.className = "station-row flow-row";
      row.innerHTML = `<span class="station-copy"><strong></strong><small></small></span><span class="dock-count"></span>`;
      row.querySelector("strong").textContent = `${stations.get(p.a).name} ⇄ ${stations.get(p.b).name}`;
      row.querySelector("small").textContent = `→ ${BB.format.number(p.ab)}  ·  ← ${BB.format.number(p.ba)}`;
      row.querySelector(".dock-count").textContent = BB.format.number(p.ab + p.ba);
      row.addEventListener("click", () => {
        const a = stations.get(p.a);
        const b = stations.get(p.b);
        ctx.map.fitBounds(L.latLngBounds([[a.lat, a.lng], [b.lat, b.lng]]), { padding: [80, 80], maxZoom: 16 });
      });
      fragment.append(row);
    });
    if (!top.length) {
      const empty = document.createElement("p");
      empty.className = "empty-note";
      empty.textContent = "No station-to-station connections with mapped stations this month.";
      fragment.append(empty);
    }
    list.replaceChildren(fragment);
    ctx.controls.querySelector("#flow-limit-value").textContent = this.limit;

    const chip = ctx.controls.querySelector("#flow-focus");
    chip.hidden = !this.focusId;
    if (this.focusId) {
      const station = stations.get(this.focusId);
      chip.innerHTML = `<span></span><button type="button" aria-label="Show all connections">Show all</button>`;
      chip.querySelector("span").textContent = `Only connections at ${station ? station.name : this.focusId}`;
      chip.querySelector("button").addEventListener("click", () => this.setFocus(ctx, null));
    }
  },

  setFocus(ctx, id) {
    this.focusId = id;
    this.render(ctx, ctx.state.monthIndex);
  },

  // A quadratic curve from a to b, bowed to the right of the direction of
  // travel, computed in Web Mercator meters so the bow is even on screen.
  arcPoints(a, b) {
    const crs = L.CRS.EPSG3857;
    const p0 = crs.project(L.latLng(a.lat, a.lng));
    const p2 = crs.project(L.latLng(b.lat, b.lng));
    const dx = p2.x - p0.x;
    const dy = p2.y - p0.y;
    const bow = 0.18;
    const control = L.point((p0.x + p2.x) / 2 + dy * bow, (p0.y + p2.y) / 2 - dx * bow);
    const points = [];
    for (let i = 0; i <= 20; i += 1) {
      const t = i / 20;
      const u = 1 - t;
      const x = u * u * p0.x + 2 * u * t * control.x + t * t * p2.x;
      const y = u * u * p0.y + 2 * u * t * control.y + t * t * p2.y;
      points.push(crs.unproject(L.point(x, y)));
    }
    return points;
  },
};
