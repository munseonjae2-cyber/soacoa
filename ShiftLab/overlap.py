"""Conservative re-fitting of residual overlaps in paired 1D spectra.

Never reassign a chemical identity. The interpolated additional subtraction
is the smooth lower envelope of two possible component assignments.
"""
import numpy as np
from scipy.optimize import least_squares


def refit(z, r, groups, offset, limit):
    A=np.array(r['beforeModel'])
    pre=r['pre']+offset; wid=np.median(A[:,2]); xx=z['x']
    if len(A)>4 or wid<4*(xx[1]-xx[0]) or wid>.016: return None
    off=(A[:,0]-pre)/wid
    # model of a whole multiplet. Unit-area absorption lines with shared width.
    eta=np.average(A[:,3],weights=A[:,1])
    if np.ptp(A[:,2])/wid>.2:return None
    f=A[:,1]*A[:,2]*(A[:,3]*np.pi+(1-A[:,3])*np.sqrt(np.pi/np.log(2)))/2
    f/=sum(f)
    k=(abs(xx-pre)<limit+.003+wid*6+np.max(abs(A[:,0]-pre)))
    scale=r['preArea']/wid; x=(xx[k]-pre)/wid; y=z['after'][k]/scale; noise=z['noise']/scale
    dx=x[1]-x[0]
    if np.max(y)<noise*55:return None
    trial=x[abs(x)<limit/wid]
    if not trial.size: return None
    # Initialize by matched filtering along all lines
    t=np.array([np.interp(trial+o,x,y) for o in off])
    center=trial[np.argmax(f@t)]
    ri=(x>=center+off[0]-6)&(x<=center+off[-1]+6)
    x,y=x[ri],y[ri]
    if len(x)<25 or len(x)>12000: return None
    if any((pre+wid*x[0])<=hi and (pre+wid*x[-1])>=lo for lo,hi in z['protected']):
        r['refitNote']='제외 구간 또는 기준 신호가 피팅 범위에 있습니다.'
        return None
    L=np.log(2);G0=np.sqrt(np.pi/L)/2;L0=np.pi/2
    def calc(p,jac=False,per=False):
        # c, area, width, eta, then offset
        c,a,w,e=p[:-1].reshape(-1,4).T
        u=(x[:,None,None]-c[:,None]-off[None,:])/w[:,None]
        Lr=1/(1+4*u*u); G=np.exp(-L*4*u*u)
        den=w*(e*L0+(1-e)*G0)
        V=(G+(Lr-G)*e[:,None])@f/den
        if per:return V*a
        if not jac:return V@a+p[-1]-y
        grad=8*u*(e[:,None]*(Lr**2)+(1-e[:,None])*L*G)
        J=np.empty((len(x),len(p)))
        J[:,0:-1:4]=(grad@f)*(a/den/w)
        J[:,1:-1:4]=V
        J[:,2:-1:4]=(((grad*u)@f)/den-V)*a/w
        J[:,3:-1:4]=((Lr-G)@f - V*w*(L0-G0))*a/den
        J[:,-1]=1.
        return J
    def fit(p):
        count=len(p)//4
        lower=np.array([center-4,0,.59,0]*count+[-noise*6])
        upper=np.array([center+4,max(6,np.sum(abs(y))*dx*1.5),2.5,1]*count+[noise*6])
        return least_squares(calc,np.clip(p,lower,upper),jac=lambda p:calc(p,True),
            bounds=(lower,upper),max_nfev=40,ftol=1e-7,xtol=1e-7,gtol=1.e-7)
    one=fit([center,max(noise,y.sum()*dx),1,eta,0])
    ratio=one.fun@one.fun/noise**2
    if ratio<len(y)+max(60,6*np.sqrt(2*len(y))):
        r['refitNote']='한 신호로 설명 가능해 추가 차감을 보류했습니다.'
        return None
    c,v,w,et,b=one.x
    delta=max(.33,min(.72,w*.35))
    two=fit([c-delta,.5*v,1,eta,c+delta,.5*v,1,eta,b])
    cost=(two.fun@two.fun)/noise**2
    if cost>len(y)*1.9 or ratio-cost<55: return None
    M=two.x[:-1].reshape(-1,4)
    if min(M[:,1])<noise*9 or abs(M[0,0]-M[1,0])<.30:return None
    # local standard errors in relative area, location and width
    try: cov=np.linalg.inv(two.jac.T@two.jac)*noise**2*max(1,cost/len(y))
    except np.linalg.LinAlgError:return None
    if not np.isfinite(cov).all() or np.any(np.diag(cov)<=0):return None
    err=np.sqrt(np.diag(cov))
    matches=[]
    for i,(c,a,w,e) in enumerate(M):
        if abs(c*wid)>limit+1.e-10 or w<.74 or w>1.38 or abs(e-eta)>.29:continue
        sc,sa,sw,se=err[i*4:i*4+4]
        for g in groups:
            if abs(np.log(a/g))<=max(.049,2.5*sa/a): matches.append((i,g))
    if len(matches)!=1:
        r['refitNote']='고유 구간의 면적비와 일치하는 후보를 하나로 좁히지 못했습니다.'
        return None
    i,g=matches[0]
    c,a,w,e=M[i];sc,sa,sw,se=err[i*4:i*4+4]
    if sa/a>.105 or sc>.10 or sw>.13 or se>.22 or abs(a-g)/g>.11:return None
    # Both labels remain plausible with only two spectra. Bound each component
    # on the signal grid, then subtract a smooth minimum of the two bounds.
    components=calc(two.x,per=True)
    bounds=[]
    for j in [0,1]:
        J=two.jac[:,4*j:4*j+4]
        C=cov[4*j:4*j+4,4*j:4*j+4]
        sd=np.sqrt(np.maximum(0,np.sum((J@C)*J,axis=1)))
        bounds.append(np.maximum(0,.965*components[:,j]-3.*sd))
    smaller=np.minimum(*bounds)
    larger=np.maximum(*bounds)
    comp=smaller/(1+(smaller/(larger+1e-30))**4)**.25

    values=comp*scale
    if not np.isfinite(values).all() or values.max()<z['noise']: return None
    center_fit=pre+c*wid
    start=int(np.flatnonzero(k)[ri][0])
    support=np.flatnonzero(values>values.max()*.01)
    return dict(start=start,values=values,pre=float(r['pre']),center=float(center_fit),
                fittedRatio=float(a),referenceRatio=float(g),relativeSE=float(sa/a),
                centers=[float(pre+cc*wid) for cc in M[:,0]],
                separation=float(abs(M[0,0]-M[1,0])*wid),
                left=float(xx[start+support[0]]),right=float(xx[start+support[-1]]),
                area=float(values.sum()*(xx[1]-xx[0])),
                width=float(wid),oneFit=float(ratio/len(y)),twoFit=float(cost/len(y)))


def attach(result, basic, offset, limit):
    # Store only the local samples to avoid duplicating the entire spectrum per peak.
    groups={g['ratio']:g['name'] for g in result['groups'] if g['count']>=2}
    pre=[r for r in result['records'] if r['pre'] is not None]
    result['extras']=[]
    if not groups:return
    taken=np.zeros(len(basic),dtype=bool)
    candidates=[]
    for i,r in enumerate(result['records']):
        if r['enabled'] or r['blocked'] or r['pre'] is None:continue
        # Keep non-unique search windows out of the second pass.
        if any(abs(r['pre']-q['pre'])<max(.20,2*limit) for q in pre if r is not q):
            r['refitNote']='반응 전 피크가 밀집해 추가 차감을 보류했습니다.'
            continue
        try:
            with np.errstate(divide='raise',over='raise',invalid='raise'):
                q=refit(result,r,groups,offset,limit)
        except (FloatingPointError, np.linalg.LinAlgError, ValueError):
            r['refitNote']='수치적으로 불안정한 피팅입니다.'
            continue
        if q is None:
            r.setdefault('refitNote','신호 품질 또는 모델 분리 기준에 미달합니다.')
            continue
        q['record']=i
        q['group']=groups[q['referenceRatio']]
        candidates.append(q)

    # Disallow overlapping additional subtractions and substantial negative artifacts.
    for q in sorted(candidates,key=lambda q:q['relativeSE']):
        r=result['records'][q['record']]
        start=q['start']; v=q['values']; sl=slice(start,start+len(v))
        signal=result['after'][sl]-basic[sl]
        if np.any(taken[sl] & (v>0)) or np.any((v>5*result['noise']) & (signal-v < -5*result['noise'])):
            r['refitNote']='다른 구간과 중복되거나 음의 잔차가 예상됩니다.'
            continue
        taken[sl] |= (v>0)
        r['extraId']=len(result['extras'])
        r['refitNote']='두 귀속 가설에서 공통으로 설명되는 신호만 추가 차감합니다.'
        result['extras'].append(q)
