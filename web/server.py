"""Loopback server. One worker owns the compute queue, each job gets a fresh interpreter."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import mimetypes
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
from urllib.parse import urlsplit
import zipfile
import traceback
import shutil
import threading
import fcntl

HERE=Path(__file__).resolve().parent
JOBS=HERE/'jobs'
ENGINE=HERE.parent/'engine'
sys.path.insert(0,str(ENGINE))
from datasets import select,metadata
from environment import inspect as preflight, land_at
from build import verify
JOB_LOCK=threading.RLock()
POOL=ThreadPoolExecutor(max_workers=1)
verify()
DATASET='med'
BASE=select(json.loads((ENGINE/'config.json').read_text()),DATASET)
META=metadata(BASE)
STEPS='ISOCHRONE_MAX_ROUTING_STEPS'
BOUNDS={STEPS:(1,180),'BOAT_SPEED':(1,15),'BOAT_SMCR_POWER':(100,100000),'BOAT_FUEL_RATE':(50,500),
        'BOAT_DRAUGHT_FORE':(.1,35),'BOAT_DRAUGHT_AFT':(.1,35),'BOAT_UNDER_KEEL_CLEARANCE':(0,200),
        'BOAT_LENGTH':(20,500),'BOAT_BREADTH':(3,100),'BOAT_HBR':(3,100),'DELTA_FUEL':(250,3000)}
FILES={'route.geojson':'min_time_route.json',**{f:f for f in
       ['config.resolved.json','summary.json','info.log','warnings.log','console.log','status.json','manifest.json']}}
FILES.update({f:'figures/'+f for f in ['fig_final_route.png','fig0.png','graph_fuel_vs_dist.png',
                                       'graph_power_vs_dist.png','graph_fuelacc_vs_dist.png']})


def checked(payload):
    def number(x,a,b):
        return type(x) in (float,int) and a<=x<=b
    if isinstance(payload,dict):
        payload = {STEPS:BASE[STEPS], **payload}
    if not isinstance(payload,dict) or set(payload)!=set(BOUNDS)|{'DEFAULT_ROUTE','DEPARTURE_TIME'}:
        raise ValueError('请检查请求字段')
    if type(payload[STEPS]) is not int:
        raise ValueError('最大搜索步数须为 1 至 180 的整数')
    for key,(a,b) in BOUNDS.items():
        if not number(payload[key],a,b):
            raise ValueError(f'{key} 超出输入范围 {a} – {b}')
    route=payload['DEFAULT_ROUTE']
    lo,west,hi,east=BASE['DEFAULT_MAP']
    if not isinstance(route,list) or len(route)!=4 or not all(number(v,*((west,east) if i%2 else (lo,hi))) for i,v in enumerate(route)):
        raise ValueError(f'坐标超出共同覆盖。纬度 {lo:.5f} 至 {hi:.5f}，经度 {west:.5f} 至 {east:.5f}')
    if route[:2]==route[2:]:
        raise ValueError('起点和终点不能相同')
    time=payload['DEPARTURE_TIME']
    if not isinstance(time,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z',time):
        raise ValueError('请输入有效的 UTC 时间')
    datetime.strptime(time,'%Y-%m-%dT%H:%MZ')
    if not META['time_start']<=time<META['time_end']:
        raise ValueError(f"出发时间须在 {META['time_start']} 至 {META['time_end']} 之间，需留出航行时间")
    cfg=BASE|payload
    return cfg


def read(path):
    return json.loads(path.read_text())


def save(job,state):
    tmp=job/'state.tmp'
    tmp.write_text(json.dumps(state,ensure_ascii=False,indent=2))
    tmp.replace(job/'state.json')


def output_for(job,state):
    return ENGINE/'output'/job.name


def files_for(state):
    return FILES|{k:k for k in ('search.jsonl','preflight.json','dataset.json')}


def delete_job(key):
    """Never derive a deletion target from client paths or the resolved config."""
    if not re.fullmatch('[0-9a-f]{16}',key):
        raise FileNotFoundError
    with JOB_LOCK:
        job=JOBS/key
        if JOBS.is_symlink() or job.is_symlink() or (job/'state.json').is_symlink():
            raise ValueError('目录校验失败，已拒绝删除')
        state=read(job/'state.json')
        if state.get('id')!=key or state.get('version')!='1.7':
            raise ValueError('任务归属不匹配')
        if state['status'] not in ('success','failed'):
            raise ValueError('任务正在排队或运行，结束后才可删除')
        output=output_for(job,state)
        if any(p.is_symlink() for p in (output,output.parent,output.parent.parent)):
            raise ValueError('计算目录存在符号链接，已拒绝删除')
        if output.exists():
            shutil.rmtree(output)
        # Keep the state until the other entries are removed, so I/O failures can be retried.
        for child in job.iterdir():
            if child.name!='state.json':
                if child.is_symlink() or not child.is_dir():
                    child.unlink()
                else:
                    shutil.rmtree(child)
        (job/'state.json').unlink()
        job.rmdir()


def history():
    rows=[]
    for path in JOBS.glob('*/state.json'):
        job=path.parent
        if not re.fullmatch('[0-9a-f]{16}',job.name) or job.is_symlink():
            continue
        state=read(path)
        if (job/'input.json').exists():
            cfg=read(job/'input.json')
            state.update(route=cfg['DEFAULT_ROUTE'],fuel_step=cfg['DELTA_FUEL'],departure=cfg['DEPARTURE_TIME'],
                         max_steps=cfg[STEPS])
        summary=output_for(job,state)/'summary.json'
        if state['status']=='success' and summary.exists():
            s=read(summary)
            state.update(distance=s['distance_km'],fuel=s['fuel_tonnes'],hours=s['duration_hours'])
        rows.append(state)
    return sorted(rows,key=lambda x:x['created'],reverse=True)


def run(job,state):
    output=output_for(job,state)
    state.update(status='running')
    save(job,state)
    stage='启动计算'
    try:
        with (job/'runner.log').open('wb') as log:
            process=subprocess.run([sys.executable,'-B',ENGINE/'run_local.py','--job',job.name,'--config',job/'input.json'],
                                   env={**os.environ,'WRT_PYTHON':sys.executable},stdout=log,stderr=subprocess.STDOUT)
        status=read(output/'status.json') if (output/'status.json').exists() else {}
        if process.returncode or status.get('status')!='success':
            lines=(job/'runner.log').read_text(errors='replace').strip().splitlines()
            fallback=lines[-1][:350] if lines else '进程未输出异常信息，请检查系统资源与运行环境。'
            stage=status.get('stage','计算进程退出')
            state['exit_code']=process.returncode
            state['error_detail']={k:status[k] for k in ('stage','step','exception','location') if k in status}
            raise RuntimeError(status.get('error') or f'{stage}，退出码 {process.returncode}。{fallback}')
        stage='验收结果读取'
        s=read(output/'summary.json')
        route=read(output/FILES['route.geojson'])
        v=s['validation']
        if not (s['arrived'] and v['passed'] and v['wind_samples_valid'] and v['last_leg_consistent'] and v['fuel_roundtrip']
                and len(route['features'])==s['segments']+1==v['replayed_segments']+1
                and all(math.isfinite(s[k]) and s[k]>0 for k in ['distance_km','duration_hours','fuel_tonnes','mean_power_kw'])):
            raise RuntimeError('独立验收未通过')
        stage='结果打包'
        with zipfile.ZipFile(job/'results.zip','w',zipfile.ZIP_DEFLATED) as z:
            for name,path in files_for(state).items():
                z.write(output/path,name)
        state.update(status='success')
    except Exception as ex:
        reason=str(ex).strip() or '未提供异常信息，请检查运行日志。'
        if 'exit_code' not in state:
            reason=f'{stage}失败 · {type(ex).__name__}\n{reason}'
        state.update(status='failed',error=reason[:1200])
        with (job/'runner.log').open('a') as log:
            traceback.print_exc(file=log)
    state['finished']=datetime.now(timezone.utc).isoformat()
    save(job,state)


class Handler(BaseHTTPRequestHandler):
    def reply(self,body,code=200,mime='application/json',filename=None):
        if not isinstance(body,bytes):
            body=json.dumps(body,ensure_ascii=False,allow_nan=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        if filename:
            self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        host=self.headers.get('Host')
        name=os.environ.get('CODESPACE_NAME')
        if name and os.environ.get('CODESPACES')=='true':
            external=f'{name}-{self.server.server_port}.app.github.dev'
            if host in (external,f'localhost:{self.server.server_port}',f'127.0.0.1:{self.server.server_port}') and (self.headers.get('Origin')=='https://'+external or (self.command=='GET' and not self.headers.get('Origin'))):
                return True
        return host in (f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}') and self.headers.get('Origin') in (None,'http://'+host)

    def do_DELETE(self):
        m=re.fullmatch(r'/api/jobs/([a-f0-9]{16})',self.path)
        if not self.allowed() or not m or self.headers.get('X-WRT-Delete')!=m[1]:
            return self.reply({'error':'请从任务记录确认删除'},403)
        try:
            delete_job(m[1])
        except FileNotFoundError:
            return self.reply({'error':'记录不存在，请刷新'},404)
        except ValueError as exc:
            return self.reply({'error':str(exc)},409)
        except OSError as exc:
            return self.reply({'error':f'文件未完全删除，请检查权限并重试。{exc.strerror}'},500)
        return self.reply({'deleted':m[1]})

    def do_POST(self):
        if not self.allowed() or self.path not in ('/api/jobs','/api/preflight') or self.headers.get_content_type()!='application/json':
            return self.reply({},403)
        try:
            n=int(self.headers.get('Content-Length',0))
            if not 0<n<=8192:
                raise ValueError('请求长度无效')
            cfg=checked(json.loads(self.rfile.read(n)))
            report=preflight(cfg,land_at)
            if self.path=='/api/preflight':
                return self.reply(report)
            if report['errors']:
                return self.reply({'error':'。'.join(report['errors'])},422)
        except ValueError as e:
            return self.reply({'error':str(e)},400)
        job=JOBS/secrets.token_hex(8)
        job.mkdir()
        (job/'input.json').write_text(json.dumps(cfg,indent=2))
        state=dict(id=job.name,version='1.7',dataset=DATASET,status='queued',created=datetime.now(timezone.utc).isoformat())
        save(job,state)
        POOL.submit(run,job,state.copy())
        self.reply(state,202)

    def do_GET(self):
        path=urlsplit(self.path).path
        if not self.allowed():
            return self.reply({},403)
        if path in ('/depth.png','/coverage.png'):
            return self.reply((ENGINE/'data'/path[1:]).read_bytes(),mime='image/png')
        if path=='/coast.json':
            return self.reply((ENGINE/'data/coast.json').read_bytes())
        if path in ['/','/app.js','/map.js','/style.css']:
            f=HERE/'static'/(path[1:] or 'index.html')
            return self.reply(f.read_bytes(),mime=mimetypes.guess_type(f)[0]+'; charset=utf-8')
        if path=='/api/defaults':
            return self.reply(dict(fields={k:BASE[k] for k in BOUNDS},bounds=BOUNDS,route=BASE['DEFAULT_ROUTE'],time=BASE['DEPARTURE_TIME'],
                dataset=DATASET,coverage=META,rasters=read(ENGINE/'data'/'bounds.json')))
        if path=='/api/jobs':
            with JOB_LOCK:
                rows=history()
            return self.reply(rows)
        with JOB_LOCK:
            try:
                return self.task(path)
            except FileNotFoundError:
                return self.reply({'error':'任务或文件已删除'},404)

    def task(self,path):
        match=re.fullmatch('/api/jobs/([0-9a-f]{16})(?:/([a-z0-9_.]+))?',path)
        if not match:
            return self.reply({},404)
        key,name=match.groups()
        job=JOBS/key

        if not (job/'state.json').exists():
            return self.reply({},404)
        state=read(job/'state.json')
        output=output_for(job,state)
        files=files_for(state)
        log=job/'runner.log'
        ok=state['status']=='success'
        if not name:
            state['log']=log.read_bytes()[-12000:].decode(errors='replace') if log.exists() else ''
            state['config']=read(job/'input.json')
            state['diagnostics']=[n for n in ['search.jsonl','preflight.json'] if (output/n).is_file()]
            if state['status']=='failed':
                state['has_log']=log.exists()
            if ok:
                state['summary']=read(output/'summary.json')
                state['points']=[f['geometry']['coordinates'] for f in read(output/'min_time_route.json')['features']]
                state['files']=list(files)
            return self.reply(state)
        if name=='runner.log' and log.exists():
            f=log
        elif ok and name=='results.zip':
            f=job/name
        elif name in ('search.jsonl','preflight.json') and name in files:
            f=output/name
        elif ok and name in files:
            f=output/files[name]
        else:
            return self.reply({},404)
        return self.reply(f.read_bytes(),mime=mimetypes.guess_type(name)[0] or 'application/octet-stream',filename=name)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8765)
    args=parser.parse_args()
    server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    JOBS.mkdir(exist_ok=True)
    lock=(HERE/'.server.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    preflight(checked({k:BASE[k] for k in [*BOUNDS,'DEFAULT_ROUTE','DEPARTURE_TIME']}), land_at)
    for file in JOBS.glob('*/state.json'):
        state=read(file)
        if state['status'] in ('queued','running'):
            save(file.parent,state|dict(status='failed',error='服务上次中断，结果未确认'))
    print(f'WRT V1.7 {DATASET}   http://127.0.0.1:{server.server_port}   Ctrl+C 停止',flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
        POOL.shutdown(cancel_futures=True)
