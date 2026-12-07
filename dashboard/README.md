# Dashboard

Static website: `index.html` links the CSS and JavaScript files. The map uses
Leaflet, and D3 is loaded for the visualizations. No build step.

Create `js/CARTO-API-KEY` with your CARTO API key as its only content. This
file is ignored by Git. The dashboard fetches it at runtime, so serve the
repository over HTTP instead of opening the HTML file directly. From the
repository root, run `python3 -m http.server 8000`, then open
`http://localhost:8000/dashboard/`. An internet connection is needed for the
map tiles and libraries.

The browser sends the key with map-tile requests, so it is visible to users.
Use a key intended for browser use and restrict it through CARTO.

## Layout

```
dashboard/
  index.html              page shell and <script> tags
  css/style.css
  js/api.js               data access (placeholder)
  js/main.js              map setup and tab switching
  js/overlays/
    explore.js            placeholder
    network.js            placeholder
    voronoi.js            placeholder
    playback.js           placeholder
```

Each overlay registers itself as `BB.overlays.<name>` with `enable(ctx)` and
`disable(ctx)`. `ctx.map` is the Leaflet map and `ctx.controls` is the sidebar
area for that overlay's controls.
