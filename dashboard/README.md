# Dashboard

Static website with no build step. Serve it locally and open it in a browser
(from the repository root):

```
python3 scripts/serve_dashboard.py
```

(On Windows, use `py` instead of `python3`.)

This serves `dashboard/` at http://localhost:8000 and opens a browser tab;
stop it with Ctrl+C. Opening `index.html` directly from disk does not work for
the map: OpenStreetMap's tile servers refuse requests without a Referer, which
`file://` pages do not send. An internet connection is needed for the Leaflet
and d3 libraries, map tiles, and web fonts.

The Stations view uses `data/stations-2017.js`, a 330-station inventory from
July 2017. It supports station search, district and public-station filters,
dock-capacity summaries, and selecting a station from the list or map.

The ride views read `data/rides.js`, which is built from the trip archives in
`data/` (from the repository root):

```
python3 scripts/data_pipeline.py dashboard-data --sample-size 1000 --overwrite
```

Without that file the page still works, with only the Stations view enabled.
All three ride views share one month control (a monthly-ride bar strip, a
slider, and previous/next buttons), and the chosen month carries across views.

- **Connections**: the busiest directed station-to-station connections for the
  month. Each direction is its own arc, bent to the right of travel, with width
  scaled to rides. Click a station to show only its connections. The export
  keeps the top 500 connections per month (`--edge-limit`).
- **Coverage**: a Voronoi cell for every station with at least one ride that
  month, clipped to 800 m, shaded by ride starts, ride ends, or starts per km².
- **Playback**: rides replayed on a 24-hour clock. Dots travel in a straight
  line from start to end over each ride's duration; routes are not recorded.
  With the playback database (below), it shows **every ride of a chosen day**:
  pick the month, then a day from the bar chart of rides per day. Without it,
  it falls back to a random sample of the month's rides (`--sample-size`; the
  checked-in file uses 1000, the command default is 200) laid onto one clock.
  Rides are drawn on a canvas, so a full day of 20,000+ rides plays smoothly.

### Every ride in Playback (optional)

Build the playback database once (about 10-15 minutes for all years, about
3 GB in `build/`, which Git ignores):

```
python3 scripts/data_pipeline.py playback-db
```

Then start the server as above. It detects `build/playback.sqlite` and serves
every ride of a day to the Playback view through a small read-only API on
localhost (`/api/playback/...`). Use `--database PATH` for a database
elsewhere.

Station locations in the ride views are averages of the coordinates recorded on
rides, so they come from the ride files rather than the 2017 inventory.

## Structure

```
dashboard/
  index.html              page shell and script loading order
  data/stations-2017.js   historical station inventory
  data/rides.js           ride aggregates built by scripts/data_pipeline.py
  css/style.css           responsive layout and map styling
  js/api.js               data access, formatting, shared month control
  js/main.js              map setup and view switching
  js/overlays/            analysis views
```

Each view registers as `BB.overlays.<name>` with `enable(ctx)` and
`disable(ctx)`. `ctx.map` is the Leaflet map, `ctx.controls` is the sidebar
control area, and `ctx.api` provides access to dashboard data.
