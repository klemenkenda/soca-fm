import os
import numpy as np, pandas as pd, glob, csv, time
t0=time.time(); R=os.environ['GW_WEATHER'].rstrip('/')+'/'; O=os.environ['GW_DIR'].rstrip('/')+'/'; RAW=os.environ['SOCA_FM_DATA_DIR']+'/raw/'
st={x['sifra']:x for x in csv.DictReader(open(os.environ['SOCA_FM_DATA_DIR']+'/_cache/arso_hydro_stations.csv',encoding='utf-8'))}
f=lambda x: float(x) if x not in ('',None) else np.nan
G=pd.read_pickle(O+'gw_daily.pkl'); G=G.where(G!=0); G.index=pd.to_datetime(G.index).tz_localize(None).normalize()
days=pd.date_range('1990-01-01','2025-12-31'); G=G.reindex(days); c=G.notna()
sel=[s for s in G if c.loc['2015':'2022',s].mean()>.6 and c.loc['2023':'2025',s].mean()>.9]
core=[s for s in sel if c.loc['2010':'2025',s].mean()>.85 and c.loc['2023':'2025',s].mean()>.95]
G=G[sel]; med=G.rolling(5,center=True,min_periods=3).median(); bad=((G-med).abs()>3); print('wells',len(sel),'core',len(core),'spikes >3 m off the 5-day median:',int(bad.sum().sum()),bad.sum()[bad.sum()>0].to_dict()); G=G.mask(bad)
la=np.array([f(st[s]['lat']) for s in sel]); lo=np.array([f(st[s]['lon']) for s in sel]); aq=[st[s]['water_body'] for s in sel]
for i in range(len(sel)):
    if not np.isfinite(la[i]):
        k=[j for j in range(len(sel)) if aq[j]==aq[i] and np.isfinite(la[j])]; la[i],lo[i]=np.nanmean(la[k]),np.nanmean(lo[k])
def w_idw(la1,lo1,la2,lo2,k,p=2):
    d=np.hypot((la1[:,None]-la2)*111,(lo1[:,None]-lo2)*77); W=1/(d+3)**p; th=np.sort(d,1)[:,k-1][:,None]; W=np.where(d<=th,W,0); return W/W.sum(1,keepdims=True),d
ser=pd.read_pickle(R+'ec_series.pkl'); print(ser.key.str.split(':').str[0].unique(), ser.variable.unique())
import json,os
# ERA5 points: names and places
tp,t2,sd=(pd.read_pickle(R+n) for n in ('era_tp.pkl','era_t2m.pkl','era_sde.pkl'))
z=np.load(R+'forcing.npz'); print('era columns',list(tp.columns)[:3],list(t2.columns)[:3],'We',z['We'].shape)
np.save(O+'g.npy',z['g'])
ec=[]
for y in (2023,2024,2025):
    d=pd.read_pickle(R+f'ec_{y}.pkl'); ec.append(d)
d=pd.concat(ec).merge(ser,on='series_id'); d['lead']=(d.valid_ts-d.issue_time).dt.total_seconds()/3600; print(d.groupby('variable').lead.max(), sorted(d.lead.unique())[-6:]); print(d[(d.variable=='tp')].groupby('lead').value.mean().round(4).to_dict())
# surface gauges
S={}
for p in glob.glob(RAW+'arso_hydro/archive_surface_*.parquet'):
    s=os.path.basename(p).split('_')[2][:-8]
    if s not in st or not np.isfinite(f(st[s]['lat'])): continue
    x=pd.read_parquet(p,columns=['series_id','timestamp','value']); x=x[x.series_id.str.contains('water_level')]
    if len(x): v=x.set_index(pd.to_datetime(x.timestamp).dt.tz_localize(None).dt.normalize())['value']; S[s]=v[~v.index.duplicated()].reindex(days)
S=pd.DataFrame(S); S=S[[s for s in S if S[s].loc['2010':'2024'].notna().mean()>.95]]; print('gauges',S.shape)
# rain gauges
x=[]; sm=[]
for p in glob.glob(RAW+'arso_meteo/daily_*.parquet'):
    try: a=pd.read_parquet(p,columns=['series_id','timestamp','value'])
    except Exception: continue
    a=a[a.series_id.str.contains('precip|rr|padav',regex=True)]
    if len(a): x.append(a)
if x:
    x=pd.concat(x); print(x.series_id.str.split(':').str[-1].value_counts().head(8).to_dict(), x.series_id.iloc[0], x.timestamp.iloc[:2].tolist()); x.to_pickle(O+'rain_raw.pkl')
m=[json.loads(l) for l in open(RAW+'arso_meteo/series.jsonl',encoding='utf-8')] if os.path.exists(RAW+'arso_meteo/series.jsonl') else []; print(len(m), m[0] if m else '')
import pickle; pickle.dump(dict(G=G,S=S,la=la,lo=lo,aq=aq,sel=sel,core=core,sla=np.array([f(st[s]['lat']) for s in S]),slo=np.array([f(st[s]['lon']) for s in S]),names=[st[s]['station_name'] for s in sel]),open(O+'wells.pkl','wb')); print(round(time.time()-t0),'s')
