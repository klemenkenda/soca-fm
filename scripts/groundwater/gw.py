# common part: features, split, scores. Train to 2021, choose on 2022, blend on 2023, test 2024-2025 with ECMWF's own forecasts
import os; E1=int(os.environ.get('E1',2021)); import numpy as np, pandas as pd, pickle, time, warnings; warnings.filterwarnings('ignore'); T0=time.time()
O=os.environ['GW_DIR'].rstrip('/')+'/'; Z=np.load(O+f"data{os.environ.get('DV','')}.npz",allow_pickle=True); y0=int(Z['y0']); days=pd.DatetimeIndex(Z['days'])[y0:]; yr=days.year.to_numpy()
Y=Z['y'].astype('f8'); H=7; N=Y.shape[1]; core=np.isin(Z['sel'],Z['core']); FULL=pd.DataFrame(Y).ffill(limit=10).to_numpy()
y=Y[y0:]; D=len(y); sd5=np.nanstd((Y[5:]-Y[:-5])[y0-5:y0+int((yr<=E1).sum())-5],0)+1e-4
lag=lambda k:FULL[y0-k:y0-k+D]; now=lag(0); tgt=np.stack([np.concatenate([y[h:],np.full((h,N),np.nan)]) for h in range(1,H+1)],-1)-y[...,None]   # change from today, m; both days measured
dn=lambda k:(now-lag(k))/sd5; clim=np.nanmean(y[yr<=E1],0); sdl=np.nanstd(y[yr<=E1],0)
old=(np.isfinite(Y[y0:][yr<=E1]).sum(0)>730); sd5=np.where(old,sd5,np.nanmedian(sd5)); clim=np.where(old,clim,np.nanmean(Y[y0:],0)); sdl=np.where(old,sdl,np.nanmedian(sdl)); core=core&old; aq=Z['aq']; doy=days.dayofyear.to_numpy()
def nb(k):   # the other wells of the aquifer
    d=dn(k); o=np.zeros((D,N))
    for a in np.unique(aq):
        i=np.where(aq==a)[0]
        if len(i)>1: g=np.isfinite(d[:,i]); s=np.where(g,d[:,i],0); o[:,i]=(s.sum(1,keepdims=True)-s)/np.maximum(g.sum(1,keepdims=True)-g,1)
    return o
OWN=[dn(k) for k in (1,2,3,4,5,6,7,8,9,10,14,21,30,60)]+[(now-clim)/sdl]; NB=[nb(k) for k in (1,2,3,5,7,14)]
SEAS=[np.repeat(f(2*np.pi*doy/365.25)[:,None],N,1) for f in (np.sin,np.cos)]
soil=Z['soil'][y0:]; swe=Z['swe'][y0:]; rain=Z['rain']; Pe=Z['Pe']; T=Z['T']
rl=lambda k:(rain if k else Pe)[y0-k:y0-k+D]
RAW=[rl(k)/10 for k in range(0,11)]+[np.stack([rl(j) for j in range(w)]).mean(0)/5 for w in range(2,11)]+[T[y0-k:y0-k+D]/10 for k in range(0,4)]
def fut(kind,h):   # weather from tomorrow to day h: 'seen' or 'fc'
    F=Z[kind]; P,Q=(Z['Pt'],Z['Tt']) if kind=='seen' else (Z['Pr'],Z['Tr']); return F,P[y0:],Q[y0:]
_F={}
def fs(kind):
    if kind not in _F: F,P,Q=fut(kind,1); _F[kind]=(np.asarray(F),P,Q)
    return _F[kind]
def X(kind,h,groups='own nb seas rech raw'):
    F,P,Q=fs(kind); L=[]
    if 'own' in groups: L+=OWN
    if 'nb' in groups: L+=NB
    if 'seas' in groups: L+=SEAS
    if 'rech' in groups: a=F[:,:,0]; b=F[:,:,h]-a; L+=[b[:,:,i,j]/10 for i in range(4) for j in range(7)]+[a[:,:,i,j]/20 for i in range(4) for j in range(7)]+[soil[...,j] for j in range(3)]+[swe/50]
    if 'raw' in groups: L+=RAW+[P[...,k]/10 for k in range(h)]+[P[...,:h].sum(-1)/20]+[Q[...,k]/10 for k in range(h)]
    if 'rain0' in groups: L+=[P[...,k]*0 for k in range(1)]
    return np.nan_to_num(np.stack(L,-1)).astype('f4')
OK=np.isfinite(y)&np.isfinite(lag(10))&old
def per(h,a,b): return (OK&np.isfinite(tgt[...,h-1]))&((yr>=a)&(yr<=b))[:,None]
def score(p,a=(2024 if E1==2021 else E1+2),b=(2025 if E1==2021 else E1+2),wells=core):   # p [D,N,H] in m of change
    r=[]
    for h in range(1,H+1):
        g=per(h,a,b); o=np.where(g,tgt[...,h-1],np.nan)[:,wells]; q=np.where(g,p[...,h-1],np.nan)[:,wells]
        p_=np.isfinite(q).sum()/max(np.isfinite(o).sum(),1); assert p_>.99 or p_<.5,p_; r2=1-np.nansum((o-q)**2,0)/np.nansum((o-np.nanmean(o,0))**2,0); sk=1-np.nansum(np.abs(o-q),0)/np.nansum(np.abs(o),0); r.append((np.median(r2),np.mean(np.clip(r2,-1,1)),np.median(sk),np.nanmean(np.abs(o-q))*100))
    return np.array(r)
def show(name,p,a=(2024 if E1==2021 else E1+2),b=(2025 if E1==2021 else E1+2),save=None):
    s=score(p,a,b); print(f'{name:44s} R2 median {s[[0,1,2,4,6],0].round(3)} | gain over "no change" {(s[[0,1,2,4,6],2]*100).round(0)} | MAE cm {s[[0,2,4,6],3].round(2)} | {time.time()-T0:.0f}s',flush=True)
    if E1!=2021:
        two=np.isin(Z['sel'],['85064','85065']); s=score(p,wells=two); g=(yr==E1+2); v=[]
        for h in range(1,6):
            o=(tgt[...,h-1]-(tgt[...,h-2] if h>1 else 0))[g][:,two]; q=(p[...,h-1]-(p[...,h-2] if h>1 else 0))[g][:,two]; k=np.isfinite(o); v.append(np.mean([1-((o-q)[k[:,i],i]**2).sum()/((o[k[:,i],i]-o[k[:,i],i].mean())**2).sum() for i in range(2)]))
        print('      the two wells: change since today R2',s[:5,1].round(3),'| change of that one day R2',np.round(v,3),flush=True)
    if save: np.save(O+f"p_{'' if E1==2021 else f'E{E1}_'}{save}{os.environ.get('DV','')}.npy",p.astype('f4'))
