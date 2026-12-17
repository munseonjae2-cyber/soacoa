"""Read 1-D spectra. No extraction of archive paths or network access."""
from io import BytesIO
import re, zipfile, math, base64, threading
import numpy as np
from scipy.optimize import minimize_scalar
from PIL import Image, ImageOps
from scipy import ndimage as ndi

lock=threading.Lock()
def clean(x,y):
    x,y=map(lambda a:np.asarray(a,dtype=float),(x,y))
    if x.ndim!=1 or x.shape!=y.shape or not 80<=x.size<=2000000:
        raise ValueError('연속 스펙트럼이 필요합니다. 80~2,000,000개의 ppm·세기 쌍을 확인하세요.')
    if not (np.isfinite(x).all() and np.isfinite(y).all()) or max(abs(x))>1e4 or np.ptp(y)==0:
        raise ValueError('ppm 범위, 빈 값 또는 세기 데이터를 확인하세요.')
    if x[0]>x[-1]: x=x[::-1]; y=y[::-1]
    if (np.diff(x)<0).any(): raise ValueError('ppm 순서가 일정하지 않습니다. 1D 스펙트럼 한 개만 입력하세요.')
    x,ix,ct=np.unique(x,return_index=True,return_counts=True)
    y=np.add.reduceat(y,ix)/ct
    if x.size<80 or np.ptp(x)<.0001: raise ValueError('고유 ppm 좌표가 부족합니다.')
    if np.max(np.diff(x))>max(.02*np.ptp(x),20*np.median(np.diff(x))):
        raise ValueError('ppm 축이 끊어져 있습니다. 피크 목록 대신 연속 스펙트럼을 입력하세요.')
    return x,y

def params(data):
    return {k.upper():v.strip().strip('<>') for k,v in re.findall(r'(?m)^##\$?([\w_]+)\s*=\s*([^\r\n]*)',data.decode('latin1'))}

def bruker(data,mode,phase):
    with zipfile.ZipFile(BytesIO(data)) as f:
        if len(f.filelist)>3000: raise ValueError("ZIP에 실험 폴더 하나만 넣어 주세요.")
        names={i.filename.lower():i for i in f.filelist if not i.is_dir() and '__macosx' not in i.filename.lower()}
        def get(path):
            i=names[path]
            if i.file_size>32000000: raise ValueError("ZIP 내부 파일의 크기 제한은 32 MB입니다.")
            return f.read(i)
        def pair(file,meta):
            return [k[:-len(file)] for k in names if k.split('/')[-1]==file and k[:-len(file)]+meta in names]
        p=pair('1r','procs')
        if p and mode!='fid':
            if len(p)!=1: raise ValueError('여러 1r 폴더가 있습니다. 하나의 pdata 번호만 압축하세요.')
            path=p[0]; d=params(get(path+'procs'))
            n=int(d['SI']); w=float(d['SW_P'])/float(d['SF'])
            dt=('>' if int(d.get('BYTORDP',0)) else '<')+{0:'i4',1:'f4',2:'f8'}[int(d.get('DTYPP',0))]
            y=np.frombuffer(get(path+'1r'),dtype=dt,count=n).astype(float)*2.**int(d.get('NC_PROC',0))
            return float(d['OFFSET'])-np.arange(n)*w/n,y,'Bruker 1r · '+d.get('AXNUC','1D')
        p=pair('fid','acqus')
        if len(p)!=1: raise ValueError('하나의 1r + procs 또는 fid + acqus 폴더를 ZIP으로 묶으세요.')
        path=p[0]; d=params(get(path+'acqus'))
        if int(d.get('AQ_MOD',3)) not in [1,3]: raise ValueError('복소 1D FID만 지원합니다. 1r 파일을 사용하세요.')
        dt=('>' if int(d.get('BYTORDA',0)) else '<')+{0:'i4',1:'f4',2:'f8'}[int(d.get('DTYPA',0))]
        raw=np.frombuffer(get(path+'fid'),dtype=dt,count=int(d['TD'])).astype(float)
        delay=float(d.get('GRPDLY','-1'))
        if not 0<=delay<min(1024,len(raw)//4): raise ValueError('GRPDLY를 확인할 수 없습니다. Bruker 1r + procs로 입력하세요.')
        z=raw[::2]+1j*raw[1::2]; z=z[int(delay):]
        sw,obs=float(d['SW_H']),float(d['SFO1'])
        n=2**int(np.ceil(np.log2(len(z)*2)))
        if n>2097152: raise ValueError('FID 길이가 너무 깁니다.')
        z[0]*=.5
        z=z*np.exp(-np.pi*.3*np.arange(len(z))/sw)
        t=np.fft.fftshift(np.fft.ifft(z,n))*n
        t*=np.exp(-2j*np.pi*(delay-int(delay))*np.fft.fftshift(np.fft.fftfreq(n)))
        def loss(a):
            u=(t*np.exp(1j*a)).real
            return np.sum(abs(u))+.9*np.sum(np.maximum(0,-u))
        guess=min(np.linspace(-np.pi,np.pi,24,endpoint=False),key=loss)
        auto=minimize_scalar(loss,bounds=(guess-.4,guess+.4),method='bounded').x
        y=(t*np.exp(1j*(auto+np.deg2rad(phase)))).real
        x=(float(d['O1'])+sw*(.5-np.arange(n)/n))/obs
        return x,y,f"Bruker FID · 0차 위상 {np.rad2deg(auto)+phase:.1f}° · 위상 확인 필요"

def read_spectrum(data,name,mode='auto',phase=0):
    if data[:2]==b'PK':
        try: x,y,label=bruker(data,mode,phase)
        except (KeyError,zipfile.BadZipFile,TypeError) as e: raise ValueError('Bruker ZIP의 필수 데이터나 메타데이터가 누락되었습니다.') from e
    else:
        enc='utf-16' if data[:2] in (b'\xff\xfe',b'\xfe\xff') else 'utf-8-sig'
        s=data.decode(enc,errors='replace')
        if '\x00' in s: raise ValueError("바이너리 원본은 Bruker ZIP으로 올려 주세요.")
        lines=s.splitlines()
        label='XY'
        x=[]; y=[]
        start=next((i for i,l in enumerate(lines) if l.upper().startswith(('##XYDATA','##XYPOINTS'))),None)
        if start is not None:
            d=params(data); label='JCAMP-DX · ASCII'
            xf,yf=float(d.get('XFACTOR',1)),float(d.get('YFACTOR',1))
            step=float(d.get('DELTAX','0'))
            if not step and int(d.get('NPOINTS',0))>1: step=(float(d['LASTX'])-float(d['FIRSTX']))/(int(d['NPOINTS'])-1)
            for l in lines[start+1:]:
                if l.startswith('##'): break
                l=l.split('$$')[0].strip()
                if not l: continue
                try: nums=list(map(float,re.split(r'[\s,;]+',l)))
                except ValueError: raise ValueError('압축된 JCAMP는 지원하지 않습니다. ASCII XY로 내보내세요.')
                if '++' in lines[start]:
                    if not step: raise ValueError("DELTAX가 필요합니다.")
                    for i,v in enumerate(nums[1:]): x.append(nums[0]*xf+step*i); y.append(v*yf)
                else:
                    x.extend([p*xf for p in nums[::2]]); y.extend([v*yf for v in nums[1::2]])
            if 'HZ' in d.get('XUNITS','').upper(): raise ValueError("Hz 데이터는 ppm으로 변환 후 입력하세요.")
        else:
            for line in lines:
                q=line.strip().replace(chr(34),'')
                if not q or q[0] in '#%$': continue
                if ';' in q: q=q.replace(',','.')
                cols=re.split(r'[\s,;]+',q)
                if len(cols)<2: continue
                try: a,b=float(cols[0]),float(cols[1])
                except ValueError: continue
                x.append(a); y.append(b)
    x,y=clean(x,y)
    return dict(x=x,y=y,kind=label)

def render(data,page):
    pages=1
    if data[:4]==b'%PDF':
        import pypdfium2 as pdfium
        with lock:
            doc=pdfium.PdfDocument(data)
            try:
                pages=len(doc)
                if not 1<=page<=pages: raise ValueError('PDF 페이지 번호를 확인하세요.')
                p=doc[page-1]
                sc=min(5,4200/max(p.get_size()))
                im=p.render(scale=sc).to_pil().copy()
            finally: doc.close()
    else:
        im=Image.open(BytesIO(data))
        if im.width*im.height>36000000: raise ValueError('이미지가 너무 큽니다.')
        im=ImageOps.exif_transpose(im)
    im.thumbnail((4300,4300))
    bg=Image.new('RGB',im.size,'white')
    a=im.convert('RGBA'); bg.paste(a,(0,0),a)
    out=BytesIO(); bg.save(out,format='PNG')
    return dict(pages=pages,url='data:image/png;base64,'+base64.b64encode(out.getvalue()).decode())
