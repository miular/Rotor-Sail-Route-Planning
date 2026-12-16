"""Numerical contracts for the offline, single-route IsoFuel build."""
import numpy as np
from pyproj import Geod
from astropy import units as u

EARTH = Geod(ellps="WGS84")


def valid_performance(power, rate, limit):
    return (np.isfinite(power) & (power > 0) & (power <= limit) &
            np.isfinite(limit) & np.isfinite(rate) & (rate > 0))


def best_candidate(arrived, blocked, fuel):
    allowed = np.asarray(arrived) & ~np.asarray(blocked, bool) & np.isfinite(fuel) & (fuel > 0)
    if not allowed.any():
        raise RuntimeError("No feasible arrival")
    return int(np.argmin(np.where(allowed, fuel, np.inf)))


def sample_legs(lat, lon, end_lat, end_lon, spacing):
    if not np.isfinite(spacing) or spacing <= 0:
        raise ValueError("Invalid constraint spacing")
    az, _, length = EARTH.inv(lon, lat, end_lon, end_lat)
    n = np.maximum(1, np.ceil(np.asarray(length)/spacing).astype(int))
    offsets = np.cumsum(n+1) - n - 1
    ids = np.repeat(np.arange(len(n)), n+1)
    fractions = (np.arange(len(ids))-offsets[ids])/n[ids]
    x, y, _ = EARTH.fwd(np.asarray(lon)[ids], np.asarray(lat)[ids],
                        np.asarray(az)[ids], np.asarray(length)[ids]*fractions)
    x[offsets], y[offsets] = lon, lat
    x[offsets+n], y[offsets+n] = end_lon, end_lat
    return x, y, ids, offsets


def wave_angle(values, unit):
    if unit in ('degree','degrees','deg'):
        return (values*u.deg).to(u.rad)
    if unit in ('radian','radians','rad'):
        return values*u.rad
    raise ValueError('Unknown VMDR unit: '+str(unit))


def signed_wind(course, wind_from):
    """Degrees clockwise from bow, positive starboard, [-180,180)."""
    return ((wind_from-course).to_value(u.deg)+180)%360*u.deg - 180*u.deg


def refine_shoals(x, y, ids, blocked, z, limit, interpolate):
    """Check only still-feasible intervals near the depth threshold, including local minima."""
    near=z>-(limit+15)
    same=ids[1:]==ids[:-1]
    i=np.flatnonzero(same & (near[:-1]|near[1:]) & ~blocked[ids[:-1]])
    if not len(i):
        return np.empty(0,dtype=int)
    sx,sy,_,offsets=sample_legs(y[i],x[i],y[i+1],x[i+1],2.5)
    depth=interpolate((sy,sx))
    bad=~np.isfinite(depth)|(depth > -limit)
    return np.unique(ids[i[np.logical_or.reduceat(bad,offsets)]])
