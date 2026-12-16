"""Validate actual wire data against route state and replay the vessel model."""
import numpy as np
from astropy import units as u
from geographiclib.geodesic import Geodesic
from WeatherRoutingTool.routeparams import RouteParams
from reliability import valid_performance


def replay(route, boat, data):
    y,x,t = route.lats_per_step,route.lons_per_step,route.starttime_per_step
    legs = [Geodesic.WGS84.Inverse(*ab) for ab in zip(y,x,y[1:],x[1:])]
    az = np.array([r['azi1']%360 for r in legs])
    lengths = np.array([r['s12'] for r in legs])
    seconds = np.array([(b-a).total_seconds() for a,b in zip(t,t[1:])])
    if not len(legs) or not boat.weather_at(y,x,t,mask=True).all():
        raise ValueError('Empty route or missing waypoint weather')
    np.testing.assert_allclose(seconds,lengths/data['BOAT_SPEED'],rtol=0,atol=1e-6)
    params = boat.get_ship_parameters(az*u.deg,y[:-1],x[:-1],t[:-1])
    from integration import integrate,apply_means
    values=integrate(boat,np.asarray(y[:-1]),np.asarray(x[:-1]),np.asarray(t[:-1],dtype='datetime64[ns]'),az,seconds)
    if not values[3].all():raise ValueError('功率积分节点越界')
    apply_means(params,values)
    actual = route.ship_params_per_step
    for field in ('power','fuel_rate','speed','wave_direction','u_wind_speed','v_wind_speed'):
        ref = getattr(params,field)
        np.testing.assert_allclose(getattr(actual,field).to_value(ref.unit),ref.value,rtol=1e-7,equal_nan=field=='wave_direction')
    power,rate = actual.power.to_value(u.kW),actual.fuel_rate.to_value(u.kg/u.s)
    if not valid_performance(power,rate,data['BOAT_SMCR_POWER']).all():
        raise ValueError('Invalid power or fuel rate')
    if np.any(seconds*rate > data['DELTA_FUEL']+1e-5):
        raise ValueError('Fuel budget exceeded')
    return dict(heading_deg=float(az[-1]),distance_m=float(lengths[-1]),seconds=float(seconds[-1]),
                power_kw=float(power[-1]),fuel_kg=float(rate[-1]*seconds[-1]))


def validate(output, data, route, summary, plots=True):
    from WeatherRoutingTool.ship.ship import DirectPowerBoat
    boat = DirectPowerBoat(file_name=str(output/"config.resolved.json"))
    boat.load_data()
    read = RouteParams.from_file(str(output/'min_time_route.json'))
    n = summary['segments']
    for r in (read,route):
        if r.count != n or any(len(v)!=n+1 for v in (r.lats_per_step,r.lons_per_step,r.starttime_per_step)):
            raise ValueError('Waypoint count mismatch')
        for vector in [r.course_per_step,r.dists_per_step,*vars(r.ship_params_per_step).values()]:
            if isinstance(vector,np.ndarray) and vector.ndim and len(vector)!=n:
                raise ValueError('Segment count mismatch')
        np.testing.assert_allclose(r.get_full_fuel().to_value(u.t),summary['fuel_tonnes'],rtol=1e-10)
        np.testing.assert_allclose(r.get_full_dist().to_value(u.km),summary['distance_km'],rtol=1e-6)
    np.testing.assert_allclose([*read.start,*read.finish],data['DEFAULT_ROUTE'],rtol=0,atol=1e-9)
    np.testing.assert_allclose(((route.course_per_step-read.course_per_step).to_value(u.deg)+180)%360,
                               180,atol=1e-6,rtol=0)
    if summary['departure_utc'] != data['DEPARTURE_TIME'][:-1]+':00Z':
        raise ValueError('Unexpected departure')
    summary['last_leg'] = replay(read,boat,data)
    from integration import integrate
    times=np.array(read.starttime_per_step,dtype='datetime64[ns]')
    dt=np.diff(times)/np.timedelta64(1,'s')
    args=(boat,read.lats_per_step[:-1],read.lons_per_step[:-1],times[:-1],read.course_per_step.to_value(u.deg),dt)
    fine=integrate(*args,n=16)
    if not fine[3].all():raise ValueError('细分复核发现风场缺测或功率越界')
    tonnes=float(np.dot(dt,fine[1])/1000)
    summary['integration']=dict(method='Simpson',nodes=5,audit_nodes=17,audit_tonnes=tonnes,
        relative_difference=abs(tonnes/summary['fuel_tonnes']-1),audit_peak_kw=float(fine[4].max()/1000))
    summary['validation']['segment_mean_peak_kw']=float(read.ship_params_per_step.power.to_value(u.kW).max())
    summary['validation'].update(replayed_segments=n, fuel_roundtrip=True, last_leg_consistent=True,
                                 peak_power_kw=float(fine[4].max()/1000))
    if not plots:
        return
    import matplotlib.pyplot as plt
    plt.close('all')
    for name,values,label in [('power',read.ship_params_per_step.power.to_value(u.kW),'Power (kW)'),
                              ('fuel',read.get_fuel_per_dist().to_value(u.kg),'Fuel per leg (kg)'),
                              ('fuelacc',np.cumsum(read.get_fuel_per_dist().to_value(u.t)),'Cumulative fuel (t)')]:
        fig,ax=plt.subplots(figsize=(9,4),layout='constrained')
        ax.plot(np.cumsum(read.dists_per_step.to_value(u.km)),values,'o-',color='#3478B9')
        ax.set(xlabel='Distance at end of leg (km)',ylabel=label)
        ax.grid(color='#DFE7F0')
        fig.savefig(output/'figures'/f'graph_{name}_vs_dist.png')
        plt.close(fig)
