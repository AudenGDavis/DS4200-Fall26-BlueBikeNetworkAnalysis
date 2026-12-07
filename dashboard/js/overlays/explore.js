window.BB = window.BB || {};
BB.overlays = BB.overlays || {};

const exploreSettings = {
  size: false,
  winterColor: false,
  mergeDuplicates: false,
};
const exploreInstances = new WeakMap();
const defaultStationColor = "#257de0";
const duplicateDistanceMeters = 50;

function stationDistanceMeters(first, second) {
  const metersPerDegree = 111_320;
  const latitudeDifference = (second.lat - first.lat) * metersPerDegree;
  const longitudeDifference =
    (second.lng - first.lng)
    * metersPerDegree
    * Math.cos(((first.lat + second.lat) / 2) * Math.PI / 180);
  return Math.hypot(latitudeDifference, longitudeDifference);
}

function displayStations(stations, mergeDuplicates) {
  if (!mergeDuplicates) {
    return stations.map((station) => ({ ...station, members: [station] }));
  }

  const groups = [];
  for (const station of stations) {
    const group = groups.find((candidate) =>
      stationDistanceMeters(candidate.anchor, station) <= duplicateDistanceMeters
    );
    if (group) {
      group.members.push(station);
    } else {
      groups.push({ anchor: station, members: [station] });
    }
  }

  return groups.map(({ members }) => {
    if (members.length === 1) {
      return { ...members[0], members };
    }

    const sum = (field) =>
      members.reduce((total, station) => total + station[field], 0);
    return {
      station_id: null,
      station_name: `${members.length} overlapping stations`,
      lat: members.reduce((total, station) => total + station.lat, 0) / members.length,
      lng: members.reduce((total, station) => total + station.lng, 0) / members.length,
      departures: sum("departures"),
      arrivals: sum("arrivals"),
      total_rides: sum("total_rides"),
      winter_rides: sum("winter_rides"),
      seasonal_rides: sum("seasonal_rides"),
      members,
    };
  });
}

BB.overlays.explore = {
  enable(ctx) {
    const layer = L.layerGroup().addTo(ctx.map);
    let markers = [];
    const instance = { active: true, layer };
    exploreInstances.set(ctx, instance);

    const fieldset = document.createElement("fieldset");
    fieldset.className = "encoding-options";
    const legend = document.createElement("legend");
    legend.textContent = "Visual encodings";
    fieldset.append(legend);

    function addOption(value, labelText, checked) {
      const label = document.createElement("label");
      label.className = "encoding-option";

      const input = document.createElement("input");
      input.type = "checkbox";
      input.name = "explore-encoding";
      input.value = value;
      input.checked = checked;

      label.append(input, document.createTextNode(labelText));
      fieldset.append(label);
      return input;
    }

    const sizeInput = addOption("size", "Size by ride activity", exploreSettings.size);
    const colorInput = addOption(
      "seasonality-color",
      "Color by winter activity",
      exploreSettings.winterColor
    );
    const mergeInput = addOption(
      "merge-duplicates",
      `Merge duplicate stations within ${duplicateDistanceMeters} m`,
      exploreSettings.mergeDuplicates
    );

    const visualLegend = document.createElement("div");
    visualLegend.className = "explore-legend";
    const status = document.createElement("p");
    status.className = "explore-status";
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    ctx.controls.replaceChildren(fieldset, visualLegend, status);

    let stations = [];
    let maximumActivity = 1;

    function winterShare(station) {
      if (!station.seasonal_rides) return null;
      return station.winter_rides / station.seasonal_rides;
    }

    function updateLegend() {
      visualLegend.replaceChildren();
      if (sizeInput.checked) {
        const sizeDescription = document.createElement("p");
        sizeDescription.textContent = "Circle size represents departures + arrivals.";
        visualLegend.append(sizeDescription);
      }
      if (colorInput.checked) {
        const title = document.createElement("p");
        title.textContent = "Winter activity share (Dec-Feb)";
        visualLegend.append(title);

        const gradient = document.createElement("div");
        gradient.className = "seasonality-gradient";
        gradient.setAttribute("role", "img");
        gradient.setAttribute(
          "aria-label",
          "Color gradient from zero to one hundred percent winter activity"
        );
        const stops = [0, 0.25, 0.5, 0.75, 1]
          .map((share) => d3.interpolateYlGnBu(share))
          .join(", ");
        gradient.style.background = `linear-gradient(to right, ${stops})`;
        visualLegend.append(gradient);

        const labels = document.createElement("div");
        labels.className = "seasonality-labels";
        labels.append(
          document.createTextNode("0%"),
          document.createTextNode("100%")
        );
        visualLegend.append(labels);

        const note = document.createElement("p");
        note.className = "seasonality-note";
        note.textContent =
          "Based on recorded rides across all available years; this does not confirm official operating dates.";
        visualLegend.append(note);
      }
    }

    function applyStyles() {
      for (const { marker, station } of markers) {
        const share = winterShare(station);
        marker.setStyle({
          radius: sizeInput.checked
            ? 4 + 12 * Math.sqrt(station.total_rides / maximumActivity)
            : 5,
          fillColor: colorInput.checked
            ? share === null
              ? "#888888"
              : d3.interpolateYlGnBu(share)
            : defaultStationColor,
        });
      }
      updateLegend();
    }

    function tooltipContent(station) {
      const tooltip = document.createElement("div");
      const heading = document.createElement("strong");
      heading.textContent = station.members.length > 1
        ? `Merged stations (${station.members.length})`
        : station.members[0].station_name || "Unnamed station";
      tooltip.append(heading);

      for (const member of station.members) {
        const row = document.createElement("div");
        row.textContent =
          `${member.station_name || "Unnamed station"} (ID: ${member.station_id})`;
        tooltip.append(row);
      }

      const traffic = document.createElement("div");
      traffic.textContent =
        `Traffic: ${station.total_rides.toLocaleString()} station trips ` +
        `(${station.departures.toLocaleString()} departures, ` +
        `${station.arrivals.toLocaleString()} arrivals)`;
      tooltip.append(traffic);
      return tooltip;
    }

    function popupContent(station) {
      const popup = document.createElement("div");
      const heading = document.createElement("strong");
      heading.textContent = station.members.length > 1
        ? `Merged stations (${station.members.length})`
        : station.members[0].station_name || "Unnamed station";
      popup.append(heading);

      for (const member of station.members) {
        const row = document.createElement("div");
        row.textContent =
          `${member.station_name || "Unnamed station"} (ID: ${member.station_id})`;
        popup.append(row);
      }

      const activity = document.createElement("div");
      activity.textContent =
        `Departures: ${station.departures.toLocaleString()} | ` +
        `Arrivals: ${station.arrivals.toLocaleString()}`;
      popup.append(activity);

      const share = winterShare(station);
      const winter = document.createElement("div");
      winter.textContent = share === null
        ? "Winter activity: unavailable"
        : `Winter activity: ${(share * 100).toFixed(1)}% of trips (Dec-Feb)`;
      popup.append(winter);
      return popup;
    }

    function renderStations() {
      const renderedStations = displayStations(stations, mergeInput.checked);
      layer.clearLayers();
      markers = [];
      maximumActivity = renderedStations.reduce(
        (maximum, station) => Math.max(maximum, station.total_rides),
        1
      );

      for (const station of renderedStations) {
        const marker = L.circleMarker([station.lat, station.lng], {
          radius: 5,
          color: "#ffffff",
          weight: 1,
          fillColor: defaultStationColor,
          fillOpacity: 0.85,
        });
        marker.bindTooltip(tooltipContent(station), {
          direction: "top",
          sticky: true,
        });
        marker.bindPopup(popupContent(station));
        marker.addTo(layer);
        markers.push({ marker, station });
      }

      status.textContent = mergeInput.checked
        ? `${stations.length.toLocaleString()} station records shown as ` +
          `${renderedStations.length.toLocaleString()} markers across all available data.`
        : `${renderedStations.length.toLocaleString()} station markers across all available data.`;
      applyStyles();
    }

    async function loadStationData() {
      status.classList.remove("is-error");
      status.textContent = "Loading station data...";
      layer.clearLayers();
      markers = [];
      stations = [];

      try {
        const result = await ctx.api.getStations();
        if (!instance.active) return;
        if (!Array.isArray(result.stations)) {
          throw new Error("The station API returned an invalid response.");
        }

        stations = result.stations.filter((station) =>
          Number.isFinite(station.lat)
          && Number.isFinite(station.lng)
          && Number.isFinite(station.total_rides)
        );
        if (!stations.length) {
          status.textContent =
            "No stations with valid coordinates were returned.";
          return;
        }

        renderStations();
      } catch (error) {
        if (!instance.active) return;
        console.error("Could not load station data for Explore.", error);
        status.textContent = `Could not load station data: ${error.message}`;
        status.classList.add("is-error");
      }
    }

    sizeInput.addEventListener("change", () => {
      exploreSettings.size = sizeInput.checked;
      applyStyles();
    });
    colorInput.addEventListener("change", () => {
      exploreSettings.winterColor = colorInput.checked;
      applyStyles();
    });
    mergeInput.addEventListener("change", () => {
      exploreSettings.mergeDuplicates = mergeInput.checked;
      if (stations.length) renderStations();
    });

    loadStationData();
  },

  disable(ctx) {
    const instance = exploreInstances.get(ctx);
    if (instance) {
      instance.active = false;
      instance.layer.remove();
      exploreInstances.delete(ctx);
    }
    ctx.controls.replaceChildren();
  },
};
