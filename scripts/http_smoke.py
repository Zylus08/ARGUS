"""Run an isolated localhost HTTP smoke test; no broker credentials or network calls."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def main():
    with tempfile.TemporaryDirectory(prefix='argus-http-') as temp:
        sock=socket.socket()
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
        sock.close()
        env=os.environ.copy()
        env['ARGUS_DB_PATH']=str(Path(temp)/'test.sqlite')
        env['PYTHONPATH']=str(Path('src').resolve())
        flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
        proc=subprocess.Popen([sys.executable,'-m','uvicorn','argus.api:app','--host','127.0.0.1','--port',str(port)],
                              env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
        base=f'http://127.0.0.1:{port}'
        try:
            for _ in range(100):
                try:
                    with urlopen(base+'/health',timeout=1) as response:
                        health=json.load(response)
                    break
                except (URLError,TimeoutError):
                    if proc.poll() is not None: raise RuntimeError('local server exited during startup')
                    time.sleep(.1)
            else: raise RuntimeError('local server did not start within 10 seconds')
            assert health['status']=='ok' and health['data_mode']=='UNAVAILABLE'
            with urlopen(base+'/app/',timeout=3) as response:
                assert b'ARGUS' in response.read()
            request=Request(base+'/api/v1/watchlists/Smoke',data=b'{"instruments":["SYN-A"]}',
                            headers={'Content-Type':'application/json','Origin':base},method='PUT')
            with urlopen(request,timeout=3) as response: assert json.load(response)['instruments']==['SYN-A']
            with urlopen(base+'/api/v1/watchlists',timeout=3) as response: assert json.load(response)['total']==1
            bad=Request(base+'/api/v1/watchlists',headers={'Host':'attacker.example'})
            try: urlopen(bad,timeout=3); raise AssertionError('host guard failed')
            except HTTPError as error: assert error.code==403
            print(json.dumps({'status':'PASS','host':'127.0.0.1','health':'PASS','static_frontend':'PASS',
                              'watchlist_put_get':'PASS','host_guard':'PASS','data_mode':health['data_mode'],
                              'limitations':['no browser rendering','no provider credentials or live data']}))
        finally:
            proc.terminate()
            try: proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill(); proc.wait()


if __name__=='__main__': main()
