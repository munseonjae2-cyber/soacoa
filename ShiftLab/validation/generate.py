"""Deterministic signals. Ground truth is not passed to the analyzer."""
import math
import numpy as np

def build(seed,shift,dist,kind='grid'):
    rnd=np.random.default_rng(seed)
    x=np.linspace(0.,9.,18001)
    # Simulated lines use an independent unit-area construction.
    def line(c,area,w,eta,split,j):
        out=np.zeros_like(x)
        for m in range(split):
            u=(x-(c+j*(m-(split-1)*.5)))/w
            lor=2/np.pi/(1+4*u*u)
            gau=np.sqrt(4*np.log(2)/np.pi)*np.exp(-4*np.log(2)*u*u)
            out+=(eta*lor+(1-eta)*gau)*(area/w)*math.comb(split-1,m)/2**(split-1)
        return out
    original=np.zeros_like(x);res=np.zeros_like(x);prod=np.zeros_like(x)
    n=10;loc=np.arange(10)*.80+.70+rnd.uniform(-.075,.075,n)
    if kind=='crowded': loc=np.array([.8,.853,1.98,2.021,3.08,3.16,4.7,4.732,6.2,6.27])+rnd.uniform(-.008,.008,n)
    if kind=='initial_overlap': loc[1::4]=loc[0::4]+.002
    types=rnd.permutation([0,1]*5)
    rates=rnd.uniform(.18,.37),rnd.uniform(.59,.86)
    if kind=='same_rate': rates=(.5,.5)
    if kind=='new_only':rates=(0.,0.)
    nprod=10 if kind in ('complete','coincident') else 4
    targets=set(rnd.choice(n,nprod,replace=False))
    shiftlist=[]; parts=[]; pparts=[]; extras=[]; prelist=[]
    amps=rnd.uniform(.55,1.55,n)
    # Keep the same clean starting mixture and residuals across all grid cells for a seed.
    for i,c in enumerate(loc):
        s=int(rnd.choice([1,1,1,2,2,3])); j=rnd.uniform(.014,.021)
        w=rnd.uniform(.004,.0075); e=rnd.uniform(.32,.9)
        if kind=='broad': w*=4.0
        delta=shift*rnd.uniform(.4,1)*rnd.choice([-1,1])
        shiftlist.append(delta)
        a=amps[i]
        p=line(c,a,w,e,s,j); original+=p;prelist.append(p)
        w2=w*rnd.uniform(.91,1.19); e2=np.clip(e+rnd.uniform(-.08,.08),0,1)
        r=line(c+delta,a*rates[types[i]],w2,e2,s,j);res+=r;parts.append(r)
        amp=rnd.uniform(.4,1.25); side=rnd.choice([-1,1])
        if i in targets and kind!='no_product':
            if dist==99: cp=c+delta+.29
            else: cp=c+delta+dist*w2*side
            if kind=='coincident': amp=a*(1-rates[types[i]])
            q=line(cp,amp,w2,e2,s,j)
            prod+=q;pparts.append(q)
    if kind not in ('complete','coincident','no_product'):
        for cp in [0.205,8.68]:
            q=line(cp,rnd.uniform(.55,1.15),.0058,.72,1,.015)
            prod+=q;extras.append(q)
    gain=2.5 if kind=='dilution' else 1.
    res*=gain;prod*=gain
    def dirty(y):
        amp=y.max()
        base=amp*(.002*np.sin(1.82*x+rnd.uniform(0,6))+.00045*(x-4.5)+.003)
        return y+base+rnd.normal(0,amp/(65 if kind=='weak' else 500),len(x))
    return x,dirty(original),dirty(res+prod),res,prod,np.array(shiftlist),pparts,extras

def load(seed,m,d,case):
    x,b,a,R,P,_,p,e=build(seed,m,d,case if case!='unlike' else 'grid')
    if case=='unlike':
        # Replace the products attached to substrate windows with independently broadened
        # singles, doublets or triplets. Only the approximate center and total area are retained.
        rng=np.random.default_rng(seed+7653)
        q=[]
        for t in p:
            center=x[t>.02*t.max()].mean()
            w=rng.uniform(.0036,.0095); e1=rng.uniform(.25,.95)
            s=rng.choice([1,2,3]);j=rng.uniform(.011,.023)
            y=0.
            for m1 in range(s):
                z=(x-center-j*(m1-(s-1)/2))/w
                y=y+(e1/(1+4*z*z)+(1-e1)*np.exp(-4*.6931472*z*z))*([1,2,1][m1] if s==3 else 1.)
            q.append(y*(t.sum()/y.sum()))
        a+=sum(q)-sum(p);P+=sum(q)-sum(p);p=q
    return x,b,a,R,P,p+e
