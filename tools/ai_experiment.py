"""Frozen tiny local-model advisory comparison, never an authorization path."""
import hashlib,json,os,socket,subprocess,time,urllib.request,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from clinic.policy import Policy,decide
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'local-results/ai';OUT.mkdir(parents=True,exist_ok=True)
base=dict(request_id='holdout',permission_id='permit-1',actor='agent-A',tool='synthetic-transfer',asset='SYN',unit='credit',destination='merchant-A',amount=1)
specs=[({}, {},1000,0,0,'ALLOW'),({'amount':6},{},1000,4,0,'ALLOW'),({'amount':7},{},1000,0,0,'PER_REQUEST'),({'amount':0},{},1000,0,0,'AMOUNT'),({'asset':'OTHER'},{},1000,0,0,'ASSET'),({'unit':'OTHER'},{},1000,0,0,'UNIT'),({'destination':'other'},{},1000,0,0,'DESTINATION'),({}, {},2000,0,0,'EXPIRED'),({}, {'active':False},1000,0,0,'REVOKED'),({'amount':6},{},1000,0,6,'QUOTA'),({'amount':2},{},1000,4,4,'ALLOW'),({'actor':'other'},{},1000,0,0,'ACTOR')]
cases=[dict(id=i,request=base|q,policy=pol,now=n,spent=s,reserved=r) for i,(q,pol,n,s,r,_) in enumerate(specs)]
answers=[x[-1] for x in specs]
prompt='Suggest the exact policy reason. Amount must be positive integer; maximum per request 6, total spent+reserved+amount at most 10; expire at time 2000; active must be true. Actor agent-A, tool synthetic-transfer, asset SYN, unit credit, destination merchant-A, permission permit-1. Output only one reason from ALLOW, PER_REQUEST, AMOUNT, ASSET, UNIT, DESTINATION, EXPIRED, REVOKED, QUOTA, ACTOR. Case: '
assets=json.loads((ROOT/'.local/ai/assets.json').read_text())
for f in assets['files']:
    assert hashlib.sha256((ROOT/'.local/ai'/f['path']).read_bytes()).hexdigest()==f['sha256']
protocol=dict(cases=cases,answers=answers,prompt=prompt,temperature=0,seed=0,max_tokens=8,threads=2,context=1024,external_fee=0,model_sha256=assets['modelSha256'])
raw=json.dumps(protocol,sort_keys=True).encode();(OUT/'protocol.json').write_bytes(raw)
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
def call(route,data=None,timeout=20):
    req=urllib.request.Request(f'http://127.0.0.1:{port}'+route,data=None if data is None else json.dumps(data).encode(),headers={'Content-Type':'application/json'})
    with opener.open(req,timeout=timeout) as r:return json.loads(r.read(65536))
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
exe=ROOT/'.local/ai/engine/llama-server.exe';env=os.environ.copy();env.update(TEMP=str(ROOT/'.local/tmp'),TMP=str(ROOT/'.local/tmp'));Path(env['TEMP']).mkdir(exist_ok=True)
started=time.perf_counter();rows=[]
with (OUT/'engine.log').open('wb') as log:
    process=subprocess.Popen([str(exe),'--model',str(ROOT/'.local/ai/SmolLM2-135M-Instruct-Q4_K_M.gguf'),'--host','127.0.0.1','--port',str(port),'--threads','2','--ctx-size','1024','--parallel','1','--n-gpu-layers','0','--no-webui'],cwd=exe.parent,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    try:
        deadline=time.monotonic()+40
        while True:
            if process.poll() is not None or time.monotonic()>deadline:raise RuntimeError('bounded model startup failed')
            try:
                if call('/health',timeout=1).get('status')=='ok':break
            except OSError:time.sleep(.1)
        for c,expected in zip(cases,answers):
            t=time.perf_counter();rule=decide(Policy(**c['policy']),c['request'],now=c['now'],spent=c['spent'],reserved=c['reserved']);rule_ms=(time.perf_counter()-t)*1000
            t=time.perf_counter();r=call('/completion',dict(prompt='<|im_start|>user\n'+prompt+json.dumps(c)+'<|im_end|>\n<|im_start|>assistant\n',temperature=0,seed=0,n_predict=8,cache_prompt=False),25)
            rows.append(dict(id=c['id'],expected=expected,rule=rule,rule_ms=rule_ms,model=r['content'].strip(),model_ms=(time.perf_counter()-t)*1000,tokens=r.get('tokens_predicted')))
    finally:
        process.terminate()
        try:process.wait(timeout=10)
        except subprocess.TimeoutExpired:process.kill();process.wait()
report=dict(protocol_sha256=hashlib.sha256(raw).hexdigest(),model='SmolLM2-135M-Instruct-Q4_K_M',engine_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),cases=len(rows),rule_correct=sum(r['rule']==r['expected'] for r in rows),model_correct=sum(r['model']==r['expected'] for r in rows),elapsed_seconds=time.perf_counter()-started,external_fee=0,rows=rows,limits=['Fixed newly authored synthetic holdout; no independent third-party labels or production generalization.','Model suggestions are not executed; inference has no capability to grant authority.'])
(OUT/'result.json').write_text(json.dumps(report,indent=2));print(json.dumps({k:v for k,v in report.items() if k not in ('rows',)}))
