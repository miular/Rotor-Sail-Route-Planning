import os
"""Live loopback test. Only removes the fresh jobs created by this invocation."""
import json,time
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from server import JOBS,ENGINE,read
from verify_export import verify

def request(path,data=None,method=None,**headers):
    req=Request('http://127.0.0.1:'+os.environ.get('TEST_PORT','8765')+'/api/'+path,data=json.dumps(data).encode() if data else None,
                headers={'Content-Type':'application/json',**headers},method=method)
    with urlopen(req,timeout=15) as response:
        return json.load(response)

def check():
    before={j['id'] for j in request('jobs')}
    d=request('defaults')
    for steps in (60,1):
        cfg=dict(d['fields'],DEFAULT_ROUTE=[38.1,4.2,38.2,7.9],DEPARTURE_TIME=d['time'],
                 ISOCHRONE_MAX_ROUTING_STEPS=steps,DELTA_FUEL=900)
        info=request('jobs',cfg)
        key=info['id']
        assert key not in before and info['version']=='1.7'
        path='jobs/'+key
        job=JOBS/key
        print('Created',key,flush=True)
        for _ in range(180):
            data=request(path)
            if data['status'] in ('success','failed'):break
            time.sleep(1)
        assert data['status']==('success' if steps==60 else 'failed'),data.get('error')
        assert all(read(job/'input.json')[k]==v for k,v in cfg.items())
        if steps==60:verify(job/'results.zip',job)
        else:print(data['error'])
        try: request(path,method='DELETE')
        except HTTPError as e:assert e.code==403
        else:raise AssertionError('Missing confirmation accepted')
        assert request(path,method='DELETE',**{'X-WRT-Delete':key})['deleted']==key
        assert not job.exists() and not (ENGINE/'output'/key).exists()
        try:request(path)
        except HTTPError as e:assert e.code==404
        else:raise AssertionError('Still present')
        print('Deleted both directories, API 404',key,flush=True)
    assert before<={j['id'] for j in request('jobs')}
    print('Preserved',len(before),'previous tasks')
if __name__=='__main__':check()
