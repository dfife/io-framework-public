"""Birth equal-log-spacing Holst wheel with derived H0 and joint CLASS/NuFIT trials."""
from concurrent.futures import ThreadPoolExecutor
import argparse
import json
from math import asinh, exp, log, sqrt
from pathlib import Path
import subprocess
import tempfile
from time import monotonic
from types import SimpleNamespace

import numpy as np
from scipy.optimize import lsq_linear, root

from kerr_cyclic_zero_mode_wave2_2026_12_01 import RidgeCycle, RidgeBackground, ridge_factor
from kerr_cyclic_zero_mode_wave4_2026_12_02 import (
    ROOT, SCALE, Release, lab_fit, mass_splits, phases, sky, splits_from_lab,
)
from kerr_cyclic_zero_mode_wave4_verify_2026_12_02 import verify


GAMMA = .237532958
GAMMA_ALT = .274067
CENTER = np.array([7.41e-5,2.511e-3])
DS = np.array([2.1e-6,2.7e-5])
WAVE4 = ROOT/'data/profile_seeds/kerr_cyclic_zero_mode_wave4_joint_results_2026_12_02.json'
COSMO = [0,1,3,4,5]
CURVATURE_MIN = .00001
CURVATURE_MAX = .0015


def birth_cycle(light_squared,splits,theta_i):
    spectrum = light_squared + splits
    a,b,c = spectrum
    invariants_ratio = (a*b + a*c + b*c)/(a+b+c)
    determinant_scale = invariants_ratio**3/float(ridge_factor(theta_i))
    return RidgeCycle(spectrum,determinant_scale)


class EqualStep:
    """Close the Friedmann normalization and the present laboratory spectrum."""
    def __init__(self,curvature,splits,gamma=GAMMA):
        self.curvature=curvature
        self.gamma=gamma
        self.theta_i=asinh(1./gamma)
        self.splits=mass_splits(*splits)

    def solve(self,source,wb,wc,guess=None):
        def evaluate(y):
            light_squared=.00118*exp(y[0])
            H0=68.*exp(y[1])
            cycle=birth_cycle(light_squared,self.splits,self.theta_i)
            model=RidgeBackground(source,H0,wb,wc,sqrt(1.5),self.theta_i,self.curvature,cycle)
            x=cycle.roots(model.today)
            return model,np.array([model.e2(1.,model.today,model.velocity)-1.,
                                   log(x[0]/light_squared)])
        args=(0.,0.) if guess is None else guess
        solved=root(lambda y:evaluate(y)[1],args,tol=4e-10)
        m,res=evaluate(solved.x)
        if max(abs(res))>4e-8:
            raise ValueError('equal-step time and spectral closure',res)
        initial=m.cycle.roots(self.theta_i)
        if abs(log(initial[1]/sqrt(initial[0]*initial[2])))>3e-10:
            raise ValueError('birth equal-step check')
        measured=m.mass_today[1:]**2-m.mass_today[0]**2
        if np.max(abs(measured-self.splits[1:]*SCALE**2))>2e-12:
            raise ValueError('present measured splits did not close')
        return m,dict(gamma=self.gamma,theta_i=self.theta_i,theta0=m.today,
                      masses_meV=(1e3*m.mass_today).tolist(),
                      birth_masses_meV=(1e3*SCALE*np.sqrt(initial)).tolist(),
                      b=m.cycle.b,H0_derived=m.H0,residual=res.tolist(),
                      birth_log_residual=log(initial[1]/sqrt(initial[0]*initial[2])),
                      discriminant_margin=1-2*m.cycle.b/m.cycle.dmax,
                      closure_jacobian=self.jacobian(evaluate,solved.x))

    @staticmethod
    def jacobian(evaluate,y):
        d=2e-5*np.eye(2)
        j=np.stack([(evaluate(y+z)[1]-evaluate(y-z)[1])/(4e-5) for z in d],axis=-1)
        return j.tolist()


def class_timeout(timeout):
    """Set the subprocess limit locally, keeping the Wave 1 scorer intact."""
    def run(*args,**kwargs):
        kwargs['timeout']=timeout
        return subprocess.run(*args,**kwargs)
    return SimpleNamespace(run=run)


def inventory(row,free):
    x=np.array(row['cosmo']['weights'])[COSMO]
    unit=sky.STEPS[COSMO].copy()
    low=sky.LO[COSMO].copy()
    high=sky.HI[COSMO].copy()
    if free:
        x=np.r_[x,abs(row['cosmo']['Omega_k'])]
        unit=np.r_[unit,.002]
        low=np.r_[low,CURVATURE_MIN]
        high=np.r_[high,CURVATURE_MAX]
    return x,unit,(low-x)/unit,(high-x)/unit


def physical_lab(row):
    return np.asarray(row['terrestrial']['lab'])


def exact_model(exe,directory,likelihood,coordinates,splits,free,gamma=GAMMA):
    wb,wc,scalar,tilt,tau=coordinates[:5]
    curvature=coordinates[-1] if free else .0002
    source=likelihood.score.source
    m,data=EqualStep(curvature,splits,gamma).solve(source,wb,wc)
    weights=np.array([wb,wc,m.H0,scalar,tilt,tau,curvature])
    bound=SimpleNamespace(solve=lambda *args:m)
    residual,score,_,_=sky.run_class(exe,directory,likelihood,weights,'closed',key=bound,precise=True)
    score.update(data,inventory=np.array(coordinates).tolist(),splits=np.array(splits).tolist())
    return residual,score,m


def measure(row,table):
    residual,score,model=row
    t=lab_fit(table,model.today,model.cycle.b/2,
              fixed_splits=tuple(model.mass_today[1:]**2-model.mass_today[0]**2))
    accurate=phases(model.today,model.cycle.b/2,np.array(t['lab']),dense=True)
    if not len(accurate) or min(abs(accurate-t['delta']))>1e-5:
        raise RuntimeError('retained root fails dense branch check')
    return dict(cosmo=score,terrestrial=t,total=score['chi2']+t['score'])


def profiled_trial(jac,extra,at,xk,lo,hi,dim,table,baseline):
    residual,score,model=at
    compressed=np.linalg.qr(np.column_stack([jac,residual]),mode='r')
    linear,constant=compressed[:,:-1],compressed[:,-1]
    block,split=linear[:,:dim],linear[:,-2:]
    lower=np.maximum(lo-xk[:dim],-.6)
    upper=np.minimum(hi-xk[:dim],.6)
    cache={}
    def propose(splits):
        ds=(np.array(splits)-CENTER)/DS
        key=tuple(ds)
        if key not in cache:
            rhs=constant+split@(ds-xk[-2:])
            ans=lsq_linear(block,-rhs,bounds=(lower,upper),tol=1e-10)
            x=np.r_[xk[:dim]+ans.x,ds]
            r=constant+linear@(x-xk)
            cache[key]=(x,float(r@r))
        return cache[key]
    def adjust(lab):
        x,chi=propose(splits_from_lab(lab))
        th,b=extra@(x-xk)+[model.today,model.cycle.b/2]
        return chi-baseline,th,b
    t=lab_fit(table,model.today,model.cycle.b/2,adjust=adjust)
    return propose(splits_from_lab(t['lab']))[0],t


def run(executable,work,release_dir,seconds,workers,timeout):
    releases={tag:Release(release_dir/f'{tag}.xz') for tag in ('SKoff','SKyes')}
    old=json.loads(WAVE4.read_text())['rows']
    likelihood=sky.Likelihood()
    sky.subprocess=class_timeout(timeout)
    start=monotonic()
    deadline=start+seconds
    with tempfile.TemporaryDirectory(prefix='wave5-class-') as directory, ThreadPoolExecutor(workers) as pool:
        def submit(free,parameters,splits,gamma=GAMMA):
            return pool.submit(exact_model,executable,Path(directory),likelihood,parameters,splits,free,gamma)
        jobs={}
        for free,label in ((False,'fixed'),(True,'free')):
            base_key='Z-H1-free' if free else 'Z-H1'
            for name,release in releases.items():
                old_row=old[f'{base_key}|{name}']['best']
                ref,unit,lo,hi=inventory(old_row,free)
                lab=physical_lab(old_row)
                # Fold the full terrestrial profile into the exact seed, with
                # predicted phase evaluated at a physical birth-locked state.
                m,_=EqualStep(ref[-1] if free else .0002,splits_from_lab(lab)).solve(likelihood.score.source,*ref[:2])
                t=lab_fit(release,m.today,m.cycle.b/2)
                s=np.array(splits_from_lab(t['lab']))
                jobs[label,name]=dict(ref=ref,unit=unit,lo=lo,hi=hi,s=s,table=release,free=free,
                                      initial=submit(free,ref,s),lab_seed=t)
        diagnostic=jobs['fixed','SKyes']
        alt=submit(False,diagnostic['ref'],diagnostic['s'],GAMMA_ALT)
        print('Scheduled locked seeds and fixed-inventory alternate gamma',flush=True)

        # Shared response columns for each curvature model. Release-specific
        # states are independently evaluated before using these columns.
        derivatives={}
        for label in ('fixed','free'):
            job=jobs[label,'SKyes']
            x,unit,upper=job['ref'],job['unit'],job['hi']
            s=job['s']
            n=len(x)
            probes=[]
            for i in range(n+2):
                h=.12 if i<n else .42
                dx=np.zeros(n)
                p=s.copy()
                if i<n:
                    if h>upper[i]:
                        h=-h
                    dx[i]=h
                else:
                    p[i-n]+=h*DS[i-n]
                probes.append((h,submit(job['free'],x+unit*dx,p)))
            derivatives[label]=probes

        def fit(label,name,job):
            ref,unit,lo,hi=job['ref'],job['unit'],job['lo'],job['hi']
            n=len(ref)
            table=job['table']
            at=job['initial'].result()
            initial=measure(at,table)
            keep=initial
            xk=np.r_[np.zeros(n),(job['s']-CENTER)/DS]
            log=[]
            steps=[]
            stop='bounded outer budget'
            print('seed',label,name,initial['total'],initial['cosmo']['H0_derived'],flush=True)
            reference=jobs[label,'SKyes']['initial'].result()
            try:
                responses=[(h,task.result()) for h,task in derivatives[label]]
            except subprocess.TimeoutExpired as error:
                responses=[]
                stop=f'response CLASS subprocess reached {error.timeout:g} seconds'
            if responses:
                jac=np.stack([(t[0]-reference[0])/h for h,t in responses],axis=-1)
                extra=np.array([[(t[2].today-reference[2].today)/h,
                                 (t[2].cycle.b-reference[2].cycle.b)/(2*h)] for h,t in responses]).T
                for index in range(3):
                    if monotonic()>deadline:
                        break
                    target,_=profiled_trial(jac,extra,at,xk,lo,hi,n,table,keep['cosmo']['chi2'])
                    offsets=[target,xk+.45*(target-xk)]
                    tested=[submit(job['free'],ref+unit*point[:n],CENTER+DS*point[-2:])
                            for point in offsets]
                    valid=[]
                    for point,task in zip(offsets,tested):
                        try:
                            raw=task.result()
                        except subprocess.TimeoutExpired:
                            continue
                        score=measure(raw,table)
                        valid.append((score,point,raw))
                        log.append(score)
                    if not valid:
                        stop='all renewed CLASS trials timed out'
                        break
                    best,point,raw=min(valid,key=lambda z:z[0]['total'])
                    step=keep['total']-best['total']
                    steps.append(step)
                    print('step',label,name,index,best['total'],step,flush=True)
                    if step<=0.:
                        stop='both exact local proposals declined'
                        break
                    d=point-xk
                    if d@d>1e-16:
                        jac=jac+np.outer(raw[0]-at[0]-jac@d,d)/(d@d)
                        delta=[raw[2].today-at[2].today,(raw[2].cycle.b-at[2].cycle.b)/2]
                        extra=extra+np.outer(delta-extra@d,d)/(d@d)
                    keep,xk,at=best,point,raw
                    if step<.001:
                        stop='accepted local improvement below 0.001'
                        break
            keep['future']=at[2].future()
            keep['texture_verification']=verify(keep)
            out=dict(initial=initial,retained=keep,trials=log,steps=steps,termination=stop,
                     finished_seconds=monotonic()-start)
            (work/f'{label}-{name}.json').write_text(json.dumps(out,indent=2,allow_nan=False)+'\n')
            return out

        with ThreadPoolExecutor(4) as coaches:
            tasks={key:coaches.submit(fit,*key,job) for key,job in jobs.items()}
            rows={'|'.join(key):value.result() for key,value in tasks.items()}
        alternative_raw=alt.result()
        alternative={name:measure(alternative_raw,table) for name,table in releases.items()}
        for a in alternative.values():
            a['future']=alternative_raw[2].future()
            a['texture_verification']=verify(a)
    result=dict(rows=rows,alternate_gamma=alternative,
                release_sources={name:table.sha256 for name,table in releases.items()},
                alternate_reference=rows['fixed|SKyes']['initial'],wall_seconds=monotonic()-start)
    (work/'wave5.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--executable',type=Path,required=True)
    p.add_argument('--release-dir',type=Path,required=True)
    p.add_argument('--work',type=Path,required=True)
    p.add_argument('--seconds',type=int,default=690)
    p.add_argument('--workers',type=int,default=28)
    p.add_argument('--timeout',type=int,default=350)
    a=p.parse_args()
    a.work.mkdir(parents=True,exist_ok=True)
    run(a.executable,a.work,a.release_dir,a.seconds,a.workers,a.timeout)
