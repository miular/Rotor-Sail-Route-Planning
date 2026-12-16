"""Recompute metrics from exported points; include every real segment, omit -99 final sentinel."""
from datetime import datetime
import numpy as np
import xarray as xr
from geographiclib.geodesic import Geodesic


def summarize(route_file, config):
    import json
    points = json.loads(route_file.read_text())["features"]
    coords = np.array([p["geometry"]["coordinates"] for p in points])
    times = [datetime.fromisoformat(p["properties"]["time"]) for p in points]
    seconds = np.array([(b-a).total_seconds() for a,b in zip(times, times[1:])])
    lines = [Geodesic.WGS84.InverseLine(a[1],a[0],b[1],b[0]) for a,b in zip(coords,coords[1:])]
    distances = np.array([line.s13 for line in lines])
    rates = np.array([p["properties"]["fuel_consumption"]["value"] for p in points[:-1]])
    powers = np.array([p["properties"]["engine_power"]["value"] for p in points[:-1]])
    if not (np.all(np.isfinite(distances)) and np.all(seconds > 0) and np.all(rates > 0) and np.all(distances > 0)):
        raise ValueError("Invalid exported distance, time or fuel values")
    end = config["DEFAULT_ROUTE"][2:]
    error = Geodesic.WGS84.Inverse(coords[-1,1],coords[-1,0],*end)["s12"]
    # Independent segmentation from GeographicLib distances and initial azimuths.
    # Use vectorized WGS84 forward geodesics to replay every 5 m on long routes.
    from environment import EARTH
    n=np.maximum(1,np.ceil(distances/5).astype(int))
    sample_segments=np.repeat(np.arange(len(lines)),n+1)
    starts=np.cumsum(n+1)-n-1
    fractions=(np.arange(len(sample_segments))-starts[sample_segments])/n[sample_segments]
    t=np.asarray(times,dtype='datetime64[ns]')
    timestamps=t[sample_segments]+np.diff(t)[sample_segments]*fractions
    azimuths=np.asarray([line.azi1 for line in lines])
    x,y,_=EARTH.fwd(coords[sample_segments,0],coords[sample_segments,1],
                    azimuths[sample_segments],distances[sample_segments]*fractions)
    samples=np.column_stack((x,y))
    samples[starts]=coords[:-1]
    samples[starts+n]=coords[1:]
    from environment import land_at
    with xr.open_dataset(config["DEPTH_DATA"]) as depth:
        z = depth.z.interp(latitude=xr.DataArray(samples[:,1], dims="sample"),
                           longitude=xr.DataArray(samples[:,0], dims="sample")).values
    required = max(config["BOAT_DRAUGHT_AFT"], config["BOAT_DRAUGHT_FORE"]) + config.get("BOAT_UNDER_KEEL_CLEARANCE",20)
    land_mask = land_at(samples[:,1],samples[:,0])
    land_count = int(np.count_nonzero(land_mask))
    shallow_count = int(np.count_nonzero(z > -required))
    min_lat,min_lon,max_lat,max_lon = config["DEFAULT_MAP"]
    inside = bool(np.all((samples[:,0] >= min_lon) & (samples[:,0] <= max_lon) &
                         (samples[:,1] >= min_lat) & (samples[:,1] <= max_lat)))
    from environment import weather,coverage
    grid=weather(config["WEATHER_DATA"])
    time_covered=bool(grid.time.values[0]<=np.datetime64(times[0]) and grid.time.values[-1]>=np.datetime64(times[-1]))
    good,missing=coverage(grid,samples[:,1],samples[:,0],timestamps,True)
    waypoints,waypoint_missing=coverage(grid,coords[:,1],coords[:,0],times,True)
    az,back,_=EARTH.inv(coords[:-1,0],coords[:-1,1],coords[1:,0],coords[1:,1])
    turns=np.abs((az[1:]-back[:-1])%360-180)
    direct=EARTH.inv(*coords[0],*coords[-1])[2]
    shallowest=int(np.nanargmax(z))
    quality=dict(min_depth_position=samples[shallowest].tolist(),
                 min_depth_segment=int(sample_segments[shallowest])+1,
                 margin_m=float(-z[shallowest]-required),direct_km=direct/1000,
                 distance_ratio=float(distances.sum()/direct),
                 max_turn_deg=float(turns.max(initial=0)),
                 turn_position=coords[1+turns.argmax()].tolist() if turns.size else None,
                 turns_over_60=int((turns>60).sum()))
    validation = {"sample_count":len(samples), "sample_spacing_approximately_m":5,
                  "land_sample_count":land_count, "shallow_sample_count":shallow_count,
                  "required_depth_m":required, "minimum_sampled_depth_m":float(np.nanmin(-z)),
                  "depth_all_finite":bool(np.all(np.isfinite(z))), "inside_map":inside,
                  "weather_time_covered":time_covered}
    validation.update(wind_samples_valid=bool(good.all()),wind_invalid_count=int((~good).sum()),
                      wind_waypoints_valid=bool(waypoints.all()),auxiliary_missing_samples=missing,
                      auxiliary_missing_waypoints=waypoint_missing)
    bad = np.flatnonzero(land_mask | (z > -required) | ~np.isfinite(z))
    validation["first_30_violations"] = [{"segment":int(sample_segments[i])+1,
        "longitude":float(samples[i,0]), "latitude":float(samples[i,1]),
        "z_m":float(z[i]), "is_land":bool(land_mask[i])} for i in bad[:30]]
    validation["passed"] = bool(land_count == 0 and shallow_count == 0 and inside and good.all() and waypoints.all() and time_covered and np.all(np.isfinite(z)))
    return {"arrived": error < 1, "destination_error_m": error,
            "validation":validation, "quality":quality,
            "points": len(points), "segments": len(points)-1,
            "departure_utc": times[0].isoformat() + "Z", "arrival_utc": times[-1].isoformat() + "Z",
            "distance_km": float(np.sum(distances)/1000), "distance_nm": float(np.sum(distances)/1852),
            "duration_hours": float(np.sum(seconds)/3600),
            "fuel_tonnes": float(np.sum(rates*seconds/3600)),
            "energy_kwh": float(np.sum(powers*seconds/3600)),
            "mean_power_kw": float(np.sum(powers*seconds)/np.sum(seconds)),
            "boat_speed_m_s": config["BOAT_SPEED"],
            "metric_method": "WGS84 segment lengths; sum segment duration * Simpson mean fuel rate (t/h)."}
