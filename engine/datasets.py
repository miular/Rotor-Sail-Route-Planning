"""Local, immutable input selection and coordinate-aware slicing."""
from pathlib import Path
from functools import lru_cache
import hashlib, json, numpy as np,xarray as xr
HERE=Path(__file__).resolve().parent
WIND=tuple(c+'-component_of_wind_height_above_ground' for c in 'uv')
MASK_BOUNDS=[29.9,-6.1,46.1,37.1]
def select(cfg,key='med'):
    if key!='med': raise ValueError('Only med is included')
    cfg['WEATHER_DATA']=str(HERE/'data/med-wind.nc')
    cfg['DEPTH_DATA']=str(HERE/'data/med-depth.nc')
    meta=metadata(cfg)
    cfg['DEFAULT_MAP']=meta['bounds']
    cfg['DELTA_TIME_FORECAST']=meta['step_hours']
    return cfg

@lru_cache(12)
def _metadata(w,d,stamp):
    with xr.open_dataset(w) as wx,xr.open_dataset(d) as z:
        for ds in (wx,z):
            for k in ('latitude','longitude'):
                a=ds[k].values
                if a.ndim!=1 or a.size<2 or not np.isfinite(a).all() or not (np.diff(a)>0).all():
                    raise ValueError(f'{k} 必须为递增的有效坐标')
        t=wx.time.values.astype('datetime64[ns]')
        dt=np.diff(t)/np.timedelta64(1,'h')
        if not len(dt) or not (dt==dt[0]).all() or dt[0]<1 or dt[0]%1 or np.isnat(t).any():
            raise ValueError('气象时次不连续或间隔无效')
        if 10 not in wx.height_above_ground.values:raise ValueError('缺少 10 m 风')
        for k in WIND:
            if k not in wx or wx[k].attrs.get('units') not in ('m/s','m s-1') or set(wx[k].dims)!={'latitude','longitude','time','height_above_ground'}:
                raise ValueError('风场缺失、维度或单位无效 '+k)
        if z.z.dims!=('latitude','longitude') or z.z.attrs.get('units') not in ('m','meters','metres'):
            raise ValueError('水深单位或维度不兼容')
        bounds=list(MASK_BOUNDS)
        for ds in (wx,z):
            bounds=[float(f(a,b)) for a,b,f in zip(bounds,[ds.latitude[0],ds.longitude[0],ds.latitude[-1],ds.longitude[-1]],(max,max,min,min))]
        if bounds[0]>=bounds[2] or bounds[1]>=bounds[3]:raise ValueError('气象、水深与陆地掩膜没有共同覆盖')
        meta=dict(bounds=bounds,time_start=str(t[0].astype('datetime64[m]'))+'Z',time_end=str(t[-1].astype('datetime64[m]'))+'Z',
            step_hours=int(dt[0]),frames=len(t),heights=wx.height_above_ground.values.tolist(),
            weather_shape=[wx.sizes['latitude'],wx.sizes['longitude']],depth_shape=list(z.z.shape),
            weather_version=wx.attrs.get('version','offline-region1'),wind_missing={k:int((~np.isfinite(wx[k].sel(height_above_ground=10).values)).sum()) for k in WIND},
            depth_missing=int((~np.isfinite(z.z.values)).sum()))
    meta['sha256']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [w,d,HERE/'data/region.npz']}
    if w.parent==HERE/'data' and w.name.endswith('-wind.nc'):
        m=json.loads(w.with_name(w.name.replace('-wind.nc','.json')).read_text())
        for p in (w,d):
            if meta['sha256'][p.name]!=m['sha256'][p.name]:raise ValueError('数据校验失败 '+p.name)
    return meta

def metadata(cfg):
    w,d=[Path(cfg[k]).resolve() for k in ('WEATHER_DATA','DEPTH_DATA')]
    return _metadata(w,d,tuple((p.stat().st_size,p.stat().st_mtime_ns) for p in (w,d,HERE/'data/region.npz')))

def crop(cfg,padding,hours,folder):
    """Opt-in search window, never silently limit a detour or extrapolate."""
    if padding<=0 or hours<=0:raise ValueError('裁剪范围和时长必须为正数')
    meta=metadata(cfg)
    lo,left,hi,right=meta['bounds']
    y,x,b,a=cfg['DEFAULT_ROUTE']
    box=[max(lo,min(y,b)-padding),max(left,min(x,a)-padding),min(hi,max(y,b)+padding),min(right,max(x,a)+padding)]
    if box[0]>=box[2] or box[1]>=box[3]:raise ValueError('裁剪区域超出覆盖')
    start=np.datetime64(cfg['DEPARTURE_TIME'].rstrip('Z'),'ns')
    def window(v,l,h):
        return slice(max(0,int(v.searchsorted(l))-1),min(len(v),int(v.searchsorted(h,'right'))+1))
    for key in ('WEATHER_DATA','DEPTH_DATA'):
        with xr.open_dataset(cfg[key]) as ds:
            index=dict(latitude=window(ds.latitude.values,box[0],box[2]),longitude=window(ds.longitude.values,box[1],box[3]))
            if key=='WEATHER_DATA':
                index['time']=window(ds.time.values,start,start+np.timedelta64(hours,'h'))
            path=folder/(key+'.nc')
            piece=ds.isel(**index).load().drop_encoding()
            piece.to_netcdf(path)
            cfg[key]=str(path)
    cfg['DEFAULT_MAP']=box
    return meta
