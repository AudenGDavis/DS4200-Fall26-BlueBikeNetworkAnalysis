window.BB = window.BB || {};
BB.overlays = BB.overlays || {};

BB.overlays.voronoi = {
  enable(ctx) {
    if (!window.d3?.Delaunay || !BB.stationUtils?.mergeNearbyStations) {
      throw new Error("Voronoi dependencies failed to load.");
    }

    const voronoiPane =
      ctx.map.getPane("voronoiPane") || ctx.map.createPane("voronoiPane");
    // Keep cells below network lines and station markers.
    voronoiPane.style.zIndex = "300";
    const layer = L.layerGroup().addTo(ctx.map);
    let active = true;

    const legend = document.createElement("div");
    legend.className = "voronoi-legend";

    const description = document.createElement("p");
    description.textContent =
      `Each map area belongs to its nearest station. Stations within ` +
      `${BB.stationUtils.duplicateDistanceMeters} m are merged; color represents recorded trips.`;
    legend.append(description);

    const scaleTitle = document.createElement("p");
    scaleTitle.textContent = "Trips per station";
    legend.append(scaleTitle);

    const gradient = document.createElement("div");
    gradient.className = "voronoi-gradient";
    gradient.setAttribute("role", "img");
    gradient.setAttribute(
      "aria-label",
      "Color gradient from lower to higher station trip counts"
    );
    const colorStops = [0, 0.25, 0.5, 0.75, 1]
      .map((value) => d3.interpolateYlGnBu(value))
      .join(", ");
    gradient.style.background = `linear-gradient(to right, ${colorStops})`;
    legend.append(gradient);

    const scaleLabels = document.createElement("div");
    scaleLabels.className = "voronoi-scale-labels";
    const minimumLabel = document.createElement("span");
    const maximumLabel = document.createElement("span");
    scaleLabels.append(minimumLabel, maximumLabel);
    legend.append(scaleLabels);

    const status = document.createElement("p");
    status.className = "voronoi-status";
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    ctx.controls.replaceChildren(legend, status);

    let stations = [];

    function groupOverlappingStations() {
      return BB.stationUtils.mergeNearbyStations(
        stations,
        BB.stationUtils.duplicateDistanceMeters
      ).map((station) => {
        const point = ctx.map.latLngToContainerPoint([station.lat, station.lng]);
        return {
          x: point.x,
          y: point.y,
          members: station.members,
          departures: station.departures,
          arrivals: station.arrivals,
          total_rides: station.total_rides,
        };
      });
    }

    function stationDetails(group) {
      const details = document.createElement("div");
      const heading = document.createElement("strong");
      heading.textContent = group.members.length > 1
        ? `Overlapping stations (${group.members.length})`
        : group.members[0].station_name || "Unnamed station";
      details.append(heading);

      for (const station of group.members) {
        const member = document.createElement("div");
        member.textContent =
          `${station.station_name || "Unnamed station"} (ID: ${station.station_id})`;
        details.append(member);
      }

      const traffic = document.createElement("div");
      traffic.textContent =
        `Traffic: ${group.total_rides.toLocaleString()} trips ` +
        `(${group.departures.toLocaleString()} departures, ` +
        `${group.arrivals.toLocaleString()} arrivals)`;
      details.append(traffic);
      return details;
    }

    function renderRegions() {
      if (!active || !stations.length) return;

      const size = ctx.map.getSize();
      if (size.x <= 0 || size.y <= 0) {
        status.textContent = "The map view is not available yet.";
        return;
      }

      try {
        const groups = groupOverlappingStations();
        const delaunay = d3.Delaunay.from(groups, (group) => group.x, (group) => group.y);
        const voronoi = delaunay.voronoi([0, 0, size.x, size.y]);
        const maximumTrips = groups.reduce(
          (maximum, group) => Math.max(maximum, group.total_rides),
          1
        );
        const color = d3.scaleSequential(d3.interpolateYlGnBu)
          .domain([0, maximumTrips]);

        layer.clearLayers();
        let renderedCells = 0;
        groups.forEach((group, index) => {
          const cell = voronoi.cellPolygon(index);
          if (!cell || cell.length < 4) return;

          const coordinates = cell.map((point) =>
            ctx.map.containerPointToLatLng(point)
          );
          const polygon = L.polygon(coordinates, {
            color: "#31566f",
            weight: 0.7,
            fillColor: color(group.total_rides),
            fillOpacity: 0.28,
            pane: "voronoiPane",
          });
          polygon.bindTooltip(stationDetails(group), {
            sticky: true,
            direction: "top",
          });
          polygon.bindPopup(stationDetails(group));
          polygon.addTo(layer);
          renderedCells += 1;
        });

        minimumLabel.textContent = "0";
        maximumLabel.textContent = maximumTrips.toLocaleString();
        status.classList.remove("is-error");
        status.textContent =
          `${renderedCells.toLocaleString()} station regions shown in the current map view.`;
      } catch (error) {
        layer.clearLayers();
        console.error("Could not render the station Voronoi diagram.", error);
        status.textContent = `Could not render station regions: ${error.message}`;
        status.classList.add("is-error");
      }
    }

    async function loadStations() {
      status.classList.remove("is-error");
      status.textContent = "Loading station locations and traffic...";
      try {
        const result = await ctx.api.getStationCounts({ limit: 10000 });
        if (!active) return;
        if (!Array.isArray(result.stations)) {
          throw new Error("The station-count API returned an invalid response.");
        }
        stations = result.stations.filter((station) =>
          Number.isFinite(station.lat)
          && Number.isFinite(station.lng)
          && Number.isFinite(station.total_rides)
          && Number.isFinite(station.departures)
          && Number.isFinite(station.arrivals)
        );
        if (!stations.length) {
          status.textContent = "No stations with valid coordinates were returned.";
          return;
        }
        renderRegions();
      } catch (error) {
        if (!active) return;
        console.error("Could not load station locations for Voronoi.", error);
        status.textContent = `Could not load station locations: ${error.message}`;
        status.classList.add("is-error");
      }
    }

    ctx.map.on("moveend resize", renderRegions);
    loadStations();

    return {
      disable() {
        active = false;
        ctx.map.off("moveend resize", renderRegions);
        layer.remove();
        ctx.controls.replaceChildren();
      },
    };
  },
};
