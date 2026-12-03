"""Exact cyclic zero mode, evolved flavor witnesses and the Wave 1 CLASS objective."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from math import asinh, cos, pi, sqrt
from pathlib import Path
import tempfile

import numpy as np
from scipy.constants import G, c, elementary_charge, hbar
from scipy.optimize import brentq, root
from scipy.special import xlogy

import kerr_cyclic_dirac_cw_background_2026_12_01 as cw
import kerr_cyclic_keyhole_joint_class_2026_12_01 as sky
from kerr_cyclic_keyhole_2026_12_01 import C12, C13, C23, J_SCALE, S12, S13, S23, hermitian, rotation
from kerr_route_a_vcdm_regular_width_2026_12_01 import DistanceModel

SEED=np.array([.022487295408934797,.11801220778312713,68.27960835141965,
               3.051025214689763,.9683521831109659,.06060430687636869])
CASES={'Z-H1':(sqrt(1.5),asinh(1/cw.GAMMA)),
       'Z-NY':(cw.WIDTH,pi-.02)}


def ridge_factor(theta):
    return np.where(np.abs(theta)==pi,0.,2*np.cos(np.asarray(theta)/2)**2)


class RidgeCycle(cw.Cycle):
    def __init__(self,spectrum,b):
        self.s1=float(sum(spectrum))
        a,m,h=spectrum
        self.s2=float(a*m+a*h+m*h)
        self.b=b
        self.dmin=0.
        self.q=(self.s1**2-3*self.s2)/9
        self.center=self.s1/3
        self.shift=self.center*(self.s2-2*self.center**2)
        self.dmax=self.shift+2*self.q**1.5
        if not 0<2*b<self.dmax or self.s1**2<=4*self.s2:
            raise ValueError("Zero-mode texture loses the simple-root cosmological branch")
        self.ref=self.log_sum(self.roots(0.))
        self.top=self.v(pi)[0]

    def roots(self,theta):
        d=self.b*ridge_factor(theta)
        angle=np.arccos((d-self.shift)/(2*self.q**1.5))/3
        high=self.center+2*sqrt(self.q)*np.cos(angle)
        pair=self.s1-high
        product=d/high
        mid=(pair+np.sqrt(pair**2-4*product))/2
        return np.stack([product/mid,mid,high],axis=-1)

    @staticmethod
    def log_sum(roots):
        return np.sum(xlogy(roots**2,roots),axis=-1)

    def v(self,theta):
        roots=self.roots(theta)
        a,m,h=np.moveaxis(roots,-1,0)
        p,q,r=xlogy(a,a),xlogy(m,m),xlogy(h,h)
        slope=((r-q)/(h-m)-(q-p)/(m-a))/(h-a)
        return cw.CW_FACTOR*(self.ref-self.log_sum(roots)),2*cw.CW_FACTOR*self.b*np.sin(theta)*slope


class RidgeBackground(cw.Background):
    def __init__(self,source,H0,omega_b,omega_c,width,theta_i,curvature,cycle):
        DistanceModel.__init__(self,source,H0,omega_b)
        self.H_SI=c/self.hubble_length
        self.critical=(3*self.H_SI**2*c*c/(8*pi*G))*(hbar*c)**3/elementary_charge**4
        self.nu_norm=cw.TEMPERATURE**4/(pi*pi*self.critical)
        self.dust=(omega_b+omega_c)/(H0/100)**2
        self.curvature=curvature
        self.f,self.theta_i=width,theta_i
        self.cycle,self.degeneracy=cycle,2
        self.n_i=np.log(cw.EARLY)
        self.solve()


def lab_spectrum(b,theta):
    determinant=b*float(ridge_factor(theta))
    # The inversion uses the measured squared mass splittings.
    light=brentq(lambda x:np.prod(x+cw.SPLITS)-determinant,0.,.035,xtol=1e-16)
    return cw.SPLITS+light


def flavor_candidates(delta,theta):
    """Enumerate the two real rotations at fixed PDG phase, then test orientation."""
    h,_,_=hermitian(0.,delta)
    pair=h[1,2]*h[2,0]
    p=pair.real
    q=(abs(h[0,2])**2-abs(h[1,2])**2)/2
    rho=np.hypot(p,q)
    target=pair.imag/np.tan(theta)/rho
    if abs(target)>1:
        return np.full(2,np.nan),np.full(2,np.nan)
    alpha=(np.arctan2(q,p)+np.array([-1.,1.])*np.arccos(target))/2
    r=h[0,1].real*np.cos(2*alpha)+(h[0,0].real-h[1,1].real)*np.sin(2*alpha)/2
    return alpha,r*pair.imag/np.sin(theta)


def phase_solutions(theta,target,samples=4097):
    """Reconstruct all bracketed phase solutions on both rotation sheets."""
    d=np.linspace(0.,2*pi,samples)
    vals=np.array([flavor_candidates(z,theta)[1] for z in d])-target
    found=[]
    for j in range(2):
        candidates=np.flatnonzero(vals[1:,j]*vals[:-1,j]<0)
        for n in candidates:
            delta=brentq(lambda z:flavor_candidates(z,theta)[1][j]-target,
                         d[n],d[n+1],xtol=3e-15)
            a,b=flavor_candidates(delta,theta)
            found.append((delta,a[j],b[j]))
    return found


def spectral_ceiling_meV(theta):
    """All-phase real-spectrum ceiling from the two cubic turning values."""
    _,a,b=cw.SPLITS
    x0,x1=(a+b+np.array([-1,1])*sqrt(a*a-a*b+b*b))/3
    p=lambda x:x*(x-a)*(x-b)
    limit=min(p(x0)/np.tan(theta/2)**2,-p(x1))
    light=brentq(lambda l:np.prod(l+cw.SPLITS)-limit,0.,2.,xtol=1e-16)
    return 1000*cw.SCALE*sqrt(light)


class BoundaryCalibration:
    def __init__(self,case,curvature,offset=None):
        self.width,self.theta_i=CASES[case]
        if offset is not None:
            self.theta_i=pi-offset
        self.curvature=curvature

    def solve(self,source,_kind,wb,wc,H0):
        def model(value):
            b=1e-4*np.exp(value[0])
            t=value[1]
            m=RidgeBackground(source,H0,wb,wc,self.width,self.theta_i,self.curvature,
                              RidgeCycle(lab_spectrum(b,t),b))
            return m,np.array([m.e2(1.,m.today,m.velocity)-1,m.today-t])
        now_guess=self.theta_i-(.11 if self.width>.5 else .066)
        opt=root(lambda value:model(value)[1], (np.log(.65),now_guess),tol=3e-10)
        trajectory,res=model(opt.x)
        if max(abs(res))>4e-8:
            raise ValueError("Evolution/energy closure residual exceeds tolerance",res)
        if abs(trajectory.mass_today[1]**2-trajectory.mass_today[0]**2-7.41e-5)>2e-12:
            raise ValueError("Laboratory solar splitting is off the calibrated branch")
        if abs(trajectory.mass_today[2]**2-trajectory.mass_today[0]**2-2.511e-3)>2e-12:
            raise ValueError("Laboratory atmospheric splitting is off the calibrated branch")
        # Exhibit a PMNS point at every evaluated cosmological trial. Refine
        # the scan if the coarse phase grid misses an admissible bracket.
        target=trajectory.cycle.b/2
        if not phase_solutions(trajectory.today,target,samples=133):
            if not phase_solutions(trajectory.today,target):
                raise ValueError("No verified charged-lepton witness for the zero mode")
        return trajectory


def make_matrix(entries,t):
    u,v,w,b,d,f=entries
    return np.array([[u,b,0],[0,v,d],[f*np.exp(1j*t),0,w]])


def all_textures(background):
    cycle=background.cycle
    t=background.today
    truth=cycle.b/2
    phases=phase_solutions(t,truth)
    if not phases:
        raise ValueError("No PDG branch realizes this phase and mass")
    tests=[]
    for delta,alpha,_ in phases:
        r=rotation(alpha)
        # The rotation convention is the same as H = R H_lab R^T.
        h,_,_=hermitian(0.,delta)
        hh=cw.SCALE**2*(r@h@r.T)+background.mass_today[0]**2*np.eye(3)
        edges=abs(hh[(0,1,2),(1,2,0)])
        at_pi=np.diag(np.diag(hh).real)
        at_pi[0,1]=at_pi[1,0]=edges[0]
        at_pi[1,2]=at_pi[2,1]=edges[1]
        at_pi[0,2]=at_pi[2,0]=-edges[2]
        vals,vec=np.linalg.eigh(at_pi)
        ap=np.abs(vec[:,0])
        u=np.sqrt(edges[[2,0,1]]*ap[[2,0,1]]/ap)
        y=edges/np.roll(u,-1)
        y[-1]=np.prod(u)/(y[0]*y[1])
        entries=np.r_[u,y]
        reconstructed=make_matrix(entries,pi)
        assert np.amax(abs(reconstructed@reconstructed.conj().T-at_pi))<2e-13
        mat=make_matrix(entries,t)
        lam,basis=np.linalg.eigh(mat@mat.conj().T)
        physical_alpha=alpha if hh[0,1].real>0 else -alpha
        mix=rotation(physical_alpha).T@basis
        j=(mix[0,0]*mix[1,1]*mix[0,1].conjugate()*mix[1,0].conjugate()).imag
        cos_delta=(abs(mix[1,0])**2-S12**2*C23**2-C12**2*S23**2*S13**2)/(2*C12*S12*C23*S23*S13)
        pdg=np.arctan2(j/J_SCALE,cos_delta)%(2*pi)
        angles=np.array([abs(mix[0,1])**2/(1-abs(mix[0,2])**2),abs(mix[0,2])**2,
                         abs(mix[1,2])**2/(1-abs(mix[0,2])**2)])
        assert np.max(abs(angles-[.307,.02203,.572]))<3e-8
        assert np.max(abs(lam[1:]-lam[0]-[7.41e-5,2.511e-3]))<2e-12
        assert abs(np.angle(np.exp(1j*(pdg-delta))))<4e-7
        phase_grid=np.linspace(0.,pi,17)
        for phase in phase_grid:
            check=make_matrix(entries,phase)
            assert np.max(abs(np.linalg.eigvalsh(check@check.conj().T)-
                              cw.SCALE**2*cycle.roots(phase)))<2e-12
        tests.append(dict(delta_CP_deg=float(pdg*180/pi),J_CP=float(j),alpha_rad=physical_alpha,
            entries_meV=(1000*entries).tolist(),sin2_angles=angles.tolist(),splittings_eV2=(lam[1:]-lam[0]).tolist(),
            ridge_real_determinant_residual=float(np.prod(u)-np.prod(y)),
            ridge_eigenvalue_residual_eV2=float(vals[0]),masses_meV=(1000*np.sqrt(lam)).tolist()))
    return sorted(tests,key=lambda q:q['delta_CP_deg'])


def reference_height(source,case,curvature,target=2.5393e-11):
    """Separate attainable-height witness at the frozen Wave 1 flat densities."""
    key=BoundaryCalibration(case,curvature)
    def value(h):
        model=key.solve(source,None,*SEED[:2],h)
        return model.cycle.v(model.today)[0],model
    H=brentq(lambda h:value(h)[0]-target,65.,70.,xtol=3e-10)
    today,model=value(H)
    return dict(H0=H,theta0=model.today,Vtoday_eV4=today,Vtop_eV4=model.cycle.top,
                masses_meV=(1000*model.mass_today).tolist(),
                ceiling_m1_meV=spectral_ceiling_meV(model.today))


def summarize(model,solver,source):
    cp=model.cycle
    kinetic=model.f**2*model.velocity**2*model.critical/6
    potential=cp.v(model.today)[0]
    delta=.02
    m=[solver.solve(source,None,model.omega_b,model.dust*(model.H0/100)**2-model.omega_b,model.H0+d)
       .mass_today[0] for d in (-delta,delta)]
    rho,pressure=cp.neutrinos(1.,model.today,full=True)
    q0=.5*(model.dust+2*model.radiation+model.nu_norm*(rho+3*pressure)+(4*kinetic-2*potential)/model.critical)
    return dict(theta_i=model.theta_i,f=model.f,theta0=model.today,
                zero_mode_eV2=float(cp.roots(pi)[0]*cw.SCALE**2),
                present_masses_meV=(1000*model.mass_today).tolist(),
                dm1_meV_per_H0=1000*(m[1]-m[0])/(2*delta),
                Vtop_eV4=cp.top,Vtoday_eV4=potential,w0=(kinetic-potential)/(kinetic+potential),
                q0=q0,determinant_amplitude_eV6=cp.b*cw.SCALE**6,spectrum_discriminant_margin=1-2*cp.b/cp.dmax,
                CP_branches=all_textures(model),future=model.future())


def run(args):
    if args.case=='closed':
        key=None
    else:
        key=BoundaryCalibration(args.case,args.curvature,args.offset)
    like=sky.Likelihood()
    start=np.array(args.start or SEED)
    with tempfile.TemporaryDirectory(prefix='ridge-class-') as scratch:
        work=Path(scratch)
        exe=args.executable or sky.build(work/'source',args.base)
        def evaluate(x,precise=False):
            return sky.run_class(exe,work,like,np.r_[x,args.curvature],'closed',key=key,precise=precise)
        if args.rounds:
            with ThreadPoolExecutor(args.workers) as pool:
                coarse=sky.optimize(pool,evaluate,'closed',start,args.rounds)[1]
            _,final,cls,model=evaluate(np.array(coarse['weights'][:6]),precise=True)
            final.update({k:coarse[k] for k in ('evaluations','projected_optimality','termination','success')})
            final['coarse_chi2']=coarse['chi2']
        else:
            _,final,cls,model=evaluate(start,precise=True)
        if model:
            final.update(summarize(model,key,like.score.source))
        final.update(case=args.case,curvature=args.curvature)
        if args.spectra:
            np.save(args.spectra,cls)
        print(json.dumps(final,indent=2,allow_nan=False))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('case',choices=(*CASES,'closed'))
    p.add_argument('--curvature',type=float,default=.0002)
    p.add_argument('--offset',type=float)
    p.add_argument('--rounds',type=int,default=3)
    p.add_argument('--workers',type=int,default=6)
    p.add_argument('--executable',type=Path)
    p.add_argument('--base',type=Path)
    p.add_argument('--spectra',type=Path)
    p.add_argument('--start',type=float,nargs=6)
    args=p.parse_args()
    run(args)
