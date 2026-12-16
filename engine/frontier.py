"""Extra search directions use bathymetry for ranking only. All still pass WRT constraints."""
import json
import logging
from pathlib import Path
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
from environment import bathymetry, land_at, EARTH

log = logging.getLogger('WRT.Isobased')


def winners(scores, numbers, bins, blocked, trim=True):
    """SciPy bins are one-based. Do not search other bins for tied maxima."""
    scores = np.asarray(scores)
    valid = ~np.asarray(blocked) & np.isfinite(scores) & (scores>0)
    chosen=[]
    for i in range(1,len(bins)):
        members=np.flatnonzero(valid & (numbers==i))
        if len(members):
            best=members[np.argmax(scores[members])]
            chosen.extend([best] if trim else members[scores[members]==scores[best]])
    return chosen


class Guidance:
    """A coarse reverse distance field avoids discarding all paths around headlands."""
    def __init__(self, cfg, finish):
        z=bathymetry(cfg.DEPTH_DATA)
        stride=max(3,int(np.ceil(np.sqrt(z.values.size/150000))))
        y,x=np.meshgrid(z.grid[0][1::stride],z.grid[1][1::stride],indexing='ij')
        # The approximate graph is not a navigation constraint or an exported route.
        depth=-z((y,x))
        data=json.loads(Path(cfg.CONFIG_PATH).read_text())
        required=max(data['BOAT_DRAUGHT_FORE'],data['BOAT_DRAUGHT_AFT'])+data.get('BOAT_UNDER_KEEL_CLEARANCE',20)
        self.depth,self.required=z,required
        ok=(depth>=required)&np.isfinite(depth)&~land_at(y,x)
        nodes=np.full(ok.shape,-1,dtype=int)
        nodes[ok]=np.arange(ok.sum())
        xy=np.column_stack((x[ok]*85,y[ok]*111))
        self.tree=None
        if not len(xy):
            return
        links=[]
        for dy,dx in [(0,1),(1,0),(1,1),(1,-1)]:
            i,j=np.where(ok)
            inside=(i+dy<len(y)) & (j+dx>=0) & (j+dx<y.shape[1])
            i,j=i[inside],j[inside]
            good=ok[i+dy,j+dx]
            if dy and dx:
                good &= ok[i+dy,j]&ok[i,j+dx]
            links.append((nodes[i,j][good],nodes[i+dy,j+dx][good]))
        a,b=np.concatenate(links,axis=1)
        graph=csr_matrix((np.linalg.norm(xy[a]-xy[b],axis=1),(a,b)),shape=(len(xy),len(xy)))
        target=np.array([finish[1]*85,finish[0]*111])
        end=np.argmin(np.linalg.norm(xy-target,axis=1))
        cost=dijkstra(graph,directed=False,indices=end)
        self.tree=cKDTree(xy)
        self.cost=cost

    def augment(self, keep, y, x, blocked):
        if self.tree is None:
            return keep
        xy=np.column_stack((x*85,y*111))
        offset,index=self.tree.query(xy)
        cost=self.cost[index]+offset
        # Keep spatially distinct alternatives, even outside the original sector.
        selected=list(keep)
        extra=0
        for i in np.argsort(cost,kind='stable'):
            if blocked[i] or not np.isfinite(cost[i]):
                continue
            if selected and np.min(np.sum((xy[selected]-xy[i])**2,axis=1)) < 3.5**2:
                continue
            selected.append(int(i))
            extra+=1
            if extra>=5:
                break
        return selected


def trace(iso, selected, primary=0):
    x,y=iso.positions
    d=iso.remaining_km
    valid=np.flatnonzero(~iso.blocked)
    best=float(d[valid].min()) if valid.size else None
    now=float(d[selected].min()) if len(selected) else None
    if now is not None and now < getattr(iso,'best_km',np.inf)-.1:
        iso.best_km=now
        iso.improved=iso.count
    stalled=iso.count-getattr(iso,'improved',iso.count)
    record=dict(step=iso.count+1,candidates=len(x),feasible=len(valid),kept=len(selected),
                primary=int(primary),rejected=iso.rejections,nearest_km=best,kept_nearest_km=now,
                stagnant_steps=stalled,arrived=iso.route_reached_destination,
                retained=[[float(x[i]),float(y[i])] for i in selected])
    with iso.trace_path.open('a') as stream:
        stream.write(json.dumps(record,ensure_ascii=False,allow_nan=False)+'\n')
    if now is not None:
        log.info('第 %s 步｜可行 %s/%s，保留 %s，距终点最近 %.2f km',iso.count+1,len(valid),len(x),len(selected),now)
    if stalled>=6:
        log.warning('连续 %s 步未刷新最近距离，可能正在绕障或搜索停滞',stalled)
