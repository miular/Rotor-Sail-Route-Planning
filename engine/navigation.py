"""Necessary travel-time bounds and high-resolution validation of arrival candidates."""
import numpy as np
from environment import EARTH,land_at,region

def via_water(route,box):
    """Any path must cross each intervening meridian. Minimize over water cells.
    A cell centre can be up to half a cell from the crossing. Subtract that
    uncertainty twice, once per geodesic. Ignore depth for an optimistic bound.
    """
    y,x,b,a=route
    direct=EARTH.inv(x,y,a,b)[2]
    r=region()
    delta=abs(r['lat'][1]-r['lat'][0])
    lo,_,hi,_=box
    lat=r['lat'][0]-(np.arange(len(r['mask']))+r['top']+.5)*delta
    lat=lat[(lat>=lo-delta)&(lat<=hi+delta)]
    best=direct
    for meridian in np.linspace(x,a,min(65,int(abs(a-x)*5)+2))[1:-1]:
        wet=lat[~land_at(lat,meridian)]
        if not wet.size:continue
        fill=lambda v:np.full_like(wet,v)
        dist=EARTH.inv(fill(x),fill(y),fill(meridian),wet)[2]+EARTH.inv(fill(meridian),wet,fill(a),fill(b))[2]
        best=max(best,dist.min()-112000*delta)
    # A north/south crossing can be obstructed even when longitudes match.
    _,left,_,right=box
    dx=abs(r['lon'][1]-r['lon'][0])
    lon=r['lon'][0]+(np.arange(r['mask'].shape[1])+r['left']+.5)*dx
    lon=lon[(lon>=left-dx)&(lon<=right+dx)]
    for parallel in np.linspace(y,b,min(33,int(abs(b-y)*4)+2))[1:-1]:
        wet=lon[~land_at(parallel,lon)]
        if not wet.size:continue
        fill=lambda v:np.full_like(wet,v)
        dist=EARTH.inv(fill(x),fill(y),wet,fill(parallel))[2]+EARTH.inv(wet,fill(parallel),fill(a),fill(b))[2]
        best=max(best,dist.min()-112000*dx)
    return float(best)

def near_coast(y,x):
    r=region()
    def idx(k,p,offset,dim):
        a=r[k]
        return np.clip(((p-a[0])/(a[1]-a[0])).astype(int)-r[offset],0,dim-1)
    h,w=r['near'].shape
    return r['near'][idx('lat',y,'top',h),idx('lon',x,'left',w)]

def check_arrivals(iso, indices, x, y, boat, end, grid):
    """Validate entire proposed paths before breaking search. Reuse shared prefix legs."""
    from reliability import sample_legs
    from integration import integrate
    from environment import coverage
    invalid=[]
    memo={}
    for i in indices:
        xx=np.r_[iso.lons_per_step[:,i][::-1],x[i]]
        yy=np.r_[iso.lats_per_step[:,i][::-1],y[i]]
        ts=np.append(np.asarray(iso.starttime_per_step[:,i][::-1],dtype='datetime64[ns]'),end[i])
        az=EARTH.inv(xx[:-1],yy[:-1],xx[1:],yy[1:])[0]%360
        seconds=np.diff(ts)/np.timedelta64(1,'s')
        if not integrate(boat,yy[:-1],xx[:-1],ts[:-1],az,seconds,n=16)[3].all():
            invalid.append(i)
            continue
        for j in range(len(xx)-1):
            key=(xx[j],yy[j],xx[j+1],yy[j+1],ts[j],ts[j+1])
            if key not in memo:
                X,Y,_,_=sample_legs(yy[j:j+1],xx[j:j+1],yy[j+1:j+2],xx[j+1:j+2],5.)
                z=-iso.guide.depth((Y,X))
                valid=np.isfinite(z)&(z>=iso.guide.required)&~land_at(Y,X)
                if not iso.full_wind:
                    tt=ts[j]+(ts[j+1]-ts[j])*np.linspace(0,1,len(X))
                    valid &= coverage(grid,Y,X,tt)[0]
                memo[key]=valid.all()
            if not memo[key]:
                invalid.append(i)
                break
    return invalid
