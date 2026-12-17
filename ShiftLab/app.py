"""Launch a local-only browser application. Run: python app.py"""
import os
for k in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS'):
    os.environ[k]='1'
import argparse, base64, json, secrets, threading, webbrowser, sys, traceback
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import numpy as np
import engine,formats,digitizer
ROOT=Path(__file__).resolve().parent
TOKEN=secrets.token_urlsafe(24)
def serial(o):
    if isinstance(o,np.ndarray): return o.tolist()
    if isinstance(o,np.generic): return o.item()
    raise TypeError(str(type(o)))

def operation(path,p):
    if path=='example':
        prefix='overlap_' if p.get('overlap') else ''
        return [formats.read_spectrum((ROOT/'examples'/f'{prefix}{s}.csv').read_bytes(),s) for s in ('before','after')]
    if path=='analyze':
        args=[formats.clean(p[k]['x'],p[k]['y']) for k in ['before','after']]
        cfg=dict(p.get('config',{}))
        cfg['image']=bool(p.get('image') or any(p[k].get('image') for k in ('before','after')))
        return engine.analyze(*args,cfg)
    if path in ('render','scan-open','scan-trace','scan-close'):
        return digitizer.handle(path,p)
    if path=='read':
        data=base64.b64decode(p['data'],validate=True)
        return formats.read_spectrum(data,p['name'],p.get('mode','auto'),float(p.get('phase',0)))
    raise ValueError("지원하지 않는 요청")
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def send(self,status,b,mime='application/json; charset=utf-8'):
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; frame-ancestors 'none'; base-uri 'none'")
        self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.headers.get('Host')!=self.server.authority or self.path not in ('/','/digitizer.js','/digitizer.css'):
            self.send(404,b'{}'); return
        if self.path!='/':
            mime='text/javascript' if self.path.endswith('.js') else 'text/css'
            self.send(200,(ROOT/self.path[1:]).read_bytes(),mime+'; charset=utf-8');return
        s=(ROOT/'index.html').read_text('utf-8').replace('__SESSION__',TOKEN)
        self.send(200,s.encode(),'text/html; charset=utf-8')
    def do_POST(self):
        if self.headers.get('Host')!=self.server.authority or self.headers.get('X-Local-Key')!=TOKEN:
            self.send(403,b'{}');return
        try:
            size=int(self.headers.get('Content-Length',0))
            if not 0<size<115000000: raise ValueError('입력 파일이 너무 큽니다.')
            q=json.loads(self.rfile.read(size))
            r=operation(self.path.strip('/'),q)
            b=json.dumps(r,default=serial,allow_nan=False,separators=(',',':')).encode()
        except Exception as e:
            traceback.print_exc()
            msg=str(e) if isinstance(e,ValueError) else '파일 형식, 페이지 또는 입력 조건을 확인하세요. 자세한 내용은 실행 창에 표시됩니다.'
            self.send(400,json.dumps({'error':msg}).encode());return
        self.send(200,b)

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--port',type=int,default=0);ap.add_argument('--no-open',action='store_true')
    opts=ap.parse_args()
    srv=ThreadingHTTPServer(('127.0.0.1',opts.port),Handler)
    srv.authority=f'127.0.0.1:{srv.server_port}';url='http://'+srv.authority+'/'
    print('ShiftLab 1.3  |  Stop: Ctrl+C\n'+url,flush=True)
    if not opts.no_open: threading.Timer(.4,webbrowser.open,args=(url,)).start()
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
    finally: srv.server_close()
