# Dashboard

The dashboard uses Leaflet and D3 and has no build step. The local Python
server serves both the dashboard and its read-only SQLite API, bound only to
`127.0.0.1`.

Generate the local database if needed:

```sh
./pipeline --to-sql
```

Store the CARTO API key in `dashboard/js/CARTO-API-KEY`; the file is ignored
by Git. The map reads it at startup and adds it to CARTO tile requests.

From the repository root, start the server with:

```sh
python3 scripts/local_server.py --port 8000
```

Open `http://127.0.0.1:8000/`. The page is intentionally a barebones layout:
the feature menu occupies its own column beside the map, which uses CARTO's
minimal light basemap. On narrow screens, the menu sits above the map. The
Explore controls include traffic encoding with incoming/outgoing choices, a
date range, and optional hover details. Network controls include a minimum
traffic threshold and a date range. Blank date fields mean all available data.
Explore and Network are independently toggleable and can be displayed
together. Voronoi shows nearest-station regions colored by recorded trip
volume; hovering or clicking a region shows its station and traffic details.
Voronoi can also be displayed with the other overlays, beneath the station
markers and network connections. Playback lets users choose a month and day
from sequential trip-count histograms, query rides starting that day, then play
or scrub through their trips. Moving dots leave short speed-scaled tracers;
playback speed can be set to 1x, 2x, or 4x.
The server accepts requests only through localhost. An internet connection is
needed for the map tiles and Leaflet library.

## Layout

```
dashboard/
  index.html              full-screen map and feature menu
  css/style.css
  js/api.js               CARTO key and local API client
  js/station-utils.js     nearby-station grouping for Voronoi regions
  js/main.js              map setup and feature selection
  js/overlays/explore.js  station traffic markers and controls
  js/overlays/network.js  weighted station connections and threshold control
  js/overlays/voronoi.js  trip-colored station regions and details
  js/overlays/playback.js animated rides and histogram-based time selection
```

Voronoi uses D3's Delaunay/Voronoi implementation and the optimized
`/api/station-counts` route. Playback uses `/api/playback-bins` for its
histograms and `/api/rides` for the selected day's trip records.

## Local API

The local server provides JSON endpoints; SQL remains inside the server. All
endpoints accept GET requests and return an error object with an appropriate
HTTP status for invalid filters. Ride and station responses are paginated with
`limit` (default 1,000, maximum 10,000), `offset` (default 0), and `has_more`.

- `GET /api/stations`: station metadata and ride counts (`departures`,
  `arrivals`, `total_rides`, `winter_rides`, and `seasonal_rides`).
- `GET /api/station-counts`: optimized station metadata and traffic counts.
  Returns `departures`, `arrivals`, and `total_rides`; supports all-time counts
  and start-time range filters. More complex filters use the general station
  query.
- `GET /api/playback-bins`: month, day, or hour trip-count histograms. Day bins
  require a `month=YYYY-MM`; hour bins require a `date=YYYY-MM-DD`. The Playback
  interface uses the month and day histograms.
- `GET /api/rides`: ride rows with start/end station names and coordinates.
- `GET /api/connections`: rows from the directional `connections` table, with
  optional `station_one` and `station_two` filters.
- `GET /api/network`: undirected station-pair counts for the network graph.
  `threshold` is the minimum pair ride count (default 1); `limit` defaults to
  10,000. Optional `bbox_south`, `bbox_north`, `bbox_west`, and `bbox_east`
  parameters restrict results to connections whose two stations are inside
  the map bounds. Unfiltered requests sum the two directional counts in
  `connections`; ride filters are aggregated from `rides`.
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

The `connections` table stores direction-specific counts for each station
pair. `/api/connections` exposes those counts, while `/api/network` adds the
two directions to return undirected weights. All-time Network queries use the
connection table; date-filtered queries use ride records. Explore uses the
optimized `/api/station-counts` route. The JavaScript API client exposes
station, ride, connection, and network queries.
