"""Collisionless susceptibility and source-bound CLASS perturbation diagnostics."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import numpy as np
from scipy.special import roots_legendre, expit
from scipy.constants import hbar, elementary_charge, c

from kerr_cyclic_dirac_cw_background_2026_12_01 import CW_FACTOR, SCALE, TEMPERATURE
from kerr_day1_pr4_lensing_2026_12_02 import (
    EXE, Planck, REFERENCE_N,
    WidthClosure, EqualStep, ROOT, chi_class, read_table, sky, source_rows,
)


def susceptibility(model):
    z=np.expm1(np.linspace(0,np.log1p(1100),2401))
    a=1/(1+z)
    theta,v=model.history(-np.log1p(z))
    cycle=model.cycle
    lam=cycle.roots(theta)
    others=np.roll(lam,1,axis=-1),np.roll(lam,2,axis=-1)
    gap=(lam-others[0])*(lam-others[1])
    d1=-cycle.b*np.sin(theta[:,None])/gap
    d2=(-cycle.b*np.cos(theta[:,None])-(6*lam-2*cycle.s1)*d1*d1)/gap
    beta=d1/(2*model.f*lam)
    m2=SCALE**2*lam
    T=TEMPERATURE*(1+z[:,None,None])
    q,qw=roots_legendre(128)
    q,qw=(q+1)*30,qw*30
    f=expit(-q)
    energy=np.sqrt(q*q+m2[:,:,None]/T**2)
    E2=model.e2(a,theta,v)
    F=3/(np.pi**2*model.critical*E2)
    w=F[:,None]*T[:,:,0]**4*np.sum(qw*q*q*f*energy,axis=2)/3
    pressure=F[:,None]*T[:,:,0]**4*np.sum(qw*q**4*f/energy,axis=2)/9
    susceptibility=(F[:,None]*beta*beta*m2*m2*np.sum(qw*q/energy*f*(1-f),axis=2))
    alpha=.5*SCALE**2*d1[:,:,None]/T**2
    alpha2=.5*SCALE**2*d2[:,:,None]/T**2
    d2r=T[:,:,0]**4*np.sum(qw*q*q*f*(alpha2/energy-alpha*alpha/energy**3),axis=2)/np.pi**2
    d2v=-CW_FACTOR*np.sum((2*np.log(lam)+3)*d1*d1+(2*np.log(lam)+1)*lam*d2,axis=1)
    mass=3*(d2v+np.sum(d2r,axis=1))/(model.f*model.f*model.critical*E2)
    exchange=np.sum(w*np.abs(beta)*(1-3*pressure/w),axis=1)
    kcrit=np.sqrt(np.maximum(0,np.sum(susceptibility,axis=1)-mass))
    # k/(aH/c) with k in h/Mpc.
    kcrit_hMpc=kcrit*a*np.sqrt(E2)*100/299792.458
    # Conservative flavor-basis rotation ratios for a one-link phase and q<=60.
    gaps=np.min(np.diff(m2,axis=1),axis=1)
    gap_energy=gaps/(2*np.sqrt(m2[:,-1]+(60*T[:,0,0])**2))
    rotation_bound=2*np.sum(m2,axis=1)/gaps
    time_eV=hbar*model.H_SI*abs(v)/elementary_charge
    gradient_eV=(hbar*c/elementary_charge)*(10*model.H0/100)/(3.0856775814913673e22)/a
    adiabatic=dict(q_upper=60,min_gap_eV=float(min(gap_energy)),
        max_time_ratio=float(max(rotation_bound*time_eV/gap_energy)),
        max_gradient_ratio_for_unit_theta=float(max(rotation_bound*gradient_eV/gap_energy)))
    return dict(flavor_basis_adiabatic=adiabatic,beta_abs_max=np.max(abs(beta),axis=0).tolist(),
                beta_sq_max=np.max(beta*beta,axis=0).tolist(),
                beta_today=beta[0].tolist(),omega_nu_today=w[0].tolist(),
                w_nu_today=(pressure/w)[0].tolist(),
                omega_trace_weighted_abs_beta_max=float(np.max(exchange)),
                susceptibility_over_H2_max_per_species=np.max(susceptibility,axis=0).tolist(),
                susceptibility_sum_over_H2_max=float(np.max(np.sum(susceptibility,axis=1))),
                mass_eff_over_H2_range=[float(np.min(mass)),float(np.max(mass))],
                kcrit_over_aH_max=float(np.max(kcrit)),kcrit_hMpc_max=float(np.max(kcrit_hMpc)),
                samples=[[float(z[i]),*beta[i].tolist(),float(mass[i]),
                          float(sum(susceptibility[i])),float(kcrit_hMpc[i])] for i in range(len(z))])


def build_diagnostics(source,target):
    if (target/'class').is_file():
        return target/'class'
    shutil.copytree(source,target,ignore=shutil.ignore_patterns('build','class','.git'))
    path=target/'source/perturbations.c'
    text=path.read_text()
    marker='        ppw->delta_m += 3. *ppw->pvecback[pba->index_bg_a]*ppw->pvecback[pba->index_bg_H] * ppw->theta_m/k2;'
    replacement='''        double fac_m = 3.*ppw->pvecback[pba->index_bg_a]*ppw->pvecback[pba->index_bg_H];
        if (ny_active(pba)) {
          double rho_m = ppw->pvecback[pba->index_bg_rho_b_clustering] + ppw->pvecback[pba->index_bg_rho_cdm];
          double p_m = 0., transfer, second, pressure_phi;
          for (int i=0; i<pba->N_ncdm; ++i) {
            rho_m += ppw->pvecback[pba->index_bg_rho_ncdm1 + i];
            p_m += ppw->pvecback[pba->index_bg_p_ncdm1 + i];
          }
          ny_moments(pba,a,ppw->pvecback[pba->index_bg_phi_scf],&transfer,&second,&pressure_phi);
          fac_m += (fac_m*p_m - transfer*ppw->pvecback[pba->index_bg_phi_prime_scf])/rho_m;
        }
        ppw->delta_m += fac_m*ppw->theta_m/k2;'''
    assert text.count(marker)==1
    text=text.replace(marker,replacement)
    marker='          delta_ncdm[n_ncdm] = rho_delta_ncdm/ppw->pvecback[pba->index_bg_rho_ncdm1+n_ncdm];'
    replacement='''          if (ny_active(pba)) {
            double phi0 = ppw->pvecback[pba->index_bg_phi_scf];
            double mass = ny_mass(pba,n_ncdm,phi0);
            double deriv = a2*ny_half_mass2_prime(pba,n_ncdm,phi0);
            double fluctuation = y[ppw->pv->index_pt_phi_scf];
            for (int j=0; j<pba->q_size_ncdm_bg[n_ncdm]; ++j) {
              double q0=pba->q_ncdm_bg[n_ncdm][j], e=sqrt(q0*q0+a2*mass*mass);
              double weight=factor*pba->w_ncdm_bg[n_ncdm][j]*q0*q0;
              rho_delta_ncdm += weight*deriv/e*fluctuation;
              delta_p_ncdm -= weight*q0*q0*deriv/(3.*e*e*e)*fluctuation;
            }
          }
'''+marker
    assert text.count(marker)==1
    text=text.replace(marker,replacement)
    marker='      class_store_columntitle(ppt->scalar_titles, "delta_scf", pba->has_scf);'
    assert text.count(marker)==1
    text=text.replace(marker,marker+'\n      class_store_columntitle(ppt->scalar_titles, "dphi_scf_sync", pba->has_scf);')
    marker='    class_store_double(dataptr, delta_scf, pba->has_scf, storeidx);'
    assert text.count(marker)==1
    text=text.replace(marker,marker+'\n    class_store_double(dataptr, pba->has_scf ? y[ppw->pv->index_pt_phi_scf] : 0., pba->has_scf, storeidx);')
    path.write_text(text)
    subprocess.run(['make','-j','6','class'],cwd=target,check=True,stdout=subprocess.DEVNULL)
    return target/'class'


def read_modes(root,retain_mode_dir):
    output=[]
    for p in sorted(root.parent.glob(root.name+'00_perturbations_k*_s.dat')):
        with p.open() as f:
            k=float(re.search(r'k = ([\d.eE+-]+)',f.readline())[1])
        table,cols=read_table(p)
        use=table[:,cols['a']]>=1/1101
        assert use.any()
        fields=[k for k in cols if k.startswith(('delta_ncdm[','theta_ncdm[')) or k in ('delta_scf','dphi_scf_sync')]
        sel=table[use]
        data=sel[:,[cols[x] for x in fields]]
        assert np.all(np.isfinite(data))
        item=dict(k_Mpc=float(k),samples_count=int(len(sel)),table_fields=fields,
                  attr_max_abs=np.max(abs(data),axis=0).tolist(),today=data[-1,:].tolist())
        output.append(item)
    assert len(output)==25
    return sorted(output,key=lambda x:x['k_Mpc'])


def isw_controls(args, like):
    rows=source_rows()
    with tempfile.TemporaryDirectory(dir=args.work) as temp,ThreadPoolExecutor(6) as pool:
        def one(tag,late_only):
            seed=rows[tag,'fixed','SKyes']['cosmo']
            wp=seed['weights']
            wb,wc,h0,amp,ns,tau=wp[:6]
            config=dict(H0=h0,omega_b=wb,omega_cdm=wc,Omega_k=seed['Omega_k'],
                N_ur=sky.NUR,N_ncdm=3,T_ncdm=', '.join([str(sky.TC_RATIO)]*3),
                ncdm_fluid_approximation=3,l_max_ncdm=25,gauge='synchronous',
                A_s=np.exp(amp)*1e-10,n_s=ns,tau_reio=tau,YHe=.2454,T_cmb=sky.T_CMB,
                output='tCl',l_max_scalars=120,lensing='no',early_late_isw_redshift=30,
                temperature_contributions='lisw' if late_only else 'tsw,eisw,dop,pol')
            if tag=='FLAT':
                mass=sky.fixed_masses(sky.STANDARD_MASS)
            else:
                model,_=(WidthClosure if tag=='NY1' else EqualStep)(abs(seed['Omega_k']),seed['splits']).solve(like.score.source,wb,wc)
                cp=model.cycle; mass=model.mass_today
                config.update(Omega_Lambda=0,Omega_fld=0,Omega_scf=-1,scf_tuning_index=1,
                    attractor_ic_scf='no',scf_parameters=', '.join(map(str,(4,CW_FACTOR/model.critical,model.f,
                       cp.s1,cp.s2,cp.dmin,cp.b,model.f*model.theta_i,0))))
            config['m_ncdm']=', '.join(map(str,mass))
            label=f'{tag}_'+('late' if late_only else 'without_late')
            root=Path(temp)/label; config['root']=str(root)+'_'
            ini=root.with_suffix('.ini')
            ini.write_text('\n'.join(f'{k} = {v}' for k,v in config.items())+'\n')
            proc=subprocess.run([str(args.executable),str(ini)],cwd=args.executable.parent,capture_output=True,text=True,timeout=500)
            if proc.returncode:
                raise RuntimeError(proc.stdout[-4500:]+proc.stderr[-2500:])
            t=np.loadtxt(str(root)+'_00_cl.dat')
            return label,np.column_stack((t[:28,0],t[:28,1]*sky.CONVERSION)).tolist()
        jobs=[pool.submit(one,tag,late) for tag in ('NY1','H1','FLAT') for late in (True,False)]
        results=dict(j.result() for j in jobs)
    (args.work/'isw.json').write_text(json.dumps(results,indent=2)+'\n')


def run(args):
    args.work.mkdir(parents=True,exist_ok=True)
    like=sky.Likelihood()
    if args.what=='susceptibility':
        data={}
        for (tag,curvature,lab),row in source_rows().items():
            if tag=='FLAT':
                continue
            c=row['cosmo']
            model,_=(WidthClosure if tag=='NY1' else EqualStep)(abs(c['Omega_k']),c['splits']).solve(like.score.source,*c['inventory'][:2])
            data['|'.join((tag,curvature,lab))]=susceptibility(model)
        (args.work/'susceptibility.json').write_text(json.dumps(data,indent=2,allow_nan=False)+'\n')
        return
    planck=Planck()
    if args.what=='isw':
        isw_controls(args,like)
        return
    repaired=build_diagnostics(args.executable.parent,args.work/'source') if args.what=='modes' else None
    rows=source_rows()
    with tempfile.TemporaryDirectory(dir=args.work) as temp,ThreadPoolExecutor(5) as pool:
        def one(tag):
            old=rows[tag,'fixed','SKyes']['cosmo']
            flat=tag=='FLAT'
            x=old['weights' if flat else 'inventory']; s=old.get('splits')
            raw=chi_class(repaired or args.executable,Path(temp),like,planck,x,tag,False,REFERENCE_N,s,
                          mode_grid=args.what in ('modes','matched'),
                          nonlinear='halofit' if args.what=='halofit' else ('hmcode' if args.what=='nonlinear' else None))
            c=raw[1]
            if not flat:
                c['stability']=susceptibility(raw[2])
            (args.work/(tag+'.json')).write_text(json.dumps(c,indent=2,allow_nan=False)+'\n')
            print(tag,c['PR4'],c['sigma8'],flush=True)
        list(pool.map(one,('NY1','H1','FLAT')))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--executable',type=Path,default=EXE)
    p.add_argument('--work',type=Path,required=True)
    p.add_argument('--what',choices=('modes','matched','nonlinear','halofit','isw','susceptibility'),required=True)
    run(p.parse_args())
