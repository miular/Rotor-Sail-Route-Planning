"""Integrate actual WGS84 track power, then invert the per-step fuel budget."""
import numpy as np
from astropy import units as u
from environment import wind_at, EARTH
from reliability import valid_performance

def integrate(boat,lat,lon,times,az,seconds,n=4):
    """Composite Simpson quadrature. Return time means and node extrema."""
    if n<2 or n%2:raise ValueError('Simpson requires an even interval count')
    ids=np.repeat(np.arange(len(seconds)),n+1)
    frac=np.tile(np.linspace(0.,1.,n+1),len(seconds))
    elapsed=seconds[ids]*frac
    x,y,b=EARTH.fwd(lon[ids],lat[ids],az[ids],elapsed*boat.speed.to_value(u.m/u.s))
    t=times[ids]+np.rint(elapsed*1e6).astype('timedelta64[us]')
    uv=wind_at(boat.weather_grid(),y,x,t)
    good=np.isfinite(uv).all(axis=0)
    r=np.full(len(ids),np.nan)
    if good.any():
        r[good]=boat.get_wind_resistance(uv[0,good]*u.m/u.s,uv[1,good]*u.m/u.s,
                                        ((b[good]+180)%360)*u.deg)['r_wind'].to_value(u.N)
    power=boat.get_power(r*u.N).to_value(u.W)
    factor=boat.fuel_rate.to_value(u.kg/u.W/u.s)
    ok=valid_performance(power,power*factor,boat.max_power.to_value(u.W))
    weights=np.ones(n+1)
    weights[1::2]=4
    weights[2:-1:2]=2
    def mean(v):return (v.reshape(-1,n+1)*weights).sum(axis=1)/(3*n)
    p=mean(power)
    return p,p*factor,mean(r),ok.reshape(-1,n+1).all(axis=1),power.reshape(-1,n+1).max(axis=1)

def apply_means(params,values):
    power,rate,r,_,_=values
    params.power=power*u.W
    params.fuel_rate=rate*u.kg/u.s
    params.r_wind=r*u.N

def advance(boat,params,lat,lon,times,az,direct,remaining,budget):
    """Bounded secant iteration. Never accept an over-budget or invalid segment."""
    start=np.asarray(times,dtype='datetime64[ns]')
    speed=boat.speed.to_value(u.m/u.s)
    rate=params.fuel_rate.to_value(u.kg/u.s)
    goal=remaining/speed
    cap=np.where(direct,goal,np.inf)
    available=(boat.weather_grid().time.values[-1]-start)/np.timedelta64(1,"s")
    cap=np.minimum(cap,available)
    seconds=np.minimum(cap,np.divide(budget,rate,out=np.zeros_like(rate),where=rate>0))
    seconds=np.clip(seconds,0,86400*4)
    prev=np.zeros_like(seconds)
    last=np.full_like(seconds,-budget)
    done=np.zeros(len(rate),bool)
    for _ in range(8):
        values=integrate(boat,lat,lon,start,az,seconds)
        residual=values[1]*seconds-budget
        finish=direct & (seconds>=goal) & (residual<=1e-7)
        done=finish | (np.abs(residual)<1e-7)
        active=~done & np.isfinite(residual)
        if not active.any():break
        slope=np.divide(residual-last,seconds-prev,out=rate.copy(),where=seconds!=prev)
        change=np.divide(residual,slope,out=np.zeros_like(rate),where=slope>0)
        prev,last=seconds,residual
        seconds=np.where(active,np.minimum(cap,np.maximum(0,seconds-change)),seconds)
    else:
        values=integrate(boat,lat,lon,start,az,seconds)
        residual=values[1]*seconds-budget
        finish=direct & (seconds>=goal) & (residual<=1e-7)
        done=finish | (np.abs(residual)<1e-7)
    apply_means(params,values)
    ok=values[3] & done & np.isfinite(seconds) & (seconds>0) & (seconds<=345600)
    return np.where(ok,seconds,0.),finish & ok,ok
