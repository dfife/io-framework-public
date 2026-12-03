"""Finite joint CLASS and NuFIT 5.3 projection-composite fit on the cyclic ridge."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import product
import argparse
import json
import lzma
from math import exp, log, log10, pi, sin, sqrt, tan
from pathlib import Path
import tempfile
from time import monotonic

import numpy as np
from scipy.optimize import brentq, least_squares, minimize, root

import kerr_cyclic_keyhole_joint_class_2026_12_01 as sky
from kerr_cyclic_dirac_cw_background_2026_12_01 import SCALE
from kerr_cyclic_zero_mode_wave2_2026_12_01 import CASES, RidgeCycle, RidgeBackground, ridge_factor
from kerr_cyclic_zero_mode_wave3_nufit_2026_12_02 import grid


LAB_CENTER = np.array([.307,.02203,.572,log10(7.41e-5),2.511])
LAB_SCALE = np.array([.012,.00056,.02,.012,.027])
BOUNDS = np.array([[.265,.353],[.0195,.025],[.381,.64],[log10(6.6e-5),log10(8.28e-5)],[2.405,2.615]])
ROOT = Path(__file__).resolve().parents[2]
WAVE3 = ROOT/'data/profile_seeds/kerr_cyclic_zero_mode_wave3_results_2026_12_02.json'
CUBE = 'T23/DMA/DCP'
ONE_D = ('T12','T13','DMS')
REQUIRED = (CUBE, *ONE_D, 'T13/T12','T13/DMS','T12/DMS','T13/DCP','T13/T23','T13/DMA',
            'T12/T23','T12/DMA','T12/DCP','DMS/T23','DMS/DCP','DMS/DMA')


class Release:
    """Load each released projection once. Its normalization is relative to NO."""
    def __init__(self, filename):
        self.sha256 = sha256(filename.read_bytes()).hexdigest()
        sections = {key: [] for key in REQUIRED}
        block = None
        with lzma.open(filename,'rt') as data:
            for line in data:
                if line.startswith('#'):
                    block = sections.get(line[2:].split(' projection:',1)[0])
                elif block is not None and line.strip():
                    block.append(line)
        self.tables = {key:grid(np.loadtxt(value)) for key,value in sections.items()}
        self.axes = self.tables[CUBE].grid
        self.minima = {key:float(p.values.min()) for key,p in self.tables.items()}
        self.points = {key:[float(a[i]) for a,i in zip(p.grid,np.unravel_index(p.values.argmin(),p.values.shape))]
                       for key,p in self.tables.items()}
        self.bounds = BOUNDS.copy()
        for i, tag in ((0,'T12'),(1,'T13'),(3,'DMS')):
            g = self.tables[tag].grid[0]
            self.bounds[i] = [max(g[0],self.bounds[i,0]),min(g[-1],self.bounds[i,1])]
        for i,j in ((2,0),(4,1)):
            self.bounds[i] = [max(self.axes[j][0],self.bounds[i,0]),min(self.axes[j][-1],self.bounds[i,1])]

    def one_dimensional(self, tag, coordinate):
        table = self.tables[tag]
        return np.interp(coordinate,table.grid[0],table.values)

    def vector(self, lab, degree):
        t12,t13,t23,ls,atm = lab
        d = (degree+180.)%360.-180.
        solar = [self.one_dimensional(tag,x) for tag,x in zip(ONE_D,(t12,t13,ls))]
        return np.array([self.tables[CUBE]((t23,atm,d)).item(),*solar])

    def components(self,lab,degree):
        score = self.vector(lab,degree)
        return dict(zip((CUBE,*ONE_D),score.tolist()))

    def projection_floor(self,lab,degree):
        vals = dict(T12=lab[0],T13=lab[1],T23=lab[2],DMS=lab[3],DMA=lab[4],DCP=(degree+180)%360-180)
        return max(p(np.array([[vals[x] for x in label.split('/')]])).item()
                   for label,p in self.tables.items()
                   if all(p.grid[i][0]<=vals[x]<=p.grid[i][-1] for i,x in enumerate(label.split('/'))))

    def reference(self):
        t23,atm,degree = self.points[CUBE]
        lab = np.array([self.points['T12'][0],self.points['T13'][0],t23,self.points['DMS'][0],atm])
        return lab,degree%360.


def mass_splits(dm21,dm31):
    return np.array([0.,dm21,dm31])/SCALE**2


def splits_from_lab(lab):
    return 10**float(lab[3]),float(lab[4])*1e-3


class Calibration:
    """Reuse the Wave 2 Fredholm-free, two-variable Friedmann and phase closure."""
    def __init__(self,case,curvature,dm21,dm31):
        self.width,self.theta_i = CASES[case]
        self.curvature = curvature
        self.splits = mass_splits(dm21,dm31)

    def solve(self,source,_kind,wb,wc,H0):
        splits = self.splits
        def trial(values):
            b = 1.e-4*exp(values[0])
            phase = values[1]
            det = b*float(ridge_factor(phase))
            light = brentq(lambda x:np.prod(x+splits)-det,0.,.035,xtol=1e-16)
            model = RidgeBackground(source,H0,wb,wc,self.width,self.theta_i,self.curvature,
                                    RidgeCycle(splits+light,b))
            return model,np.array([model.e2(1.,model.today,model.velocity)-1,model.today-phase])
        guess = self.theta_i-(.11 if self.width>.5 else .066)
        solved = root(lambda x:trial(x)[1],(log(.65),guess),tol=3e-10)
        result,res = trial(solved.x)
        if max(abs(res))>4e-8 or np.max(abs(np.diff(result.mass_today**2)-np.diff(splits)*SCALE**2))>2e-12:
            raise ValueError('laboratory-splitting background closure')
        return result


def flat_masses(dm21,dm31):
    def f(x):
        return x+sqrt(x*x+dm21)+sqrt(x*x+dm31)-.060
    if f(0.)>0:
        raise ValueError('Normal ordering minimum exceeds the fixed sum')
    light = brentq(f,0.,.060,xtol=1e-15)
    return [light,sqrt(light*light+dm21),sqrt(light*light+dm31)]


def orientation(delta,theta,angles,splits):
    """Two rephased real 1–2 rotations, expressed by the oriented edge product."""
    s12,s13,s23 = np.sqrt(angles)
    c12,c13,c23 = np.sqrt(1.-np.asarray(angles))
    e = np.exp(1j*np.asarray(delta))
    u = np.empty(e.shape+(3,3),dtype=complex)
    u[...,0,0],u[...,0,1],u[...,0,2] = c12*c13,s12*c13,s13*e.conj()
    u[...,1,0],u[...,1,1],u[...,1,2] = -s12*c23-c12*s23*s13*e,c12*c23-s12*s23*s13*e,s23*c13
    u[...,2,0],u[...,2,1],u[...,2,2] = s12*s23-c12*c23*s13*e,-c12*s23-s12*c23*s13*e,c23*c13
    h = (u*splits)@u.conj().swapaxes(-1,-2)
    h01 = abs(h[...,0,1])
    pair = h[...,1,2]*h[...,2,0]*h[...,0,1]/h01
    p = pair.real
    q = (abs(h[...,0,2])**2-abs(h[...,1,2])**2)/2
    arg = pair.imag/(tan(theta)*np.hypot(p,q))
    with np.errstate(invalid='ignore'):
        a = np.arctan2(q,p)[...,None]+np.arccos(arg)[...,None]*[-1.,1.]
    r = h01[...,None]*np.cos(a)+(h[...,0,0]-h[...,1,1]).real[...,None]*np.sin(a)/2
    return r*pair.imag[...,None]/sin(theta)


# Resolve small NY branches around 0 and 180 even in the cheap optimizer pass.
BRACKETS = np.unique(np.r_[np.linspace(0.,pi,81),
                           np.linspace(0.,.16,65),pi-np.linspace(0.,.16,65)])
def phases(theta,amp,lab,dense=False):
    splits = mass_splits(*splits_from_lab(lab))
    points = np.linspace(0.,pi,8193) if dense else BRACKETS
    values = orientation(points,theta,lab[:3],splits)-amp
    roots = []
    for j in range(2):
        hits = np.flatnonzero(values[:-1,j]*values[1:,j]<0)
        for k in hits:
            phase = brentq(lambda d:orientation(d,theta,lab[:3],splits)[j]-amp,
                           points[k],points[k+1],xtol=2e-13)
            roots.append(phase*180./pi)
    return np.sort(np.r_[roots,360.-np.array(roots)])


def lab_fit(release,theta,amp,*,fixed_splits=None,adjust=None):
    """Profile both octants and all numerically bracketed phases at each trial."""
    indices = [0,1,2] if fixed_splits is not None else list(range(5))
    ref,_ = release.reference()
    if fixed_splits is not None:
        ref[3:] = [log10(fixed_splits[0]),fixed_splits[1]*1e3]
    bounds = ((release.bounds-LAB_CENTER[:,None])/LAB_SCALE[:,None])[indices]
    def physical(point):
        lab = ref.copy()
        lab[indices] = LAB_CENTER[indices]+LAB_SCALE[indices]*point
        return lab
    def run(point,detail=False):
        lab=physical(point)
        shift,th,b = (0.,theta,amp) if adjust is None else adjust(lab)
        pp = phases(th,b,lab)
        if not pp.size:
            return 1.e5
        deg = (pp+180.)%360.-180.
        coords = np.column_stack([np.full_like(deg,lab[2]),np.full_like(deg,lab[4]),deg])
        chi = release.tables[CUBE](coords)
        j = int(np.argmin(chi))
        addition = sum(release.one_dimensional(tag,lab[i]) for i,tag in zip((0,1,3),ONE_D))
        value = float(chi[j]+addition+shift)
        if detail:
            return dict(lab=lab.tolist(),delta=float(pp[j]),terms=release.components(lab,pp[j]),
                        profile_max=release.projection_floor(lab,pp[j]),score=float(chi[j]+addition),
                        objective=value,phases=pp.tolist())
        return value
    starts=[]
    for s23 in (.445,.470,.557,.580):
        point = ref.copy()
        point[2] = s23
        starts.append((point[indices]-LAB_CENTER[indices])/LAB_SCALE[indices])
    trials=[]
    for p in starts:
        opt=minimize(run,p,bounds=bounds,method='L-BFGS-B',options=dict(ftol=2e-9,gtol=2e-5,maxiter=70))
        trials.append(opt)
    seed=min(trials,key=lambda x:x.fun)
    # Piecewise interpolation can stop quasi-Newton at a derivative jump.
    polished=minimize(run,seed.x,bounds=bounds,method='Powell',options=dict(ftol=1e-8,xtol=1e-5,maxiter=40))
    best=min([seed,polished],key=lambda x:x.fun)
    final=run(best.x,True)
    final['octant_witnesses']=[run(x.x,True) for x in trials]
    return final


def fallback_flat_lab(release,adjust=None):
    ref,phase=release.reference()
    if adjust is None:
        score=release.components(ref,phase)
        return dict(lab=ref.tolist(),delta=phase,terms=score,score=sum(score.values()),
                    profile_max=release.projection_floor(ref,phase))
    phase_bounds = (-180.,180.)
    nuisance_bounds = ((release.bounds-LAB_CENTER[:,None])/LAB_SCALE[:,None]).tolist()+[phase_bounds]
    def physical(x):
        return LAB_CENTER+LAB_SCALE*x[:5],float(x[5])%360.
    def value(x):
        lab,deg=physical(x)
        if sum(map(sqrt,splits_from_lab(lab)))>.060:
            return 1.e5
        shift,_,_=adjust(lab)
        return sum(release.components(lab,deg).values())+shift
    trials=[]
    for cut in (.45,.565):
        # Phase is already free. Seed the separate octants using their genuine cube minima.
        mask = release.axes[0]<.5 if cut<.5 else release.axes[0]>.5
        v = release.tables[CUBE].values[mask]
        ii,jj,kk=np.unravel_index(v.argmin(),v.shape)
        p=ref.copy()
        p[2]=release.axes[0][mask][ii]
        p[4]=release.axes[1][jj]
        x0=np.r_[(p-LAB_CENTER)/LAB_SCALE,release.axes[2][kk]]
        trials.append(minimize(value,x0,bounds=nuisance_bounds,method='Powell',
                               options=dict(ftol=1e-10,xtol=1e-6,maxiter=50)))
    x=min(trials,key=lambda item:item.fun).x
    lab,deg=physical(x)
    terms=release.components(lab,deg)
    return dict(lab=lab.tolist(),delta=deg,terms=terms,score=sum(terms.values()),
                profile_max=release.projection_floor(lab,deg))


def outer_pack(previous,case):
    ref=np.array(previous['weights'][:6])
    scale=sky.STEPS.copy()
    lo,hi=sky.LO.copy(),sky.HI.copy()
    if case=='Z-H1-free':
        ref=np.r_[ref,abs(previous['Omega_k'])]
        scale=np.r_[scale,.002]
        lo,hi=np.r_[lo,.00001],np.r_[hi,.0015]
    return ref,scale,(lo-ref)/scale,(hi-ref)/scale


def run(exe,work,releases,seconds,workers):
    started=monotonic()
    previous=json.loads(WAVE3.read_text())['rows']
    like=sky.Likelihood()
    centered=np.array([7.41e-5,2.511e-3])
    split_scale=np.array([2.1e-6,2.7e-5])
    info={}
    deadline=started+seconds
    with tempfile.TemporaryDirectory(prefix='wave4-class-') as scratch, ThreadPoolExecutor(workers) as pool:
        def exact(case,params,ds):
            dm21,dm31=ds
            k=params[6] if case=='Z-H1-free' else 0. if case=='flat' else .0002
            kind='flat' if case=='flat' else 'closed'
            cal=None if case=='flat' else Calibration(case.split('-free')[0],k,*ds)
            weights=np.r_[params[:6],k] if cal else params[:6]
            result=sky.run_class(exe,Path(scratch),like,weights,kind,key=cal,
                                 masses=flat_masses(dm21,dm31) if cal is None else None,precise=True)
            return result
        for case,row in previous.items():
            ref,scale,lo,hi=outer_pack(row,case)
            tasks=[]
            for i in range(len(ref)+2):
                dc=np.zeros(len(ref))
                ds=centered.copy()
                step=.065 if i<len(ref) else .40
                if i<len(ref):
                    dc[i]=step if hi[i]>=step else -step
                    step=dc[i]
                else:
                    ds[i-len(ref)]+=step*split_scale[i-len(ref)]
                tasks.append((step,pool.submit(exact,case,ref+scale*dc,ds)))
            info[case]=(ref,scale,lo,hi,tasks,pool.submit(exact,case,ref,centered))
        print('Scheduled',sum(len(i[4])+1 for i in info.values()),'full CLASS calls for physical derivatives',flush=True)
        # Compute terrestrial starts while CLASS calls use the independent spectra workers.
        targets={}
        for case,row in previous.items():
            for release,table in releases.items():
                if case=='flat':
                    t=fallback_flat_lab(table)
                else:
                    t=lab_fit(table,row['theta0'],row['determinant_amplitude_eV6']/(2*SCALE**6))
                targets[case,release]=(t,pool.submit(exact,case,info[case][0],splits_from_lab(t['lab'])))
                print('terrestrial-start',case,release,t['score'],t['delta'],t['lab'],flush=True)

        def measure(case,release,table,r):
            res,cosmo,_,model=r
            if model:
                t=lab_fit(table,model.today,model.cycle.b/2,
                          fixed_splits=tuple(model.mass_today[1:]**2-model.mass_today[0]**2))
                accurate=phases(model.today,model.cycle.b/2,np.asarray(t['lab']),dense=True)
                assert min(abs(accurate-t['delta']))<1e-5
                cosmic=dict(cosmo,theta0=model.today,b=model.cycle.b,masses_meV=(1000*model.mass_today).tolist())
            else:
                raise AssertionError('flat control requires a supplied release point')
            return dict(cosmo=cosmic,terrestrial=t,total=cosmic['chi2']+t['score'])

        def fit_case(case,release,table):
            ref,scale,lo,hi,tasks,base_future=info[case]
            baseline=base_future.result()
            res,cosmo,_,model=baseline
            trial0,exact0=targets[case,release]
            def check(r,t0):
                if case=='flat':
                    cosmic=r[1]
                    return dict(cosmo=cosmic,terrestrial=t0,total=cosmic['chi2']+t0['score'])
                return measure(case,release,table,r)
            start=check(exact0.result(),trial0)
            out=dict(initial=start,trials=[])
            xk=np.r_[(np.array(start['cosmo']['weights'][:len(ref)])-ref)/scale,
                     (np.array(splits_from_lab(start['terrestrial']['lab']))-centered)/split_scale]
            at=exact0.result()
            jac=np.stack([(item.result()[0]-res)/step for step,item in tasks],axis=-1)
            if model:
                extra=np.array([[(item.result()[3].today-model.today)/step,
                                  (item.result()[3].cycle.b-model.cycle.b)/(2*step)] for step,item in tasks]).T
            best=start
            step_history=[]
            for iteration in range(2):
                if monotonic()>deadline:
                    break
                center_r,_,_,m=at
                rhs=center_r-jac[:,-2:]@xk[-2:]
                local_cache={}
                def propose(ds):
                    delta=(np.asarray(ds)-centered)/split_scale
                    key=tuple(delta)
                    if key in local_cache:
                        return local_cache[key]
                    q=rhs+jac[:,-2:]@delta
                    block=jac[:,:len(ref)]
                    lower=np.maximum(lo-xk[:len(ref)],-.28)
                    upper=np.minimum(hi-xk[:len(ref)],.28)
                    config=least_squares(lambda v:q+block@v,np.clip(np.zeros(len(ref)),lower,upper),
                                         jac=lambda _:block,bounds=(lower,upper),gtol=1e-9)
                    x=np.r_[xk[:len(ref)]+config.x,delta]
                    dx=x-xk
                    v=center_r+jac@dx
                    local_cache[key]=(x,float(v@v))
                    return x,float(v@v)
                def adjusted(lab):
                    x,score=propose(splits_from_lab(lab))
                    if not m:
                        return score-best['cosmo']['chi2'],0.,0.
                    th,amplitude=extra@(x-xk)+[m.today,m.cycle.b/2]
                    return score-best['cosmo']['chi2'],th,amplitude
                proposed=fallback_flat_lab(table,adjusted) if not m else lab_fit(table,m.today,m.cycle.b/2,adjust=adjusted)
                x,_=propose(splits_from_lab(proposed['lab']))
                first=pool.submit(exact,case,ref+scale*x[:len(ref)],centered+split_scale*x[-2:])
                # A second spectrum tests a shorter cosmology step at the same profiled splittings.
                half=x.copy()
                half[:len(ref)]=(xk[:len(ref)]+x[:len(ref)])/2
                second=pool.submit(exact,case,ref+scale*half[:len(ref)],centered+split_scale*half[-2:])
                exact_trials=[]
                for point,evalf in ((x,first),(half,second)):
                    result=evalf.result()
                    checked=check(result,proposed)
                    out['trials'].append(checked)
                    exact_trials.append((checked,point,result))
                score,point,ans=min(exact_trials,key=lambda v:v[0]['total'])
                change=best['total']-score['total']
                step_history.append(change)
                print('outer',case,release,iteration,score['total'],change,flush=True)
                if change<=0.:
                    break
                d=point-xk
                jac=jac+np.outer(ans[0]-center_r-jac@d,d)/(d@d)
                out['last_shift']=d.tolist()
                best,at,xk=score,ans,point
                if change<.001:
                    break
            out.update(best=best,steps=step_history,finished_in_seconds=monotonic()-started)
            filename=work/f'{case}-{release}.json'
            filename.write_text(json.dumps(out,indent=2,allow_nan=False)+'\n')
            return out
        with ThreadPoolExecutor(8) as supervisors:
            jobs={(case,name):supervisors.submit(fit_case,case,name,table)
                  for case,name in product(previous,releases) for table in (releases[name],)}
            rows={'|'.join(key):job.result() for key,job in jobs.items()}
    result=dict(releases={name:dict(sha256=table.sha256,grid_minima=table.minima,
                                      grid_best_points=table.points) for name,table in releases.items()},
                rows=rows)
    (work/'wave4.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--executable',type=Path,required=True)
    parser.add_argument('--work',type=Path,required=True)
    parser.add_argument('--release-dir',type=Path,required=True)
    parser.add_argument('--seconds',type=int,default=520)
    parser.add_argument('--workers',type=int,default=30)
    args=parser.parse_args()
    args.work.mkdir(parents=True,exist_ok=True)
    releases={tag:Release(args.release_dir/f'{tag}.xz') for tag in ('SKoff','SKyes')}
    run(args.executable,args.work,releases,args.seconds,args.workers)
