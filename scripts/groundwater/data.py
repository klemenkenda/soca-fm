import os
# wells x days x horizons: what is known at the end of day t, and what the weather then does (seen, or forecast)
import numpy as np, pandas as pd, pickle, json, time, warnings; warnings.filterwarnings('ignore'); t0=time.time()
O=os.environ['GW_DIR'].rstrip('/')+'/'; R=os.environ['GW_WEATHER'].rstrip('/')+'/'
W=pickle.load(open(O+'wells.pkl','rb')); G=W['G']; days=G.index; D=len(days); N=G.shape[1]; H=7; la,lo=W['la'],W['lo']
def idw(la2,lo2,k): d=np.hypot((la[:,None]-la2)*111,(lo[:,None]-lo2)*77); w=1/(d+3)**2; return np.where(d<=np.sort(d,1)[:,k-1][:,None],w,0)
L=pd.read_pickle(O+'eraloc.pkl').drop_duplicates('id').set_index('id')
def era(n,how):
    x=pd.read_pickle(R+n); x.columns=[int(c) for c in x.columns]; x.index=x.index.tz_localize(None); x=getattr(x.resample('D'),how)().reindex(days); w=idw(L.loc[x.columns].lat.to_numpy(),L.loc[x.columns].lon.to_numpy(),4); return x.to_numpy()@(w/w.sum(1,keepdims=True)).T
# ERA5 tp is the hour that ends at the stamp: 01..00
x=pd.read_pickle(R+'era_tp.pkl'); x.columns=[int(c) for c in x.columns]; x.index=x.index.tz_localize(None)-pd.Timedelta(hours=1); k_=1000 if x.sum().mean()/46<20 else 1
w=idw(L.loc[x.columns].lat.to_numpy(),L.loc[x.columns].lon.to_numpy(),4); Pe=(x.resample('D').sum().reindex(days)*k_).to_numpy()@(w/w.sum(1,keepdims=True)).T
T=era('era_t2m.pkl','mean'); T=T-273.15 if np.nanmean(T)>100 else T
r=pd.read_pickle(O+'rain_raw.pkl'); r['s']=r.series_id.str.split(':').str[3]; r['timestamp']=pd.to_datetime(r.timestamp).dt.tz_localize(None).dt.normalize(); r=r.drop_duplicates(['s','timestamp'],keep='last').pivot(index='timestamp',columns='s',values='value').reindex(days)
m={j['station_id']:(float(j['lat']),float(j['lon'])) for j in map(json.loads,open(os.environ['SOCA_FM_DATA_DIR']+'/raw/arso_meteo/series.jsonl',encoding='utf-8')) if j['series_id'].endswith('padavine_klima') and j.get('lat')}
r=r[[s for s in r if s in m and r[s].loc['2004':].notna().mean()>.5]]; print('rain gauges',r.shape[1])
a=r.mean(1); b=pd.Series(Pe.mean(1),days); print('label of the rain day: correlation with ERA5 shifted by',{k:round(a.corr(b.shift(k)),3) for k in (-1,0,1)})
w=idw(np.array([m[s][0] for s in r]),np.array([m[s][1] for s in r]),12)
v=r.to_numpy(); ok=np.isfinite(v); Ps=(np.nan_to_num(v)@w.T)/np.maximum(ok@w.T,1e-9); Ps=np.where(ok@w.T>0,Ps,np.nan)
S1=np.vstack([Ps[1:],Ps[-1:]*np.nan]); y0=days.get_loc(pd.Timestamp('2004-01-01'))   # the reading of the morning after is the rain of the day
cal=np.nansum(S1[y0:],0)/np.nansum(np.where(np.isfinite(S1),Pe,np.nan)[y0:],0); Pe=Pe*cal; rain=np.where(np.isfinite(S1),S1,Pe); print('gauges over ERA5',np.percentile(cal,[5,50,95]).round(2),'mm a year',(rain[y0:].mean()*365).round())
s6=pd.read_parquet(R+'st6h.parquet').merge(pd.read_parquet(R+'st_meta.parquet')[['series_id','lat','lon','code']],on='series_id'); s6['day']=(pd.to_datetime(s6.step_end).dt.tz_localize(None)-pd.Timedelta(hours=1)).dt.floor('D')
gd=s6.groupby(['day','code']).mm.agg(['sum','count']); gd=gd['sum'].where(gd['count']==4).unstack().reindex(days); pl=s6.drop_duplicates('code').set_index('code').loc[gd.columns]
d_=np.hypot((la[:,None]-pl.lat.to_numpy())*111,(lo[:,None]-pl.lon.to_numpy())*77); w=1/(d_+2)**2; v=gd.to_numpy(); RS=np.full((D,N),np.nan)
for t in np.where(np.isfinite(v).sum(1)>=15)[0]:
    g=np.isfinite(v[t]); q=np.where(d_[:,g]<=np.sort(d_[:,g],1)[:,5][:,None],w[:,g],0); RS[t]=(q@v[t,g])/q.sum(1)
b=np.isfinite(RS)&np.isfinite(S1)&(days.year<2023)[:,None]; k=np.nansum(np.where(b,rain,0),0)/np.nansum(np.where(b,RS,0),0); print('days with the dense gauges',np.isfinite(RS[days.year>=2015]).mean().round(3),'old over new',np.percentile(k,[5,50,95]).round(2),'median distance to the nearest km',np.median(d_.min(1)).round(1)); RS*=k; k_old=k.copy()
rain=np.where(np.isfinite(RS),RS,rain); Pe=np.where(np.isfinite(RS),RS,Pe)
def mix(w,z): g=np.isfinite(z); q=w[:,g].sum(1); return np.where(q>.05,(w[:,g]@z[g])/np.maximum(q,1e-9),np.nan)
# ECMWF as issued at 00 UTC of day t+1
ser=pd.read_pickle(R+'ec_series.pkl'); d=pd.concat([pd.read_pickle(R+f'ec_{y}.pkl') for y in (2023,2024,2025)]).merge(ser,on='series_id'); d['lead']=((d.valid_ts-d.issue_time).dt.total_seconds()/3600).astype(int); d=d[d.issue_time.dt.hour==0]
Pf=np.full((D,N,4),np.nan,'f4'); Tf=Pf.copy()
for var,out in (('tp',Pf),('2t',Tf)):
    e=d[d.variable==var]; print(var,len(e),e.issue_time.nunique(),e.key.nunique()); keys=sorted(e.key.unique()); ll=np.array([[float(q) for q in k.split(':')[1].split('_')] for k in keys]); w=idw(ll[:,0],ll[:,1],10); w/=w.sum(1,keepdims=True)
    p=e.pivot_table(index=['issue_time','lead'],columns='key',values='value')[keys]
    for iss,q in p.groupby(level=0):
        t=pd.Timestamp(iss).tz_localize(None)-pd.Timedelta(days=1); q=q.droplevel(0)
        if t not in days: continue
        n=days.get_loc(t)
        for k in range(4):
            if var=='tp':
                if 24*(k+1) in q.index and (k==0 or 24*k in q.index): z=q.loc[24*(k+1)].to_numpy()-(q.loc[24*k].to_numpy() if k else 0); out[n,:,k]=mix(w,np.asarray(z,float))*1000
            else:
                z=q[(q.index>24*k)&(q.index<=24*(k+1))]; out[n,:,k]=mix(w,z.mean().to_numpy(float)) if len(z) else np.nan
if np.nanmean(Tf)>100: Tf-=273.15
print('forecasts',np.isfinite(Pf).all((1,2)).sum(),'days, 2024-25:',np.isfinite(Pf).all((1,2))[days.year>=2024].mean().round(3),'mean mm',np.nanmean(Pf,(0,1)).round(2))
ah=lambda A:np.stack([np.concatenate([A[k:],np.repeat(A[-1:]*np.nan,k,0)]) for k in range(1,H+1)],-1)
Pt,Tt=ah(rain),ah(T); doy=days.dayofyear.to_numpy(); cm=lambda A:np.stack([np.nanmean(A[(days.year>=2004)&(days.year<2023)&(np.abs((doy-q+183)%366-183)<=15)],0) for q in range(1,367)])[doy-1]
cp,ct=ah(cm(rain)),ah(cm(T)); y23=days.year==2023; Pr,Tr=np.array(cp),np.array(ct); mos=[]; mos_=[]
for k in range(4):                                             # how much of the forecast rain falls: 2023 only
    f,o=Pf[y23,:,k],Pt[y23,:,k]; g=np.isfinite(f)&np.isfinite(o); X=np.stack([f[g],np.ones(g.sum())],1); be=np.linalg.lstsq(X,o[g],rcond=None)[0]; mos.append(be.round(2)); mos_.append(be); z=np.clip(Pf[...,k]*be[0]+be[1]*(Pf[...,k]>.3),0,None); Pr[...,k]=np.where(np.isfinite(z),z,cp[...,k]); Tr[...,k]=np.where(np.isfinite(Tf[...,k]),Tf[...,k]+np.nanmean(Tt[y23,:,k]-Tf[y23,:,k],0),ct[...,k])
print('rain that falls for a mm of forecast',mos)
# snow and soil -> water that goes down; three depths of soil. State after the gauges' last day (t-1), day t from ERA5
def pet(T,doy):
    ph=np.radians(46.1); de=.409*np.sin(2*np.pi*doy/365-1.39); ws=np.arccos(-np.tan(ph)*np.tan(de)); ra=37.6*(1+.033*np.cos(2*np.pi*doy/365))*(ws*np.sin(ph)*np.sin(de)+np.cos(ph)*np.cos(de)*np.sin(ws)); return ra[...,None]/2.45*np.clip(T+5,0,None)/100
FC=np.array([40.,100.,200.])
def step(sn,so,p,t,e):
    s=1/(1+np.exp((t-.8)/.6)); sn=sn+p*s; me=np.minimum(sn,np.clip(t,0,None)*3.); sn=sn-me; wa=(p*(1-s)+me)[...,None]; ru=wa*np.clip(so/FC,0,1)**2; so=so+wa-ru; ov=np.clip(so-FC,0,None); so=so-ov; so=np.clip(so-e[...,None]*np.clip(so/(.6*FC),0,1),0,None); return sn,so,ru+ov
E=pet(T,doy); Eh=np.stack([pet(Tt[...,k],(doy+k)%365+1) for k in range(H)],-1); Er=np.stack([pet(Tr[...,k],(doy+k)%365+1) for k in range(H)],-1); Pt_,Tt_,Eh=np.nan_to_num(Pt),np.nan_to_num(Tt),np.nan_to_num(Eh)
TAU=np.array([1.5,4,10,25,60,150,365]); al=np.exp(-1/TAU); K=len(TAU)
sn=np.zeros(N); so=np.tile(FC*.7,(N,1)); F=np.zeros((N,4,K)); y0=days.get_loc(pd.Timestamp('2004-01-01'))
nt=np.arange(D); out={k:np.zeros((D,N,H+1,4,K),'f4') for k in ('seen','fc')}; swe=np.zeros((D,N),'f4'); soil=np.zeros((D,N,3),'f4')
def add(F,p,ru): return F*al+np.concatenate([p[...,None],ru],-1)[...,None]
for t in range(D):
    # day t with ERA5, then the days ahead
    if t>=y0-400:
        for k,(P_,T_,E_) in (('seen',(Pt_,Tt_,Eh)),('fc',(Pr,Tr,Er))):
            a,b,ru=step(sn,so,Pe[t],T[t],E[t]); f=add(F,Pe[t],ru); out[k][t,:,0]=f; swe[t]=a; soil[t]=b/FC
            for h in range(H): a,b,ru=step(a,b,P_[t,:,h],T_[t,:,h],E_[t,:,h]); f=add(f,P_[t,:,h],ru); out[k][t,:,h+1]=f
    sn,so,ru=step(sn,so,rain[t],T[t],E[t]); F=add(F,rain[t],ru)
bt=np.stack([np.nanmean(Tt[y23,:,k]-Tf[y23,:,k],0) for k in range(4)],-1); one=pd.date_range('2023-01-01',periods=365).dayofyear; tab=lambda A:np.stack([np.nanmean(A[(days.year>=2004)&(days.year<2023)&(np.abs((doy-q+183)%366-183)<=15)],0) for q in range(1,367)])
np.savez(O+'const.npz',k=k_old,la=la,lo=lo,mos=np.array(mos_),bt=bt,cr=tab(rain),ct=tab(T),sn=sn,so=so,F=F,end=str(days[-1].date()),sel=W['sel'],rain=rain[-160:].astype('f4'),T=T[-160:].astype('f4'),names=np.array(W['names']),aq=np.array(W['aq'])); print('const saved',round(time.time()-t0),'s')
