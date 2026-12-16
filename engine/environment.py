"""Coverage contract for the offline Direct Power Method."""
from functools import lru_cache
import numpy as np
import xarray as xr
from scipy.interpolate import RegularGridInterpolator
from pyproj import Geod

WIND = ('u-component_of_wind_height_above_ground', 'v-component_of_wind_height_above_ground')
EARTH = Geod(ellps='WGS84')


@lru_cache(maxsize=2)
def weather(path):
    with xr.open_dataset(path) as ds:
        grid=ds.sel(height_above_ground=10)
        if 'depth' in grid.dims:grid=grid.sel(depth=.5,method='nearest')
        grid=grid.transpose('time','latitude','longitude').load()
    for name in WIND:
        if name not in grid:
            raise ValueError(f'缺少必要风场 {name}')
    return grid


@lru_cache(maxsize=2)
def bathymetry(path):
    with xr.open_dataset(path) as source:
        ds = source.load()
    return RegularGridInterpolator((ds.latitude.values, ds.longitude.values), ds.z.values,
                                   bounds_error=False, fill_value=np.nan)


def nearest(axis, values):
    # As in xarray nearest, ties select the greater coordinate.
    idx = np.clip(np.searchsorted(axis, values), 1, len(axis)-1)
    return idx - ((values-axis[idx-1]) < (axis[idx]-values))


def coverage(ds, y, x, times, auxiliary=False):
    query = dict(latitude=np.asarray(y), longitude=np.asarray(x), time=np.asarray(times, dtype='datetime64[ns]'))
    valid = np.ones(len(y), bool)
    indices = {}
    for name, values in query.items():
        axis = ds[name].values
        valid &= (values >= axis[0]) & (values <= axis[-1])
        indices[name] = nearest(axis, values)
    missing = {}
    for name in (ds.data_vars if auxiliary else WIND):
        var = ds[name]
        bad = ~np.isfinite(var.values[tuple(indices[dim] for dim in var.dims)])
        if name in WIND:
            valid &= ~bad
        elif bad.any():
            missing[name] = int(bad.sum())
    if any(k in ds for k in WIND):
        valid &= np.isfinite(wind_at(ds,y,x,times)).all(axis=0)
    if auxiliary:
        missing.update({k:len(y) for k in AUX if k not in ds})
    return valid, missing


def inspect(cfg, land):
    from datasets import metadata
    meta=metadata(cfg)
    ds = weather(cfg['WEATHER_DATA'])
    depth = bathymetry(cfg['DEPTH_DATA'])
    start = np.datetime64(cfg['DEPARTURE_TIME'].rstrip('Z'), 'ns')
    times = ds.time.values
    hours = float((times[-1]-start)/np.timedelta64(1,'h'))
    limit = max(cfg['BOAT_DRAUGHT_FORE'],cfg['BOAT_DRAUGHT_AFT']) + cfg.get('BOAT_UNDER_KEEL_CLEARANCE',20)
    y,x,b,a = cfg['DEFAULT_ROUTE']
    shortest = EARTH.inv(x,y,a,b)[2]/cfg['BOAT_SPEED']/3600
    result = dict(dataset=meta,points=[], earliest_hours=shortest, available_hours=hours,
                  weather_start=str(times[0].astype('datetime64[m]'))+'Z',
                  weather_end=str(times[-1].astype('datetime64[m]'))+'Z',
                  requested_hours=cfg['TIME_FORECAST'], required_depth_m=limit, errors=[])
    errors = result['errors']
    if start < times[0] or start >= times[-1]:
        errors.append(f"出发时间超出可用时段 {result['weather_start']} 至 {result['weather_end']}，须为航行留出时间")
        result['available_hours']=0.
        return result
    if shortest <= 0 or not np.isfinite(shortest):
        errors.append('起终点无效或重合')
    elif shortest > hours:
        errors.append(f'按固定航速直达至少需 {shortest:.2f} 小时，气象仅剩 {hours:.2f} 小时。请提前出发或缩短航程')
    for label,lat,lon in [('起点',y,x),('终点',b,a)]:
        lo,west,hi,east=[f(a,b) for a,b,f in zip(cfg['DEFAULT_MAP'],meta['bounds'],(max,max,min,min))]
        if not (lo<=lat<=hi and west<=lon<=east):
            errors.append(f'{label}超出地图范围')
            continue
        z = float(-depth([[lat,lon]])[0])
        if land(lat,lon):
            errors.append(f'{label}在陆地掩膜内，请向外海移动')
        elif not np.isfinite(z):
            errors.append(f'{label}超出水深网格或水深缺测')
        elif z < limit:
            errors.append(f'{label}水深 {z:.2f} m，低于要求 {limit:g} m，请向深水区移动')
        # Arrival time is unknown. Check the nearest feasible frame and later ones.
        checks = [start]
        if label=='终点' and np.isfinite(shortest) and 0 < shortest <= hours:
            earliest = start+np.timedelta64(int(shortest*3600*1e6),'us')
            checks = [earliest,*times[times>earliest]]
        valid, missing = coverage(ds,[lat]*len(checks),[lon]*len(checks),checks,True)
        if not valid.any():
            errors.append(f'{label}可用时段内缺少必要的 10 m 风场，请调整时间或位置')
        result['points'].append(dict(label=label,depth_m=z if np.isfinite(z) else None,
                                     auxiliary_missing=list(missing),wind_valid=bool(valid.any())))
    if not errors:
        from navigation import via_water
        bound=via_water(cfg['DEFAULT_ROUTE'],cfg['DEFAULT_MAP'])/cfg['BOAT_SPEED']/3600
        result['water_lower_bound_hours']=bound
        estimate=bound*.75*cfg['BOAT_SMCR_POWER']*cfg['BOAT_FUEL_RATE']/1000
        result.update(nominal_fuel_kg=estimate,budget_kg=cfg['DELTA_FUEL']*cfg['ISOCHRONE_MAX_ROUTING_STEPS'],
                      recommended_steps=int(np.ceil(estimate*1.2/cfg['DELTA_FUEL'])))
        if bound>hours:
            errors.append(f'考虑陆地绕行至少需 {bound:.2f} 小时，可用 {hours:.2f} 小时。请提前出发或更换数据集')
    return result


@lru_cache(maxsize=1)
def region():
    from pathlib import Path
    with np.load(Path(__file__).parent/'data/region.npz') as data:
        return dict(data)


def land_at(y,x):
    r=region()
    def index(axis,v):
        return ((np.asarray(v)-axis[0])/(axis[1]-axis[0])).astype(int)
    i,j=index(r['lat'],y)-r['top'],index(r['lon'],x)-r['left']
    h,w=r['mask'].shape
    return (i<0)|(j<0)|(i>=h)|(j>=w)|r['mask'][np.clip(i,0,h-1),np.clip(j,0,w-1)]

AUX={'VTPK':'s','VHM0':'m','VMDR':'degree','utotal':'m s-1','vtotal':'m s-1',
     'Pressure_reduced_to_MSL_msl':'Pa','Temperature_surface':'K','so':'1e-3','thetao':'degrees_C'}

def wind_at(ds,y,x,t):
    """Bilinear space and linear UTC time on vector components. Ignore zero-weight corners only."""
    y,x,t=np.broadcast_arrays(np.asarray(y,float),np.asarray(x,float),np.asarray(t,dtype='datetime64[ns]'))
    ok=np.ones(y.shape,dtype=bool)
    dims=[]
    for axis,v in ((ds.time.values,t),(ds.latitude.values,y),(ds.longitude.values,x)):
        i=np.clip(np.searchsorted(axis,v,'right')-1,0,len(axis)-2)
        ok &= (v>=axis[0])&(v<=axis[-1])
        f=(v-axis[i])/(axis[i+1]-axis[i])
        dims.append(((i,1-f),(i+1,f)))
    out=np.zeros((2,)+y.shape)
    fields=[ds[k].values for k in WIND]
    for it,wt in dims[0]:
        for iy,wy in dims[1]:
            for ix,wx in dims[2]:
                w=wt*wy*wx
                for j,field in enumerate(fields):
                    z=field[it,iy,ix]
                    out[j]+=np.where(w==0,0.,w*z)
    return np.where(ok,out,np.nan)

def wind_at_height(path,y,x,t,height_m):
    """Use observed levels only, interpolate vector components between them without extrapolation."""
    with xr.open_dataset(path) as ds:
        levels=ds.height_above_ground.values
        if not np.isfinite(height_m) or not levels.min()<=height_m<=levels.max():
            raise ValueError(f'风高 {height_m} m 超出可用高度 {levels.tolist()}')
        i,j=levels[levels<=height_m].max(),levels[levels>=height_m].min()
        def sample(h):
            return wind_at(ds[list(WIND)].sel(height_above_ground=h).transpose('time','latitude','longitude'),y,x,t)
        a=sample(i)
        return a if i==j else a+(sample(j)-a)*((height_m-i)/(j-i))
