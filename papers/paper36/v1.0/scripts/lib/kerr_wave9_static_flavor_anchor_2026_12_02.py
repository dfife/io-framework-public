"""Wave 5/8 likelihood for a spectral equal-spacing anchor independent of birth."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import argparse
import json
from math import exp, log, pi, sqrt
from pathlib import Path
from subprocess import TimeoutExpired
import tempfile
from time import monotonic
from types import SimpleNamespace

import numpy as np
from scipy.optimize import root

from kerr_cyclic_zero_mode_wave5_2026_12_02 import (
    CENTER, DS, GAMMA, ROOT, EqualStep, Release, RidgeBackground,
    birth_cycle, class_timeout, inventory, measure, profiled_trial, sky,
)
from kerr_cyclic_zero_mode_wave4_verify_2026_12_02 import verify

ANCHORS = {"Z3":2*pi/3,"quarter":pi/2,"zero":0.}
WIDTHS = {"NY1":sqrt(2/3),"H1":sqrt(3/2)}
BASELINES = {
    "NY1": ("kerr_wave8_nieh_yan_joint_class_reprofile_2026_12_02.json","nominal|"),
    "H1": ("kerr_cyclic_zero_mode_wave5_equal_step_joint_results_2026_12_02.json",""),
}


class StaticClosure(EqualStep):
    def __init__(self, curvature, splits, anchor, width):
        super().__init__(curvature, splits, GAMMA)
        self.anchor, self.width = anchor, width

    def solve(self, source, wb, wc):
        def evaluate(z):
            light_squared = exp(z[0])
            h0 = exp(z[1])
            cycle = birth_cycle(light_squared,self.splits,self.anchor)
            model = RidgeBackground(source,h0,wb,wc,self.width,self.theta_i,self.curvature,cycle)
            x = cycle.roots(model.today)
            return model,np.array([model.e2(1.,model.today,model.velocity)-1.,
                                    log(x[0]/light_squared)])
        scale = (1+np.cos(self.theta_i))/(1+np.cos(self.anchor))
        guess = [log(.00118*scale), log(68*sqrt(.3+.7*scale))]
        solved = root(lambda z:evaluate(z)[1],guess,tol=4e-10)
        model,res = evaluate(solved.x)
        assert max(abs(res))<4e-8
        a = model.cycle.roots(self.anchor)
        b = model.cycle.roots(self.theta_i)
        spacing = float(a[1]/sqrt(a[0]*a[2]))
        assert abs(spacing-1)<3e-10
        measured = model.mass_today[1:]**2-model.mass_today[0]**2
        assert max(abs(measured-self.splits[1:]*sky.SCALE**2))<2e-12
        k = model.f**2*model.velocity**2/6
        v = model.cycle.v(model.today)[0]/model.critical
        return model, dict(
            theta0=model.today,theta_i=self.theta_i,anchor=self.anchor,width_MPl=self.width,
            masses_meV=(1000*model.mass_today).tolist(),b=model.cycle.b,H0_derived=model.H0,
            w_phi0=float((k-v)/(k+v)),residual=res.tolist(),
            static_gap_ratio=spacing,birth_gap_ratio=float(b[1]/sqrt(b[0]*b[2])),
            discriminant_margin=1-2*model.cycle.b/model.cycle.dmax,
        )


def exact_model(exe,directory,like,coordinate,splits,anchor,width,free):
    wb,wc,amp,tilt,tau=coordinate[:5]
    curvature=coordinate[-1] if free else .0002
    model,data=StaticClosure(curvature,splits,anchor,width).solve(like.score.source,wb,wc)
    bound=SimpleNamespace(solve=lambda *args:model)
    weight=np.array([wb,wc,model.H0,amp,tilt,tau,curvature])
    r,score,_,_=sky.run_class(exe,directory,like,weight,"closed",key=bound,precise=True)
    score.update(data,inventory=coordinate.tolist(),splits=splits.tolist())
    return r,score,model


def run(args):
    old={}
    for name,(path,tag) in BASELINES.items():
        old[name]={k.removeprefix(tag):v["retained"] for k,v in
                   json.loads((ROOT/"parameter_scans"/path).read_text())["rows"].items()
                   if k.startswith(tag)}
    releases={tag:Release(args.release_dir/f"{tag}.xz") for tag in ("SKoff","SKyes")}
    like=sky.Likelihood()
    sky.subprocess=class_timeout(args.timeout)
    started=monotonic()
    with tempfile.TemporaryDirectory(prefix="wave9-class-") as tmp,ThreadPoolExecutor(args.workers) as workers:
        def call(spec,x,s):
            return workers.submit(exact_model,args.executable,Path(tmp),like,np.array(x),np.array(s),*spec)
        families={}
        for anchor in args.anchors:
            for width in WIDTHS:
                for label in ("fixed","free"):
                    free=label=="free"
                    spec=(ANCHORS[anchor],WIDTHS[width],free)
                    seed=old[width][f"{label}|SKyes"]
                    ref,unit,lo,hi=inventory(seed,free)
                    unit,lo,hi = unit*args.trust_rescale,lo/args.trust_rescale,hi/args.trust_rescale
                    splits=np.array(seed["cosmo"]["splits"])
                    base=call(spec,ref,splits)
                    families[anchor,width,label]=(spec,ref,unit,lo,hi,splits,base,[])

        for family,entry in families.items():
            spec,ref,unit,lo,hi,s,base,columns=entry
            width_name,label=family[1:]
            if args.seeds_only:
                continue
            count=len(ref)
            for idx in range(count+2):
                x,split=ref.copy(),s.copy()
                h=.20/args.trust_rescale if idx<count else .4
                if idx<count:
                    if h>hi[idx]:
                        h=-h
                    x[idx]+=unit[idx]*h
                else:
                    split[idx-count]+=h*DS[idx-count]
                columns.append((h,call(spec,x,split)))

        def fit(name,entry,tag):
            spec,ref,unit,lo,hi,s,base,columns=entry
            table=releases[tag]
            key=f"{name[0]}|{name[1]}|{name[2]}|{tag}"
            raw=base.result()
            initial=keep=measure(raw,table)
            ref_raw=raw
            xk=np.r_[np.zeros(len(ref)),(s-CENTER)/DS]
            steps,trials=[],[]
            stop="seed-only controlled comparison" if args.seeds_only else "finite iteration budget"
            path=args.work/("-".join((*name,tag))+".json")

            def save():
                row=dict(initial=initial,retained=keep,trials=trials,steps=steps,termination=stop,
                         matched_old_total=old[name[1]][f"{name[2]}|{tag}"]["total"],
                         wall_seconds=monotonic()-started)
                path.write_text(json.dumps(row,indent=2,allow_nan=False)+"\n")
                return row

            print("seed",key,keep["total"],keep["cosmo"]["H0_derived"],flush=True)
            save()
            if columns:
                response=[(h,f.result()) for h,f in columns]
                jac=np.stack([(z[0]-ref_raw[0])/h for h,z in response],axis=-1)
                extra=np.array([[(z[2].today-ref_raw[2].today)/h,
                                 (z[2].cycle.b-ref_raw[2].cycle.b)/(2*h)] for h,z in response]).T
                for rd in range(args.rounds):
                    q,_=profiled_trial(jac,extra,raw,xk,lo,hi,len(ref),table,keep["cosmo"]["chi2"])
                    directions=[q,xk+.4*(q-xk)]
                    futures=[(p,call(spec,ref+unit*p[:len(ref)],CENTER+DS*p[-2:])) for p in directions]
                    tested=[]
                    for p,f in futures:
                        try:
                            a=f.result()
                        except TimeoutExpired:
                            continue
                        b=measure(a,table)
                        trials.append(b)
                        tested.append((b,p,a))
                    if not tested:
                        stop="CLASS proposals exceeded timeout"
                        break
                    best,p,a=min(tested,key=lambda z:z[0]["total"])
                    gain=keep["total"]-best["total"]
                    steps.append(gain)
                    print("step",key,rd,best["total"],gain,flush=True)
                    if gain<=0:
                        stop="both exact local proposals declined"
                        break
                    d=p-xk
                    if d@d>1e-16:
                        jac+=np.outer(a[0]-raw[0]-jac@d,d)/(d@d)
                        dp=[a[2].today-raw[2].today,(a[2].cycle.b-raw[2].cycle.b)/2]
                        extra+=np.outer(dp-extra@d,d)/(d@d)
                    raw,keep,xk=a,best,p
                    save()
                    if gain<.001:
                        stop="accepted score gain below .001"
                        break
            keep["texture_verification"]=verify(keep)
            return key,save()

        with ThreadPoolExecutor(len(families)*2) as managers:
            tasks=[managers.submit(fit,name,entry,tag)
                   for name,entry in families.items() for tag in releases]
            rows=dict(job.result() for job in as_completed(tasks))
    result=dict(rows=dict(sorted(rows.items())),release_sha256={k:v.sha256 for k,v in releases.items()},
                wall_seconds=monotonic()-started)
    (args.work/"static.json").write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--executable",type=Path,required=True)
    p.add_argument("--release-dir",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--workers",type=int,default=28)
    p.add_argument("--rounds",type=int,default=3)
    p.add_argument("--timeout",type=int,default=660)
    p.add_argument("--anchors",nargs="+",choices=tuple(ANCHORS),default=["Z3"])
    p.add_argument("--seeds-only",action="store_true")
    p.add_argument("--trust-rescale",type=float,default=1.)
    a=p.parse_args()
    a.work.mkdir(parents=True,exist_ok=True)
    run(a)
