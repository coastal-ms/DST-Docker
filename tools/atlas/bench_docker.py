"""Isolated Atlas timing probe. Run inside disposable Docker image only."""
import importlib.util,os,sys,json,threading,time,statistics,urllib.request,urllib.error
from pathlib import Path
def module(name,file):
    spec=importlib.util.spec_from_file_location(name,file)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
lab=Path('/tmp/atlas-lab')
service=module('svc',lab/'packaging/docker/atlas-service.py')
service.APP=lab/'app'
root=service.runtime_root()
service.prepare(root)
os.environ.update(DST_ATLAS_APP_ROOT=str(service.APP),DST_ATLAS_PREFERENCES_ROOT=str(root/'prefs'),DST_HOSTING_BACKEND='docker')
sys.path.insert(0,str(root))
s=module('bench_server',root/'server.py')
obs=module('observer',lab/'packaging/docker/map-observer.py')
s.state['refreshSeconds']=1
s.state['benchmarkPayload']=[dict(id=i,name='marker',x=i*1.3,y=i*2.8) for i in range(2000)]
time.sleep(2)
def start(server):
    threading.Thread(target=server.serve_forever,daemon=True).start()
s.Handler.log_message=lambda *args:None
web=s.ThreadingHTTPServer(('127.0.0.1',0),s.Handler)
start(web)
def call(i,path='/state',data=None,admin=False):
    url=f'http://127.0.0.1:{web.server_port}{path}?key={s.KEY}'
    headers={'X-DST-Atlas-Viewer':str(i).zfill(17),'X-DST-Atlas-User':'user-'+str(i).zfill(64),'X-DST-Atlas-Timing':'local' if admin else 'remote','Content-Type':'application/json'}
    with urllib.request.urlopen(urllib.request.Request(url,None if data is None else json.dumps(data).encode(),headers),timeout=4) as r:return json.load(r)
reads={}
errors=[]
def add(name,folder,part):
    start(obs.Server('/map-control/game-'+part+'.sock',obs.Handler))
    cmd=folder/'sample.cmd';out=folder/'sample.txt'
    cmd.write_text('head -c 131072 /dev/zero | base64')
    reads[name]=[]
    def sample():
        r=s.atlas_process.run(['pwsh','-NoProfile','-File',str(folder/'remote.ps1'),'-CommandFile',str(cmd),'-OutputFile',str(out)],timeout=10,capture_output=True,text=True)
        if r.returncode or out.stat().st_size<131072:
            errors.append(r.stderr[:200]);return
        reads[name].append(time.monotonic())
    threading.Thread(target=s.collection_worker,args=(name,sample),daemon=True).start()
add('positions',root,'8')
add('haggaPositions',root/'hagga','1')
s.polar_ready=lambda:True
s.state['polarNative']={'ready':True}
add('polarPositions',root/'polar','polar')
# Even a slow SQL snapshot must not stall the position lane.
threading.Thread(target=s.collection_worker,args=('db',lambda:time.sleep(2)),daemon=True).start()
# Optional portal path exercises the real proxy, account isolation, player
# address filtering and response compression in the disposable lab.
proxy=None
if os.getenv('BENCH_PORTAL'):
    import subprocess
    (service.DATA/'docker-ready.json').write_text(json.dumps({'url':f'http://127.0.0.1:{web.server_port}/?key={s.KEY}'}))
    proxy=subprocess.Popen(['pwsh','-NoProfile','-File','tools/atlas/bench_proxy.ps1'],
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
    def player(index):
        proxy.stdin.write(str(index)+'\n');proxy.stdin.flush()
        result=proxy.stdout.readline().strip()
        assert result=='OK',result[:100]
    player(0)
    with s.control:s.viewers.clear();s.control.notify_all()
    time.sleep(2)
def cpu():
    if proxy:
        return int(dict(line.split() for line in Path('/sys/fs/cgroup/cpu.stat').read_text().splitlines())['usage_usec'])/1e6
    import resource
    return sum(sum(resource.getrusage(target)[:2]) for target in (resource.RUSAGE_SELF,resource.RUSAGE_CHILDREN))
def run(count,duration):
    for r in reads.values():r.clear()
    a=cpu();t=time.monotonic();tick=t
    while time.monotonic()-t<duration-.05:
        for i in range(count):
            if proxy:player(i)
            else:assert call(i)['refreshSeconds']==1
        tick+=1;time.sleep(max(0,tick-time.monotonic()))
    used=(cpu()-a)/(time.monotonic()-t)*100
    print(count,round(used,2),'% core',round(used/(os.cpu_count() or 1),3),'% host',[(k,len(r),round(statistics.mean(b-a for a,b in zip(r,r[1:])),3) if len(r)>1 else None) for k,r in reads.items()],flush=True)
    assert not errors,errors[:1]
    if not count or s.state.get('mapsDisabled'): assert not any(reads.values())
    elif 'mapsDisabled' in s.state:
        for r in reads.values():
            assert len(r)>=duration-1 and .9<statistics.mean(b-a for a,b in zip(r,r[1:]))<1.1
    if proxy:
        with s.control:s.viewers.clear();s.control.notify_all()
    else:
        for i in range(count):call(i,'/viewer',{'active':False})
    time.sleep(1.5)
for n in (0,1,5):run(n,4 if not n else int(os.environ.get('SECONDS_PER_CASE','15')))
if 'mapsDisabled' in s.state:
    call(0,'/live/stop',{'mapsDisabled':True},True)
    assert call(1)['mapsDisabled']
    for path,body in [('/live/start',{}),('/live/stop',{'mapsDisabled':False}),('/refresh',{})]:
        try:call(1,path,body)
        except urllib.error.HTTPError as e:assert e.code in (403,409)
        else:raise AssertionError(path)
    run(5,4)
    assert not any(reads.values())
    call(0,'/live/start',{'mapsDisabled':False},True)
    assert call(1)['live']
s.stop.set()
web.shutdown()

if proxy:proxy.stdin.close();proxy.wait(timeout=5)
