# Dashboard

Static website: `index.html` links the CSS and JavaScript files. The map uses
Leaflet, and D3 is loaded for the visualizations. No server or build step.

Open `dashboard/index.html` in a browser (needs an internet connection for
the map tiles and libraries).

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
