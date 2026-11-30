"""Check supplied offline runtime files against the accepted consumer pins."""
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
rows=json.loads((ROOT/'vendor/runtime-lock.json').read_bytes())['files']+json.loads((ROOT/'vendor/pins.json').read_bytes())
for row in rows:
    path=(ROOT/row['path']).resolve()
    if not path.is_relative_to(ROOT) or hashlib.sha256(path.read_bytes()).hexdigest()!=row['sha256']:raise ValueError('dependency mismatch: '+row['path'])
print(json.dumps(dict(checked=len(rows),mismatches=0)))
