"""Explicit integrated synthetic session CLI; no network or wallet support."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from clinic.integrated import Integrated,BudgetError
p=argparse.ArgumentParser();p.add_argument('command',choices=['create','run','prepare','cancel','recover','refund']);p.add_argument('root',type=Path);p.add_argument('arguments',nargs='*');a=p.parse_args()
try:
    if a.command=='create':Integrated.create(a.root);result={'status':'CREATED','profile':'g3-lab-consumer/1.0'}
    else:
        x=Integrated(a.root)
        if a.command in ('run','prepare'):
            e=json.loads(Path(a.arguments[0]).read_bytes());result=x.run(e['request'],e['proof'],now=e.get('now',1000),reserve_only=a.command=='prepare')
        elif a.command=='cancel':result=x.cancel(a.arguments[0])
        elif a.command=='recover':result=x.recover(a.arguments[0])
        else:result=x.refund(a.arguments[0],a.arguments[1],int(a.arguments[2]))
    print(json.dumps(result));raise SystemExit(0)
except (ValueError,OSError,KeyError,IndexError,BudgetError) as ex:
    print(json.dumps({'status':getattr(ex,'status','INVALID'),'error':str(ex)}),file=sys.stderr);raise SystemExit(2)
