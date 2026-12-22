# weights + constants + bands -> the file the live service reads; and: does the live code say what the fitted models said
import os, sys, numpy as np, pandas as pd, warnings; warnings.filterwarnings('ignore')
from soca_fm.forecast import wells as L
from soca_fm.store import db
O=os.environ['GW_DIR'].rstrip('/')+'/'; Q=[.01,.05,.1,.25,.5,.75,.9,.95,.99]
R=dict(np.load(O+'resid.npz',allow_pickle=True)); p,t=R['p'].astype(float),R['t'].astype(float); yr=pd.DatetimeIndex(R['days']).year; H=7
def bands(m):
    e=(t-p)[m]; n=np.isfinite(e).sum(0); miss=np.nanmean(np.abs(e),0); rel=miss/R['sd5'][:,None]; miss=np.where(n>=100,miss,np.nanmedian(rel[n[:,0]>=100],0)*R['sd5'][:,None])+1e-3
    z=e/miss; size=np.abs(p[m])/miss; edges=np.zeros((H,3)); sp=np.zeros((H,4,len(Q)))
    for h in range(H):
        g=np.isfinite(z[...,h]); edges[h]=np.quantile(size[...,h][g],[.5,.8,.95]); b=np.searchsorted(edges[h],size[...,h])
        for k in range(4): sp[h,k]=np.quantile(z[...,h][g&(b==k)],Q)
    return dict(miss=miss,edges=edges,spread=sp,quantiles=np.array(Q))
a=bands(yr==2024); n=L.Net(a,[],''); m=yr==2025; cov=[]
q=np.stack([n.bands(p[i],[.1,.9]) for i in np.where(m)[0]]); g=np.isfinite(t[m]); ins=(t[m]>=q[...,0])&(t[m]<=q[...,1])
print('80 % band made of 2024 holds in 2025, by day ahead:',[round(float(ins[...,h][g[...,h]].mean()),3) for h in range(H)])
C=dict(np.load(O+'const.npz',allow_pickle=True)); W=dict(np.load(O+'weights_2025.npz')); sel=[str(s) for s in C['sel']]
# the height of the ground: the pages' readings of summer 2020 (cm from the surface) against the archive's daily means (m a.s.l.)
r=db.fetch_df("""select split_part(s.key,':',4) c, date_trunc('day',o.ts,'UTC') ts, avg(o.value) v, count(*) n from series s join obs o using(series_id) where s.key like 'atena:%%ground:%%:gw_level_rel_surface_cm' group by 1,2 having count(*)>=20"""); r['ts']=pd.to_datetime(r.ts).dt.tz_localize(None).dt.normalize()
Z=np.load(O+'data2.npz',allow_pickle=True); days=pd.DatetimeIndex(Z['days']); Y=pd.DataFrame(Z['y'],index=days,columns=sel)
ground=np.full(len(sel),np.nan); sp=[]
for c,x in r.groupby('c'):
    if c in sel:
        d=(Y[c].reindex(x.ts).to_numpy()-x.v.to_numpy()/100); d=d[np.isfinite(d)]
        if len(d)>=20 and np.subtract(*np.percentile(d,[90,10]))<.1: ground[sel.index(c)]=np.median(d); sp.append(np.std(d))
print('height of the ground known for',np.isfinite(ground).sum(),'of',len(sel),'wells; spread of the differences, m',np.round(np.percentile(sp,[50,95]),3) if sp else '')
W.update(bands(yr>=2024)); W.update(codes=np.array(sel),version=np.array('2025-12-31'),end=np.array(str(C['end'])),aq=C['aq'].astype(str),lat=C['la'],lon=C['lo'],ground=ground,k=C['k'],mos=C['mos'],bt=C['bt'],cr=C['cr'],ct=C['ct'],sn=C['sn'],so=C['so'],F=C['F'])
W={k:(v.astype('f4') if v.dtype==np.float64 and k not in('sn','so','F') else v) for k,v in W.items()}; assert not [k for k,v in W.items() if v.dtype==object]
out=O+'groundwater_mix.npz'; np.savez_compressed(out,**W); import os,hashlib; print(round(os.path.getsize(out)/1e6,1),'MB sha256',hashlib.sha256(open(out,'rb').read()).hexdigest()[:16])
import dataclasses; N=L.net(__import__('pathlib').Path(out)); N=dataclasses.replace(N,w={**N.w,'ground':np.zeros(len(sel))}); y0=int(Z['y0']); P=np.load(O+'parity_2025.npz'); fc=Z['fc']
for j,i in enumerate(P['days']):
    t_=y0+i; b=slice(t_-L.LENGTH+1,t_+1); g=[L.Ground(Z['swe'][s].astype(float),Z['soil'][s]*L.SOIL,fc[s-y0,:,0].astype(float)) for s in range(b.start,b.stop)]
    f=L.Forcing(days[t_],Z['rain'][t_-160:t_+1].T.astype(float),Z['T'][t_-160:t_+1].T.astype(float),Z['Pr'][t_].astype(float),Z['Tr'][t_].astype(float),g,{})
    lv=Z['y'][t_-41:t_+1].T.astype(float); u=N.parts(lv,f); ok=np.isfinite(lv).all(1)&W['old']
    for k,s in (('mlp','network'),('lstm','sequence'),('tree','trees')): d=np.abs(u[s]-P[k][j])[ok]*100; print(days[t_].date(),s,'live code against the fitted model, cm: median',round(float(np.median(d)),4),'largest',round(float(d.max()),3),'| size of the change',round(float(np.abs(P[k][j][ok]).mean()*100),2))
