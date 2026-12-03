"""Birth equal-step spectral audit, fixed-density Friedmann solve and collar."""
import json
from math import acos, asinh, cos, exp, log, pi, sqrt

import numpy as np
from scipy.integrate import solve_ivp
from scipy.interpolate import CubicSpline
from scipy.optimize import brentq

from holst_ridge_friedmann_collar_2026_12_02 import (
    A_LAST_SCATTER, Background, KG, MPC, PHOTON, RHO_CRIT,
)
from holst_cyclic_causal_collar_2026_12_02 import attach
import schwarzschild_zero_cosine_collar_slice_2026_12_01 as collar
from nieh_yan_cyclic_neutrino_audit_2026_12_01 import (
    invariants, off_product, pmns, rotation_12,
)


REF = 68.
OMEGA_CB = .14175
GAMMAS = (.237532958,.274067)
INPUTS = {
    "supplied": (.002507, (.307,.02203,.572), (-.000026,.000027)),
    "no_SK": (.002511, (.307,.02203,.572), (-.000027,.000027)),
    "with_SK": (.002505, (.307,.02224,.454), (-.000026,.000024)),
}
D21 = 7.41e-5


def determinant_cap(x, a, b):
    s1,s2,_ = invariants(np.array([0.,a,b])+x)
    t = s2/(s1+sqrt(a*a-a*b+b*b))
    return t*t*(s1-2*t)


def ratio(x,a,b):
    s1,s2,d = invariants(np.array([0.,a,b])+x)
    return d*(s1/s2)**3


def fixed_phase_roots(a,b,ti,t0,bound):
    r=(1+cos(t0))/(1+cos(ti))
    derivative=np.array([-(a-2*b)*(a+b)*(2*a-b),
                         -2*a*b*(a*a-4*a*b+b*b),a*a*b*b*(a+b)])
    peak=max(np.roots(derivative))
    delta=lambda x:ratio(x,a,b)-r
    roots=[]
    if 0<r<ratio(peak,a,b):
        roots.append(brentq(delta,0.,peak,xtol=1.e-18))
        if r>1:
            roots.append(brentq(delta,peak,10*b,xtol=1.e-18))
    return dict(all_positive_meV=[1000*sqrt(x) for x in roots],
                admissible_meV=[1000*sqrt(x) for x in roots if x<=bound],
                ratio_at_spectral_cap=ratio(bound,a,b),ratio_at_phase=r)


def spectral_bound(a,b,theta_i):
    def guard(x):
        s1,s2,_ = invariants(np.array([0.,a,b])+x)
        return determinant_cap(x,a,b)*(s1/s2)**3-2/(1+cos(theta_i))
    return brentq(guard,0.,b,xtol=1.e-17)


class EqualStep(Background):
    def __init__(self,x,a,b,theta_i,grid_size):
        self.hubble=REF*1000/MPC
        self.critical=RHO_CRIT
        self.photon=PHOTON/self.critical
        self.dust=OMEGA_CB/(REF/100)**2
        self.theta_i=theta_i
        self.spectrum=np.array([x,x+a,x+b])
        s1,s2,_=invariants(self.spectrum)
        self.product=(s2/s1)**3/(2*(1+cos(theta_i)))
        self.theta0=acos(np.clip((1+cos(theta_i))*ratio(x,a,b)-1,-1,1))
        # Use the trial splittings in every phase, including the regular well.
        def values(theta):
            return np.sort(np.roots([1.,-s1,s2,-2*self.product*(1+np.cos(theta))]).real).clip(0)
        l0=values(0.)
        f0=np.dot(l0,l0*np.log(l0))
        def vacuum(theta):
            eig=values(theta)
            return (f0-np.dot(eig,eig*np.log(np.maximum(eig,1.e-300))))/(16*pi*pi*self.critical)
        grid=np.linspace(0,pi,grid_size)
        null=np.zeros(3)
        self.spectral=CubicSpline(grid,[values(t) for t in grid],bc_type=((1,null),(1,null)))
        self.vacuum=CubicSpline(grid,[vacuum(t) for t in grid],bc_type=((1,0.),(1,0.)))
        self.v2,self.v4,self.m2,self.m24=self.well_coefficients(l0)
        self.initial_eigenvalues=values(theta_i)

    def evolve(self,kappa_frac,tol):
        def rhs(n,state):
            a=exp(n)
            t,v,_=state
            h=sqrt(self.friedmann(a,t,v))
            force=self.value_force(t)[1]+self.relic(a,t)[2]
            return v/h,-3*v-force/(2*KG*h),sqrt(self.kappa)/(a*h)
        h2=1.
        for _ in range(12):
            self.kappa=kappa_frac*h2
            solution=solve_ivp(rhs,(log(1.e-4),0.),(self.theta_i,0.,0.),
                               method="DOP853",rtol=tol,atol=tol/100,max_step=.18,dense_output=True)
            assert solution.success
            theta,velocity,_=solution.y[:,-1]
            correct=self.friedmann(1.,theta,velocity)
            # Do not demand an outer fixed-point change below the
            # integration noise from adaptive steps in the spline force.
            if abs(correct-h2)<2.e-11:
                return solution,correct
            h2=correct
        raise RuntimeError("Friedmann curvature normalization did not converge")


def root_solution(d21,d31,theta_i,kappa,grid,tol):
    bound=spectral_bound(d21,d31,theta_i)
    history={}
    def score(x):
        if x not in history:
            model=EqualStep(x,d21,d31,theta_i,grid)
            trajectory,h2=model.evolve(kappa,tol)
            theta=trajectory.y[0,-1]
            discrepancy=(1+cos(theta_i))*ratio(x,d21,d31)-1-cos(theta)
            history[x]=(model,trajectory,h2,discrepancy)
        return history[x][-1]
    m=brentq(score,1.e-8,min(9.e-6,.99*bound),xtol=2.e-17)
    model,traj,h2,_=history[m]
    theta,v,chi=traj.y[:,-1]
    roots_birth=model.initial_eigenvalues
    k=KG*v*v
    V=model.value_force(theta)[0]
    E,P,force=model.relic(1.,theta)
    ret=dict(m1_meV=sqrt(m)*1000,sum_meV=np.sqrt(model.spectrum).sum()*1000,
             today_mass_meV=(1000*np.sqrt(model.spectrum)).tolist(),
             H0=REF*sqrt(h2),theta_i=theta_i,theta0=theta,theta_dot_over_H0=v/sqrt(h2),
             angle_equation_error=score(m),m1_spectral_cap_meV=1000*sqrt(bound),
             frac_DE=(V+k)/h2,frac_kinetic=k/h2,scalar_w=(k-V)/(k+V),
             Omega_nu=E/h2,Omega_cb=model.dust/h2,Omega_photon=model.photon/h2,
             chi_lss=chi-traj.sol(log(A_LAST_SCATTER))[2],
             birth_mass_meV=(1000*np.sqrt(roots_birth)).tolist(),
             birth_equal_log_residual=abs(log(roots_birth[1]**2/(roots_birth[0]*roots_birth[2]))),
             present_friedmann_residual=abs((V+k+E+model.dust+model.photon)/h2-1-kappa),
             fixed_phase_roots=fixed_phase_roots(d21,d31,theta_i,theta,bound),
             spectral0_det_margin=determinant_cap(m,d21,d31)/(4*model.product)-1)
    return ret,model,traj,h2,bound


def flavor(model,angles,resolution=1401):
    def lab(delta):
        u=pmns(angles,delta)
        H=(u*model.spectrum)@u.conjugate().T
        g=H[0,1]/abs(H[0,1])
        H[1,:]*=g
        H[:,1]*=g.conjugate()
        return H
    theta=model.theta0
    def candidates(delta):
        H=lab(delta)
        a,b=H[0,2],H[1,2]
        c2,c1,c0=(np.exp(-1j*theta)*np.array([
                   -a*b.conjugate(),abs(a)**2-abs(b)**2,b*a.conjugate()])).imag
        if c2==0 or c1*c1<4*c2*c0:
            return ()
        q=(-c1-np.copysign(sqrt(c1*c1-4*c2*c0),c1))/2
        if q==0:
            return ()
        answers=[]
        for alpha in (np.arctan(q/c2),np.arctan(c0/q)):
            R=rotation_12(alpha)
            Hc=R.T@H@R
            p=off_product(Hc)*np.exp(-1j*theta)
            if p.real>0:
                answers.append((alpha,p.real))
        return answers
    def magnitude(delta,side):
        return next((p for alpha,p in candidates(delta) if (alpha>-.5)==side),0.)
    rows=[]
    nodes=np.linspace(1.e-10,2*pi-1.e-10,2*resolution-1)
    for side in (False,True):
        differences=[magnitude(t,side)-model.product for t in nodes]
        for left,right,lo,hi in zip(nodes[:-1],nodes[1:],differences[:-1],differences[1:]):
            if lo*hi>=0:
                continue
            delta=brentq(lambda y:magnitude(y,side)-model.product,left,right,xtol=1.e-14)
            alpha,p=next((alpha,p) for alpha,p in candidates(delta) if (alpha>-.5)==side)
            if abs(p/model.product-1)>1.e-6:
                continue
            R=rotation_12(alpha)
            h=R.T@lab(delta)@R
            negative=-np.abs(h)
            np.fill_diagonal(negative,h.diagonal().real)
            masses,vectors=np.linalg.eigh(negative)
            assert abs(masses[0])<2.e-15
            ell=1/abs(vectors[:,0])
            r=np.sqrt(-negative[(2,0,1),(0,1,2)]/(np.roll(ell,1)*ell))
            u,y=ell*r,ell*np.roll(r,-1)
            M=np.diag(u).astype(complex)
            M[(0,1,2),(1,2,0)]=y*np.array([1.,1.,np.exp(1j*theta)])
            hc=M@M.conjugate().T
            phases=np.ones(3,dtype=complex)
            phases[1]=hc[0,1]/h[0,1]
            phases[2]=hc[1,2]*phases[1]/h[1,2]
            phases/=abs(phases)
            restored=R@(hc*phases[:,None]*phases.conjugate()[None,:])@R.T
            residual=float(np.max(abs(restored-lab(delta))))
            assert residual<2.e-14
            u_pmns=pmns(angles,delta)
            J=np.imag(u_pmns[0,0]*u_pmns[1,1]*u_pmns[0,1].conjugate()*u_pmns[1,0].conjugate())
            rows.append(dict(delta_deg=np.rad2deg(delta),J=J,alpha_deg=np.rad2deg(alpha),
                             u_meV=(1000*u).tolist(),y_meV=(1000*y).tolist(),
                             reconstructed_gram_residual_eV2=residual))
    return sorted(rows,key=lambda v:v["delta_deg"])


def work_balance(model,traj):
    errors=[]
    step=2.e-5
    for n in np.linspace(-8.8,-.01,141):
        theta,v,_=traj.sol(n)
        a=exp(n)
        h=sqrt(model.friedmann(a,theta,v))
        E,P,F=model.relic(a,theta)
        partial=(model.relic(a*exp(step),theta)[0]-model.relic(a*exp(-step),theta)[0])/(2*step)
        force=(model.relic(a,theta+step)[0]-model.relic(a,theta-step)[0])/(2*step)
        errors.append(max(abs(partial+3*(E+P)),abs(force-F))/E)
    return max(errors)


def summarize(name,d21,d31,gamma,kappa,grid=601,tol=4.e-11):
    ti=asinh(1/gamma)
    data,model,traj,h2,cap=root_solution(d21,d31,ti,kappa,grid,tol)
    data.update(gamma=gamma,kappa=kappa,set=name,d21=d21,d31=d31,
                work_relative_residual=work_balance(model,traj))
    data["flavor"]=flavor(model,np.array(INPUTS[name][1]))
    return data,model,traj,h2,cap


def extended(name,gamma,kappa):
    d31,angles,_=INPUTS[name]
    data,model,traj,h2,cap=summarize(name,D21,d31,gamma,kappa,1201,7.e-12)
    initial=traj.y[:,-1]
    coarse=flavor(model,np.array(angles),2801)
    assert len(coarse)==len(data["flavor"])
    if kappa>0:
        # Reuse the padded analytic DEC bound from the preceding audit.
        # Reallocate both photon and neutrino energies from the dust budget
        # on the initial slice with the same momentum taper.
        theta,velocity,_=initial
        model.kappa=kappa
        saved=collar.DUST_TAPER,collar.MATTER_EDGE
        scale=min(1.,sqrt(kappa/.002))
        try:
            collar.DUST_TAPER,collar.MATTER_EDGE=np.array(saved)*scale
            geo=attach(model,theta,velocity/sqrt(h2),.90,70000.,(.35,.80),sqrt(h2))
        finally:
            collar.DUST_TAPER,collar.MATTER_EDGE=saved
        geo["parent_mass_kg"]/=sqrt(h2)
        geo["chi_cmb"]=data["chi_lss"]
        geo["dust_margin_with_relic_and_photon_E8"]=(geo["dust_margin_in_8pi_units"]
                                                     -3*(data["Omega_nu"]+data["Omega_photon"])/kappa)
        assert geo["dust_margin_with_relic_and_photon_E8"]>0.
        data["collar"]=geo
    return data


if __name__=="__main__":
    import sys
    mode=sys.argv[1] if len(sys.argv)>1 else "central"
    if mode=="central":
        for gamma in GAMMAS:
            for name in INPUTS:
                for k in (.002,.0002):
                    print(json.dumps(extended(name,gamma,k),default=lambda x:x.tolist()),flush=True)
    elif mode=="sensitivity":
        name=sys.argv[2]
        d31,_,db=INPUTS[name]
        for gamma in GAMMAS:
            for i in (0.,-.20e-5,.21e-5):
                for j in (0.,*db):
                    data,*_=summarize(name,D21+i,d31+j,gamma,.0002)
                    data["offsets"]=(i,j)
                    print(json.dumps(data,default=lambda x:x.tolist()),flush=True)
    else:
        name=sys.argv[2]
        d31=INPUTS[name][0]
        for gamma in GAMMAS:
            ti=asinh(1/gamma)
            cap=spectral_bound(D21,d31,ti)
            for x in np.linspace(0.,cap*(1-1.e-8),61):
                model=EqualStep(x,D21,d31,ti,301)
                traj,h2=model.evolve(.0002,1.e-9)
                present=traj.y[0,-1]
                f=(1+cos(ti))*ratio(x,D21,d31)-1-cos(present)
                print(json.dumps([gamma,x,present,REF*sqrt(h2),f]),flush=True)
