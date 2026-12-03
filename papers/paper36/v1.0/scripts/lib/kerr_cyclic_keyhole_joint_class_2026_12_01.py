"""Bounded common CLASS likelihood and active-relic chemical-potential controls."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from itertools import count
import json
from pathlib import Path
from math import pi, sqrt, exp
import shutil
import subprocess
import sys
import tempfile
import re

import numpy as np
import pandas as pd
from scipy.constants import Boltzmann, c, elementary_charge
from scipy.linalg import cholesky, solve_triangular
from scipy.interpolate import CubicSpline
from scipy.optimize import brentq, least_squares
from scipy.integrate import quad
from scipy.special import expit

from kerr_cyclic_dirac_cw_background_2026_12_01 import CW_FACTOR, TEMPERATURE, SCALE, SPLITS
from kerr_cyclic_keyhole_2026_12_01 import Keyhole, texture, selected_peak
from paper36_inputs import verify, PANTHEON, COVARIANCE
from kerr_nieh_yan_latch_sky_2026_12_01 import BOSS
from kerr_route_a_holst_class_2026_12_01 import LITE, CONVERSION, T_CMB, parse_growth, growth_grid
from kerr_route_a_vcdm_regular_width_2026_12_01 import Scores
from kerr_route_a_vcdm_closed_turn_2026_12_01 import pantheon
import schwarzschild_q161_geometric_deficit_2026_11_30 as ng

STANDARD_MASS=.06
COUNTER=count()
CAL=1.
TC_RATIO=TEMPERATURE*elementary_charge/(Boltzmann*T_CMB)
NUR=3.046-3*(TC_RATIO/(4/11)**(1/3))**4

# Units are physical density, H0 or meV, ln(1e10 A_s), tilt and reionization depth.
REFERENCE=np.array([.02237,.120,67.7,3.047,.966,.055])
STEPS=np.array([.00040,.004,2.,.035,.014,.022])
LO=np.array([.020,.10,58.,2.8,.90,.015])
HI=np.array([.025,.15,76.,3.3,1.03,.115])


def build(directory,base):
    if base:
        shutil.copytree(base,directory,ignore=shutil.ignore_patterns('build','class'))
    else:
        raise ValueError("Supply a built CLASS source tree")
    path=directory/'source/background.c'
    s=path.read_text()
    a='  double angle=phi/f, q=(s1*s1-3.*s2)/9., ctr=s1/3.;'
    b='''  static __thread int initialized=0;
  static __thread double xphi, params[5], cache[3][3];
  if (initialized && phi==xphi && params[0]==f && params[1]==s1 &&
      params[2]==s2 && params[3]==d0 && params[4]==b) {
    for (int i=0;i<3;i++) {
      lam[i]=cache[0][i]; first[i]=cache[1][i]; second[i]=cache[2][i];
    }
    return;
  }
  initialized=1; xphi=phi;
  params[0]=f; params[1]=s1; params[2]=s2; params[3]=d0; params[4]=b;
'''
    s=s.replace(a,b+a,1)
    a='    second[i]=(-b*cos(angle)/(f*f)-(6.*lam[i]-2.*s1)*first[i]*first[i])/k;'
    assert s.count(a)==1
    s=s.replace(a,a+'\n    cache[0][i]=lam[i]; cache[1][i]=first[i]; cache[2][i]=second[i];')
    path.write_text(s)
    out=subprocess.run(['make','-j','12','class'],cwd=directory,capture_output=True,text=True,timeout=180)
    if out.returncode:
        raise RuntimeError(out.stderr[-4000:])
    return directory/'class'


def fixed_masses(total):
    mass=SCALE*np.sqrt(SPLITS)
    light=brentq(lambda t:np.sqrt(mass**2+t*t).sum()-total,0,.10,xtol=1e-15)
    return np.sqrt(mass**2+light*light)


def ocean_moments(xi, masses=None, redshifts=(0.,1090.,1e9)):
    if masses is None:
        masses=fixed_masses(STANDARD_MASS)
    def moments(z):
        t=TEMPERATURE*(1+z)
        rho=pressure=0.
        for m in masses:
            def f(q):
                return expit(xi-q)+expit(-xi-q)
            rho+=quad(lambda q:q*q*np.hypot(q,m/t)*f(q),0,75,epsabs=1e-10)[0]
            pressure+=quad(lambda q:q**4/np.hypot(q,m/t)*f(q),0,75,epsabs=1e-10)[0]/3
        return dict(z=z,w=pressure/rho,rho_ev4=rho*t**4/(2*pi*pi))
    return dict(xi=xi,Delta_Neff=3*(30/7*(xi/pi)**2+15/7*(xi/pi)**4),
                moments=[moments(z) for z in redshifts])


class Likelihood:
    def __init__(self):
        self.score=Scores()
        verify(PANTHEON)
        verify(COVARIANCE)
        table=pd.read_csv(ng.q161.DATA,sep=r'\s+')
        take=np.flatnonzero(table.zHD.to_numpy()>.01)
        self.z,hel,mb=table.iloc[take][['zHD','zHEL','m_b_corr']].to_numpy().T
        self.log_hel=np.log10(1+hel)
        cov=pantheon.load_covariance(ng.q161.COV)[np.ix_(take,take)]
        self.sn_cov=cholesky(cov,lower=True)
        self.ones=self.whiten_sn(np.ones_like(mb))
        self.ones/=np.linalg.norm(self.ones)
        self.sn=self.whiten_sn(mb-5*self.log_hel)
        self.bao_cov=cholesky(self.score.covariance,lower=True)
        obs=np.loadtxt(BOSS/'final_consensus_results_dM_Hz_fsig.txt',dtype=str)
        cov=np.loadtxt(BOSS/'final_consensus_covtot_dM_Hz_fsig.txt')
        ids=np.flatnonzero(obs[:,1]=='fsig8')
        self.growth_z=obs[ids,0].astype(float)
        self.growth=obs[ids,2].astype(float)
        self.growth_cov=cholesky(cov[np.ix_(ids,ids)],lower=True)
        sys.path.insert(0,str(LITE))
        from planck_lite_py import PlanckLitePy
        self.lite=PlanckLitePy(data_directory=str(LITE/'data'),year=2018,spectra='TTTEEE')
        self.planck_cov=cholesky(self.lite.fisher,lower=False)
        windows=[]
        for n in (self.lite.nbintt,self.lite.nbinte,self.lite.nbinee):
            window=np.zeros((n,2507))
            for i,(l,r) in enumerate(zip(self.lite.blmin[:n],self.lite.blmax[:n])):
                ell=np.arange(l+30,r+31)
                window[i,ell-2]=self.lite.bin_w[l:r+1]*2*pi/(ell*(ell+1))
            windows.append(window)
        self.windows=windows

    def whiten_sn(self,v):
        return solve_triangular(self.sn_cov,v,lower=True,check_finite=False)

    def residual(self,spectra,back,z_columns,drag,growth,tau):
        z=back[::-1,0]
        dm=CubicSpline(z,back[::-1,z_columns['ang.diam.dist.']]* (1+z))
        hub=CubicSpline(z,back[::-1,z_columns['H']])
        r=self.sn-self.whiten_sn(5*np.log10(dm(self.z)))
        sn=r-self.ones*(self.ones@r)
        pred=np.column_stack([dm(self.score.z),1/hub(self.score.z)]).ravel()/drag
        bao=solve_triangular(self.bao_cov,self.score.y-pred,lower=True)
        fg=np.array([{p['z']:p['fsigma8'] for p in growth}[k] for k in self.growth_z])
        rsd=solve_triangular(self.growth_cov,self.growth-fg,lower=True)
        spec=np.concatenate([window@col for window,col in zip(self.windows,spectra[:,1:].T)])
        plik=self.planck_cov@(self.lite.X_data-spec/CAL**2)
        expected=-2*self.lite.loglike(*spectra[:,1:].T,ellmin=2)
        assert abs(plik@plik-expected)<2e-7
        prior=np.array([(tau-.0544)/.0073])
        components=dict(plik=float(plik@plik),tau=float(prior@prior),SN=float(sn@sn),
                        BAO=float(bao@bao),BOSS=float(rsd@rsd))
        return np.r_[plik,prior,sn,bao,rsd],components,fg.tolist()


def run_class(executable,directory,likelihood,parameters,kind,*,key=None,masses=None,xi=0,precise=False):
    wb,wc,third,scalar,tilt,tau=parameters[:6]
    curvature=0. if kind=='flat' else (-.0002 if len(parameters)==6 else -parameters[6])
    number=next(COUNTER)
    with tempfile.TemporaryDirectory(prefix=f'c{number}_',dir=directory) as temp:
        root=Path(temp)/'c_'
        phase=None
        if key is not None:
            phase=key.solve(likelihood.score.source,kind,wb,wc,third)
            masses=phase.mass_today
        if masses is None:
            masses=fixed_masses(STANDARD_MASS)
        config=dict(H0=phase.H0 if phase else third,omega_b=wb,omega_cdm=wc,Omega_k=curvature,
            N_ur=NUR,N_ncdm=3,m_ncdm=', '.join(map(str,masses)),T_ncdm=', '.join([str(TC_RATIO)]*3),
            ksi_ncdm=', '.join([str(xi)]*3),
            ncdm_fluid_approximation=3,l_max_ncdm=25 if precise else 17,
            gauge='synchronous',A_s=exp(scalar)*1e-10,n_s=tilt,tau_reio=tau,YHe=.2454,T_cmb=T_CMB,
            output='tCl,pCl,lCl,mPk',l_max_scalars=2508,lensing='yes',P_k_max_h__Mpc=12. if precise else 3.,
            z_pk=', '.join(map(str,np.unique(growth_grid()))),root=root,thermodynamics_verbose=1,
            **{'write background':'yes'})
        if phase:
            cp=phase.cycle
            config.update(input_verbose=1,Omega_Lambda=0,Omega_fld=0,Omega_scf=-1,
                scf_tuning_index=1,attractor_ic_scf='no',
                scf_parameters=', '.join(map(str,(4,CW_FACTOR/phase.critical,phase.f,
                    cp.s1,cp.s2,cp.dmin,cp.b,phase.f*phase.theta_i,0))))
        ini=root.with_suffix('.ini')
        ini.write_text('\n'.join(f'{key.replace("__","/")} = {val}' for key,val in config.items())+'\n')
        command=subprocess.run([str(executable),str(ini)],cwd=executable.parent,
                              capture_output=True,text=True,timeout=210)
        if command.returncode:
            raise ValueError(command.stdout[-3700:]+command.stderr[-1000:])
        cl=np.loadtxt(str(root)+'00_cl_lensed.dat')[:2507,[0,1,3,2]]
        cl[:,1:]*=CONVERSION
        bfile=Path(str(root)+'00_background.dat')
        b=np.loadtxt(bfile)
        with bfile.open() as src:
            header=next(line for line in src if 'ang.diam.dist.' in line)
        cols={m[2].strip():int(m[1])-1 for m in re.finditer(r'\s*(\d+):(.+?)(?=\s+\d+:|$)',header)}
        hcol=next(k for k in cols if k.startswith('H '))
        cols['H']=cols[hcol]
        h0=b[-1,cols['H']]*c/1000
        rd=float(re.search(r'with comoving sound horizon rs = ([\d.]+)',command.stdout)[1])
        angles=float(re.search(r'100\*theta_s = ([\d.]+)',command.stdout)[1])
        growth=parse_growth(root)
        residual,components,fg=likelihood.residual(cl,b,cols,rd,growth,tau)
        detail=dict(chi2=(residual@residual),H0=h0,Omega_k=curvature,weights=parameters.tolist(),
                    rd_Mpc=rd,theta_s_100=angles,parts=components,fsigma8=fg,sum_mnu=sum(masses))
        if phase:
            phicol=next(k for k in cols if k.startswith('phi_scf'))
            class_theta=b[-1,cols[phicol]]/phase.f
            amp=float(re.search(r"found 'scf_shooting_parameter = ([^']+)'",command.stdout)[1])
            detail.update(theta0=phase.today,theta_CLASS=class_theta,amp_shooting_ratio=amp/(CW_FACTOR/phase.critical))
            if abs(class_theta-phase.today)>2e-4 or abs(amp/(CW_FACTOR/phase.critical)-1)>5e-4:
                raise ValueError('CLASS closure drift',detail)
    return residual,detail,cl,phase


def optimize(pool,solver,kind,start,rounds=4):
    base=REFERENCE.copy()
    step=STEPS.copy()
    lo=LO.copy()
    hi=HI.copy()
    if kind in ('N-H1','N-NY'):
        base[2],step[2],lo[2],hi[2]=(10.,2.0,4.5,21.)
    if kind=='closed_free':
        base,step,lo,hi=(np.r_[a,b] for a,b in zip((base,step,lo,hi),(.002,.012,0.,.06)))
    l,u=(lo-base)/step,(hi-base)/step
    x0=np.clip((start-base)/step,l,u)
    measurements={}
    def evaluate(x):
        key=tuple(x)
        if key not in measurements:
            try:
                measurements[key]=solver(base+step*x)
            except ValueError as e:
                print(kind,'invalid geometry',e, file=sys.stderr,flush=True)
                return None
        return measurements[key]

    first=evaluate(x0)
    if first is None:
        raise ValueError('Invalid start',kind,start)
    def fun(x):
        out=evaluate(x)
        if out is None:
            return first[0]+1e3
        print(kind,'iteration',len(measurements),f'{out[1]["chi2"]:.5f}',out[1]['weights'],file=sys.stderr,flush=True)
        return out[0]

    def jac(x):
        unit=np.eye(len(x))
        increments=np.where(x+.035<=u,.035,-.035)
        tests=x+unit*increments[:,None]
        f0=fun(x)
        f=list(pool.map(evaluate,tests))
        if any(r is None for r in f):
            raise ValueError('Derivative reached a boundary of the texture')
        return (np.stack([r[0] for r in f])-f0).T/increments

    result=least_squares(fun,x0,jac=jac,bounds=(l,u),max_nfev=rounds,
                         ftol=1e-6,xtol=6e-5,gtol=.015,x_scale='jac')
    best=min(measurements.values(),key=lambda item:item[1]['chi2'])
    best[1].update(evaluations=len(measurements),success=bool(result.success),
                   termination=result.message,projected_optimality=float(result.optimality))
    return best


def run(args):
    like=Likelihood()
    with tempfile.TemporaryDirectory(prefix='keyhole-eval-') as tmp:
        directory=Path(tmp)
        exe=args.executable or build(directory/'source',args.base)
        key=Keyhole() if args.kind in ('N-H1','N-NY') else None
        masses=fixed_masses(args.sum_mass)
        start=np.array(args.start or REFERENCE)
        if args.start is None and key:
            start[2]=8.9 if args.kind=='N-H1' else 14.
        if args.kind=='closed_free' and start.size==6:
            start=np.r_[start,.002]
        def solver(x,**opts):
            return run_class(exe,directory,like,x,args.kind,key=key,masses=masses,**opts)
        with ThreadPoolExecutor(args.workers) as pool:
            if args.xi is not None:
                fitted=solver(start,xi=args.xi,precise=True)
            elif args.rounds==0:
                fitted=solver(start,precise=True)
            else:
                fitted=optimize(pool,solver,args.kind,start,args.rounds)
        output=fitted[1]
        if args.rounds and args.xi is None:
            _,fine,cls,phase=solver(np.array(output['weights']),precise=True)
            fine['coarse_chi2']=output['chi2']
            fine.update({k:output[k] for k in ('evaluations','success','termination','projected_optimality')})
            output=fine
        else:
            cls,phase=fitted[2:]
        if phase:
            output['texture']=texture(phase,phase.today)
            output['future']=phase.future()
            v=phase.cycle.v(phase.today)[0]/phase.critical
            k=phase.f**2*phase.velocity**2/6
            output.update(w0=(k-v)/(k+v),Vtop=phase.cycle.top,Vtoday=v*phase.critical)
        print(json.dumps(output,default=lambda x:x.tolist(),indent=2,allow_nan=False))
        if args.spectra:
            np.save(args.spectra,cls)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('kind',choices=('flat','closed','closed_free','N-H1','N-NY'))
    p.add_argument('--executable',type=Path)
    p.add_argument('--base',type=Path)
    p.add_argument('--compile-at',type=Path)
    p.add_argument('--spectra',type=Path)
    p.add_argument('--rounds',type=int,default=4)
    p.add_argument('--workers',type=int,default=7)
    p.add_argument('--sum-mass',type=float,default=STANDARD_MASS)
    p.add_argument('--xi',type=float)
    p.add_argument('--start',type=float,nargs='+')
    flags=p.parse_args()
    if flags.compile_at:
        print(build(flags.compile_at,flags.base))
    else:
        run(flags)
