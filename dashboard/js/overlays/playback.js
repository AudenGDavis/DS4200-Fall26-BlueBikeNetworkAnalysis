// Playback overlay: replays rides on a 24-hour clock. Each ride is a dot
// moving in a straight line from its start to its end coordinates over its
// recorded duration (routes are not in the data).
//
// Two sources:
//   - Every ride of one day, from the playback database that
//     scripts/serve_dashboard.py serves when build/playback.sqlite exists
//     (python3 scripts/data_pipeline.py playback-db). This is the default.
//   - Otherwise, the fixed random sample per month in data/rides.js, with all
//     sampled days laid onto one clock.
//
// Rides are drawn on a canvas, not as Leaflet markers: a busy day has over
// 20,000 rides, far more than one map marker per ride can animate smoothly.

window.BB = window.BB || {};
BB.overlays = BB.overlays || {};

BB.overlays.playback = {
  colors: { member: "#245c46", casual: "#d76f45", other: "#7c8a82" },
  speeds: [
    { label: "1 hour / 4 s", secondsPerSecond: 900 },
    { label: "1 hour / 10 s", secondsPerSecond: 360 },
    { label: "1 hour / 30 s", secondsPerSecond: 120 },
  ],

  enable(ctx) {
    this.ctx = ctx;
    this.clock = 7.5 * 3600;
    this.playing = false;
    this.speed = this.speeds[1].secondsPerSecond;
    this.frame = null;
    this.rides = [];
    this.loadToken = 0;
    this.mode = "sample";
    this.canvas = this.makeCanvas(ctx.map);

    const legend = document.createElement("div");
    legend.innerHTML = `
      <p class="legend-title">RIDER TYPE</p>
      <div class="legend-districts">
        <span><i class="swatch" style="--swatch:${this.colors.member}"></i>Member</span>
        <span><i class="swatch" style="--swatch:${this.colors.casual}"></i>Casual</span>
      </div>
      <div class="legend-size"><span>Dot = a ride in progress; faint line = its path so far, drawn straight from start to end</span></div>`;
    ctx.setFrame({
      intro: {
        kicker: "RIDE PLAYBACK",
        title: "A day of rides",
        text: "Rides from the selected month, replayed on one 24-hour clock.",
      },
      kicker: "RIDES IN MOTION",
      title: "Playback",
      date: { label: "CLOCK", value: "07:30" },
      legend,
      source: "Source: Bluebikes trip data",
      note: "",
    });

    BB.ui.monthControl(ctx, (index) => this.load(ctx, index));

    const options = document.createElement("div");
    options.innerHTML = `
      <div class="filter-block" id="play-mode-block" hidden>
        <span class="field-label">Rides shown</span>
        <div class="segmented" role="group" aria-label="Rides shown">
          <button type="button" data-mode="day" aria-pressed="true">Every ride, one day</button>
          <button type="button" data-mode="sample" aria-pressed="false">Month sample</button>
        </div>
      </div>
      <div class="filter-block" id="play-day-block" hidden>
        <label class="field-label">Day <span class="field-value" id="play-day-value"></span></label>
        <div class="day-chart" id="day-chart"></div>
      </div>
      <div class="playback-bar">
        <button type="button" id="play-toggle" class="play-button" aria-pressed="false">Play</button>
        <select id="play-speed" class="select-input" aria-label="Playback speed">
          ${this.speeds.map((s) => `<option value="${s.secondsPerSecond}">${s.label}</option>`).join("")}
        </select>
      </div>
      <div class="filter-block">
        <label class="field-label" for="play-clock">Time of day <span class="field-value" id="play-clock-value"></span></label>
        <div class="hour-chart" id="hour-chart" aria-hidden="true"></div>
        <input id="play-clock" class="plain-range" type="range" min="0" max="86399" step="60">
      </div>
      <div class="summary-strip" aria-live="off">
        <div><strong id="play-active">0</strong><span>RIDING NOW</span></div>
        <div><strong id="play-total">0</strong><span id="play-total-label">SAMPLED RIDES</span></div>
      </div>`;
    ctx.controls.append(options);
    options.querySelector("#play-speed").value = String(this.speed);
    options.querySelector("#play-speed").addEventListener("change", (event) => {
      this.speed = Number(event.target.value);
    });
    options.querySelector("#play-toggle").addEventListener("click", () => this.setPlaying(!this.playing));
    options.querySelector("#play-clock").addEventListener("input", (event) => {
      this.clock = Number(event.target.value);
      this.draw(ctx);
    });
    options.querySelectorAll("[data-mode]").forEach((button) =>
      button.addEventListener("click", () => this.setMode(ctx, button.dataset.mode)));

    // Most rides happen in the Boston-Cambridge core.
    ctx.map.setView([42.357, -71.085], 13);
    this.load(ctx, ctx.state.monthIndex);

    // Switch to every-ride mode once the server confirms the database exists.
    ctx.api.playback.available().then((available) => {
      if (!available || !this.canvas) return;
      ctx.controls.querySelector("#play-mode-block").hidden = false;
      this.setMode(ctx, ctx.state.playbackMode || "day");
    });
  },

  disable(ctx) {
    this.setPlaying(false);
    this.loadToken += 1;
    if (this.canvas) this.canvas.remove();
    this.canvas = null;
    this.rides = [];
  },

  setMode(ctx, mode) {
    this.mode = mode;
    ctx.state.playbackMode = mode;
    ctx.controls.querySelectorAll("[data-mode]").forEach((button) =>
      button.setAttribute("aria-pressed", String(button.dataset.mode === mode)));
    ctx.controls.querySelector("#play-day-block").hidden = mode !== "day";
    ctx.controls.querySelector("#play-total-label").textContent = mode === "day" ? "RIDES THAT DAY" : "SAMPLED RIDES";
    document.getElementById("intro-text").textContent = mode === "day"
      ? "Every ride of the chosen day, replayed on its 24-hour clock."
      : "Sampled rides from the selected month, replayed on one 24-hour clock.";
    this.load(ctx, ctx.state.monthIndex);
  },

  load(ctx, monthIndex) {
    if (!this.canvas || !ctx.controls.querySelector("#hour-chart")) return;
    if (this.mode === "day") this.loadMonthDays(ctx, monthIndex);
    else this.loadSample(ctx, monthIndex);
  },

  // Month sample from data/rides.js (the original Playback behavior).
  loadSample(ctx, monthIndex) {
    this.loadToken += 1;
    const month = ctx.api.rides().months[monthIndex];
    const sample = ctx.api.rides().playbackByMonth[monthIndex].map((r) => {
      const [, time] = r.startedAt.split("T");
      const [h, m, s] = time.split(":").map(Number);
      return { ...r, startSec: h * 3600 + m * 60 + s };
    });
    this.setRides(ctx, sample);
    this.setNote(!this.rides.length
      ? `No rides to play for ${BB.format.month(month.key)}: trip files before 2015 do not record station coordinates, so there is nothing to place on the map.`
      : `${BB.format.number(this.rides.length)} of ${BB.format.number(month.rides)} rides in ${BB.format.month(month.key)}, chosen at random from rides with start and end coordinates. `
        + "All days in the month share one clock, so the dots show a typical day's rhythm, not one date.");
  },

  // Every ride: list the month's days, then load the chosen day.
  async loadMonthDays(ctx, monthIndex) {
    const token = ++this.loadToken;
    const month = ctx.api.rides().months[monthIndex];
    let days;
    try {
      days = await ctx.api.playback.days(month.key);
    } catch (error) {
      if (token === this.loadToken) this.setNote(`Could not load days for ${BB.format.month(month.key)}: ${error.message}`);
      return;
    }
    if (token !== this.loadToken || !this.canvas) return;
    this.renderDays(ctx, days);
    if (!days.length) {
      this.setRides(ctx, []);
      ctx.controls.querySelector("#play-day-value").textContent = "";
      this.setNote(`No rides with a map location in ${BB.format.month(month.key)}.`);
      return;
    }
    // Keep the same day of the month when stepping months; otherwise start on
    // the month's busiest day.
    const dayOfMonth = ctx.state.playbackDay ? ctx.state.playbackDay.slice(8) : null;
    const same = days.find(([day]) => day.slice(8) === dayOfMonth);
    const busiest = days.reduce((a, b) => (b[1] > a[1] ? b : a));
    this.loadDay(ctx, (same || busiest)[0]);
  },

  async loadDay(ctx, day) {
    const token = ++this.loadToken;
    ctx.state.playbackDay = day;
    const label = this.formatDay(day);
    ctx.controls.querySelector("#play-day-value").textContent = label;
    if (this.dayBars) this.dayBars.classed("is-current", (d) => d[0] === day);
    this.setNote(`Loading every ride on ${label}…`);
    let rides;
    try {
      rides = await ctx.api.playback.rides(day);
    } catch (error) {
      if (token === this.loadToken) this.setNote(`Could not load rides for ${label}: ${error.message}`);
      return;
    }
    if (token !== this.loadToken || !this.canvas) return;
    this.setRides(ctx, rides);
    const skipped = rides.length - this.rides.length;
    this.setNote(`Every ride that started on ${label}: ${BB.format.number(this.rides.length)} rides`
      + (skipped ? ` (${BB.format.number(skipped)} under a minute or over three hours left out)` : "")
      + ". Rides from 2011-2014 are placed at their station's location in the 2017 station list.");
  },

  setRides(ctx, rides) {
    // Rides under a minute or over three hours are mostly docking errors or
    // lost bikes, and would sit motionless or streak across the map.
    this.rides = rides
      .filter((r) => r.duration >= 60 && r.duration <= 3 * 3600)
      .map((r) => ({ ...r, start: r.startSec, color: this.colors[r.riderType] || this.colors.other }));
    this.projectedZoom = null;
    // Faint finished paths pile up on a busy day; keep the map readable by
    // making each one fainter as the ride count grows.
    const n = Math.max(this.rides.length, 1);
    this.doneAlpha = Math.max(0.025, Math.min(0.14, 0.14 * Math.sqrt(1000 / n)));
    this.dotRadius = n > 2000 ? 3.5 : 5;
    ctx.controls.querySelector("#play-total").textContent = BB.format.number(this.rides.length);
    this.renderHours(ctx);
    this.draw(ctx);
  },

  setNote(text) {
    document.getElementById("data-note").textContent = text;
  },

  formatDay(day) {
    const [y, m, d] = day.split("-").map(Number);
    return new Date(y, m - 1, d).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", year: "numeric" });
  },

  // Rides per day in the month; click a bar to play that day.
  renderDays(ctx, days) {
    const container = ctx.controls.querySelector("#day-chart");
    container.replaceChildren();
    const width = 300;
    const height = 34;
    const x = d3.scaleBand().domain(days.map((d) => d[0])).range([0, width]).paddingInner(0.2);
    const y = d3.scaleLinear().domain([0, d3.max(days, (d) => d[1]) || 1]).range([height, 2]);
    const svg = d3.select(container).append("svg").attr("viewBox", `0 0 ${width} ${height}`).attr("preserveAspectRatio", "none");
    this.dayBars = svg.selectAll("rect.day-bar").data(days).join("rect")
      .attr("class", "day-bar spark-bar")
      .attr("x", (d) => x(d[0]))
      .attr("width", x.bandwidth())
      .attr("y", (d) => y(d[1]))
      .attr("height", (d) => height - y(d[1]));
    svg.selectAll("rect.spark-hit").data(days).join("rect")
      .attr("class", "spark-hit")
      .attr("x", (d) => x(d[0]) - (x.step() - x.bandwidth()) / 2)
      .attr("width", x.step())
      .attr("height", height)
      .on("click", (_, d) => this.loadDay(ctx, d[0]))
      .append("title")
      .text((d) => `${this.formatDay(d[0])}: ${BB.format.number(d[1])} rides`);
  },

  // Departures per hour, with a marker at the current clock.
  renderHours(ctx) {
    const container = ctx.controls.querySelector("#hour-chart");
    container.replaceChildren();
    const counts = d3.range(24).map((h) => ({ h, n: 0 }));
    this.rides.forEach((r) => { counts[Math.floor(r.start / 3600) % 24].n += 1; });
    const noun = this.mode === "day" ? "departures" : "sampled departures";
    const width = 300;
    const height = 34;
    const x = d3.scaleBand().domain(d3.range(24)).range([0, width]).paddingInner(0.2);
    const y = d3.scaleLinear().domain([0, d3.max(counts, (c) => c.n) || 1]).range([height, 2]);
    const svg = d3.select(container).append("svg").attr("viewBox", `0 0 ${width} ${height}`).attr("preserveAspectRatio", "none");
    svg.selectAll("rect.hour-bar").data(counts).join("rect")
      .attr("class", "hour-bar spark-bar")
      .attr("x", (c) => x(c.h))
      .attr("width", x.bandwidth())
      .attr("y", (c) => y(c.n))
      .attr("height", (c) => height - y(c.n));
    svg.selectAll("rect.spark-hit").data(counts).join("rect")
      .attr("class", "spark-hit")
      .attr("x", (c) => x(c.h) - (x.step() - x.bandwidth()) / 2)
      .attr("width", x.step())
      .attr("height", height)
      .on("click", (_, c) => {
        this.clock = c.h * 3600;
        this.draw(ctx);
      })
      .append("title")
      .text((c) => `${String(c.h).padStart(2, "0")}:00 – ${String(c.h).padStart(2, "0")}:59: ${BB.format.number(c.n)} ${noun}`);
    this.hourBars = svg.selectAll("rect.hour-bar");
  },

  setPlaying(playing) {
    this.playing = playing;
    const button = document.getElementById("play-toggle");
    if (button) {
      button.textContent = playing ? "Pause" : "Play";
      button.setAttribute("aria-pressed", String(playing));
    }
    if (this.frame) cancelAnimationFrame(this.frame);
    this.frame = null;
    if (!playing) return;
    let last = performance.now();
    const tick = (now) => {
      // Cap the step so a background tab does not jump hours on return.
      const elapsed = Math.min(now - last, 100) / 1000;
      last = now;
      this.clock = (this.clock + elapsed * this.speed) % 86400;
      this.draw(this.ctx);
      this.frame = requestAnimationFrame(tick);
    };
    this.frame = requestAnimationFrame(tick);
  },

  // A canvas over the map. Positions are kept as world pixels for the current
  // zoom, so panning and animating only subtract the view's top-left corner.
  makeCanvas(map) {
    const canvas = L.DomUtil.create("canvas", "playback-canvas", map.getContainer());
    const resize = () => {
      const size = map.getSize();
      const ratio = window.devicePixelRatio || 1;
      canvas.width = size.x * ratio;
      canvas.height = size.y * ratio;
      canvas.style.width = `${size.x}px`;
      canvas.style.height = `${size.y}px`;
      canvas.getContext("2d").setTransform(ratio, 0, 0, ratio, 0, 0);
      this.draw(this.ctx);
    };
    const redraw = () => this.draw(this.ctx);
    const hide = () => { canvas.style.visibility = "hidden"; };
    const show = () => { canvas.style.visibility = "visible"; redraw(); };
    const hover = (event) => this.hover(map, event);
    const leave = () => map.closeTooltip(this.tooltip);
    this.tooltip = L.tooltip({ direction: "top", offset: [0, -6] });
    map.on("resize", resize).on("move", redraw).on("zoomstart", hide).on("zoomend", show)
      .on("mousemove", hover).on("mouseout", leave);
    resize();
    return {
      element: canvas,
      remove: () => {
        map.off("resize", resize).off("move", redraw).off("zoomstart", hide).off("zoomend", show)
          .off("mousemove", hover).off("mouseout", leave);
        map.closeTooltip(this.tooltip);
        canvas.remove();
      },
    };
  },

  project(map) {
    const zoom = map.getZoom();
    if (this.projectedZoom === zoom) return;
    this.rides.forEach((r) => {
      const a = map.project([r.startLat, r.startLng], zoom);
      const b = map.project([r.endLat, r.endLng], zoom);
      r.ax = a.x; r.ay = a.y; r.bx = b.x; r.by = b.y;
    });
    this.projectedZoom = zoom;
  },

  draw(ctx) {
    if (!ctx || !this.canvas) return;
    const map = ctx.map;
    const g = this.canvas.element.getContext("2d");
    const size = map.getSize();
    g.clearRect(0, 0, size.x, size.y);
    this.project(map);
    const origin = map.getPixelBounds().min;
    const ox = origin.x;
    const oy = origin.y;
    const t = this.clock;
    const groups = new Map(Object.values(this.colors).map((c) => [c, { done: [], riding: [] }]));
    this.riding = [];

    // Each ride is in one of three states: not started (nothing drawn),
    // riding (dot plus path so far), or finished (a faint full path, so the
    // day's pattern builds up as the clock runs).
    for (const r of this.rides) {
      const progress = (t - r.start) / r.duration;
      if (progress < 0) continue;
      const group = groups.get(r.color);
      if (progress > 1) {
        group.done.push(r);
      } else {
        r.x = r.ax + (r.bx - r.ax) * progress - ox;
        r.y = r.ay + (r.by - r.ay) * progress - oy;
        group.riding.push(r);
        this.riding.push(r);
      }
    }

    g.lineWidth = 1.5;
    groups.forEach(({ done }, color) => {
      if (!done.length) return;
      g.globalAlpha = this.doneAlpha;
      g.strokeStyle = color;
      g.beginPath();
      for (const r of done) { g.moveTo(r.ax - ox, r.ay - oy); g.lineTo(r.bx - ox, r.by - oy); }
      g.stroke();
    });
    groups.forEach(({ riding }, color) => {
      if (!riding.length) return;
      g.globalAlpha = 0.4;
      g.strokeStyle = color;
      g.beginPath();
      for (const r of riding) { g.moveTo(r.ax - ox, r.ay - oy); g.lineTo(r.x, r.y); }
      g.stroke();
    });
    g.globalAlpha = 0.95;
    g.strokeStyle = "#fbfcf8";
    groups.forEach(({ riding }, color) => {
      if (!riding.length) return;
      g.fillStyle = color;
      g.beginPath();
      for (const r of riding) { g.moveTo(r.x + this.dotRadius, r.y); g.arc(r.x, r.y, this.dotRadius, 0, Math.PI * 2); }
      g.fill();
      g.stroke();
    });
    g.globalAlpha = 1;

    const hours = Math.floor(t / 3600);
    const minutes = Math.floor((t % 3600) / 60);
    const label = `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}`;
    ctx.setDate(label);
    const controls = ctx.controls;
    const clockInput = controls.querySelector("#play-clock");
    if (clockInput) {
      clockInput.value = Math.floor(t);
      clockInput.setAttribute("aria-valuetext", label);
      controls.querySelector("#play-clock-value").textContent = label;
      controls.querySelector("#play-active").textContent = BB.format.number(this.riding.length);
    }
    if (this.hourBars) this.hourBars.classed("is-current", (c) => c.h === hours);
  },

  // Canvas dots have no DOM element, so find the nearest one under the cursor.
  hover(map, event) {
    const point = event.containerPoint;
    let best = null;
    let bestDistance = 10;
    for (const r of this.riding || []) {
      const distance = Math.hypot(r.x - point.x, r.y - point.y);
      if (distance < bestDistance) { best = r; bestDistance = distance; }
    }
    if (!best) {
      map.closeTooltip(this.tooltip);
      return;
    }
    const type = best.riderType ? best.riderType[0].toUpperCase() + best.riderType.slice(1) : "Unknown rider type";
    const h = Math.floor(best.start / 3600);
    const m = Math.floor((best.start % 3600) / 60);
    const bike = best.electric === 1 ? " · e-bike" : best.electric === 0 ? " · classic bike" : "";
    this.tooltip
      .setLatLng(map.containerPointToLatLng([best.x, best.y]))
      .setContent(`${type}${bike} · started ${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")} · ${Math.round(best.duration / 60)} min`);
    map.openTooltip(this.tooltip);
  },
};
