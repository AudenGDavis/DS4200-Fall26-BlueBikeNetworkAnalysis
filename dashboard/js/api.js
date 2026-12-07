window.BB = window.BB || {};

// Rough Boston-area bounds. Ride files occasionally contain placeholder or
// GPS-error coordinates (0,0, test stations); those stay out of map views.
const BB_AREA = { minLat: 42.15, maxLat: 42.55, minLng: -71.35, maxLng: -70.9 };

function bbInArea(lat, lng) {
  return lat != null && lng != null
    && lat >= BB_AREA.minLat && lat <= BB_AREA.maxLat
    && lng >= BB_AREA.minLng && lng <= BB_AREA.maxLng;
}

BB.api = {
  getStations() {
    return Array.isArray(window.BB_STATION_SNAPSHOT)
      ? window.BB_STATION_SNAPSHOT
      : [];
  },

  hasRideData() {
    const data = window.BB_RIDE_DATA;
    return Boolean(data && Array.isArray(data.months) && data.months.length);
  },

  // Indexes the exported ride aggregates once, on first use.
  rides() {
    if (this._rides) return this._rides;
    const data = window.BB_RIDE_DATA;
    const stationsById = new Map();
    data.stations.forEach((station) => {
      if (!bbInArea(station.lat, station.lng)) return;
      const byMonth = new Map(station.counts.map(([month, starts, ends]) => [month, { starts, ends }]));
      stationsById.set(station.id, { ...station, byMonth });
    });

    const flowsByMonth = data.months.map(() => []);
    data.flows.forEach(([month, from, to, count]) => {
      flowsByMonth[month].push({ from, to, count });
    });

    const playbackByMonth = data.months.map(() => []);
    data.playback.forEach(([month, startedAt, startLat, startLng, endLat, endLng, riderType, duration]) => {
      if (!bbInArea(startLat, startLng) || !bbInArea(endLat, endLng)) return;
      playbackByMonth[month].push({ startedAt, startLat, startLng, endLat, endLng, riderType, duration });
    });

    // A month with under 1% of its neighbors' rides has no source file of its
    // own; its rides are spillover from adjacent files (rides that started
    // just before midnight at a month boundary). Genuinely quiet months, such
    // as the July 2011 launch or early Hubway winters, sit well above 1%.
    const months = data.months.map((month, index) => {
      const nearby = data.months.slice(Math.max(0, index - 6), index + 7).map((m) => m.rides);
      const typical = d3.median(nearby) || 0;
      return { ...month, partial: month.rides < typical * 0.01 };
    });

    this._rides = { meta: data.meta, months, stationsById, flowsByMonth, playbackByMonth };
    return this._rides;
  },

  // Active stations in a month, with that month's starts and ends.
  stationsForMonth(monthIndex) {
    const result = [];
    this.rides().stationsById.forEach((station) => {
      const counts = station.byMonth.get(monthIndex);
      if (counts) result.push({ ...station, starts: counts.starts, ends: counts.ends });
    });
    return result;
  },
};

// Every ride of a day, from the optional playback database served by
// scripts/serve_dashboard.py (built with data_pipeline.py playback-db).
// Without that server or database, available() resolves to false and
// Playback uses the monthly sample in data/rides.js instead.
BB.api.playback = {
  _cache: new Map(),

  async getJson(path) {
    if (!this._cache.has(path)) {
      const request = fetch(path).then(async (response) => {
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || `Server returned ${response.status}`);
        return body;
      });
      this._cache.set(path, request);
      request.catch(() => this._cache.delete(path));
    }
    return this._cache.get(path);
  },

  async available() {
    try {
      return (await this.getJson("/api/playback/status")).available === true;
    } catch {
      return false; // plain file server, or opened from disk
    }
  },

  // -> [[ "YYYY-MM-DD", rides ], ...] for each day of the month with rides
  async days(monthKey) {
    return (await this.getJson(`/api/playback/days?month=${monthKey}`)).days;
  },

  // -> [{ startSec, duration, startLat, startLng, endLat, endLng, riderType, electric }]
  async rides(day) {
    const body = await this.getJson(`/api/playback/rides?day=${day}`);
    const riderTypes = ["member", "casual", null];
    return body.rides.map(([startSec, duration, startLat, startLng, endLat, endLng, rider, electric]) => ({
      startSec, duration, startLat, startLng, endLat, endLng,
      riderType: riderTypes[rider] ?? null,
      electric,
    }));
  },
};

BB.format = {
  month(key) {
    const [year, month] = key.split("-").map(Number);
    return new Date(year, month - 1, 1).toLocaleDateString("en-US", { month: "short", year: "numeric" });
  },
  number(value) {
    return Number(value).toLocaleString("en-US");
  },
};

BB.ui = {
  // Month picker shared by the ride views: a sparkline of monthly rides with a
  // marker for the selected month, a slider, and previous/next buttons.
  // The selected month lives on ctx.state so it carries across views.
  monthControl(ctx, onChange) {
    const { months } = ctx.api.rides();
    const wrap = document.createElement("div");
    wrap.className = "month-control";
    wrap.innerHTML = `
      <div class="month-control-head">
        <span class="field-label" id="month-label-title">Month</span>
        <strong class="month-current" aria-live="polite"></strong>
      </div>
      <div class="month-spark" aria-hidden="true"></div>
      <div class="month-stepper">
        <button type="button" class="step-button" data-step="-1" aria-label="Previous month">&lsaquo;</button>
        <input type="range" class="month-range" min="0" max="${months.length - 1}" step="1" aria-labelledby="month-label-title">
        <button type="button" class="step-button" data-step="1" aria-label="Next month">&rsaquo;</button>
      </div>
      <p class="month-summary"></p>
    `;
    ctx.controls.append(wrap);

    const range = wrap.querySelector(".month-range");
    const spark = this.sparkline(wrap.querySelector(".month-spark"), months, (index) => set(index));

    const set = (index) => {
      index = Math.max(0, Math.min(months.length - 1, index));
      ctx.state.monthIndex = index;
      const month = months[index];
      range.value = index;
      range.setAttribute("aria-valuetext", BB.format.month(month.key));
      wrap.querySelector(".month-current").textContent = BB.format.month(month.key);
      const typed = month.member + month.casual;
      const memberShare = typed ? Math.round((month.member / typed) * 100) : null;
      const summary = wrap.querySelector(".month-summary");
      summary.classList.toggle("is-warning", month.partial);
      summary.textContent = month.partial
        ? `Incomplete: no trip file for this month, only ${BB.format.number(month.rides)} rides that spilled over from neighboring files`
        : `${BB.format.number(month.rides)} rides` + (memberShare == null ? "" : ` · ${memberShare}% members`);
      spark.mark(index);
      onChange(index);
    };

    range.addEventListener("input", () => set(Number(range.value)));
    wrap.querySelectorAll(".step-button").forEach((button) =>
      button.addEventListener("click", () => set(ctx.state.monthIndex + Number(button.dataset.step))));

    if (ctx.state.monthIndex == null) {
      const complete = months.map((m, i) => (m.partial ? -1 : i)).filter((i) => i >= 0);
      ctx.state.monthIndex = complete.length ? complete[complete.length - 1] : months.length - 1;
    }
    set(ctx.state.monthIndex);
    return { set };
  },

  sparkline(container, months, onPick) {
    const width = 300;
    const height = 44;
    const x = d3.scaleBand().domain(d3.range(months.length)).range([0, width]).paddingInner(0.15);
    const y = d3.scaleLinear().domain([0, d3.max(months, (m) => m.rides) || 1]).range([height, 2]);
    const svg = d3.select(container).append("svg")
      .attr("viewBox", `0 0 ${width} ${height}`)
      .attr("preserveAspectRatio", "none");
    const bars = svg.selectAll("rect").data(months).join("rect")
      .attr("x", (_, i) => x(i))
      .attr("width", x.bandwidth())
      .attr("y", (m) => y(m.rides))
      .attr("height", (m) => height - y(m.rides))
      .attr("class", (m) => (m.partial ? "spark-bar is-partial" : "spark-bar"));
    // Wide transparent hit areas so a month is easy to click.
    svg.selectAll("rect.spark-hit").data(months).join("rect")
      .attr("class", "spark-hit")
      .attr("x", (_, i) => x(i) - (x.step() - x.bandwidth()) / 2)
      .attr("width", x.step())
      .attr("y", 0)
      .attr("height", height)
      .on("click", (_, m) => onPick(months.indexOf(m)))
      .append("title")
      .text((m) => `${BB.format.month(m.key)}: ${BB.format.number(m.rides)} rides${m.partial ? " (incomplete month)" : ""}`);
    return {
      mark(index) {
        bars.classed("is-current", (_, i) => i === index);
      },
    };
  },
};
