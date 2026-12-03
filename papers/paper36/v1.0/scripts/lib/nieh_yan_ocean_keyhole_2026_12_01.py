"""Spherical mass/weak pairing bounds and Holst cyclic-texture peak audit."""

import json
from functools import lru_cache
from math import asinh, exp, log, pi, sqrt

import numpy as np
from scipy.constants import G, c, elementary_charge, hbar
from scipy.integrate import solve_ivp
from scipy.interpolate import CubicSpline
from scipy.optimize import brentq, minimize_scalar
from scipy.special import roots_legendre, expit

from horizon_entropy_relaxation_audit_2026_12_01 import CRITICAL_TODAY, DUST, KAPPA, RAD
from nieh_yan_cyclic_neutrino_audit_2026_12_01 import (
    ANGLES, LOOP, SPLITTINGS, TARGET, TNU, YE2, h_from_eigenvalues, height_from_delta,
    h_of_texture, invariants, inverse_texture, off_product, oscillation_observables,
    pmns, rotation_12,
)
from schwarzschild_zero_cosine_collar_slice_2026_12_01 import run as collar_slice
from cyclic_dirac_electroweak_threshold_2026_12_01 import finite_threshold


F_HOLST = sqrt(1.5)
THETA_INIT = asinh(1/.237532958)
HBAR_C = hbar*c/elementary_charge
M_PL = 2.435e27
G_F = 1.1663787e-23  # eV^-2
RHO_SI = TARGET*elementary_charge/HBAR_C**3
RHO_CRIT = CRITICAL_TODAY*HBAR_C**3/elementary_charge


def ocean():
    pass_mass = sqrt(3*c**8/(32*pi*G**3*RHO_SI))
    data = []
    for name, number_density in (("112_per_cm3",112.e6),
                                 ("DE_density_upper_n",TARGET/(.05*HBAR_C**3))):
        # Two spin states. Treat the decoupled distribution as maximally
        # degenerate at this density for the generous pairing estimate.
        number = number_density*HBAR_C**3
        pf = (3*pi*pi*number)**(1/3)
        ef = np.hypot(pf,.05)
        dos = pf*ef/pi**2
        data.append(dict(control=name, number_per_cm3=number_density/1.e6,pF_eV=pf,
                         dos_eV2=dos,Z_upper_strength=dos*4*G_F,
                         Holst_upper_strength=dos/M_PL**2,
                         Z_lower_exponent=1/(dos*4*G_F),
                         Holst_lower_exponent=M_PL**2/dos))
    return dict(rho_SI=RHO_SI, equality_mass_kg=pass_mass,
                excess_ratios={str(m):(m/pass_mass)**2 for m in (1.34e54,1.48e56,1.e59)},
                Fermi_bounds=data)


@lru_cache(maxsize=8)
def rephased(delta):
    h = h_from_eigenvalues(SPLITTINGS,delta)
    z = h[0,1]/abs(h[0,1])
    h[1,:] *= z
    h[:,1] *= z.conjugate()
    return h


def candidates(delta, theta):
    h = rephased(delta)
    a,b = h[0,2],h[1,2]
    polynomial = (np.exp(-1j*theta)*np.array([-a*b.conjugate(),
                   abs(a)**2-abs(b)**2,b*a.conjugate()])).imag
    aa,bb,cc = polynomial
    disc = bb*bb-4*aa*cc
    if disc < 0 or aa == 0:
        return []
    q = (-bb-np.copysign(sqrt(disc),bb))/2
    angles = sorted([np.arctan(q/aa), np.arctan(cc/q)])
    results = []
    for alpha in angles:
        rotation = rotation_12(alpha)
        cyc = rotation.T@h@rotation
        product = off_product(cyc)*np.exp(-1j*theta)
        if product.real > 0:
            assert abs(product.imag) < 4.e-22
            results.append((alpha, product.real))
    return results


def branch_product(delta, theta, side):
    for a,p in candidates(delta, theta):
        if int(a > -.5) == side:
            return p
    return 0.


@lru_cache(maxsize=24)
def peak(theta):
    phases = np.linspace(1.e-10, 2*pi-1.e-10, 1401)
    rows = []
    extrema = []
    for side in (0,1):
        mags = [branch_product(d,theta,side) for d in phases]
        for i in range(1,len(mags)-1):
            if mags[i]>max(mags[i-1],mags[i+1]):
                result = minimize_scalar(lambda d: -branch_product(d,theta,side),
                                         bounds=(phases[i-1],phases[i+1]),method="bounded",
                                         options={"xatol": 2.e-12})
                extrema.append((float(result.x), float(-result.fun), side))
        rows += [(d,a,p) for d in phases for a,p in candidates(d,theta)
                 if int(a > -.5)==side]
    return extrema, rows


def maximum_product(theta,m1):
    peaks,_ = peak(theta)
    peak_p = max(p for _,p,_ in peaks)
    det = np.prod(SPLITTINGS+m1*m1)
    physical_cap = det/(2*(1+np.cos(theta)))
    return min(physical_cap, peak_p)


def peak_height(theta,m1):
    return height_from_delta(SPLITTINGS+m1*m1,2*(1-np.cos(theta))*maximum_product(theta,m1))


def stationary_height(theta,m1,mag):
    return height_from_delta(SPLITTINGS+m1*m1,2*(1-np.cos(theta))*mag)


def angle_solutions(theta, magnitude):
    _,rows = peak(theta)
    found = []
    for side in (0,1):
        d_samples = np.r_[1.e-12,sorted(set(d for d,a,p in rows if int(a>-.5)==side)),
                          2*pi-1.e-12]
        values = [branch_product(d,theta,side)-magnitude for d in d_samples]
        for i in range(len(values)-1):
            if values[i]*values[i+1]<0:
                d = brentq(lambda dp:branch_product(dp,theta,side)-magnitude,
                            d_samples[i],d_samples[i+1],xtol=2.e-14)
                a,p = next((a,p) for a,p in candidates(d,theta) if int(a>-.5)==side)
                if not any(abs(d-r[0])<1.e-9 and abs(a-r[1])<1.e-9 for r in found):
                    found.append((d,a,p))
    return found


def jarlskog(delta):
    unitary = pmns(ANGLES,delta)
    return float(np.imag(unitary[0,0]*unitary[1,1]*unitary[0,1].conjugate()
                         *unitary[1,0].conjugate()))


def potential(theta0,m1,magnitude):
    spectra = SPLITTINGS+m1*m1
    s1,s2,det_lab = invariants(spectra)
    # Use the spectral determinant and evaluate dCW/d(theta) independently
    # by tracing a reconstructed matrix later.
    det0 = det_lab+2*magnitude*(1-np.cos(theta0))
    def values(t):
        det = det_lab+2*magnitude*(np.cos(t)-np.cos(theta0))
        return np.sort(np.roots([1.,-s1,s2,-det]).real).clip(0)
    def vacuum(t):
        eig = values(t)
        change = np.dot(values(0.)**2,np.log(values(0.)))-np.dot(eig, np.log(np.maximum(eig,1.e-300))*eig)
        return change/LOOP
    return values,vacuum,det0


def evolve(theta0,m1,mag, future=False):
    eigenspectrum,vacuum,_ = potential(theta0,m1,mag)
    grid = np.linspace(0.,pi,601)
    spline = CubicSpline(grid,[vacuum(t)/RHO_CRIT for t in grid], bc_type=((1,0.),(1,0.)))
    masses = CubicSpline(grid,[eigenspectrum(t) for t in grid], bc_type=((1,np.zeros(3)),(1,np.zeros(3))))
    q,w = roots_legendre(80)
    q,w = 27.5*(q+1), 27.5*w
    fermi = w*q*q*expit(-q)/pi**2/RHO_CRIT
    photon = RAD-3*7*pi*pi/120*TNU**4/RHO_CRIT

    def relic(a,t):
        u = (t+pi)%(2*pi)-pi
        temperature=TNU/a
        energies = np.sqrt(q[:,None]**2+np.maximum(masses(abs(u)),0.)/temperature**2)
        rho = temperature**4*np.dot(fermi,energies.sum(axis=1))
        pressure = temperature**4/3*np.dot(fermi*q*q,(1/energies).sum(axis=1))
        force = temperature**2/2*np.dot(fermi,(1/energies)@masses(abs(u),1))*np.sign(u)
        return rho,pressure,force

    dust = DUST-relic(1.,theta0)[0]
    def value(t):
        return spline(abs(t)%(2*pi) if abs(t)<=pi else abs((t+pi)%(2*pi)-pi))
    def gradient(t):
        u = (t+pi)%(2*pi)-pi
        return np.sign(u)*spline(abs(u),1)
    def h2(a,t,v):
        return photon/a**4+dust/a**3-KAPPA/a**2+value(t)+F_HOLST**2*v*v/6+relic(a,t)[0]

    def rhs(n,state):
        t,v=state
        a=exp(n)
        h = sqrt(h2(a,t,v))
        return v/h, -3*v-3*(gradient(t)+relic(a,t)[2])/(F_HOLST**2*h)

    past = solve_ivp(rhs,(log(1.e-4),0.),(THETA_INIT,0.),method="DOP853",
                     rtol=1.e-11,atol=1.e-13,max_step=.12)
    assert past.success
    today,v_today = past.y[:,-1]
    h_today = sqrt(h2(1.,today,v_today))
    data = dict(theta0_ODE=float(today), v_today=float(v_today),h_today=h_today)
    if not future:
        return data

    def ode(_,state):
        a,t,v,ah,chi=state
        kin = F_HOLST**2*v*v/6
        rn,pn,source=relic(a,t)
        return (ah,v,-3*ah*v/a-3*(gradient(t)+source)/F_HOLST**2,
                -a/2*(dust/a**3+2*photon/a**4+4*kin-2*value(t)+rn+3*pn),sqrt(KAPPA)/a)
    frequency = sqrt(3*spline(0.,2))/F_HOLST
    cuts = []
    for ratio in (.01,.003):
        def event(_,y):
            return y[3]/y[0]-ratio*frequency
        event.terminal = True
        event.direction = -1
        orbit=solve_ivp(ode,(0.,3000.),[1.,today,v_today,h_today,0.],events=event,
                        rtol=8.e-12,atol=2.e-14,max_step=.4,method="DOP853")
        assert orbit.status==1
        a,t,v,ah,chi=orbit.y[:,-1]
        h=ah/a
        comoving=dust+relic(a,0.)[0]*a**3+a**3*F_HOLST**2*((v+1.5*h*t)**2+frequency**2*t*t)/6
        disc=sqrt(comoving**2+4*KAPPA*RAD)
        at=(comoving+disc)/(2*KAPPA)
        residual=abs(h2(a,t,v)-h*h)
        cuts.append(dict(cut_a=a,a_turn_averaged=at,chi_averaged=chi+np.arccos(
                    (2*KAPPA*a-comoving)/disc), constraint_at_cut=residual,
                    small_well=abs(t), H_over_frequency=h/frequency))
    data["future_cuts"]=cuts
    scale_today=h_today*h_today
    geo=collar_slice((1.,float(today*F_HOLST),float(v_today*F_HOLST/h_today),None,None),
                     lambda phi: float(value(phi/F_HOLST)/scale_today),
                     radiation=photon/scale_today, kappa=KAPPA/scale_today)
    geo["parent_mass_kg"]/=h_today
    # Relabel part of the isotropic matter energy in the constraint witness
    # as the relic stress, tapered with the radiation profile. The pressure
    # is unconstrained on the slice; the residual dust remains positive.
    nu_density=relic(1.,today)[0]
    geo["dust_margin_with_relic"]=geo["dust_margin_in_8pi_units"]-3*nu_density/KAPPA
    assert geo["dust_margin_with_relic"]>0
    data["collar"]=geo
    return data


def physical_texture(theta0, m1, delta, alpha):
    h = rephased(delta)+m1*m1*np.eye(3)
    rotation=rotation_12(alpha)
    hc=rotation.T@h@rotation
    sign = np.sign(hc[0,1].real)
    gauge = np.array([1.,sign,sign*hc[1,2]/abs(hc[1,2])])
    gauged=gauge[:,None]*hc*gauge.conjugate()[None,:]
    real_pi=gauged.real.copy()
    real_pi[0,2]=real_pi[2,0]=-abs(hc[0,2])
    real_pi[1,2]=real_pi[2,1]=abs(hc[1,2])
    texture,_=inverse_texture(real_pi)
    actual=h_of_texture(texture,theta0)
    assert np.max(abs(actual-gauged)) < 1.e-12
    osc=oscillation_observables(rotation@(actual*gauge.conjugate()[:,None]*gauge[None,:])@rotation.T)
    assert np.max(abs(osc-np.r_[ANGLES,SPLITTINGS[1:]])) < 1.e-11
    e=gauge[:,None]*(rotation.T@np.diag(YE2)@rotation)*gauge.conjugate()[None,:]
    assert e[0,2]==e[1,2]==0
    return texture,e


def evaluate():
    max_mass = brentq(lambda m: np.sqrt(SPLITTINGS+m*m).sum()-.072,.005,.02)
    def boundary_mass(theta):
        return brentq(lambda m: peak_height(theta,m)-TARGET, .0008,.002,xtol=2.e-14)
    def closure(theta):
        m=boundary_mass(theta)
        mag=maximum_product(theta,m)
        return evolve(theta,m,mag)["theta0_ODE"]-theta
    theta=brentq(closure,1.99,2.05,xtol=2.e-12)
    m1=boundary_mass(theta)
    mag=maximum_product(theta,m1)
    branches=[]
    for d,a,p in angle_solutions(theta,mag):
        m,e=physical_texture(theta,m1,d,a)
        angle = -a if e[0,1].real*np.sin(a)*np.cos(a)>0 else a
        threshold=finite_threshold(m,angle,theta)
        exact_sum=finite_threshold(m,angle,theta,decimal_places=107)["sum"]
        assert abs(exact_sum-threshold["sum"]) < 1.e-22
        scale_variation = [finite_threshold(m,angle,theta,scale=str(scale))["sum"]
                           for scale in (200,5000)]
        # Explicitly check the phase-insensitive d=0 electroweak control.
        if not branches:
            assert abs(finite_threshold(m,angle,theta,decoupled=True)["sum"]) < 1.e-32
        branches.append(dict(delta_CP_deg=np.rad2deg(d),alpha_deg=np.rad2deg(a),J=jarlskog(d),
                             texture=m.tolist(), E=e.real.tolist(), finite_EW_eV4=threshold,
                             EWK_scale_200_and_5000_GeV_eV4=scale_variation))
    roots=[]
    for cp_side in (0,1):
        def stationary(t):
            extrema,_=peak(t)
            d,p,side=max((row for row in extrema if row[0]<pi and int(row[0]>pi/2)==cp_side),
                         key=lambda row:row[1])
            root=brentq(lambda l:stationary_height(t,l,p)-TARGET,.005,.03,xtol=1.e-14)
            return d,p,side,root
        def self_consistency(t):
            _,p,_,root=stationary(t)
            return evolve(t,root,p)["theta0_ODE"]-t
        t=brentq(self_consistency,1.99,2.05,xtol=2.e-12)
        d,p,side,root=stationary(t)
        amin=brentq(lambda l:np.prod(SPLITTINGS+l*l)-2*(1+np.cos(t))*p,.0001,.005)
        a=next(a for a,_ in candidates(d,t) if int(a>-.5)==side)
        roots.append(dict(theta0=t, conjugate_delta_CP_deg=[np.rad2deg(d),360-np.rad2deg(d)],
                          alpha_deg=np.rad2deg(a),abs_J=jarlskog(d),Dpi_zero_floor=amin,
                          equality_mass=root,equality_sum=np.sqrt(SPLITTINGS+root*root).sum(),
                          max_height_at_mass_cut=stationary_height(t,max_mass,p)))
    ranges=[]
    for t in [2.08,theta,2.11]:
        _,rows=peak(t)
        cap=maximum_product(t,m1)
        spans=[]
        for side in (0,1):
            a=[a for _,a,p in rows if int(a>-.5)==side and p<=cap*(1+1.e-12)]
            spans.append(np.rad2deg([min(a),max(a)]).tolist())
        ranges.append(dict(theta=t,alpha_span_deg=spans))
    output=dict(ocean=ocean(),theta0=theta, Dpi_zero_mass_root=m1,
                boundary_sum=np.sqrt(SPLITTINGS+m1*m1).sum(), P=mag, alpha_spans=ranges,
                stationary_branches=roots,boundary_branches=branches, mass_cut_m1=max_mass)
    output["evolution"]=evolve(theta,m1,mag,future=True)
    return output


if __name__=="__main__":
    print(json.dumps(evaluate(),indent=2,allow_nan=False))
