window.BB = window.BB || {};
BB.overlays = BB.overlays || {};

BB.overlays.explore = {
  enable(ctx) {
    const layer = L.layerGroup().addTo(ctx.map);
    const markers = [];
    let active = true;
    let stations = [];
    let appliedStartDate = "";
    let appliedEndDate = "";

    const form = document.createElement("form");
    form.className = "explore-controls";

    function createCheckbox(labelText, checked) {
      const label = document.createElement("label");
      label.className = "explore-option";
      const input = document.createElement("input");
      input.type = "checkbox";
      input.checked = checked;
      label.append(input, document.createTextNode(labelText));
      return { label, input };
    }

    const encodingFieldset = document.createElement("fieldset");
    encodingFieldset.className = "explore-subsection";
    const encodingLegend = document.createElement("legend");
    const encodeTrafficInput = document.createElement("input");
    encodeTrafficInput.type = "checkbox";
    encodeTrafficInput.checked = true;
    const encodingLabel = document.createElement("label");
    encodingLabel.className = "explore-option";
    encodingLabel.append(
      encodeTrafficInput,
      document.createTextNode("Encode traffic")
    );
    encodingLegend.append(encodingLabel);
    encodingFieldset.append(encodingLegend);

    const directionOptions = document.createElement("div");
    directionOptions.className = "explore-nested-options";
    const { label: trafficInLabel, input: trafficInInput } =
      createCheckbox("Traffic in", true);
    const { label: trafficOutLabel, input: trafficOutInput } =
      createCheckbox("Traffic out", true);
    directionOptions.append(trafficInLabel, trafficOutLabel);
    encodingFieldset.append(directionOptions);

    const rangeFieldset = document.createElement("fieldset");
    rangeFieldset.className = "explore-subsection";
    const rangeLegend = document.createElement("legend");
    rangeLegend.textContent = "Date range";
    rangeFieldset.append(rangeLegend);

    function addDateInput(labelText, id) {
      const label = document.createElement("label");
      label.className = "date-range-field";
      label.htmlFor = id;
      label.textContent = labelText;
      const input = document.createElement("input");
      input.id = id;
      input.type = "date";
      label.append(input);
      rangeFieldset.append(label);
      return input;
    }

    const startDateInput = addDateInput("From", "explore-date-from");
    const endDateInput = addDateInput("Through", "explore-date-to");
    const rangeNote = document.createElement("p");
    rangeNote.className = "date-range-note";
    rangeNote.textContent = "Leave both dates blank for all available data.";
    rangeFieldset.append(rangeNote);

    const showDetails = createCheckbox("Show details on hover", false);
    const hoverInput = showDetails.input;
    const applyButton = document.createElement("button");
    applyButton.type = "submit";
    applyButton.textContent = "Apply date range";
    form.append(
      encodingFieldset,
      rangeFieldset,
      showDetails.label,
      applyButton
    );

    const legendContainer = document.createElement("div");
    legendContainer.className = "traffic-legend";
    const status = document.createElement("p");
    status.className = "explore-status";
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    ctx.controls.replaceChildren(form, legendContainer, status);
    let requestNumber = 0;

    function trafficFor(station) {
      return (trafficOutInput.checked ? station.departures : 0)
        + (trafficInInput.checked ? station.arrivals : 0);
    }

    function selectedTrafficLabel() {
      if (trafficInInput.checked && trafficOutInput.checked) return "incoming + outgoing";
      if (trafficOutInput.checked) return "outgoing";
      if (trafficInInput.checked) return "incoming";
      return "no selected traffic";
    }

    function selectedDateLabel() {
      if (appliedStartDate && appliedEndDate) {
        return `${appliedStartDate} through ${appliedEndDate}`;
      }
      if (appliedStartDate) return `from ${appliedStartDate}`;
      if (appliedEndDate) return `through ${appliedEndDate}`;
      return "all available dates";
    }

    function tooltipContent(station) {
      const content = document.createElement("div");
      const title = document.createElement("strong");
      title.textContent = station.station_name || "Unnamed station";
      content.append(title);

      const coordinates = document.createElement("div");
      coordinates.textContent =
        `Lat: ${station.lat.toFixed(5)}, Lng: ${station.lng.toFixed(5)}`;
      content.append(coordinates);

      const traffic = document.createElement("div");
      traffic.textContent =
        `Traffic: ${trafficFor(station).toLocaleString()} selected ` +
        `(${station.departures.toLocaleString()} outgoing, ` +
        `${station.arrivals.toLocaleString()} incoming)`;
      content.append(traffic);
      return content;
    }

    function updateLegend(maxTraffic) {
      legendContainer.replaceChildren();
      if (!encodeTrafficInput.checked) {
        legendContainer.textContent = "Traffic encoding is off.";
        return;
      }
      if (maxTraffic === 0) {
        legendContainer.textContent = "No selected traffic recorded.";
        return;
      }

      const title = document.createElement("p");
      title.textContent = `Marker size: ${selectedTrafficLabel()} traffic`;
      legendContainer.append(title);

      const levels = [
        { label: "Low", value: maxTraffic * 0.1 },
        { label: "Medium", value: maxTraffic * 0.5 },
        { label: "High", value: maxTraffic },
      ];
      const scale = document.createElement("div");
      scale.className = "traffic-legend-levels";
      for (const level of levels) {
        const item = document.createElement("div");
        item.className = "traffic-legend-item";
        const circle = document.createElement("span");
        circle.className = "traffic-legend-circle";
        circle.style.width = `${8 + 14 * Math.sqrt(level.value / maxTraffic)}px`;
        circle.style.height = circle.style.width;
        const label = document.createElement("span");
        label.textContent = `${level.label} (${Math.round(level.value).toLocaleString()})`;
        item.append(circle, label);
        scale.append(item);
      }
      legendContainer.append(scale);
    }

    function updateMarkers() {
      const maxTraffic = stations.reduce(
        (maximum, station) => Math.max(maximum, trafficFor(station)),
        0
      );
      for (const { marker, station } of markers) {
        const traffic = trafficFor(station);
        let radius = 6;
        if (encodeTrafficInput.checked) {
          radius = maxTraffic > 0
            ? 4 + 14 * Math.sqrt(traffic / maxTraffic)
            : 4;
        }
        marker.setRadius(radius);
        if (hoverInput.checked) {
          marker.bindTooltip(tooltipContent(station), {
            direction: "top",
            sticky: true,
          });
        } else {
          marker.closeTooltip();
          marker.unbindTooltip();
        }
      }
      updateLegend(maxTraffic);
      if (stations.length) {
        status.textContent =
          `${stations.length.toLocaleString()} stations for ${selectedDateLabel()}. ` +
          (encodeTrafficInput.checked
            ? `Sizing by ${selectedTrafficLabel()} traffic.`
            : "Equal-size markers.");
      }
    }

    async function loadStations() {
      const currentRequest = ++requestNumber;
      const filters = {};
      if (appliedStartDate) filters.start_time_from = appliedStartDate;
      if (appliedEndDate) filters.start_time_to = appliedEndDate;
      status.classList.remove("is-error");
      status.textContent = `Loading station traffic for ${selectedDateLabel()}...`;
      applyButton.disabled = true;
      layer.clearLayers();
      markers.length = 0;
      stations = [];
      try {
        const result = await ctx.api.getStationCounts({
          limit: 10000,
          ...filters,
        });
        if (!active || currentRequest !== requestNumber) return;
        if (!Array.isArray(result.stations)) {
          throw new Error("The station-count API returned an invalid response.");
        }
        stations = result.stations.filter(
          (station) =>
            Number.isFinite(station.lat)
            && Number.isFinite(station.lng)
            && Number.isFinite(station.departures)
            && Number.isFinite(station.arrivals)
        );
        for (const station of stations) {
          const marker = L.circleMarker([station.lat, station.lng], {
            radius: 6,
            color: "#fff",
            weight: 1,
            fillColor: "#257de0",
            fillOpacity: 0.82,
          }).addTo(layer);
          markers.push({ marker, station });
        }
        if (!stations.length) {
          status.textContent =
            `No stations with valid coordinates were returned for ${selectedDateLabel()}.`;
          return;
        }
        updateMarkers();
      } catch (error) {
        if (!active || currentRequest !== requestNumber) return;
        console.error("Could not load station traffic for Explore.", error);
        status.classList.add("is-error");
        status.textContent = `Could not load stations: ${error.message}`;
      } finally {
        if (active && currentRequest === requestNumber) {
          applyButton.disabled = false;
        }
      }
    }

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const startDate = startDateInput.value;
      const endDate = endDateInput.value;
      if (startDate && endDate && startDate > endDate) {
        status.classList.add("is-error");
        status.textContent = "The start date must be on or before the end date.";
        return;
      }
      appliedStartDate = startDate;
      appliedEndDate = endDate;
      loadStations();
    });

    function syncDirectionInputs() {
      trafficInInput.disabled = !encodeTrafficInput.checked;
      trafficOutInput.disabled = !encodeTrafficInput.checked;
    }

    encodeTrafficInput.addEventListener("change", () => {
      syncDirectionInputs();
      updateMarkers();
    });

    for (const input of [trafficInInput, trafficOutInput, hoverInput]) {
      input.addEventListener("change", updateMarkers);
    }

    syncDirectionInputs();
    loadStations();

    return {
      disable() {
        active = false;
        layer.remove();
        ctx.controls.replaceChildren();
      },
    };
  },
};
