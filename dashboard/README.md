# Dashboard

Static website with no build step or local server. Open `index.html` in a
browser with an internet connection for the Leaflet libraries, map tiles, and
web fonts.

The Stations view uses `data/stations-2017.js`, a 330-station inventory from
July 2017. It supports station search, district and public-station filters,
dock-capacity summaries, and selecting a station from the list or map. The
inventory does not contain ride volumes or current station status, so the
Connections, Coverage, and Playback views remain disabled until ride data is
prepared and connected.

## Structure

```
dashboard/
  index.html              page shell and script loading order
  data/stations-2017.js   historical station inventory
  css/style.css           responsive layout and map styling
  js/api.js               station data access
  js/main.js              map setup and view switching
  js/overlays/            analysis views
```

Each view registers as `BB.overlays.<name>` with `enable(ctx)` and
`disable(ctx)`. `ctx.map` is the Leaflet map, `ctx.controls` is the sidebar
control area, and `ctx.api` provides access to dashboard data.
