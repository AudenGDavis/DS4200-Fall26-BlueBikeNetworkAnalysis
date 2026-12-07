window.BB = window.BB || {};
BB.overlays = BB.overlays || {};

const networkInstances = new WeakMap();
const networkSettings = { minimumRides: 1 };

BB.overlays.network = {
  enable(ctx) {
    const layer = L.layerGroup().addTo(ctx.map);
    const instance = { active: true, layer, onMoveEnd: null };
    networkInstances.set(ctx, instance);

    const form = document.createElement("form");
    form.className = "network-controls";

    const fieldset = document.createElement("fieldset");
    fieldset.className = "encoding-options";
    const legend = document.createElement("legend");
    legend.textContent = "Connection threshold";
    fieldset.append(legend);

    const label = document.createElement("label");
    label.className = "network-threshold";
    label.htmlFor = "network-min-rides";
    label.textContent = "Minimum rides per connection";

    const thresholdInput = document.createElement("input");
    thresholdInput.id = "network-min-rides";
    thresholdInput.name = "minimum-rides";
    thresholdInput.type = "number";
    thresholdInput.min = "1";
    thresholdInput.step = "1";
    thresholdInput.required = true;
    thresholdInput.value = String(networkSettings.minimumRides);
    label.append(thresholdInput);
    fieldset.append(label);

    const note = document.createElement("p");
    note.className = "network-note";
    note.textContent =
      "Only connections with both stations in view render. Ride counts combine both directions.";

    const applyButton = document.createElement("button");
    applyButton.type = "submit";
    applyButton.textContent = "Apply threshold";
    form.append(fieldset, note, applyButton);

    const status = document.createElement("p");
    status.className = "network-status";
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    ctx.controls.replaceChildren(form, status);

    let connections = [];
    let requestGeneration = 0;

    function renderConnections(minimumRides) {
      const bounds = ctx.map.getBounds();
      const visibleConnections = connections.filter(
        (connection) =>
          connection.ride_count >= minimumRides
          && bounds.contains([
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
            weight: 1 + 5 * Math.sqrt(connection.ride_count / maximumRides),
            opacity: 0.7,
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
          `(minimum ${minimumRides.toLocaleString()} rides).`
        : `No connections in this view have at least ${minimumRides.toLocaleString()} rides.`;
    }

    async function loadConnections() {
      const generation = ++requestGeneration;
      applyButton.disabled = true;
      thresholdInput.disabled = true;
      status.classList.remove("is-error");
      status.textContent = "Loading station connections...";

      try {
        const result = await ctx.api.getNetwork();
        if (!instance.active || generation !== requestGeneration) return;
        if (!Array.isArray(result.connections)) {
          throw new Error("The network API returned an invalid response.");
        }

        connections = result.connections.filter((connection) =>
          Number.isFinite(connection.station_a_lat)
          && Number.isFinite(connection.station_a_lng)
          && Number.isFinite(connection.station_b_lat)
          && Number.isFinite(connection.station_b_lng)
          && Number.isFinite(connection.ride_count)
          && connection.ride_count > 0
        );
        renderConnections(Number(thresholdInput.value));
      } catch (error) {
        if (!instance.active || generation !== requestGeneration) return;
        console.error("Could not load station network.", error);
        status.textContent = `Could not load station connections: ${error.message}`;
        status.classList.add("is-error");
      } finally {
        if (instance.active && generation === requestGeneration) {
          applyButton.disabled = false;
          thresholdInput.disabled = false;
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
      networkSettings.minimumRides = minimumRides;
      renderConnections(minimumRides);
    });

    instance.onMoveEnd = () => {
      if (instance.active && connections.length) {
        renderConnections(networkSettings.minimumRides);
      }
    };
    ctx.map.on("moveend", instance.onMoveEnd);
    loadConnections();
  },

  disable(ctx) {
    const instance = networkInstances.get(ctx);
    if (instance) {
      instance.active = false;
      ctx.map.off("moveend", instance.onMoveEnd);
      instance.layer.remove();
      networkInstances.delete(ctx);
    }
    ctx.controls.replaceChildren();
  },
};
