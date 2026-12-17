"""ShiftLab. Pairwise 1D mixture comparison, no library or structure labels."""
from dataclasses import dataclass
import overlap
from collections import Counter
from itertools import combinations
import re, math
import numpy as np
from scipy import ndimage as ndi
from scipy.signal import find_peaks, peak_widths
from scipy.optimize import least_squares, linear_sum_assignment

def windows(s):
    if not str(s).strip(): return []
    out=[]
    for part in re.split('[,;\n]',str(s).strip()):
        vals=re.split('[:~]',part.strip())
        if len(vals)!=2: raise ValueError("구간은 4.6:4.9, 7.2:7.3 형식으로 입력하세요.")
        lo,hi=sorted(map(float,vals))
        if not np.isfinite([lo,hi]).all() or lo==hi: raise ValueError("구간 양 끝을 확인하세요.")
        out.append((lo,hi))
    return out

def mad(a):
    return float(np.median(abs(a-np.median(a)))*1.4826)

def prep(x,y,correct):
    step=np.median(np.diff(x))
    noise=max(mad(np.diff(y))/np.sqrt(2),np.ptp(y)*1.e-7,1.e-13)
    if correct:
        span=max(21,min(len(y)//5,round(0.22/step)))
        # Downsample long traces to avoid a very large running order filter.
        sk=max(1,span//140)
        ym=ndi.percentile_filter(y[::sk],26,size=max(7,span//sk),mode='reflect')
        base=np.interp(x,x[::sk],ndi.gaussian_filter1d(ym,max(1.,span/sk/5)))+0.643*noise
        y=y-base
    else: base=np.zeros_like(y)
    return y,base,noise

@dataclass
class Line:
    pos:float
    h:float
    w:float
    eta:float
    err:float
    a:float # integrated area
    @property
    def atom(self):
        return [float(self.pos),float(self.h),float(self.w),float(self.eta)]

def shape(t,e):
    return e/(1+t*t)+(1-e)*np.exp(-np.log(2)*t*t)

def signal(x,atoms):
    a=np.zeros_like(x,dtype=float)
    for c,h,w,e in atoms:
        a+=h*shape(2*(x-c)/w,e)
    return a

def fitwindow(x,y,seeds,noise,mx,split):
    # Bounded joint pseudo-Voigt fit in sample coordinates. Shared local offset.
    dx=x[1]-x[0]; scale=max(y.max(),noise)
    z=y/scale
    q=np.arange(len(x),dtype=float)
    ln2=np.log(2.)
    def calc(p,jac=False):
        u=p[:-1].reshape((-1,4))
        c,h,w,e=u.T
        t=2*(q[:,None]-c)/w
        L=1/(1+t*t); G=np.exp(-ln2*t*t); V=e*L+(1-e)*G
        if jac:
            g=2*h*t*(e*L*L+(1-e)*ln2*G)/w
            J=np.empty((len(q),len(p)))
            J[:,0:-1:4]=g*2
            J[:,1:-1:4]=V
            J[:,2:-1:4]=g*t
            J[:,3:-1:4]=h*(L-G)
            J[:,-1]=1
            return J
        return (V*h).sum(axis=1)+p[-1]-z
    def fit(ss,initial=None):
        p=[]; lo=[]; hi=[]
        for i,(k,width) in enumerate(ss):
            w=max(1.1,min(width,mx*.94))
            lim=max(1.5,w*.74)
            p.extend([k,max(.00001,z[int(round(k))]),w,.56])
            lo.extend([max(0,k-lim),0,.76,0])
            hi.extend([min(len(x)-1,k+lim),1.6,mx,1])
        b=max(.007,min(.15,noise*5/scale))
        p+=[0.]; lo+=[-b]; hi+=[b]
        if initial is not None:
            p[:len(initial)-1]=initial[:-1]
            p[-1]=initial[-1]
        p=np.clip(p,np.array(lo)+1e-7,np.array(hi)-1e-7)
        sol=least_squares(calc,p,jac=lambda p:calc(p,True),bounds=(lo,hi),
                          max_nfev=42,ftol=2.e-7,xtol=2.e-7,gtol=2.e-7)
        return sol.x,sol.fun
    p,res=fit(seeds)
    # Extra component only for a structured shoulder, never for a mere ratio change.
    if split and len(seeds)<6 and len(x)>18:
        k=int(np.argmin(res)); nearest=min(abs(k-c) for c in p[:-1:4])
        if -res[k]>max(5.5*noise/scale,.024) and 2<k<len(x)-3 and nearest>1.35:
            sw=max(1.4,min(2*nearest,np.median(p[2:-1:4])))
            p2,r2=fit(seeds+[(k,sw)],p)
            if r2@r2<.54*(res@res) and min(np.diff(np.sort(p2[:-1:4])))>1.2:
                p,res=p2,r2
    for c,h,w,e in p[:-1].reshape((-1,4)):
        if h*scale<max(3.5*noise,scale*.001): continue
        rr=res[abs(q-c)<1.6*w]
        err=np.sqrt(np.mean(rr**2))/max(h,.001)
        area=h*scale*w*dx*(e*np.pi/2+(1-e)*np.sqrt(np.pi/ln2)/2)
        yield Line(x[0]+dx*c,h*scale,w*dx,e,err,area)

def lines(x,y,noise,snr,rel):
    step=x[1]-x[0]
    z=ndi.gaussian_filter1d(y,.55)
    thresh=max(noise*snr,z.max()*rel/100,1e-13)
    peaks,prop=find_peaks(z,prominence=thresh*.68,height=thresh,distance=2)
    if not len(peaks): return []
    if len(peaks)>850: raise ValueError("피크가 너무 많습니다. 최소 높이나 S/N을 높여 주세요.")
    widths=peak_widths(z,peaks,rel_height=.5)[0]
    blocks=[]
    for k,w in zip(peaks,widths):
        w=np.clip(w,1.15,max(2,.09/step))
        if blocks and len(blocks[-1])<7 and k-blocks[-1][-1][0]<max(6,3.5*max(blocks[-1][-1][1],w)):
            blocks[-1].append((k,w))
        else: blocks.append([(k,w)])
    out=[]
    for i,ss in enumerate(blocks):
        l,w=ss[0]; r,v=ss[-1]
        start=max(0,l-int(max(6,5*w)))
        stop=min(len(x),r+int(max(7,5*v))+1)
        if i: start=max(start,(blocks[i-1][-1][0]+l)//2+1)
        if i+1<len(blocks): stop=min(stop,(blocks[i+1][0][0]+r)//2+1)
        if stop-start<7: continue
        out.extend(fitwindow(x[start:stop],y[start:stop],[(k-start,w) for k,w in ss],
                             noise,max(3,min(stop-start,.12/step)),True))
    return sorted([l for l in out if l.h>thresh*.72],key=lambda l:l.pos)

def splitgroups(ls,gap):
    gs=[]
    for a in ls:
        if gs and a.pos-gs[-1][-1].pos<=gap and len(gs[-1])<6: gs[-1].append(a)
        else: gs.append([a])
    return gs

def center(ls):
    return sum(l.pos*l.a for l in ls)/sum(l.a for l in ls)

def group_shift(before,after,limit,dx):
    if not before or not after: return 0.
    a=np.array([l.pos for l in before]); b=np.array([l.pos for l in after])
    d=b[None,:]-a[:,None]
    j=np.argmin(abs(d),axis=1)
    z=d[np.arange(len(a)),j]
    z=z[abs(z)<=limit]
    if len(z)<3: return 0.
    # Use only a coherent common offset. Local candidates still use the full search range.
    w=max(.003,3*dx)
    n=(abs(z[:,None]-z[None,:])<w).sum(axis=1)
    if n.max()<max(3,len(z)*.42): return 0.
    return float(np.median(z[abs(z-z[n.argmax()])<w]))

def options(g,post,limit,offset,dx):
    a=np.array([l.pos for l in g])
    cand=[j for j,l in enumerate(post) if a[0]-limit-dx<=l.pos<=a[-1]+limit+dx]
    if len(cand)<len(g): return []
    prearea=np.array([l.a for l in g]); w0=np.array([l.w for l in g])
    ans=[]
    for j in cand:
        dist=post[j].pos-a[0]
        if abs(dist)>limit+dx: continue
        tail=[i for i in cand if i>j and post[i].pos<=a[-1]+dist+max(.004,2*dx)]
        if len(tail)>11: tail=tail[:11]
        for t in combinations(tail,len(g)-1):
            ids=(j,)+t
            hs=[post[k] for k in ids]
            dif=np.array([l.pos for l in hs])-a
            if abs(dif).max()>limit+dx: continue
            jitter=np.ptp(dif)/max(.0015,dx*1.7,.3*np.median(w0))
            if jitter>2.7: continue
            ratio=np.array([l.a for l in hs])/prearea
            width=np.array([l.w for l in hs])/w0
            area=np.median(ratio)
            variation=max(abs(np.log(ratio/area)))
            dw=max(abs(np.log(width)))
            cost=.35*abs(dif.mean()-offset)/limit+.51*dw+.27*jitter+.45*min(2,variation)
            cost+=.15*np.mean([abs(l.eta-h.eta) for l,h in zip(g,hs)])
            ans.append((float(cost),ids,float(area),float(variation),float(dw),float(jitter)))
    return sorted(ans)[:8]

def clusters(values,tol,min_n):
    # 1D mode seeking on log(area ratios); a grouping heuristic, not compound identification.
    free=list(values)
    groups=[]
    while len(free)>=min_n:
        z=np.log([v for _,v in free])
        candidates=[]
        for mid in np.unique(z):
            mask=abs(z-mid)<=tol
            m=np.median(z[mask])
            mask=abs(z-m)<=tol
            candidates.append((mask.sum(),-np.std(z[mask]),mask))
        n,_,mask=max(candidates,key=lambda k:k[:2])
        if n<min_n: break
        ix=[k for k,ok in enumerate(mask) if ok]
        group=[free[k] for k in ix]
        med=float(np.median([v for i,v in group]))
        groups.append((med,[i for i,v in group]))
        free=[t for k,t in enumerate(free) if not mask[k]]
    return sorted(groups)

def analyze(pre,post,cfg=None):
    cfg=cfg or {}
    def num(key,default,low,high):
        v=float(cfg.get(key,default))
        if not np.isfinite(v) or not low<=v<=high: raise ValueError(f"{key} 값 범위 {low} ~ {high}")
        return v
    lim=num("shift",.08,.0005,.6)
    tol=np.log1p(num('tol',13,1,50)/100)
    # Broad tolerance is only for candidate assignment. Independent agreement
    # across separated, well-fitted lines must be tighter to seed a group.
    core=min(tol,np.log1p(.032))
    snr=num('snr',6,2,200)
    rel=num('rel',.35,0,80)
    gap=num('gap',.030,0,.09)
    min_n=int(num("support",2,2,10))
    off=num("offset",0,-5,5)
    ex=windows(cfg.get("exclude",""))
    anchor=windows(cfg.get("anchor",""))
    notes=[]
    before_x,before_y=pre
    after_x,after_y=post
    before_x=before_x+off
    low=max(before_x[0],after_x[0]); high=min(before_x[-1],after_x[-1])
    n=min(131072,int(round((high-low)/min(np.median(np.diff(before_x)),np.median(np.diff(after_x)))))+1)
    if n<80: raise ValueError("두 데이터의 공통 ppm 범위가 너무 좁습니다.")
    x=np.linspace(low,high,n); dx=x[1]-x[0]
    raw=[np.interp(x,xs,ys) for xs,ys in ((before_x,before_y),(after_x,after_y))]
    b,bb,noise_b=prep(x,raw[0],cfg.get("baseline",True))
    a,ba,noise_a=prep(x,raw[1],cfg.get("baseline",True))
    mult=num('gain',1,.0000000001,1e10)
    calibrated=bool(cfg.get("same",False))
    if anchor:
        if len(anchor)>1: raise ValueError('정규화 구간은 하나만 지정하세요.')
        lo,hi=anchor[0]; q=(x>=lo)&(x<=hi)
        if q.sum()<5 or lo<low or hi>high: raise ValueError("세기 기준 구간이 공통 ppm 범위를 벗어나거나 너무 좁습니다.")
        if b[q].sum()<8*noise_b*np.sqrt(q.sum()) or a[q].sum()<8*noise_a*np.sqrt(q.sum()):
            raise ValueError('세기 기준 신호가 부족합니다. 전후 모두 분명한 비반응성 신호를 선택하세요.')
        mult=float(a[q].sum()/b[q].sum()); calibrated=True
        ex+=anchor
    if not calibrated: notes.append("세기 기준 미지정 · 배율은 상대 신호비이며 반응 전환율이 아닙니다.")
    b*=mult; noise_b*=mult
    if any(np.min(s)<-.12*np.max(s) for s in (b,a)): notes.append("큰 음의 신호가 있습니다. 위상과 기준선을 점검하세요.")
    def protected(l):
        return any(lo-l.w<=l.pos<=hi+l.w for lo,hi in ex)
    p=lines(x,b,noise_b,snr,rel)
    h=lines(x,a,noise_a,snr,rel)
    if not p and not h: raise ValueError("검출된 피크가 없습니다. 양의 흡수형 스펙트럼과 검출 기준을 확인하세요.")
    gs=splitgroups(p,gap)
    shift=group_shift(p,h,lim,dx)
    opts=[options(g,h,lim,shift,dx) for g in gs]
    # Unique assignment of leading peaks and rejection of any shared sub-line.
    cost=np.full((len(gs),len(h)+len(gs)),1.19)
    for i,oo in enumerate(opts):
        for c,jj,*_ in oo: cost[i,jj[0]]=min(cost[i,jj[0]],c)
    ii,jj=linear_sum_assignment(cost)
    order=sorted(zip(ii,jj),key=lambda ij:cost[ij]-.12*len(gs[ij[0]]))
    taken=set(); match={}
    for i,j in order:
        if j>=len(h): continue
        for opt in opts[i]:
            if opt[1][0]==j and not taken.intersection(opt[1]) and opt[0]<1.19:
                match[i]=opt; taken.update(opt[1]); break
    seed=[]; rec=[]
    def add(g,hh,status,reason):
        pp=center(g) if g else None
        aa=center(hh) if hh else None
        return dict(pre=pp-off if g else None,post=aa,delta=aa-pp+off if g and hh else None,
                    n=len(g),preArea=sum(l.a for l in g),postArea=sum(l.a for l in hh),
                    model=[l.atom for l in hh],beforeModel=[l.atom for l in g],
                    status=status,reason=reason,group='',ratio=None,scale=0.,enabled=False,
                    blocked=any(protected(l) for l in g+hh))
    for i,g in enumerate(gs):
        if i not in match:
            r=add(g,[],'전만 검출','미매칭 · 이동 범위 밖이거나 반응 후 검출 한계 미만')
            if r['blocked']: r.update(status='보호',reason='제외 또는 세기 기준 구간')
            rec.append(r); continue
        c,ids,ratio,variation,dw,jitter=match[i]
        hh=[h[k] for k in ids]
        r=add(g,hh,'검토','반복되는 면적비 근거 부족')
        r.update(ratio=ratio,cost=c)
        other=[v for v in opts[i] if v[1]!=ids and v[0]<c+.17 and not set(v[1]).intersection(taken-set(ids))]
        close=any(any(abs(h[j].pos-l.pos)<max(1.2*dx,1.28*max(h[j].w,l.w))
                      for j in range(len(h)) if j not in ids) for l in hh)
        near=any(any(abs(h[j].pos-l.pos)<3.5*max(h[j].w,l.w)
                      for j in range(len(h)) if j not in ids) for l in hh)
        if r['blocked']: r.update(status='보호',reason='제외 또는 세기 기준 구간')
        elif other: r.update(reason='대응할 피크가 여럿입니다.')
        elif close: r.update(reason='인접 신호와 강하게 겹쳐 기여분이 불확실합니다.')
        elif max(l.err for l in hh+g)>.115 or min(l.w for l in hh+g)<dx*1.4:
            r.update(reason='피팅 오차 또는 디지털 분해능 한계')
        elif dw>.53 or c>.93 or jitter>1.4: r.update(reason='선폭 또는 분할 간격 변화가 큽니다.')
        elif ratio>=.97 and variation<tol:
            r.update(status='검토',reason='미보정 배율이 1에 가깝거나 증가 · 세기 기준 확인' if not calibrated else '유지 또는 증가한 신호')
        else:
            r.update(eligible=True,near=near)
            if variation<tol and not near and ratio<.97:
                seed.append((i,ratio))
        rec.append(r)
    modes=clusters(seed,core,min_n)
    if not calibrated and any(r.get('ratio') is not None and r['ratio']>=.97 for r in rec):
        notes.append("기본 차감은 배율 0.97 미만을 대상으로 합니다. 농도·증폭 차이가 크면 세기 기준을 설정하세요.")
    # Second pass: isolated anchors can resolve alternative shifted assignments
    # in a partially overlapping window. Use an alternative only when unique.
    for i,r in enumerate(rec):
        if i not in match or r['blocked'] or not modes: continue
        if r.get('eligible') and not r.get('near') and len(opts[i])==1: continue
        g=gs[i]
        taken_else=taken-set(match[i][1])
        supported=[]
        for opt in opts[i]:
            c,jj,ratio,variation,dw,jitter=opt
            if c>.93 or dw>.47 or jitter>1.4 or variation>tol or ratio>=.97 or taken_else.intersection(jj): continue
            cand=[h[j] for j in jj]
            if any(protected(y) for y in cand) or max(y.err for y in cand+g)>.10 or min(y.w for y in cand+g)<dx*1.4: continue
            if any(abs(h[j].pos-z.pos)<max(dx*1.5,1.20*max(z.w,h[j].w)) for j in range(len(h)) if j not in jj for z in cand): continue
            for k,(v,ix) in enumerate(modes):
                diff=abs(np.log(ratio/v))
                if diff<=min(.058,tol):
                    supported.append((opt,k))
        if len(supported)==1:
            opt,k=supported[0]
            c,jj,ratio,variation,dw,jitter=opt
            cand=[h[j] for j in jj]
            if i in modes[k][1] and jj!=match[i][1]: continue
            taken=taken_else.union(jj)
            match[i]=opt
            r.update(add(g,cand,'검토','독립 구간 배율로 대응 후보 재평가'))
            r.update(ratio=ratio,cost=c,eligible=True,near=True)
    
    groups=[dict(name=f'G{k+1}',ratio=v,count=len(m)) for k,(v,m) in enumerate(modes)]
    for i,r in enumerate(rec):
        if not r.get('eligible'): continue
        g=gs[i]; hh=[h[j] for j in match[i][1]]
        local=np.array([l.a/k.a for l,k in zip(hh,g)])
        valid=[]
        for k,(v,idx) in enumerate(modes):
            # At least one independently estimated match. No arbitrary assignment by enlarged area.
            # Never infer the identity of an enlarged singlet just from proximity.
            ok=abs(np.log(local/v))<=tol
            if abs(np.log(np.median(local)/v))>min(.058,tol) and len(local)<3: continue
            if ok.all() or (ok.sum()>=2 and (local>=v*np.exp(-tol)).all()):
                valid.append((k,v,idx,ok))
        if len(valid)!=1:
            r['reason']='여러 그룹의 배율이 일치합니다.' if valid else '면적비 불일치 또는 독립 피크 부족'
            continue
        k,v,idx,ok=valid[0]
        r.update(group=groups[k]['name'],scale=v)
        if v>=.97:
            r.update(reason='세기 변화가 작거나 증가한 구간'); continue
        # Each fitted post line is scaled to the area predicted by the other group members.
        # Cap at the observed fitted area to avoid a negative component.
        r['model']=[[l.pos,l.h*min(1.,v/u),l.w,l.eta] for l,u in zip(hh,local)]
        r.update(enabled=True,status='차감',reason=f'독립 구간 {len(idx)}곳의 배율 일치')
        if r.get('near') or not ok.all(): r.update(status='부분 차감',reason='다중선 또는 인접 피크 동시 피팅 · 일치하는 기여분만 차감')
    for g in splitgroups([l for j,l in enumerate(h) if j not in taken],gap):
        r=add([],g,'신규 후보','반응 전 대응 신호 없음 · 신규 성분으로 확정할 수 없음')
        if r['blocked']: r.update(status='보호',reason='제외 또는 세기 기준 구간')
        rec.append(r)
    rec.sort(key=lambda r:r['post'] if r['post'] is not None else r['pre']+off,reverse=True)
    if not modes: notes.append('반복되는 면적비 그룹 없음 · 자동 차감을 보류했습니다.')
    if max(np.median(np.diff(before_x)),np.median(np.diff(after_x)))>.0025:
        notes.append('ppm 간격이 넓어 근접 피크 분리가 제한됩니다.')
    if min(before_x[0],after_x[0])<low-2*dx or max(before_x[-1],after_x[-1])>high+2*dx:
        notes.append('공통 ppm 범위만 표시합니다.')
    # Negative residual quality gate. Leave negative values intact in the exported trace.
    result=dict(x=x,before=b,after=a,rawBefore=raw[0],rawAfter=raw[1],records=rec,groups=groups,
                gain=mult,common=shift+off,notes=notes,noise=noise_a,protected=ex,calibrated=calibrated)
    d=estimate(result)
    bad=(a-d < -max(5*noise_a,.001*a.max())) & (d>5*noise_a) & (a<.82*d)
    if bad.any():
        for r in rec:
            if r['enabled'] and any(bad.any() and np.any(abs(x[bad]-c)<w*2.5) for c,_,w,_ in r['model']):
                r.update(enabled=False,status='검토',reason='과차감 가능성 · 음의 잔차 검출')
    result['extras']=[]
    result['image']=bool(cfg.get('image',False))
    if result['image']:
        for r in rec:
            if r['enabled']:
                r.update(enabled=False,status='검토',reason='이미지 추출 자료 · 원본 확인 후 수동 선택')
        notes.insert(0,'이미지 포함 · 근사 분석입니다. 기본 차감과 중첩 추가 차감은 자동 적용하지 않습니다.')
    elif cfg.get('refit',True):
        overlap.attach(result,estimate(result,False),off,lim)
    return result

def estimate(res, enhanced=True):
    x=res['x']; d=signal(x,[a for r in res['records'] if r['enabled'] for a in r['model']])
    if enhanced:
        for q in res.get('extras',()):
            lo=q['start']
            d[lo:lo+len(q['values'])]+=q['values']
    for lo,hi in res['protected']: d[(x>=lo)&(x<=hi)]=0
    return d
