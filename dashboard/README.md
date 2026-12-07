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
