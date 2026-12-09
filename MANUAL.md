# Bluebikes data pipeline manual

Run commands from the repository root. The pipeline uses Python's standard
library and builds a SQLite database at `build/bluebikes.sqlite`.

## Build the database

```sh
./pipeline --help
./pipeline --to-sql
```

By default, the command scans CSV files under `data/`. To process selected
inputs instead, pass one or more CSV paths or directories after the command.
All selected CSVs are compiled into the same database and processed newest
first. An optional output path can be provided for the SQLite database:

```sh
./pipeline --to-sql data/2026/202610-bluebikes-tripdata.csv
./pipeline --to-sql data/2026/202610-bluebikes-tripdata.csv --output build/october.sqlite
./pipeline --to-sql data/2026/202610-bluebikes-tripdata.csv data/2026/202609-bluebikes-tripdata.csv --output build/selected.sqlite
```

Each run builds a fresh database and replaces the database at the output path.
CSV files are processed newest-first, and rows are streamed into SQLite rather
than held in memory.

The database contains two tables:

- `stations`: `id`, `name`, `long`, `lat`
- `rides`: `start_id`, `end_id`, `start_time`, `end_time`, `bike_number`,
  `member_type`, `bike_type`, `zip_code`, `gender`, `birth_year`

The pipeline reads station CSVs as well as ride CSVs. It also adds stations
found in ride files. If a new station is within 50 meters of a station already
added, rides use the already-added station ID. Missing station coordinates
remain null. Gender values are normalized to lowercase `male` or `female`
(`1`/`Male` and `2`/`Female`); `0` and unrecognized values are null. Missing
zip codes are null, missing birth years are `0`, and unspecified bike types
are `classic`; electric bikes are stored as `electric`.
