window.BB = window.BB || {};
BB.overlays = BB.overlays || {};

const networkSettings = { minimumRides: 1 };

BB.overlays.network = {
  enable(ctx) {
    const networkPane =
      ctx.map.getPane("networkPane") || ctx.map.createPane("networkPane");
    // Keep connection lines beneath station markers in Leaflet's overlay pane.
    networkPane.style.zIndex = "350";
    const layer = L.layerGroup().addTo(ctx.map);
    let active = true;
    let requestGeneration = 0;
    let connections = [];
    let hasMore = false;
    let appliedStartDate = "";
    let appliedEndDate = "";

    const form = document.createElement("form");
    form.className = "network-controls";

    const thresholdFieldset = document.createElement("fieldset");
    thresholdFieldset.className = "network-subsection";
    const thresholdLegend = document.createElement("legend");
    thresholdLegend.textContent = "Traffic threshold";
    thresholdFieldset.append(thresholdLegend);

    const label = document.createElement("label");
    label.className = "network-threshold";
    label.htmlFor = "network-min-rides";
    label.textContent = "Minimum rides";

    const thresholdInput = document.createElement("input");
    thresholdInput.id = "network-min-rides";
    thresholdInput.name = "minimum-rides";
    thresholdInput.type = "number";
    thresholdInput.min = "1";
    thresholdInput.step = "1";
    thresholdInput.required = true;
    thresholdInput.value = String(networkSettings.minimumRides);
    label.append(thresholdInput);
    thresholdFieldset.append(label);

    const rangeFieldset = document.createElement("fieldset");
    rangeFieldset.className = "network-subsection";
    const rangeLegend = document.createElement("legend");
    rangeLegend.textContent = "Data range";
    rangeFieldset.append(rangeLegend);

    function addDateInput(labelText, id) {
      const dateLabel = document.createElement("label");
      dateLabel.className = "date-range-field";
      dateLabel.htmlFor = id;
      dateLabel.textContent = labelText;
      const input = document.createElement("input");
      input.id = id;
      input.type = "date";
      dateLabel.append(input);
      rangeFieldset.append(dateLabel);
      return input;
    }

    const startDateInput = addDateInput("From", "network-date-from");
    const endDateInput = addDateInput("Through", "network-date-to");
    const rangeNote = document.createElement("p");
    rangeNote.className = "date-range-note";
    rangeNote.textContent = "Leave both dates blank for all available data.";
    rangeFieldset.append(rangeNote);

    const note = document.createElement("p");
    note.className = "network-note";
    note.textContent =
      "Line width represents rides between stations in either direction. " +
      "Connections are limited to the current map view.";

    const applyButton = document.createElement("button");
    applyButton.type = "submit";
    applyButton.textContent = "Apply filters";
    form.append(thresholdFieldset, rangeFieldset, note, applyButton);

    const status = document.createElement("p");
    status.className = "network-status";
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    ctx.controls.replaceChildren(form, status);

    function selectedDateLabel() {
      if (appliedStartDate && appliedEndDate) {
        return `${appliedStartDate} through ${appliedEndDate}`;
      }
      if (appliedStartDate) return `from ${appliedStartDate}`;
      if (appliedEndDate) return `through ${appliedEndDate}`;
      return "all available dates";
    }

    function renderConnections(minimumRides) {
      const bounds = ctx.map.getBounds();
      const visibleConnections = connections.filter(
        (connection) =>
          bounds.contains([
            connection.station_a_lat,
            connection.station_a_lng,
          ])
          && bounds.contains([
            connection.station_b_lat,
            connection.station_b_lng,
          ])
      );
      const maximumRides = visibleConnections.reduce(
        (maximum, connection) => Math.max(maximum, connection.ride_count),
        1
      );

      layer.clearLayers();
      for (const connection of visibleConnections) {
        const line = L.polyline(
          [
            [connection.station_a_lat, connection.station_a_lng],
            [connection.station_b_lat, connection.station_b_lng],
          ],
          {
            color: "#276b8e",
            weight: 3 + 5 * Math.sqrt(connection.ride_count / maximumRides),
            opacity: 0.2,
            pane: "networkPane",
          }
        );
        const tooltip = document.createElement("div");
        tooltip.textContent =
          `${connection.station_a_name || "Unnamed station"} ` +
          `(ID: ${connection.station_a_id}) <-> ` +
          `${connection.station_b_name || "Unnamed station"} ` +
          `(ID: ${connection.station_b_id}): ` +
          `${connection.ride_count.toLocaleString()} rides in both directions`;
        line.bindTooltip(tooltip, { sticky: true });
        line.addTo(layer);
      }

      status.classList.remove("is-error");
      status.textContent = visibleConnections.length
        ? `${visibleConnections.length.toLocaleString()} connections in view ` +
          `(minimum ${minimumRides.toLocaleString()} rides; ${selectedDateLabel()}).`
        : `No connections in this view have at least ${minimumRides.toLocaleString()} rides ` +
          `for ${selectedDateLabel()}.`;
      if (hasMore) {
        status.textContent +=
          " Showing the strongest 10,000; zoom in or raise the threshold to narrow the results.";
      }
    }

    async function loadConnections() {
      const generation = ++requestGeneration;
      const minimumRides = networkSettings.minimumRides;
      const bounds = ctx.map.getBounds();
      applyButton.disabled = true;
      thresholdInput.disabled = true;
      startDateInput.disabled = true;
      endDateInput.disabled = true;
      status.classList.remove("is-error");
      status.textContent = "Loading station connections...";

      try {
        const filters = {
          threshold: minimumRides,
          limit: 10000,
          bbox_south: Math.max(-90, bounds.getSouth()),
          bbox_north: Math.min(90, bounds.getNorth()),
          bbox_west: Math.max(-180, bounds.getWest()),
          bbox_east: Math.min(180, bounds.getEast()),
        };
        if (appliedStartDate) filters.start_time_from = appliedStartDate;
        if (appliedEndDate) filters.start_time_to = appliedEndDate;
        const result = await ctx.api.getNetwork(filters);
        if (!active || generation !== requestGeneration) return;
        if (!Array.isArray(result.connections)) {
          throw new Error("The network API returned an invalid response.");
        }

        connections = result.connections.filter(
          (connection) =>
            Number.isFinite(connection.station_a_lat)
            && Number.isFinite(connection.station_a_lng)
            && Number.isFinite(connection.station_b_lat)
            && Number.isFinite(connection.station_b_lng)
            && Number.isFinite(connection.ride_count)
            && connection.ride_count >= minimumRides
        );
        hasMore = result.has_more === true;
        renderConnections(minimumRides);
      } catch (error) {
        if (!active || generation !== requestGeneration) return;
        console.error("Could not load station network.", error);
        status.textContent = `Could not load station connections: ${error.message}`;
        status.classList.add("is-error");
      } finally {
        if (active && generation === requestGeneration) {
          applyButton.disabled = false;
          thresholdInput.disabled = false;
          startDateInput.disabled = false;
          endDateInput.disabled = false;
        }
      }
    }

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const minimumRides = Number(thresholdInput.value);
      if (!Number.isInteger(minimumRides) || minimumRides < 1) {
        status.textContent = "Enter a whole number of rides greater than zero.";
        status.classList.add("is-error");
        return;
      }
      const startDate = startDateInput.value;
      const endDate = endDateInput.value;
      if (startDate && endDate && startDate > endDate) {
        status.textContent = "The start date must be on or before the end date.";
        status.classList.add("is-error");
        return;
      }
      networkSettings.minimumRides = minimumRides;
      appliedStartDate = startDate;
      appliedEndDate = endDate;
      loadConnections();
    });

    const onMoveEnd = () => loadConnections();
    ctx.map.on("moveend", onMoveEnd);
    loadConnections();

    return {
      disable() {
        active = false;
        requestGeneration += 1;
        ctx.map.off("moveend", onMoveEnd);
        layer.remove();
        ctx.controls.replaceChildren();
      },
    };
  },
};
