"""Re-evaluate retained cyclic profiles and locally minimize the PR4 joint score."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import copy
from itertools import count
import json
from math import exp, pi
from pathlib import Path
import re
import subprocess
import tempfile
from types import SimpleNamespace

import numpy as np
from scipy.linalg import cholesky, solve_triangular
from scipy.optimize import lsq_linear
from scipy.constants import c, G, Stefan_Boltzmann

from kerr_cyclic_zero_mode_wave5_2026_12_02 import (
    CENTER, DS, ROOT, EqualStep, Release, inventory, measure, profiled_trial, sky,
)
from kerr_wave8_nieh_yan_profile_2026_12_02 import WidthClosure


from paper36_inputs import EXTERNAL

RUN_ID = count()
REFERENCE_N = 3.046  # Historical CLASS normalization for exact score replay.
NEW_N = 3.044
PACKAGES = EXTERNAL / 'cobaya_packages'
EXE = EXTERNAL / 'class-paper36/class'
SCANS = ROOT / 'data/profile_seeds'


class Planck:
    def __init__(self):
        from planckpr4lensing import PlanckPR4LensingMarged
        from cobaya.likelihoods.planck_2018_lowl.EE import EE
        from cobaya.likelihoods.planck_2018_lowl.TT import TT
        lens = PlanckPR4LensingMarged()
        assert lens.pcl_lmin == 2 and lens.pcl_lmax == 2500 and lens.nbins_used == 9
        self.lens = lens
        self.tt = TT(packages_path=str(PACKAGES))
        self.ee = EE(packages_path=str(PACKAGES))
        self.windows = (lens.bins.binning_matrix[0]+lens.linear_correction.binning_matrix[0])
        self.data = lens.bandpower_matrix[:,0,0]+lens.fid_correction.ravel()
        self.cholesky = cholesky(lens.cov,lower=True)
        fid = np.loadtxt(EXTERNAL/'planck_PR4_lensing/planckpr4lensing/data_pr4/FFP10_wdipole_lenspotentialCls.dat')
        cl = np.zeros(2501)
        ell = fid[:,0].astype(int)
        use = ell <= 2500
        cl[ell[use]]=fid[use,5]
        residual=self.lens_residual(cl)
        assert abs(-2*lens.log_likelihood({'pp':cl})-residual@residual) < 1e-9

    def lens_residual(self,lensing_dls):
        return solve_triangular(self.cholesky,self.data-self.windows@lensing_dls[2:2501],lower=True)

    def low(self,cl):
        tt = np.r_[0.,0.,cl[:28,1]]
        ee = np.r_[0.,0.,cl[:28,3]]
        return {'Commander_TT':-2*float(self.tt.log_likelihood(tt)),
                'SimAll_EE':-2*float(self.ee.log_likelihood(ee))}


def read_table(file):
    with file.open() as stream:
        header=next(line for line in stream if re.search(r'\b1:',line))
    cols={m[2].strip():int(m[1])-1 for m in re.finditer(r'\s*(\d+):(.+?)(?=\s+\d+:|$)',header)}
    return np.loadtxt(file),cols


def chi_class(exe, work, like, planck, coords, tag, free, neff, splits=None,
              count_lensing=True, nonlinear=None, mode_grid=False, retain_mode_dir=None):
    flat=tag=='FLAT'
    if flat:
        wb,wc,h0,amp,ns,tau=coords
        curv=0.
        masses=sky.fixed_masses(sky.STANDARD_MASS)
        m=None
        diagnostics={}
    else:
        wb,wc,amp,ns,tau=coords[:5]
        curv=coords[-1] if free else .0002
        closure=(WidthClosure if tag=='NY1' else EqualStep)(curv,splits)
        source=copy(like.score.source)
        hunit=1e5/(source.k.Mpc_km*1000)
        omega_photon=4*Stefan_Boltzmann*sky.T_CMB**4/(c*(3*hunit**2*c*c/(8*pi*G)))
        source.C_r=source.C_r + omega_photon*(7/8)*(4/11)**(4/3)*(neff-REFERENCE_N) * (source.r_s_m*hunit/c)**2
        m,diagnostics=closure.solve(source,wb,wc)
        h0,masses=m.H0,m.mass_today

    with tempfile.TemporaryDirectory(prefix=f'd{next(RUN_ID)}_',dir=work) as temp:
        root=Path(temp)/'c_'
        config=dict(H0=h0,omega_b=wb,omega_cdm=wc,Omega_k=-curv,
            N_ur=sky.NUR+neff-REFERENCE_N,N_ncdm=3,m_ncdm=', '.join(map(str,masses)),
            T_ncdm=', '.join([str(sky.TC_RATIO)]*3),ncdm_fluid_approximation=3,l_max_ncdm=25,
            gauge='synchronous',A_s=exp(amp)*1e-10,n_s=ns,tau_reio=tau,YHe=.2454,T_cmb=sky.T_CMB,
            output='tCl,pCl,lCl,mPk',l_max_scalars=2508,lensing='yes',P_k_max_h__Mpc=12.,
            z_pk=', '.join(map(str,np.unique(sky.growth_grid()))),root=root,thermodynamics_verbose=1,
            **{'write background':'yes'})
        if m is not None:
            cp=m.cycle
            config.update(input_verbose=1,Omega_Lambda=0,Omega_fld=0,Omega_scf=-1,
                scf_tuning_index=1,attractor_ic_scf='no',
                scf_parameters=', '.join(map(str,(4,sky.CW_FACTOR/m.critical,m.f,
                    cp.s1,cp.s2,cp.dmin,cp.b,m.f*m.theta_i,0))))
        if nonlinear:
            config['non linear']=nonlinear
        if mode_grid:
            config['k_output_values']=', '.join(map(str,np.geomspace(1e-4,10,25)*(h0/100)))
            config['get_perturbations_in_current_gauge']='yes'
        ini=root.with_suffix('.ini')
        ini.write_text('\n'.join(f'{key.replace("__","/")} = {value}' for key,value in config.items())+'\n')
        result=subprocess.run([str(exe),str(ini)],cwd=exe.parent,capture_output=True,text=True,timeout=740)
        if result.returncode:
            raise RuntimeError(result.stdout[-4500:]+result.stderr[-2500:])
        spectra,scols=read_table(Path(str(root)+'00_cl_lensed.dat'))
        pp_col=next(v for k,v in scols.items() if k.lower() in ('pp','phiphi'))
        ell=spectra[:2507,0].astype(int)
        cl=spectra[:2507,[0,1,3,2]].copy()
        cl[:,1:]*=sky.CONVERSION
        dpp=np.r_[0.,0.,spectra[:2507,pp_col]*ell*(ell+1)]
        lens=planck.lens_residual(dpp)
        back,cols=read_table(Path(str(root)+'00_background.dat'))
        cols['H']=next(v for k,v in cols.items() if k.startswith('H '))
        rd=float(re.search(r'with comoving sound horizon rs = ([\d.]+)',result.stdout)[1])
        growth=sky.parse_growth(root)
        residual,terms,fg=like.residual(cl,back,cols,rd,growth,tau)
        if count_lensing:
            residual=np.r_[residual,lens]
            terms['PR4']=float(lens@lens)
        rho_m=sum(back[-1,v] for k,v in cols.items() if k.startswith(('(.)rho_b','(.)rho_cdm','(.)rho_ncdm')))
        h0_class=back[-1,cols['H']]*c/1000
        if rho_m<=0:
            raise RuntimeError(f'Background density columns not found: {cols}')
        omega_m=rho_m/back[-1,cols['H']]**2
        sigma8=next(row['sigma8'] for row in growth if row['z']==0)
        out=dict(chi2=float(residual@residual),parts=terms,PR4=float(lens@lens),lowell=planck.low(cl),
                 lowell_Dl=cl[:28].tolist(),pp_bins=(planck.data-planck.cholesky@lens).tolist(),
                 H0=h0_class,Omega_k=-curv,Omega_m=omega_m,sigma8=sigma8,S8=sigma8*np.sqrt(omega_m/.3),
                 fsigma8=fg,rd_Mpc=rd,sum_mnu=float(sum(masses)),neff=neff,weights=list(map(float,coords)),
                 mode_grid=mode_grid,nonlinear=nonlinear)
        if m is not None:
            out.update(diagnostics,inventory=np.asarray(coords).tolist(),splits=np.asarray(splits).tolist())
            phicol=next(v for k,v in cols.items() if k.startswith('phi_scf'))
            theta_class=back[-1,phicol]/m.f
            amp_ratio=float(re.search(r"found 'scf_shooting_parameter = ([^']+)'",result.stdout)[1])/(sky.CW_FACTOR/m.critical)
            if abs(theta_class-m.today)>2e-4 or abs(amp_ratio-1)>5e-4:
                raise RuntimeError(('CLASS closure drift',theta_class,m.today,amp_ratio))
            out.update(theta_CLASS=theta_class,amp_shooting_ratio=amp_ratio)
        if mode_grid:
            from kerr_day1_stability_2026_12_02 import read_modes
            out['mode_diagnostics']=read_modes(root,retain_mode_dir)
    return residual,out,m


def source_rows():
    f4=json.loads((SCANS/'kerr_cyclic_zero_mode_wave4_joint_results_2026_12_02.json').read_text())['rows']
    w5=json.loads((SCANS/'kerr_cyclic_zero_mode_wave5_equal_step_joint_results_2026_12_02.json').read_text())['rows']
    w8=json.loads((SCANS/'kerr_wave8_nieh_yan_joint_class_reprofile_2026_12_02.json').read_text())['rows']
    return {(tag,curv,lab): row for lab in ('SKoff','SKyes') for tag,curv,row in (
        ('FLAT','fixed',f4[f'flat|{lab}']['best']),
        *((tag,curv,tab[f'{prefix}{curv}|{lab}']['retained'])
          for tag,tab,prefix in [('H1',w5,''),('NY1',w8,'nominal|')] for curv in ('fixed','free')))}


def run(args):
    like,planck=sky.Likelihood(),Planck()
    old=source_rows()
    releases={name:Release(args.release_dir/f'{name}.xz') for name in ('SKoff','SKyes')}
    args.work.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='day1-class-',dir=args.work) as temp, ThreadPoolExecutor(args.workers) as pool:
        directory=Path(temp)
        def spec(tag,curv,lab):
            oldrow=old[tag,curv,lab]
            if tag=='FLAT':
                x=np.array(oldrow['cosmo']['weights']); unit=sky.STEPS
                return x,unit,(sky.LO-x)/unit,(sky.HI-x)/unit,None
            x,unit,lo,hi=inventory(oldrow,curv=='free')
            return x,unit,lo,hi,np.array(oldrow['cosmo']['splits'])

        def call(tag,curv,neff,x,s,**options):
            return pool.submit(chi_class,args.executable,directory,like,planck,x,tag,curv=='free',neff,s,**options)

        def score(raw,tag,lab):
            if tag=='FLAT':
                skyrow=raw[1]
                t=old[tag,'fixed',lab]['terrestrial']
                return dict(cosmo=skyrow,terrestrial=t,total=skyrow['chi2']+t['score'])
            return measure(raw,releases[lab])

        seeds={}
        for tag,curv,lab in (() if args.what=='h1' else old):
            x,_,_,_,s=spec(tag,curv,lab)
            options={}
            if args.modes and lab=='SKyes' and curv=='fixed':
                options['mode_grid']=True
            seeds[tag,curv,lab]=call(tag,curv,REFERENCE_N,x,s,count_lensing=False,**options)
        saved={}
        def save(key,value):
            (args.work/(key+'.json')).write_text(json.dumps(value,indent=2,allow_nan=False)+'\n')
            return value

        families=[]
        if args.what in ('all','h1'):
            variants=([('FLAT','fixed',NEW_N),('NY1','fixed',NEW_N),('NY1','free',NEW_N),
                       ('FLAT','fixed',NEW_N+.125),('NY1','fixed',NEW_N+.125)] if args.what=='all'
                      else [('H1','fixed',NEW_N),('H1','free',NEW_N)])
            for tag,curv,neff in variants:
                labs=('SKoff','SKyes') if neff==NEW_N else ('SKyes',)
                x,unit,lo,hi,s=spec(tag,curv,'SKyes')
                if neff>NEW_N:
                    # Include a directional warm start in the extra-radiation family.
                    x=x.copy(); x[1]+=.0014
                    if tag=='FLAT': x[2]+=.65
                    _,_,a,b,_=spec(tag,curv,'SKyes'); lo=a-(x-spec(tag,curv,'SKyes')[0])/unit; hi=b-(x-spec(tag,curv,'SKyes')[0])/unit
                jobs={}
                for lab in labs:
                    xl,_,al,ah,sl=spec(tag,curv,lab)
                    if lab=='SKyes':
                        xl,al,ah=x,lo,hi
                    jobs[lab]=(xl,al,ah,sl,call(tag,curv,neff,xl,sl))
                columns=[]
                for i in range(len(x)+(0 if s is None else 2)):
                    xi=x.copy(); si=None if s is None else s.copy()
                    q=.15
                    if i<len(x):
                        if hi[i]<q:q=-q
                        xi[i]+=q*unit[i]
                    else:
                        q=.25
                        si[i-len(x)]+=q*DS[i-len(x)]
                    columns.append((q,call(tag,curv,neff,xi,si)))
                families.append((tag,curv,neff,x,unit,s,jobs,columns))

        def persist_seed(key,future):
            tag,curv,lab=key
            raw=future.result()
            evaluation=score(raw,tag,lab)
            evaluation['archive_total']=old[key]['total']
            name='retained|'+'|'.join(key)
            print(name,evaluation['total'],evaluation['cosmo']['PR4'],flush=True)
            return name,save(name,evaluation)

        def fit(family,lab):
            tag,curv,neff,x,unit,s,jobs,cols=family
            xl,lo,hi,sl,seed=jobs[lab]
            raw=seed.result(); keep=initial=score(raw,tag,lab)
            print('start',tag,curv,lab,neff,keep['total'],flush=True)
            shared=jobs['SKyes'][-1].result()
            displaced=[(q,res.result()) for q,res in cols]
            jac=np.stack([(e[0]-shared[0])/q for q,e in displaced],axis=-1)
            extra=None if s is None else np.array([[(e[2].today-shared[2].today)/q,
                    (e[2].cycle.b-shared[2].cycle.b)/(2*q)] for q,e in displaced]).T
            qnow=np.zeros(len(xl)) if sl is None else np.r_[np.zeros(len(xl)),(sl-CENTER)/DS]
            scores=[]
            reason='finite local iteration budget'
            for _ in range(args.rounds):
                if s is None:
                    delta=lsq_linear(jac,-raw[0],bounds=(np.maximum(lo-qnow,-.5),np.minimum(hi-qnow,.5)),tol=1e-10).x
                    target=qnow+delta
                else:
                    target,_=profiled_trial(jac,extra,raw,qnow,lo,hi,len(xl),releases[lab],keep['cosmo']['chi2'])
                trials=[]
                for q in [target,qnow+.4*(target-qnow)]:
                    qsplit=None if s is None else CENTER+DS*q[-2:]
                    trials.append((q,call(tag,curv,neff,xl+unit*q[:len(xl)],qsplit)))
                evaluated=[]
                for q,future in trials:
                    try:
                        nxt=future.result(); evaluated.append((score(nxt,tag,lab),q,nxt))
                    except (subprocess.TimeoutExpired,RuntimeError,ValueError) as exc:
                        print('proposal failed',tag,curv,lab,neff,str(exc)[-350:],flush=True)
                if not evaluated:
                    reason='no valid CLASS proposal'; break
                best,q,nxt=min(evaluated,key=lambda raw:raw[0]['total'])
                gain=keep['total']-best['total']
                scores.append(dict(gain=gain,exact=[v[0] for v in evaluated]))
                print('trial',tag,curv,lab,neff,best['total'],gain,flush=True)
                if gain<=0:
                    reason='both exact proposals declined'; break
                d=q-qnow
                jac+=np.outer(nxt[0]-raw[0]-jac@d,d)/(d@d)
                if extra is not None:
                    e=[nxt[2].today-raw[2].today,(nxt[2].cycle.b-raw[2].cycle.b)/2]
                    extra+=np.outer(e-extra@d,d)/(d@d)
                raw,keep,qnow=nxt,best,q
                if gain<.001:
                    reason='accepted improvement below .001'; break
            name='polished|'+'|'.join((tag,curv,lab,f'{neff:.3f}'))
            return name,save(name,dict(initial=initial,retained=keep,trials=scores,termination=reason))

        with ThreadPoolExecutor(len(seeds)+sum(len(f[6]) for f in families)) as managers:
            pending=[managers.submit(persist_seed,k,v) for k,v in seeds.items()]
            pending.extend(managers.submit(fit,f,lab) for f in families for lab in f[6])
            for future in as_completed(pending):
                name,value=future.result(); saved[name]=value
        save('summary',dict(rows=saved,releases={k:r.sha256 for k,r in releases.items()}))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--executable',type=Path,default=EXE)
    p.add_argument('--work',type=Path,required=True)
    p.add_argument('--release-dir',type=Path,default=EXTERNAL / 'NuFIT53')
    p.add_argument('--workers',type=int,default=27)
    p.add_argument('--rounds',type=int,default=3)
    p.add_argument('--what',choices=('all','retained','h1'),default='all')
    p.add_argument('--modes',action='store_true')
    run(p.parse_args())
