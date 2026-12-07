// Playback overlay: plays a random sample of the selected month's rides on a
// single 24-hour clock. Each ride is a dot moving in a straight line from its
// start to its end coordinates over its recorded duration (routes are not in
// the data). The export keeps a fixed-size sample per month, so all sampled
// days are laid onto one clock rather than played day by day.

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
    this.layer = L.layerGroup().addTo(ctx.map);
    this.clock = 7.5 * 3600;
    this.playing = false;
    this.speed = this.speeds[1].secondsPerSecond;
    this.frame = null;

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
        text: "Sampled rides from the selected month, replayed on one 24-hour clock.",
      },
      kicker: "RIDES IN MOTION",
      title: "Playback",
      date: { label: "CLOCK", value: "07:30" },
      legend,
      source: "Source: Bluebikes trip data (random sample per month)",
      note: "",
    });

    BB.ui.monthControl(ctx, (index) => this.load(ctx, index));

    const options = document.createElement("div");
    options.innerHTML = `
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
        <div><strong id="play-total">0</strong><span>SAMPLED RIDES</span></div>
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
    this.load(ctx, ctx.state.monthIndex);
    // Most rides happen in the Boston-Cambridge core.
    ctx.map.setView([42.357, -71.085], 13);
  },

  disable(ctx) {
    this.setPlaying(false);
    if (this.layer) ctx.map.removeLayer(this.layer);
    this.layer = null;
  },

  load(ctx, monthIndex) {
    if (!this.layer || !ctx.controls.querySelector("#hour-chart")) return;
    const month = ctx.api.rides().months[monthIndex];
    const sample = ctx.api.rides().playbackByMonth[monthIndex];
    // Rides under a minute or over three hours are mostly docking errors or
    // lost bikes, and would sit motionless or streak across the map.
    this.rides = sample
      .filter((r) => r.duration >= 60 && r.duration <= 3 * 3600)
      .map((r) => {
        const [, time] = r.startedAt.split("T");
        const [h, m, s] = time.split(":").map(Number);
        return { ...r, start: h * 3600 + m * 60 + s, color: this.colors[r.riderType] || this.colors.other };
      });

    this.layer.clearLayers();
    this.rides.forEach((r) => {
      r.trail = L.polyline([[r.startLat, r.startLng]], { color: r.color, weight: 1.5, opacity: 0.35, interactive: false });
      r.dot = L.circleMarker([r.startLat, r.startLng], {
        radius: 5,
        color: "#fbfcf8",
        weight: 1.5,
        fillColor: r.color,
        fillOpacity: 0.95,
      });
      const tip = document.createElement("span");
      const type = r.riderType ? r.riderType[0].toUpperCase() + r.riderType.slice(1) : "Unknown rider type";
      tip.textContent = `${type} · ${r.startedAt.replace("T", " ").slice(0, 16)} · ${Math.round(r.duration / 60)} min`;
      r.dot.bindTooltip(tip);
      r.state = "waiting";
    });

    ctx.controls.querySelector("#play-total").textContent = BB.format.number(this.rides.length);
    this.renderHours(ctx);
    document.getElementById("data-note").textContent = !this.rides.length
      ? `No rides to play for ${BB.format.month(month.key)}: trip files before 2015 do not record station coordinates, so there is nothing to place on the map.`
      : `${BB.format.number(this.rides.length)} of ${BB.format.number(month.rides)} rides in ${BB.format.month(month.key)}, chosen at random from rides with start and end coordinates. `
      + "All days in the month share one clock, so the dots show a typical day's rhythm, not one date.";
    this.draw(ctx);
  },

  // Departures per hour in the sample, with a marker at the current clock.
  renderHours(ctx) {
    const container = ctx.controls.querySelector("#hour-chart");
    container.replaceChildren();
    const counts = d3.range(24).map((h) => ({ h, n: 0 }));
    this.rides.forEach((r) => { counts[Math.floor(r.start / 3600)].n += 1; });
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
      .text((c) => `${String(c.h).padStart(2, "0")}:00 – ${String(c.h).padStart(2, "0")}:59: ${c.n} sampled departures`);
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

  draw(ctx) {
    this.ctx = ctx;
    if (!this.layer || !this.rides) return;
    const t = this.clock;
    let active = 0;
    // Each ride is in one of three states: not started (nothing drawn),
    // riding (dot plus path so far), or finished (a faint full path, so the
    // day's pattern builds up as the clock runs).
    this.rides.forEach((r) => {
      const progress = (t - r.start) / r.duration;
      const state = progress < 0 ? "waiting" : progress <= 1 ? "riding" : "done";
      if (state === "riding") {
        active += 1;
        const point = [r.startLat + (r.endLat - r.startLat) * progress, r.startLng + (r.endLng - r.startLng) * progress];
        r.dot.setLatLng(point);
        r.trail.setLatLngs([[r.startLat, r.startLng], point]);
      }
      if (state === r.state) return;
      if (state === "riding") {
        r.trail.setStyle({ opacity: 0.4 });
        this.layer.addLayer(r.trail);
        this.layer.addLayer(r.dot);
      } else {
        this.layer.removeLayer(r.dot);
        if (state === "done") {
          r.trail.setLatLngs([[r.startLat, r.startLng], [r.endLat, r.endLng]]);
          r.trail.setStyle({ opacity: 0.14 });
          this.layer.addLayer(r.trail);
        } else {
          this.layer.removeLayer(r.trail);
        }
      }
      r.state = state;
    });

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
      controls.querySelector("#play-active").textContent = BB.format.number(active);
    }
    if (this.hourBars) this.hourBars.classed("is-current", (c) => c.h === hours);
  },
};
