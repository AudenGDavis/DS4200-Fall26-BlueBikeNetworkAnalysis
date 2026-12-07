# Bluebikes data pipeline manual

Run commands from the repository root. The `pipeline` shell wrapper forwards
arguments to the Python data pipeline. Set `PYTHON` to use a specific Python
executable.

```sh
./pipeline manual
./pipeline --help
./pipeline merge --help
./pipeline to-sqlite --help
./pipeline playback-db --help
```

## Merge and normalize data

Merge CSV files into one normalized CSV. With no options, the pipeline
reads from `data/` and writes `build/rides.csv`.

```sh
./pipeline merge
./pipeline merge --input data/2024 --output build/2024-rides.csv
./pipeline merge --from-date 2019-01-01 --through-date 2024-12-31
```

Available merge options:

- `--input PATH`: source CSV file or directory of CSV files (default: `data/`).
- `--output PATH`: output CSV (default: `build/rides.csv`).
- `--from-date YYYY-MM-DD`, `--through-date YYYY-MM-DD`: inclusive start-date
  range.
- `--member-type member|casual`: keep a rider type; repeat to select both.
- `--min-duration SECONDS`, `--max-duration SECONDS`: inclusive duration range.
- `--require-stations`: drop rows missing station IDs or names.
- `--require-coordinates`: drop rows with missing or out-of-range coordinates.
- `--drop-invalid-times`: drop rows without parseable start/end timestamps.
- `--overwrite`: replace an existing output file.

The merged CSV uses a common set of columns across historical schemas. Fields
not present in a source file are left blank. Each row also records its source in
`source_file`.

## Create a SQLite database

Import the normalized CSV into SQLite. The default database path is
`build/rides.sqlite`.

```sh
./pipeline to-sqlite --input build/rides.csv
./pipeline to-sqlite --input build/rides.csv --output build/bluebikes.sqlite
```

Available SQLite options:

- `--input PATH`: normalized CSV from the merge step (required).
- `--output PATH`: SQLite database (default: `build/rides.sqlite`).
- `--table NAME`: table name (default: `rides`).
- `--batch-size NUMBER`: rows per insert batch (default: `10000`).
- `--overwrite`: replace an existing database file.

## Build the playback database (every ride)

The dashboard's `data/rides.js` holds totals plus a random sample of rides per
month. To let the Playback view show every ride of a chosen day, write every
ride to a SQLite database. It reads the ZIP archives in `data/` directly; no
unzipping or merge step is needed.

```sh
python3 scripts/data_pipeline.py playback-db
```

This takes about 10-15 minutes for all years and writes
`build/playback.sqlite` (about 3 GB; `build/` is ignored by Git). The server,
`python3 scripts/serve_dashboard.py`, uses it automatically when it exists.

Available options:

- `--input PATH`: CSV or ZIP file or directory (default: `data/`).
- `--output PATH`: SQLite database (default: `build/playback.sqlite`).
- `--batch-size NUMBER`: rows per insert batch (default: `20000`).
- `--overwrite`: replace an existing database file.

Rides are kept only if they have a start time, a duration between 0 seconds and
one day, and a start and end location in the Boston area. Files from 2011-2014
record no coordinates, so those rides are placed at their station's location
from `data/Hubway_Stations_as_of_July_2017.zip`, falling back to
`data/previous_Hubway_Stations_as_of_July_2017.zip`; their durations, recorded
in milliseconds, are converted to seconds.

## Unzipped files

Every command that reads `data/` skips a CSV when a ZIP with the same name sits
beside it (for example `202507-bluebikes-tripdata.csv` next to
`202507-bluebikes-tripdata.zip`), so unzipping the archives in place does not
count those rides twice.

The pipeline uses Python's standard library; no third-party packages are
required.
