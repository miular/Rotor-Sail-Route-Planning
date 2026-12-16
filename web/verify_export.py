"""Reopen a browser export and compare it to an existing job and UI observations."""
import argparse
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
from math import isclose
from pathlib import Path
from zipfile import ZipFile
from PIL import Image
from pyproj import Geod
from server import JOBS, files_for, output_for, read


def verify(path, job):
    state=read(job/'state.json')
    FILES=files_for(state)
    data=path.read_bytes()
    if data!=(job/'results.zip').read_bytes():
        raise ValueError('Archive differs from task')
    print(path,sha256(data).hexdigest())
    with ZipFile(BytesIO(data)) as z:
        assert sorted(z.namelist())==sorted(FILES) and z.testzip() is None
        for name,src in FILES.items():
            raw=z.read(name)
            assert raw==(output_for(job,state)/src).read_bytes()
            if name.endswith('json'):
                json.loads(raw)
            elif name.endswith('.jsonl'):
                assert all(json.loads(line)['step']==i for i,line in enumerate(raw.splitlines(),1))
            elif name.endswith('.png'):
                with Image.open(BytesIO(raw)) as im:
                    assert im.format=='PNG'
                    im.load()
                    assert im.convert('L').getextrema()[0]!=im.convert('L').getextrema()[1]
            else:
                assert raw.decode().strip()
            print('OK', name, len(raw))
        assert 'Initiating last step' in z.read('info.log').decode()
        assert json.loads(z.read('status.json'))['status']=='success'
        s=json.loads(z.read('summary.json'))
        cfg=json.loads(z.read('config.resolved.json'))
        for k,v in read(job/'input.json').items():
            if k not in ('ROUTE_PATH','COURSES_FILE'):
                assert v==cfg[k],k
        assert Path(cfg['ROUTE_PATH']).name==job.name
        geo=json.loads(z.read('route.geojson'))
    pts=geo['features']
    assert geo['type']=='FeatureCollection' and len(pts)==s['segments']+1
    assert all(p['type']=='Feature' and p['geometry']['type']=='Point' for p in pts)
    coords=[p['geometry']['coordinates'] for p in pts]
    assert coords[0][::-1]+coords[-1][::-1]==cfg['DEFAULT_ROUTE']
    props=[p['properties'] for p in pts]
    times=[datetime.fromisoformat(p['time']) for p in props]
    hours=energy=fuel=0.
    for p,t0,t1 in zip(props,times,times[1:]):
        dt=(t1-t0).total_seconds()/3600
        assert dt>0 and p['engine_power']['unit']=='kW' and p['fuel_consumption']['unit']=='t/h'
        hours+=dt
        energy+=dt*p['engine_power']['value']
        fuel+=dt*p['fuel_consumption']['value']
    km=Geod(ellps='WGS84').line_length(*zip(*coords))/1000
    for k,v in dict(distance_km=km,energy_kwh=energy,mean_power_kw=energy/hours,
                    duration_hours=hours,fuel_tonnes=fuel).items():
        assert isclose(s[k],v,rel_tol=1e-10),k
    assert times[-1].isoformat()+'Z'==s['arrival_utc']
    assert s['validation']['passed'] and s['arrived']
    fields=[f'{km:.2f}',f'{hours:.2f}',f'{fuel:.3f}',f'{energy/hours:.1f}',str(times[-1])[:19],
            str(s['segments']),format(s['validation']['minimum_sampled_depth_m'],'.1f')]
    print('PASS',job.name,fields)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('job')
    parser.add_argument('zip',type=Path,nargs='?')
    args=parser.parse_args()
    job=JOBS/args.job
    verify(args.zip or job/'results.zip',job)
