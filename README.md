# DS4200-Fall26-BlueBikeNetworkAnalysis

The goal if this project is to analyze Bluebikes rides in the Boston area. The is made possible by the enormous public dataset of all bluebike rides going back more than a decade. The project contains a dashboard that allows the users to analyize the data in many helpful and interesting ways, primary as overlays 

**Current dashboard state:** the page has a map and feature menu. Explore and
Network can be enabled independently or together; Voronoi and Ride Playback
are being rebuilt.
The descriptions below summarize the intended overlay features.

- **Explore Overlay:** users can see station locations sized by ride activity and colored by recorded winter activity share. Winter ride activity is an indicator of seasonality, not an official station operating calendar.
- **Network Overlay:** Shows one connection per station pair, combining rides in both directions. Set a minimum ride-count threshold to control which connections render; line width scales with total traffic.
- **Voronoi Overlay**: Partitions the current map view into regions nearest to each station, merges records within 70 meters, and colors cells by recorded trip volume.
- **Ride Playback Overlay:** Users can query a timeframe of rides and play back the rides as traveling dots on the city map.

## The Data

Ride data is published as CSV files inside ZIP archives. `*` marks fields added; struck-through fields were removed from the preceding format.

## Build the data pipeline

Build a SQLite database containing normalized `rides` and `stations` tables,
plus directional station connections:

```sh
./pipeline --to-sql
```

By default, the command processes CSVs under `data/`, newest first, and writes
`build/bluebikes.sqlite`. Pass one or more CSV paths or directories to compile
only those inputs together; they are processed newest first:

```sh
./pipeline --to-sql data/2026/202610-bluebikes-tripdata.csv
./pipeline --to-sql data/2026/202610-bluebikes-tripdata.csv data/2026/202609-bluebikes-tripdata.csv
```

The `stations` table contains `id`, `name`, `long`, and `lat`. The `rides`
table contains `start_id`, `end_id`, `start_time`, `end_time`, `bike_number`,
`member_type`, `bike_type`, `zip_code`, `gender`, and `birth_year`. Stations
from rides are added automatically; new station IDs within 50 meters of an
already-added station are mapped to that station ID. Missing zip codes and
unrecognized genders are null; gender values are normalized to lowercase
`male`/`female` (`1`/`Male` → `male`, `2`/`Female` → `female`). Missing birth
years are `0`, and unspecified bike types are `classic`. See
[MANUAL.md](./MANUAL.md) for details.

The `connections` table stores one row per station pair in lexical station-ID
order. `number_to_one` counts rides from `station_one` to `station_two`, and
`number_to_from` counts rides in the reverse direction.

### 2011–2014 · Legacy trip format

<table>
<tr>
<td valign="top"><ul>
<li>Duration</li>
<li>Start date</li>
<li>End date</li>
<li>Start station number</li>
<li>Start station name</li>
<li>End station number</li>
</ul></td>
<td valign="top"><ul>
<li>End station name</li>
<li>Bike number</li>
<li>Member type</li>
<li>Zip code</li>
<li>Gender</li>
</ul></td>
</tr>
</table>

### 2015–April 2020 · Station-coordinate trip format
Applies to 2015–2019 and January–April 2020.

<table>
<tr>
<td valign="top"><ul>
<li>tripduration</li>
<li>starttime</li>
<li>stoptime</li>
<li>start station id</li>
<li>start station name</li>
<li>end station id</li>
<li>end station name</li>
<li>bikeid</li>
</ul></td>
<td valign="top"><ul>
<li>usertype</li>
<li>gender</li>
<li><del>zip code</del></li>
<li>end station latitude*</li>
<li>end station longitude*</li>
<li>start station latitude*</li>
<li>start station longitude*</li>
<li>birth year*</li>
</ul></td>
</tr>
</table>

### May 2020–March 2023 · Postal-code trip format
Applies to May–December 2020, all of 2021–2022, and January–March 2023.

<table>
<tr>
<td valign="top"><ul>
<li>tripduration</li>
<li>starttime</li>
<li>stoptime</li>
<li>start station id</li>
<li>start station name</li>
<li>start station latitude</li>
<li>start station longitude</li>
<li>end station id</li>
</ul></td>
<td valign="top"><ul>
<li>end station name</li>
<li>end station latitude</li>
<li>end station longitude</li>
<li>bikeid</li>
<li>usertype</li>
<li><del>birth year</del></li>
<li><del>gender</del></li>
<li>postal code*</li>
</ul></td>
</tr>
</table>

### April 2023–2024 · Modern ride format
Applies to April–December 2023 and every available month in 2024. New rideable type added for new Ebike rollout.

<table>
<tr>
<td valign="top"><ul>
<li>started_at</li>
<li>ended_at</li>
<li>start_station_name</li>
<li>start_station_id</li>
<li>end_station_name</li>
<li>end_station_id</li>
<li>start_lat</li>
<li>start_lng</li>
<li>end_lat</li>
</ul></td>
<td valign="top"><ul>
<li>end_lng</li>
<li>member_casual</li>
<li><del>tripduration</del></li>
<li><del>bikeid</del></li>
<li><del>usertype</del></li>
<li><del>postal code</del></li>
<li>ride_id*</li>
<li>rideable_type*</li>
</ul></td>
</tr>
</table>