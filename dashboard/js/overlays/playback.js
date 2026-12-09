window.BB = window.BB || {};
BB.overlays = BB.overlays || {};

const playbackDayMilliseconds = 24 * 60 * 60 * 1000;
const playbackTickMilliseconds = 100;
const playbackStepMilliseconds = 6000;
const playbackTraceDurationSeconds = 60;
const playbackTraceMaximumMeters = 400;

BB.overlays.playback = {
  enable(ctx) {
    const tracePane =
      ctx.map.getPane("playbackTracePane")
      || ctx.map.createPane("playbackTracePane");
    tracePane.style.zIndex = "440";
    const pane =
      ctx.map.getPane("playbackPane") || ctx.map.createPane("playbackPane");
    pane.style.zIndex = "450";
    const traceRenderer = L.canvas({ pane: "playbackTracePane", padding: 0.5 });
    const dotRenderer = L.canvas({ pane: "playbackPane", padding: 0.5 });
    const layer = L.layerGroup().addTo(ctx.map);
    let active = true;
    let requestGeneration = 0;
    let monthBins = [];
    let dayBins = [];
    let selectedMonth = null;
    let selectedDate = null;
    let playbackRides = [];
    let timer = null;
    let playbackSpeed = 1;

    const controls = document.createElement("div");
    controls.className = "playback-controls";

    function makeHistogram(title, description, id) {
      const section = document.createElement("section");
      section.className = "playback-stage";
      section.setAttribute("aria-labelledby", `${id}-title`);

      const heading = document.createElement("h2");
      heading.id = `${id}-title`;
      heading.textContent = title;
      section.append(heading);

      const note = document.createElement("p");
      note.className = "playback-note";
      note.textContent = description;
      section.append(note);

      const histogram = document.createElement("div");
      histogram.id = id;
      histogram.className = "playback-histogram";
      histogram.setAttribute("role", "group");
      histogram.setAttribute("aria-label", title);
      section.append(histogram);
      return { section, histogram };
    }

    const monthStage = makeHistogram(
      "1. Select a month",
      "Choose a month to see daily trip counts.",
      "playback-month-histogram"
    );
    const dayStage = makeHistogram(
      "2. Select a day",
      "Choose a day to load rides that started on that date.",
      "playback-day-histogram"
    );
    dayStage.section.hidden = true;
    controls.append(monthStage.section, dayStage.section);

    const queryButton = document.createElement("button");
    queryButton.className = "playback-query-button";
    queryButton.type = "button";
    queryButton.textContent = "Query selected day";
    queryButton.disabled = true;
    controls.append(queryButton);

    const transport = document.createElement("section");
    transport.className = "playback-transport";
    transport.hidden = true;

    const transportHeading = document.createElement("h2");
    transportHeading.textContent = "Playback timeline";
    transport.append(transportHeading);

    const transportControls = document.createElement("div");
    transportControls.className = "playback-transport-controls";
    const playButton = document.createElement("button");
    playButton.className = "playback-play-button";
    playButton.type = "button";
    playButton.textContent = "Play";
    playButton.disabled = true;
    const speedControls = document.createElement("div");
    speedControls.className = "playback-speed-controls";
    speedControls.setAttribute("role", "group");
    speedControls.setAttribute("aria-label", "Playback speed");
    const speedButtons = new Map();
    for (const speed of [1, 2, 4]) {
      const speedButton = document.createElement("button");
      speedButton.className = "playback-speed-button";
      speedButton.type = "button";
      speedButton.textContent = `${speed}x`;
      speedButton.setAttribute("aria-label", `${speed}x playback speed`);
      speedButton.setAttribute("aria-pressed", String(speed === playbackSpeed));
      speedButton.addEventListener("click", () => {
        playbackSpeed = speed;
        for (const [buttonSpeed, button] of speedButtons) {
          button.setAttribute(
            "aria-pressed",
            String(buttonSpeed === playbackSpeed)
          );
        }
      });
      speedButtons.set(speed, speedButton);
      speedControls.append(speedButton);
    }
    transportControls.append(playButton, speedControls);

    const timeLabel = document.createElement("output");
    timeLabel.className = "playback-time-label";
    timeLabel.setAttribute("aria-live", "polite");
    transportControls.append(timeLabel);

    const timelineLabel = document.createElement("label");
    timelineLabel.className = "playback-timeline-label";
    timelineLabel.textContent = "Time";
    const timeline = document.createElement("input");
    timeline.className = "playback-timeline";
    timeline.type = "range";
    timeline.min = "0";
    timeline.max = "1";
    timeline.step = String(60 * 1000);
    timeline.disabled = true;
    timeline.setAttribute("aria-label", "Playback time");
    timelineLabel.append(timeline);
    transport.append(transportControls, timelineLabel);
    controls.append(transport);

    const status = document.createElement("p");
    status.className = "playback-status";
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    ctx.controls.replaceChildren(controls, status);

    function renderHistogram(container, bins, selectedKey, onSelect) {
      container.replaceChildren();
      if (!bins.length) {
        container.textContent = "No trips were recorded for this selection.";
        return;
      }

      const maximum = bins.reduce(
        (largest, bin) => Math.max(largest, bin.count),
        0
      );
      for (const bin of bins) {
        const button = document.createElement("button");
        button.className = "playback-bin";
        button.type = "button";
        button.disabled = bin.count === 0;
        button.setAttribute("aria-pressed", String(bin.key === selectedKey));
        button.setAttribute(
          "aria-label",
          `${bin.label}: ${bin.count.toLocaleString()} trips`
        );
        button.title = `${bin.label}: ${bin.count.toLocaleString()} trips`;

        const count = document.createElement("span");
        count.className = "playback-bin-count";
        count.textContent = bin.count.toLocaleString();
        const bar = document.createElement("span");
        bar.className = "playback-bin-bar";
        const height = maximum > 0 && bin.count > 0
          ? Math.max(2, (bin.count / maximum) * 28)
          : 0;
        bar.style.height = `${height}px`;
        const label = document.createElement("span");
        label.className = "playback-bin-label";
        label.textContent = bin.label;
        button.append(count, bar, label);
        button.addEventListener("click", () => onSelect(bin));
        container.append(button);
      }
    }

    function pausePlayback() {
      if (timer !== null) {
        window.clearInterval(timer);
        timer = null;
      }
      playButton.textContent = "Play";
    }

    function clearPlayback() {
      requestGeneration += 1;
      pausePlayback();
      playbackRides = [];
      layer.clearLayers();
      transport.hidden = true;
      playButton.disabled = true;
      timeline.disabled = true;
      queryButton.disabled = true;
    }

    async function loadHistogram(level, filters, container, onSelect) {
      const generation = ++requestGeneration;
      status.classList.remove("is-error");
      status.textContent = `Loading ${level} histogram...`;
      container.replaceChildren();
      try {
        const result = await ctx.api.getPlaybackBins({ level, ...filters });
        if (!active || generation !== requestGeneration) return;
        if (!Array.isArray(result.bins)) {
          throw new Error("The playback histogram API returned an invalid response.");
        }
        if (level === "month") monthBins = result.bins;
        if (level === "day") dayBins = result.bins;
        renderHistogram(container, result.bins, null, onSelect);
        status.textContent = result.bins.some((bin) => bin.count > 0)
          ? `Select a ${level} bin to continue.`
          : `No trips are available in the ${level} histogram.`;
      } catch (error) {
        if (!active || generation !== requestGeneration) return;
        console.error(`Could not load playback ${level} bins.`, error);
        status.textContent = `Could not load ${level} histogram: ${error.message}`;
        status.classList.add("is-error");
      }
    }

    function selectMonth(bin) {
      clearPlayback();
      selectedMonth = bin.key;
      selectedDate = null;
      renderHistogram(monthStage.histogram, monthBins, selectedMonth, selectMonth);
      dayStage.section.hidden = false;
      loadHistogram(
        "day",
        { month: selectedMonth },
        dayStage.histogram,
        selectDay
      );
    }

    function selectDay(bin) {
      clearPlayback();
      selectedDate = bin.key;
      renderHistogram(dayStage.histogram, dayBins, selectedDate, selectDay);
      queryButton.disabled = false;
      status.classList.remove("is-error");
      status.textContent = `Selected ${selectedDate}. Query this day to load rides.`;
    }

    function parseTimestamp(value) {
      if (typeof value !== "string") return Number.NaN;
      return Date.parse(value.replace(" ", "T"));
    }

    function renderAt(timestamp) {
      const currentTime = Number(timestamp);
      timeLabel.textContent = new Date(currentTime).toLocaleString(undefined, {
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      });
      for (const ride of playbackRides) {
        const isActive = currentTime >= ride.startTime
          && currentTime <= ride.endTime;
        if (isActive) {
          const progress = (currentTime - ride.startTime)
            / (ride.endTime - ride.startTime);
          const latitude = ride.startLat
            + (ride.endLat - ride.startLat) * progress;
          const longitude = ride.startLng
            + (ride.endLng - ride.startLng) * progress;
          const traceStartProgress = ride.distanceMeters > 0
            ? Math.max(
              0,
              progress - ride.traceLengthMeters / ride.distanceMeters
            )
            : progress;
          const traceStart = [
            ride.startLat + (ride.endLat - ride.startLat) * traceStartProgress,
            ride.startLng + (ride.endLng - ride.startLng) * traceStartProgress,
          ];
          const traceCoordinates = [traceStart, [latitude, longitude]];
          if (!ride.visible) {
            ride.tracer = L.polyline(
              traceCoordinates,
              {
                pane: "playbackTracePane",
                renderer: traceRenderer,
                color: "#e2533f",
                opacity: 0.65,
                weight: 2,
                lineCap: "round",
                lineJoin: "round",
                interactive: false,
              }
            ).addTo(layer);
            ride.marker = L.circleMarker(
              [latitude, longitude],
              {
                pane: "playbackPane",
                renderer: dotRenderer,
                radius: 3,
                color: "#fff",
                weight: 0.7,
                fillColor: "#e2533f",
                fillOpacity: 0.9,
                opacity: 0.9,
                interactive: false,
              }
            ).addTo(layer);
            ride.visible = true;
          } else {
            ride.tracer.setLatLngs(traceCoordinates);
            ride.marker.setLatLng([latitude, longitude]);
          }
        } else if (ride.visible) {
          layer.removeLayer(ride.tracer);
          layer.removeLayer(ride.marker);
          ride.visible = false;
        }
      }
    }

    async function querySelectedDay() {
      if (!selectedDate) return;
      pausePlayback();
      layer.clearLayers();
      playbackRides = [];
      transport.hidden = true;
      queryButton.disabled = true;
      status.classList.remove("is-error");
      status.textContent = `Querying rides for ${selectedDate}...`;
      const generation = ++requestGeneration;
      const startTime = `${selectedDate} 00:00:00`;
      const endTime = `${selectedDate} 23:59:59.999999`;
      const fetchedRides = [];

      try {
        let offset = 0;
        while (true) {
          const result = await ctx.api.getRides({
            start_time_from: startTime,
            start_time_to: endTime,
            limit: 10000,
            offset,
          });
          if (!active || generation !== requestGeneration) return;
          if (!Array.isArray(result.rides)) {
            throw new Error("The rides API returned an invalid response.");
          }
          fetchedRides.push(...result.rides);
          if (result.has_more !== true) break;
          if (result.rides.length === 0) {
            throw new Error("The rides API returned an empty page with more results.");
          }
          offset += result.rides.length;
        }

        const startOfDay = Date.parse(`${selectedDate}T00:00:00`);
        let lastArrival = startOfDay + playbackDayMilliseconds;
        for (const ride of fetchedRides) {
          const startTimestamp = parseTimestamp(ride.start_time);
          const endTimestamp = parseTimestamp(ride.end_time);
          if (
            !Number.isFinite(ride.start_lat)
            || !Number.isFinite(ride.start_lng)
            || !Number.isFinite(ride.end_lat)
            || !Number.isFinite(ride.end_lng)
            || ride.start_lat < -90
            || ride.start_lat > 90
            || ride.end_lat < -90
            || ride.end_lat > 90
            || ride.start_lng < -180
            || ride.start_lng > 180
            || ride.end_lng < -180
            || ride.end_lng > 180
            || !Number.isFinite(startTimestamp)
            || !Number.isFinite(endTimestamp)
            || endTimestamp <= startTimestamp
          ) {
            continue;
          }
          const distanceMeters = ctx.map.distance(
            [ride.start_lat, ride.start_lng],
            [ride.end_lat, ride.end_lng]
          );
          const durationSeconds = (endTimestamp - startTimestamp) / 1000;
          const traceLengthMeters = Math.min(
            (distanceMeters / durationSeconds) * playbackTraceDurationSeconds,
            playbackTraceMaximumMeters
          );
          playbackRides.push({
            marker: null,
            tracer: null,
            distanceMeters,
            traceLengthMeters,
            startTime: startTimestamp,
            endTime: endTimestamp,
            startLat: ride.start_lat,
            startLng: ride.start_lng,
            endLat: ride.end_lat,
            endLng: ride.end_lng,
            visible: false,
          });
          lastArrival = Math.max(lastArrival, endTimestamp);
        }

        if (!playbackRides.length) {
          status.textContent =
            `No rides with valid station coordinates were found for ` +
            `${selectedDate}.`;
          return;
        }

        timeline.min = String(startOfDay);
        timeline.max = String(lastArrival);
        timeline.value = String(startOfDay);
        timeline.disabled = false;
        transport.hidden = false;
        playButton.disabled = false;
        renderAt(startOfDay);
        const skippedRideCount = fetchedRides.length - playbackRides.length;
        status.textContent =
          `${playbackRides.length.toLocaleString()} rides loaded for ` +
          `${selectedDate}. Playback continues through ` +
          `the last arrival; use Play or move the timeline.` +
          (skippedRideCount
            ? ` ${skippedRideCount.toLocaleString()} rides with invalid times or ` +
              `station coordinates were skipped.`
            : "");
      } catch (error) {
        if (!active || generation !== requestGeneration) return;
        console.error("Could not load rides for playback.", error);
        status.textContent = `Could not load playback rides: ${error.message}`;
        status.classList.add("is-error");
        layer.clearLayers();
      } finally {
        if (active && generation === requestGeneration) {
          queryButton.disabled = selectedDate === null;
        }
      }
    }

    function togglePlayback() {
      if (timer !== null) {
        pausePlayback();
        return;
      }
      if (!playbackRides.length) return;

      const maximum = Number(timeline.max);
      let current = Number(timeline.value);
      if (current >= maximum) {
        current = Number(timeline.min);
        timeline.value = String(current);
        renderAt(current);
      }
      playButton.textContent = "Pause";
      timer = window.setInterval(() => {
        current = Math.min(
          maximum,
          current + playbackStepMilliseconds * playbackSpeed
        );
        timeline.value = String(current);
        renderAt(current);
        if (current >= maximum) pausePlayback();
      }, playbackTickMilliseconds);
    }

    queryButton.addEventListener("click", querySelectedDay);
    playButton.addEventListener("click", togglePlayback);
    timeline.addEventListener("input", () => {
      pausePlayback();
      renderAt(timeline.value);
    });

    loadHistogram("month", {}, monthStage.histogram, selectMonth);

    return {
      disable() {
        active = false;
        requestGeneration += 1;
        pausePlayback();
        layer.remove();
        ctx.controls.replaceChildren();
      },
    };
  },
};
