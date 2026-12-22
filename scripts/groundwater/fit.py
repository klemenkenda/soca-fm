# the live version of the mix: levels at most 30 days back; E1=2023: check on 2024-25 and residuals; E1=2025: the one that runs
import sys; sys.path.insert(0,'lib'); from gw import *; import torch, lightgbm as lgb; from torch import nn; from joblib import Parallel, delayed; dv='cuda'
LAGS=(1,2,3,4,5,6,7,8,9,10,14,21,30); NBL=(1,2,3,5,7,14); L=150; BACK=30; HS=(1,2,3,5,7)
OWN[:]=[dn(k) for k in LAGS]+[(now-clim)/sdl]; W={}; tr=(yr>=2005)&(yr<=E1); te=yr>E1; use=np.where(old)[0]; print('wells',len(use),'core',core.sum(),'train days',tr.sum())
TG=torch.tensor(np.clip(np.nan_to_num(tgt/sd5[:,None]),-12,12).astype('f4'),device=dv); Mn=np.stack([OK&np.isfinite(tgt[...,h]) for h in range(H)],-1); Mg=torch.tensor(Mn,device=dv)
par=[int(np.where((days==d))[0][0]) for d in ('2025-03-20','2025-09-15','2025-11-25')]      # days on which the live code must say the same
def loop(Net,I,bs,ep,lr,most,K,name,E):
    S={k:0 for k in ('seen','fc')}; mem=[]
    for seed in range(K):
        torch.manual_seed(seed); n=Net().to(dv); op=torch.optim.AdamW(n.parameters(),lr,weight_decay=.05); ns=min(len(I)//bs,most); sc=torch.optim.lr_scheduler.OneCycleLR(op,lr*2,total_steps=ep*ns+1); gs=torch.amp.GradScaler('cuda')
        for e in range(ep):
            n.train(); pm=torch.randperm(len(I),device=dv); tot=0
            for a in range(ns):
                j=I[pm[a*bs:(a+1)*bs]]; d,i=j[:,0],j[:,1]
                with torch.autocast('cuda',dtype=torch.float16): p=n('seen',d,i)
                g=Mg[d,i]; l=(nn.functional.smooth_l1_loss(p.float(),TG[d,i],reduction='none',beta=1.)*g).sum()/g.sum(); op.zero_grad(); gs.scale(l).backward(); gs.unscale_(op); nn.utils.clip_grad_norm_(n.parameters(),1.); gs.step(op); gs.update(); sc.step(); tot+=l.detach()
        print(name,seed,'loss',round(float(tot)/ns,4),f'{time.time()-T0:.0f}s',flush=True); n.eval(); mem.append({k:v.detach().cpu().numpy().astype('f4') for k,v in n.state_dict().items()})
        with torch.no_grad():
            for k in S: S[k]=S[k]+torch.cat([n(k,j[:,0],j[:,1]).float() for j in E.split(8192)])/K
    for s,m in enumerate(mem):
        for k,v in m.items(): W[f'{name}.{s}.{k}']=v
    out={}
    E_=E.cpu().numpy()
    for k in S: P=np.zeros((D,N,H)); P[E_[:,0],E_[:,1]]=S[k].cpu().numpy()*sd5[E_[:,1]][:,None]; out[k]=P
    return out
pt=te.copy(); pt[par]=True; E=torch.tensor(np.argwhere(OK&pt[:,None]),device=dv); I=lambda m:torch.tensor(np.argwhere((OK&m[:,None])&Mn.any(-1)),device=dv)
def mk(kind):
    F,P,Q=fs(kind); a=X(kind,1,'own nb seas raw'); f0=F[:,:,0].reshape(D,N,-1); s=np.concatenate([soil,swe[...,None]/50],-1); fu=((F[:,:,1:]-F[:,:,:1])/10).reshape(D,N,-1); return np.clip(np.nan_to_num(np.concatenate([a,f0/20,s,fu,P/10,Q/10,np.repeat((sdl/sd5)[None,:,None]/3,D,0)],-1)),-20,20).astype('f4')
A={k:torch.tensor(mk(k)) for k in ('seen','fc')}; mu=A['seen'][tr].mean((0,1)); sd=A['seen'][tr].std((0,1))+1e-3; A={k:((v-mu)/sd).clamp(-8,8).to(dv) for k,v in A.items()}; NF=A['seen'].shape[-1]; W['mu'],W['sd']=mu.numpy(),sd.numpy()
class Mlp(nn.Module):
    def __init__(z,w=256): super().__init__(); z.e=nn.Embedding(N,24); z.g=nn.Linear(24,NF); nn.init.zeros_(z.g.weight); nn.init.zeros_(z.g.bias); z.lin=nn.Linear(NF,H); z.own=nn.Embedding(N,NF*H); nn.init.zeros_(z.own.weight); z.f=nn.Sequential(nn.Linear(NF+24,w),nn.SiLU(),nn.Dropout(.3),nn.Linear(w,w),nn.SiLU(),nn.Dropout(.3),nn.Linear(w,H)); z.o=nn.Embedding(N,H); nn.init.zeros_(z.o.weight)
    def forward(z,k,d,i): e=z.e(i); x=A[k][d,i]*(1+z.g(e)); return z.lin(x)+(z.own(i).view(-1,NF,H)*x[...,None]).sum(1)/4+z.f(torch.cat([x,e],-1))+z.o(i)
PM=loop(Mlp,I(tr),4096,8,1.5e-3,220,3,'mlp',E)
def ch(kind):
    F,P,Q=fs(kind); y_=np.nan_to_num((now-clim)/sd5); past=np.stack([y_/5,np.nan_to_num(dn(1)),rl(0)/10,rl(1)/10,T[y0:]/10,np.nan_to_num(NB[0]),swe/50]+[F[:,:,0,i,0]/10 for i in range(4)]+SEAS,-1)
    ho=np.stack([P/10,Q/10]+[F[:,:,1:,i,0]/10 for i in range(4)],-1); return torch.tensor(np.nan_to_num(past).astype('f4'),device=dv),torch.tensor(np.nan_to_num(ho).astype('f4'),device=dv)
del A; torch.cuda.empty_cache(); A={k:ch(k) for k in ('seen','fc')}; LL=torch.arange(-L+1,1,device=dv)
class Lstm(nn.Module):
    def __init__(z,w=160): super().__init__(); z.e=nn.Embedding(N,16); p,f=A['seen'][0].shape[-1],A['seen'][1].shape[-1]; z.a=nn.LSTM(p+16,w,batch_first=True); z.b=nn.LSTM(f+16,w,batch_first=True); z.d=nn.Dropout(.3); z.o=nn.Linear(w,1); z.skip=nn.Linear(10,H)
    def forward(z,k,d,i):
        p,f=A[k]; e=z.e(i); x=p[d[:,None]+LL,i[:,None]].clone(); y_=x[...,0]*5; r=((y_-y_[:,-1:])/5).clamp(-10,10); c=L-BACK; r=torch.cat([r[:,c:c+1].expand(-1,c),r[:,c:]],1); x[...,0]=r; x[:,:c+1,1]=0; x[:,:c+1,5]=0   # what is known of levels ends 30 days back
        _,s=z.a(torch.cat([x,e[:,None].expand(-1,L,-1)],-1)); q,_=z.b(torch.cat([f[d,i],e[:,None].expand(-1,H,-1)],-1),s); return z.o(z.d(q))[...,0]+z.skip(x[:,-10:,1].clamp(-10,10))
PL=loop(Lstm,I(tr&(np.arange(D)>=L)),1024,4,2e-3,420,2,'lstm',E); del A; torch.cuda.empty_cache()
PT={k:np.zeros((D,N,H)) for k in ('seen','fc')}; T_={}
def flat(m):   # a booster as arrays [tree, 14 splits], children: >=0 split, <0 leaf -(i+1)
    F_,V,Lc,Rc,Lf=np.zeros((300,14),'u1'),np.full((300,14),np.inf,'f4'),np.full((300,14),-1,'i1'),np.full((300,14),-1,'i1'),np.zeros((300,15),'f4')
    for t,q in enumerate(m.booster_.dump_model()['tree_info']):
        def go(o):
            if 'split_index' in o:
                s=o['split_index']; F_[t,s]=o['split_feature']; v=np.float32(o['threshold']); V[t,s]=v if v<=o['threshold'] else np.nextafter(v,np.float32(-np.inf)); Lc[t,s]=go(o['left_child']); Rc[t,s]=go(o['right_child']); return s
            i=o.get('leaf_index',0); Lf[t,i]=o['leaf_value']; return -(i+1)
        go(q['tree_structure'])
    return F_,V,Lc,Rc,Lf
for hi,h in enumerate(HS):
    a_,b_=X('seen',h),X('fc',h); g=per(h,2005,E1)
    def one(i):
        m=lgb.LGBMRegressor(n_estimators=300,learning_rate=.04,num_leaves=15,min_child_samples=20,subsample=.7,subsample_freq=1,colsample_bytree=.3,reg_lambda=1.,n_jobs=1,verbose=-1,objective='huber',alpha=2.).fit(a_[g[:,i],i],tgt[g[:,i],i,h-1]/sd5[i]); return i,m.predict(a_[pt,i])*sd5[i],m.predict(b_[pt,i])*sd5[i],flat(m)
    for i,u,v,f in Parallel(5,prefer='threads')(delayed(one)(i) for i in use): PT['seen'][pt,i,h-1]=u; PT['fc'][pt,i,h-1]=v; T_[hi,i]=f
    print('trees',h,f'{time.time()-T0:.0f}s',flush=True)
for k in PT:
    for h in (3,5): PT[k][...,h]=(PT[k][...,h-1]+PT[k][...,h+1])/2
MX={k:(PM[k]+PL[k]+PT[k])/3 for k in PT}
for q,nm in enumerate(('split','thr','left','right','leaf')): W['tree.'+nm]=np.stack([np.stack([T_[hi,i][q] if (hi,i) in T_ else np.zeros_like(T_[hi,use[0]][q]) for i in range(N)]) for hi in range(len(HS))])
W.update(sd5=sd5,clim=clim,sdl=sdl,old=old,core=core)
if E1==2023:
    for nm,p in (('network',PM),('LSTM',PL),('trees',PT),('mix',MX)): show('live version, '+nm+' | ECMWF',p['fc'],2024,2025)
    show('no change',MX['fc']*0,2024,2025); show('mix, 2024',MX['fc'],2024,2024); show('mix, 2025',MX['fc'],2025,2025)
    np.savez(O+'resid.npz',p=MX['fc'][te].astype('f4'),t=np.where(OK[...,None],tgt,np.nan)[te].astype('f4'),days=days[te].to_numpy(),sel=Z['sel'],core=core,old=old,sd5=sd5)
np.savez(O+f'weights_{E1}.npz',**W); np.savez(O+f'parity_{E1}.npz',days=np.array(par),mlp=PM['fc'][par],lstm=PL['fc'][par],tree=PT['fc'][par],mix=MX['fc'][par]); print('done',f'{time.time()-T0:.0f}s')
