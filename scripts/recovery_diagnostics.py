"""Bounded independent runtime probes; does not overwrite M1 evidence."""
import json
import subprocess
import sys
import time
from pathlib import Path

out = Path('reports/M1_1')
out.mkdir(parents=True, exist_ok=True)
probes = {
 'filesystem': "from pathlib import Path; import tempfile; p=Path(tempfile.mkdtemp())/'probe.json'; p.write_text('hello',encoding='utf-8'); assert p.read_text()=='hello'; p.unlink(); p.parent.rmdir(); print('OK')",
 'sqlite': "import sqlite3,tempfile,pathlib; d=tempfile.TemporaryDirectory(); p=pathlib.Path(d.name)/'x.db'; c=sqlite3.connect(p); c.execute('create table x(a)'); c.commit(); c.close(); d.cleanup(); print('OK')",
 'socketpair': "import socket; a,b=socket.socketpair(); a.close(); b.close(); print('OK')",
 'asyncio': "import asyncio; asyncio.run(asyncio.sleep(0)); print('OK')",
 'api_test': "import pytest; raise SystemExit(pytest.main(['-q','tests/test_foundation.py::test_api_fixture_and_routes']))",
}
results = {}
for name, code in probes.items():
    start=time.monotonic()
    try:
        run=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,timeout=8)
        results[name]={'exit_code':run.returncode,'stdout':run.stdout,'stderr':run.stderr,'elapsed_seconds':round(time.monotonic()-start,3)}
    except subprocess.TimeoutExpired as exc:
        results[name]={'status':'TIMEOUT','elapsed_seconds':round(time.monotonic()-start,3),'stdout':str(exc.stdout or ''),'stderr':str(exc.stderr or '')}
(out/'environment_diagnostics.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')
print(json.dumps(results,indent=2))
