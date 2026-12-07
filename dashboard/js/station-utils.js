window.BB = window.BB || {};
BB.stationUtils = BB.stationUtils || {};

const duplicateStationDistanceMeters = 70;

function stationDistanceMeters(first, second) {
  const metersPerDegree = 111_320;
  const latitudeDifference = (second.lat - first.lat) * metersPerDegree;
  const longitudeDifference =
    (second.lng - first.lng)
    * metersPerDegree
    * Math.cos(((first.lat + second.lat) / 2) * Math.PI / 180);
  return Math.hypot(latitudeDifference, longitudeDifference);
}

BB.stationUtils.duplicateDistanceMeters = duplicateStationDistanceMeters;
BB.stationUtils.mergeNearbyStations = function (stations, distanceMeters) {
  const groups = [];
  for (const station of stations) {
    const group = groups.find((candidate) =>
      stationDistanceMeters(candidate.anchor, station) <= distanceMeters
    );
    if (group) {
      group.members.push(station);
    } else {
      groups.push({ anchor: station, members: [station] });
    }
  }

  return groups.map(({ members }) => {
    if (members.length === 1) {
      return { ...members[0], members };
    }

    const sum = (field) =>
      members.reduce((total, station) => total + station[field], 0);
    return {
      station_id: null,
      station_name: `${members.length} overlapping stations`,
      lat: members.reduce((total, station) => total + station.lat, 0) / members.length,
      lng: members.reduce((total, station) => total + station.lng, 0) / members.length,
      departures: sum("departures"),
      arrivals: sum("arrivals"),
      total_rides: sum("total_rides"),
      winter_rides: sum("winter_rides"),
      seasonal_rides: sum("seasonal_rides"),
      members,
    };
  });
};
