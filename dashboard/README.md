# Dashboard

The dashboard uses Leaflet and D3 and has no build step. The local Python
server serves both the dashboard and its read-only SQLite API, bound only to
`127.0.0.1`.

Create `js/CARTO-API-KEY` with your CARTO API key as its only content. This
file is ignored by Git. Generate the local database if needed:

```sh
./pipeline --to-sql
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

## Local API

The browser uses JSON endpoints; SQL remains inside the local server. All
endpoints accept GET requests and return an error object with an appropriate
HTTP status for invalid filters. Ride and station responses are paginated with
`limit` (default 1,000, maximum 10,000), `offset` (default 0), and `has_more`.

- `GET /api/stations`: station metadata and ride counts (`departures`,
  `arrivals`, `total_rides`, `winter_rides`, and `seasonal_rides`).
- `GET /api/station-counts`: same station count response, with the option to
  filter the rides being counted.
- `GET /api/rides`: ride rows with start/end station names and coordinates.
- `GET /api/network`: undirected station-pair counts for the network graph.
  `threshold` is the minimum pair ride count (default 1); `limit` defaults to
  10,000.
- `GET /api/health`: reports whether the SQLite rides and stations tables can
  be opened.

Filters are query parameters and can be combined. Station filters include
`id`, `name` (case-insensitive substring), `lat`, `long`, and station bounds
`min_lat`, `max_lat`, `min_lng`, `max_lng`. Ride filters include exact
`start_id`, `end_id`, `bike_number`, `member_type`, `bike_type`, `zip_code`,
`gender`, and `birth_year`; timestamp ranges `start_time_from`,
`start_time_to`, `end_time_from`, `end_time_to`; and start/end coordinate
filters. Coordinate filters support exact `start_lat`, `start_lng`, `end_lat`,
`end_lng` or bounds such as `start_min_lat`, `start_max_lat`,
`start_min_lng`, `start_max_lng` (and the corresponding `end_` parameters).
`start_name` and `end_name` filter by case-insensitive station-name substring.
Use `null` for an exact filter to select rows whose field is SQL NULL. A
date-only `*_to` timestamp is inclusive through the end of that day.

For example:

```text
/api/rides?start_time_from=2025-01-01&start_time_to=2025-01-31&bike_type=electric
/api/stations?min_lat=42.3&max_lat=42.4&min_lng=-71.2&max_lng=-71.0
/api/station-counts?member_type=member&start_time_from=2024-01-01
/api/network?threshold=100&bike_type=classic
```

The JavaScript client exposes these as `BB.api.getStations(filters)`,
`getStationCounts(filters)`, `getRides(filters)`, and `getNetwork(filters)`.
Filter values are encoded as URL query parameters.
