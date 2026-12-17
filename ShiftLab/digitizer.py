"""Local-only PDF and image reader. All geometry uses the visible page, origin top left."""
import base64
import math
import secrets
import threading
from collections import OrderedDict
from contextlib import contextmanager
from io import BytesIO
import numpy as np
from PIL import Image, ImageOps

# PDFium is not thread-safe, even for separate documents.
_lock = threading.Lock()
_assets = OrderedDict()
# At most one graph in memory, at one byte per pixel. Never store an unmasked trace.
_gray = {}
_MAX_INPUT = 32_000_000
_MAX_SIDE = 65536
_MAX_PIXELS = 112_000_000
_MAX_TILE = 4_000_000

def _rect(values):
    if len(values) != 4:
        raise ValueError("사각형 좌표를 확인하세요.")
    x0,y0,x1,y1 = map(float, values)
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise ValueError("페이지 안에서 영역을 선택하세요.")
    return x0,y0,x1,y1

def _white(im):
    if im.mode == 'RGB':
        return im
    if 'A' not in im.getbands() and 'transparency' not in im.info:
        return im.convert('RGB')
    rgba = im.convert('RGBA')
    bg = Image.new('RGB', im.size, 'white')
    bg.paste(rgba, mask=rgba.getchannel('A'))
    return bg

@contextmanager
def _page(data, number):
    if b'%PDF-' in data[:512] and not data.startswith((b'\x89PNG',b'\xff\xd8')):
        import pypdfium2 as pdf
        try:
            doc = pdf.PdfDocument(data)
        except pdf.PdfiumError as err:
            raise ValueError("PDF를 열 수 없습니다. 잠금과 파일 손상을 확인하세요.") from err
        try:
            n = len(doc)
            if not 1 <= number <= n:
                raise ValueError("PDF 페이지 번호를 확인하세요.")
            page = doc[number-1]
            w,h = page.get_size()
            if not (0 < w <= 1e6 and 0 < h <= 1e6 and max(w/h,h/w) < 500):
                raise ValueError("지원하지 않는 PDF 페이지 크기입니다.")
            yield page, True, w, h, n
        finally:
            doc.close()
    else:
        if number != 1:
            raise ValueError("이미지는 첫 페이지만 사용할 수 있습니다.")
        with Image.open(BytesIO(data)) as im:
            if im.width*im.height > 36_000_000 or max(im.size)>_MAX_SIDE:
                raise ValueError("이미지 크기는 3,600만 화소 이하로 줄여 주세요.")
            img = _white(ImageOps.exif_transpose(im))
            yield img, False, img.width, img.height, 1

def _tile(src, scale, width, height, box):
    if not scale:
        return src.crop(box)
    x0,y0,x1,y1 = box
    # PDFium rounds each crop outward. Bias by a fraction of a pixel for exact shared edges.
    crop = tuple(max(0,v-.25)/scale for v in (x0,height-y1,width-x1,y0))
    bitmap = src.render(scale=scale,crop=crop,rev_byteorder=True)
    try:
        return bitmap.to_pil().copy()
    finally:
        bitmap.close()

def _preview(info,p):
    src,is_pdf,w,h,pages = info
    a,b,c,d = _rect(p.get('box',[0,0,1,1]))
    side = min(4096,max(400,int(p.get('pixels',2880))))
    target = min(side/max(w*(c-a),h*(d-b)), (_MAX_SIDE-1)/max(w,h))
    if is_pdf:
        scale = target
        width,height = math.ceil(w*scale),math.ceil(h*scale)
    else:
        scale = None
        width,height = w,h
    box = (math.floor(a*width),math.floor(b*height),math.ceil(c*width),math.ceil(d*height))
    im = _tile(src,scale,width,height,box)
    if not is_pdf:
        im.thumbnail((side,side),Image.Resampling.LANCZOS)
    buf = BytesIO()
    im.save(buf,format='PNG',compress_level=2)
    return dict(pages=pages,pdf=is_pdf,width=w,height=h,pixels=list(im.size),
                box=[box[0]/width,box[1]/height,box[2]/width,box[3]/height],
                url='data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode('ascii'))

def _luminance(strip,gray_only):
    """Optional neutral-ink filter for a black trace with a coloured integral."""
    light=np.asarray(strip.convert('L'))
    if not gray_only:
        return light
    pixels=np.asarray(strip.convert('RGB'))
    r,g,b=pixels[...,0],pixels[...,1],pixels[...,2]
    spread=np.maximum(np.maximum(r,g),b)-np.minimum(np.minimum(r,g),b)
    return np.where(spread<=28,light,np.uint8(255))


def _first_band(dark, yt, yb, edge, done, missing):
    """Find the uppermost pixel of the lowest connected vertical ink run.

    Read strips bottom to top. An open run at the top of one strip continues
    on the next. A single background pixel closes it, even on a strip seam.
    """
    active=np.flatnonzero(~done)
    if not len(active):
        return
    # Each row of scan is a column in the PDF, nearest the baseline first.
    scan=np.ascontiguousarray(dark[::-1,active].T)
    open_run=edge[active]!=missing
    hit=open_run | scan.any(axis=1)
    if not hit.any():
        return
    start=scan.argmax(axis=1)
    start[open_run]=0
    # Background before the first stroke is the gap from zero to the trace.
    white=(~scan) & (np.arange(yb-yt)[None,:] >= start[:,None])
    stop=white.argmax(axis=1)
    closed=white.any(axis=1)
    # When the next strip starts on white, stop == 0 and yb is the
    # previous strip's first row. No background pixel contributes height.
    edge[active[hit]]=np.where(closed, yb-stop, yt)[hit]
    done[active[hit & closed]]=True


def _trace(info,p):
    src,is_pdf,w,h,_ = info
    pts = np.asarray(p['pts'],dtype=float)
    if pts.shape!=(3,2) or not np.isfinite(pts).all() or np.any((pts<0)|(pts>1)):
        raise ValueError("기준점 3개를 선택하세요.")
    (l,a),(r,b),(_,top) = pts
    th = int(p.get('threshold',155))
    goal = int(p.get('resolution',8192))
    rects = p.get('masks',[])
    method = p.get('traceMode','baseline')
    gray_only = p.get('grayOnly',False)
    if method not in ('baseline','top') or not isinstance(gray_only,bool):
        raise ValueError("추출 방식이나 색상 설정을 확인하세요.")
    if not (20 <= th <= 250 and goal in (4096,8192,16384) and len(rects)<=200):
        raise ValueError("명도, 해상도 또는 가림 영역 수를 확인하세요.")
    if r-l < .002 or min(a,b)-top < .001:
        raise ValueError("왼쪽 기준선, 오른쪽 기준선, 피크 상단 순서로 지정하세요.")
    if is_pdf:
        sx,sy = w*(r-l),h*(max(a,b)-top)
        # Only rasterize the graph, in strips. Display zoom never affects analysis.
        scale = min(goal/sx, (_MAX_SIDE-1)/max(w,h), math.sqrt(_MAX_PIXELS/(sx*sy)))
        W,H = math.ceil(w*scale), math.ceil(h*scale)
    else:
        scale,W,H = None,w,h
    left = max(0,round(l*W))
    right = min(W-1,round(r*W))
    y0 = int(top*H)
    y1 = min(H,math.floor(max(a,b)*H)+1) if method=="baseline" else min(H,math.ceil(max(a,b)*H))
    if is_pdf and right-left+1 > goal:
        left += (right-left+1-goal)//2
        right = left+goal-1
    n = right-left+1
    if n<80 or (min(a,b)-top)*H < 5:
        raise ValueError("분석 구간이 너무 작습니다. 영역을 넓히거나 해상도를 높이세요.")
    # Round each mask outwards. Never blank an entire ppm column just for a label.
    boxes=[]
    for rec in rects:
        x,y,u,v=_rect(rec)
        boxes.append((math.floor(x*W),math.floor(y*H),math.ceil(u*W),math.ceil(v*H)))
    base = np.linspace(a*H,b*H,n)
    first = np.full(n,H,dtype=np.int32)
    done = np.zeros(n,dtype=bool)
    bottom = np.minimum(np.floor(base).astype(np.int32),H-1)
    step = max(1, _MAX_TILE//n)
    # Moving masks or changing the threshold reuses only the original luminance.
    cache_key=(p.get('asset'),p.get('page',1),W,H,left,y0,right,y1,gray_only)
    if _gray.get('key') != cache_key:
        _gray.clear()
    strips = _gray.get('strips',{})
    if cache_key[0]:
        _gray.update(key=cache_key,strips=strips)
    covered = np.zeros(n,dtype=bool)
    tiles=range(y0,y1,step)
    for yt in (reversed(tiles) if method=="baseline" else tiles):
        yb = min(y1,yt+step)
        if yt not in strips:
            strip = _tile(src,scale,W,H,(left,yt,right+1,yb))
            strips[yt] = _luminance(strip,gray_only)
        dark = strips[yt] < th
        # Tilted axes have a different bottom row in every column.
        dark &= np.arange(yt,yb)[:,None] <= bottom[None,:]
        for x,y,u,v in boxes:
            i,j = max(0,x-left),min(n,u-left)
            s,t = max(0,y-yt),min(yb-yt,v-yt)
            if i<j and s<t:
                covered[i:j] |= dark[s:t,i:j].any(axis=0)
                dark[s:t,i:j] = False
        if method=='baseline':
            _first_band(dark,yt,yb,first,done,H)
            if done.all():
                break
        else:
            use = (first==H)&dark.any(axis=0)
            first[use] = yt+np.argmax(dark,axis=0)[use]
            if (first!=H).all():
                break
    # Missing samples stay on the baseline. Do not fabricate a peak across a mask.
    values = np.maximum(0,base-first-.5)
    if values.max()<1 or np.ptp(values)<1:
        raise ValueError("피크를 찾지 못했습니다. 기준점을 스펙트럼의 평평한 선에 놓고 명도·색상·가림 설정을 확인하세요.")
    return dict(y=values.tolist(),height=H,points=n,traceMode=method,grayOnly=gray_only,
                emptyMasked=int(np.count_nonzero(covered & (first==H))),
                limited=bool(is_pdf and n<goal*.99))

def handle(action,p):
    # A scan handle is random, local to this process and released when the editor closes.
    key = str(p.get('asset',''))
    with _lock:
        if action=='scan-close':
            _assets.pop(key,None)
            if _gray and _gray["key"][0]==key:
                _gray.clear()
            return {}
        if key:
            data=_assets.get(key)
            if data is None:
                raise ValueError("파일을 다시 열어 주세요.")
            _assets.move_to_end(key)
        else:
            data=base64.b64decode(p['data'],validate=True)
            if not 0<len(data)<=_MAX_INPUT:
                raise ValueError("파일당 최대 32 MB입니다.")
        with _page(data,int(p.get('page',1))) as info:
            result = _trace(info,p) if action=='scan-trace' else _preview(info,p)
        if action=='scan-open':
            key=secrets.token_urlsafe(24)
            _assets[key]=data
            while len(_assets)>4:
                evicted,_=_assets.popitem(last=False)
                if _gray and _gray["key"][0]==evicted:
                    _gray.clear()
            result['asset']=key
        return result
