"""Replay 600 pairs through the shipped engine, comparing base and conservative subtraction."""
import os,sys,hashlib,csv
for k in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS'): os.environ[k]='1'
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import numpy as np
import engine
from generate import load

def metrics(R,P,D):
    loss=np.minimum(np.maximum(D-R,0),P)
    return [
       100*np.minimum(R,D).sum()/R.sum() if R.sum()>0 else float('nan'),
       100*(1-loss.sum()/P.sum()),
       100*(1-np.minimum(P,D).sum()/P.sum()),
       100*np.abs(D-R).sum()/(P.sum()+R.sum())]
def evaluate(s):
    code=(int(s['seed']),float(s['shift']),float(s['distance']),s['case'])
    x,b,a,R,P,_=load(*code)
    z=engine.analyze((x,b),(x,a))
    H=engine.estimate(z,False);N=engine.estimate(z)
    assert np.all(np.isfinite(N)) and (N>=H-1e-10).all()
    out={k:s[k] for k in ['seed','shift','distance','case']}
    out.update(count=len(z['extras']))
    for k,d in [('old',H),('v11',N)]:
        for field,t in zip(['rem','pres','low','err'],metrics(R,P,d)):
            out[k+'_'+field]=t
            if k=='old':assert np.isclose(t,float(s[k+'_'+field]),atol=1e-6,equal_nan=True)
    out['vs_study_rem_pp']=out['v11_rem']-float(s['proposed_rem'])
    out['vs_study_pres_pp']=out['v11_pres']-float(s['proposed_pres'])
    return out
if __name__=='__main__':
    with open(HERE/'reference.csv') as f:rows=list(csv.DictReader(f))
    with ProcessPoolExecutor(max_workers=min(6,os.cpu_count() or 1)) as pool:
        out=list(pool.map(evaluate,rows,chunksize=3))
    assert len(out)==600
    with open(HERE/'validation_1.1.csv','w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(out[0]));w.writeheader();w.writerows(out)
    print('ShiftLab 1.1, 600 pairs, baseline scores verified.')
