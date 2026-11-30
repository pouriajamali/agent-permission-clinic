import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from clinic.integrated import Integrated
x=json.loads(Path(sys.argv[2]).read_text())
obj=Integrated(sys.argv[1])
if len(sys.argv)>3 and sys.argv[3]=='refund-observed':obj.refund(x['request']['request_id'],'crashRefund',x['request']['amount'],crash_at='refund-observed')
y=obj.run(x['request'],x['proof'],crash_at=sys.argv[3] if len(sys.argv)>3 else None)
print(json.dumps(dict(decision=y['decision'],downstream_calls=y['downstream_calls'])))
