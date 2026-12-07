# DS4200-Fall26-BlueBikeNetworkAnalysis

The goal if this project is to analyze Bluebikes rides in the Boston area. The is made possible by the enormous public dataset of all bluebike rides going back more than a decade. The project contains a dashboard that allows the users to analyize the data in many helpful and interesting ways, primary as overlays 
- **Explore Overlay:** users can see station locations sized by ride activity and colored by recorded winter activity share. Winter ride activity is an indicator of seasonality, not an official station operating calendar.
- **Network Overlay:** Shows one connection per station pair, combining rides in both directions. Set a minimum ride-count threshold to control which connections render; line width scales with total traffic.
- **Voronoi Overlay**: Partitions the current map view into regions nearest to each station, merges records within 70 meters, and colors cells by recorded trip volume.
- **Ride Playback Overlay:** Users can query a timeframe of rides and play back the rides as traveling dots on the city map.

## The Data

The data format has changed several times since Bluebikes began publishing ride data. The CSV files are stored as ZIP archives. The ride CSV columns are categorized below by the year and month ranges that use each format.

### 2011 - 2014: Legacy trip format
These formats are used by all trip files from 2011 through 2014.

- Duration
- Start date
- End date
- Start station number
- Start station name
- End station number
- End station name
- Bike number
- Member type
- Zip code
- Gender

### 2015 - 2019 and January - April 2020: Station-coordinate trip format
These columns are present in:

- Every month from 2015 through 2019
- January through April 2020

Columns:

- tripduration
- starttime
- stoptime
- start station id
- start station name
- start station latitude
- start station longitude
- end station id
- end station name
- end station latitude
- end station longitude
- bikeid
- usertype
- birth year
- gender

### May 2020 - March 2023: Postal-code trip format
These columns are present in:

- May through December 2020
- Every month from 2021 through 2022
- January through March 2023

Columns:

- tripduration
- starttime
- stoptime
- start station id
- start station name
- start station latitude
- start station longitude
- end station id
- end station name
- end station latitude
- end station longitude
- bikeid
- usertype
- postal code

### April 2023 - 2024: Modern ride format
These columns are present in:

- April through December 2023
- Every available month from 2024

Columns:

- ride_id
- rideable_type
- started_at
- ended_at
- start_station_name
- start_station_id
- end_station_name
- end_station_id
- start_lat
- start_lng
- end_lat
- end_lng
- member_casual
