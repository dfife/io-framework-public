"""Independent equal-step algebra and nearer-flat CLASS checks."""
from concurrent.futures import ThreadPoolExecutor
import argparse
import json
from pathlib import Path
import tempfile

import numpy as np
from numpy.polynomial import Polynomial

from kerr_cyclic_zero_mode_wave5_2026_12_02 import (
    CENTER, GAMMA, GAMMA_ALT, WAVE4, EqualStep, Release, SCALE, birth_cycle,
    class_timeout, exact_model, inventory, lab_fit, mass_splits, measure,
    ridge_factor, sky, splits_from_lab, verify,
)


def algebraic_roots(cosmo):
    splits=mass_splits(*cosmo['splits'])
    a,b=splits[1:]
    x=Polynomial([0.,1.])
    s1=3*x+a+b
    s2=3*x*x+2*(a+b)*x+a*b
    d=x*(x+a)*(x+b)
    phase=cosmo['theta_i']
    ratio=float(ridge_factor(phase)/ridge_factor(cosmo['theta0']))
    coefficients=(s2**3-ratio*s1**3*d).coef
    solutions=Polynomial(coefficients).roots()
    positive=[]
    admissible=[]
    for y in sorted(float(z.real) for z in solutions if abs(z.imag)<1e-10 and z.real>0.):
        m1=float(1e3*SCALE*np.sqrt(y))
        positive.append(m1)
        try:
            birth_cycle(y,splits,phase)
        except ValueError:
            continue
        admissible.append(m1)
    if not admissible or min(abs(m-cosmo['masses_meV'][0]) for m in admissible)>2e-8:
        raise ValueError('fixed-phase polynomial did not recover evolved mass')
    return dict(all_positive_m1_meV=positive,full_circle_admissible_m1_meV=admissible)


def fast_controls():
    src=sky.Scores().source
    settings=[
        ('reference',CENTER,GAMMA),('alternate_gamma',CENTER,GAMMA_ALT),
        ('solar_plus',CENTER+[2.1e-6,0],GAMMA),('solar_minus',CENTER-[2.1e-6,0],GAMMA),
        ('atmospheric_plus',CENTER+[0,2.7e-5],GAMMA),('atmospheric_minus',CENTER-[0,2.7e-5],GAMMA),
    ]
    rows={}
    for label,splits,gamma in settings:
        _,row=EqualStep(.0002,splits,gamma).solve(src,.02237,.120)
        row['splits']=splits.tolist()
        row['static_equal_step_roots']=algebraic_roots(row)
        rows[label]=row
    return rows


def nearer_flat(executable,release_dir,curvature):
    releases={k:Release(release_dir/f'{k}.xz') for k in ('SKoff','SKyes')}
    old=json.loads(WAVE4.read_text())['rows']
    likelihood=sky.Likelihood()
    sky.subprocess=class_timeout(325)
    with tempfile.TemporaryDirectory(prefix='wave5-nearer-flat-') as directory:
        def probe(tag,release):
            old_row=old[f'Z-H1-free|{tag}']['best']
            coordinates,*_=inventory(old_row,True)
            coordinates[-1]=curvature
            model,_=EqualStep(curvature,splits_from_lab(old_row['terrestrial']['lab'])).solve(
                likelihood.score.source,*coordinates[:2])
            terrestrial=lab_fit(release,model.today,model.cycle.b/2)
            raw=exact_model(executable,Path(directory),likelihood,coordinates,
                            splits_from_lab(terrestrial['lab']),True)
            row=measure(raw,release)
            row['future']=raw[2].future()
            row['texture_verification']=verify(row)
            row['static_equal_step_roots']=algebraic_roots(row['cosmo'])
            return row
        with ThreadPoolExecutor(2) as pool:
            jobs={tag:pool.submit(probe,tag,release) for tag,release in releases.items()}
            return {tag:f.result() for tag,f in jobs.items()}


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--executable',type=Path)
    cli.add_argument('--release-dir',type=Path)
    cli.add_argument('--curvature',type=float,default=1e-6)
    args=cli.parse_args()
    result=(nearer_flat(args.executable,args.release_dir,args.curvature) if args.executable
            else fast_controls())
    print(json.dumps(result,indent=2,allow_nan=False))
