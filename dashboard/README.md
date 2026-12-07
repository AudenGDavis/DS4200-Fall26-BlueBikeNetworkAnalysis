# Dashboard

The dashboard uses Leaflet and D3 and has no build step. The local Python
server serves both the dashboard and its read-only SQLite API, bound only to
`127.0.0.1`.

Create `js/CARTO-API-KEY` with your CARTO API key as its only content. This
file is ignored by Git. Generate the local database if needed:

```sh
./pipeline merge
./pipeline to-sqlite --input build/rides.csv --output build/bluebikes.sqlite
```

From the repository root, start the server with:

```sh
python3 scripts/local_server.py --port 8000
```

Open `http://127.0.0.1:8000/`. The port field in the sidebar defaults to the
port serving the page; use it to connect to a server running on another local
port. The server accepts requests only through localhost. An internet
connection is still needed for the map tiles and libraries.

The browser sends the key with map-tile requests, so it is visible to users.
Use a key intended for browser use and restrict it through CARTO.

## Layout

```
dashboard/
  index.html              page shell and <script> tags
  css/style.css
  js/api.js               CARTO key loading and local API access
  js/station-utils.js     shared station-distance and merge helpers
  js/main.js              map setup and tab switching
  js/overlays/
    explore.js            station map and traffic/seasonality encodings
    network.js            station connections and ride threshold
    voronoi.js            traffic-colored station coverage regions
    playback.js           placeholder
```

Each overlay registers itself as `BB.overlays.<name>` with `enable(ctx)` and
`disable(ctx)`. Overlays are independently toggled and can be visible together.
The overlay buttons stack vertically, and each selected overlay can show its
own menu directly below its button. `ctx.map` is the Leaflet map and
`ctx.controls` is that menu. Explore displays station markers from SQLite;
marker size represents station departures plus arrivals, and optional color
represents the share of station activity in December through February.
Seasonality is inferred from ride records and is not an authoritative station
operating calendar. The duplicate-station option merges records within 50
meters, sums their activity encodings, and lists the constituent stations in
the marker tooltip with the combined traffic amount. `disable(ctx)` removes the
overlay's map layers and controls. Network renders a single line per station
pair, combining rides in both directions, and renders only connections whose
two stations are in the current map view. Set the minimum ride count in the
Network menu to control which connections render; line width scales with the
combined ride count. Voronoi partitions the current map view into regions
nearest to each station, colors them by all-time station trips, and updates
after map movement or resizing. It also merges station records within 70 meters
and lists the merged members and combined traffic in each region's tooltip.
