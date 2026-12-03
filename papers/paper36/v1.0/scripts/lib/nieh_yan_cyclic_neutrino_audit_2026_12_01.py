"""Exact spectral tests and electroweak spurion diagnostics for a Dirac cycle.

Texture entries are in eV. All fits calibrate in the theta=pi laboratory
control unless explicitly testing the reverse (theta=0) branch.
"""

import json

import numpy as np
import sympy as sp
from scipy.constants import Boltzmann, elementary_charge
from scipy.integrate import quad
from scipy.optimize import brentq
from scipy.special import expit, xlogy


ANGLES = np.array([.307, .02203, .572])
SPLITTINGS = np.array([0., 7.41e-5, 2.511e-3])
TARGET = (2.245e-3)**4
LOOP = 16*np.pi**2
VEV, HIGGS = 246.22e9, 125.25e9
YE2 = 2*(np.array([.51099895e6, 105.6583755e6, 1776.86e6])/VEV)**2
TNU = .16764e-3


def symbolic():
    u, v, w, a, b, c = sp.symbols("u v w a b c", positive=True)
    phase = sp.symbols("z", nonzero=True)
    trial = [sp.Matrix([[u,a,0],[0,v,b],[c*phase,0,w]]),
             sp.Matrix([[u,a,0],[a,0,b],[0,b,c*phase]])]
    results = []
    for matrix in trial:
        h = matrix*matrix.T.subs(phase, 1/phase)
        det = sp.factor(h.det())
        assert phase not in sp.expand(sp.trace(h)).free_symbols
        assert phase not in sp.expand(sp.trace(h*h)).free_symbols
        assert phase in det.free_symbols
        results.append(str(det))
    return results


def pmns(s2, delta):
    s12,s13,s23 = np.sqrt(s2)
    c12,c13,c23 = np.sqrt(1-s2)
    z = np.exp(1j*delta)
    return np.array([[c12*c13,s12*c13,s13/z],
                     [-s12*c23-c12*s23*z*s13,c12*c23-s12*s23*z*s13,s23*c13],
                     [s12*s23-c12*c23*z*s13,-c12*s23-s12*c23*z*s13,c23*c13]])


def h_from_eigenvalues(values, delta=np.pi):
    rotation = pmns(ANGLES, delta)
    return (rotation*values)@rotation.conj().T


def off_product(h):
    return h[0,1]*h[1,2]*h[2,0]


def cyclic_h(hpi, angle):
    h = hpi.astype(complex).copy()
    h[2,0] *= np.exp(1j*(angle-np.pi))
    h[0,2] = h[2,0].conjugate()
    return h


def h_of_texture(parameters, angle):
    u,v,w,a,b,c = parameters
    m = np.array([[u,a,0.],[0.,v,b],[c*np.exp(1j*angle),0.,w]])
    return m@m.conj().T


def oscillation_observables(h):
    masses, rotation = np.linalg.eigh(h)
    weights = abs(rotation)**2
    c13_sq = 1-weights[0,2]
    return [weights[0,1]/c13_sq, weights[0,2], weights[1,2]/c13_sq,
            masses[1]-masses[0], masses[2]-masses[0]]


def cw_difference(h_high, h_low):
    values_high = np.maximum(np.linalg.eigvalsh(h_high), 0.)
    values_low = np.maximum(np.linalg.eigvalsh(h_low), 0.)
    m4log = lambda values: np.dot(values, xlogy(values, values))
    return -(m4log(values_high)-m4log(values_low))/LOOP


def invariants(eigenvalues):
    a,b,c = eigenvalues
    return a+b+c, a*b+a*c+b*c, a*b*c


def height_from_delta(eigenvalues, delta_det):
    s1,s2,d0 = invariants(eigenvalues)
    # x=p_E^2. The split subtraction is positive and absolutely convergent.
    def integrand(t):
        x = np.exp(t)
        return x*x*np.log1p(delta_det/(x*(x*(x+s1)+s2)+d0))
    return quad(integrand, -58, 45, epsabs=2.e-19, epsrel=2.e-10)[0]/(8*np.pi**2)


def ceiling():
    s1,s2,_ = invariants(SPLITTINGS)
    small = s2/(s1+np.sqrt(s1*s1-3*s2))
    cap = small**2*(s1-2*small)
    one_loop = height_from_delta(SPLITTINGS, cap)
    example = np.array([35.600,5.990,4.321,34.739,4.319,6.141])*1.e-3
    rounded_hi = h_of_texture(example,np.pi)
    # Build a positive-phase H with double lower eigenvalue and solve det(pi)=0.
    def saturated_h(t):
        weights = np.array([t,(1-t)/2,(1-t)/2])
        direction = np.sqrt(weights*(s1-3*small))
        return small*np.eye(3)+np.outer(direction,direction)
    desired_product = cap/4
    t = brentq(lambda t: off_product(saturated_h(t))-desired_product, 1.e-12, 1/3)
    saturated = saturated_h(t)
    texture,_ = inverse_texture(saturated)
    assert max(abs(np.linalg.eigvalsh(h_of_texture(texture,np.pi))-SPLITTINGS)) < 1.e-14
    assert abs(cw_difference(h_of_texture(texture,np.pi),h_of_texture(texture,0))-one_loop) < 1.e-19
    return dict(D_max_eV6=cap, lower_double_eigenvalue_eV2=small, height_eV4=one_loop,
                exact_example_meV=(texture*1000).tolist(),
                user_rounded_split_eV2=np.linalg.eigvalsh(rounded_hi).tolist(),
                user_rounded_height_eV4=cw_difference(rounded_hi,h_of_texture(example,0)))


def comparison(h):
    return 2*np.diag(np.diag(h).real)-abs(h)


def inverse_texture(h):
    """Solve the Möbius fixed point for the three squared diagonal entries."""
    h = h.real
    diag = h.diagonal()
    kk = np.array([h[0,1],h[1,2],h[2,0]])**2
    matrix = np.eye(2)
    scale = max(diag)
    for d,k in zip(diag/scale,kk/scale**2):
        matrix = np.array([[0.,k],[-1.,d]])@matrix
    a,b,c,d = matrix.ravel()
    candidates = []
    signs = np.array([1.,np.sign(h[0,1]),np.sign(h[0,1]*h[1,2])])
    rotated = signs[:,None]*h*signs[None,:]
    angle = 0. if off_product(h)>0 else np.pi
    for x in np.roots([c,d-a,-b]):
        if abs(x.imag)>3.e-7:
            continue
        x0 = x.real*scale
        if not 0<x0<diag[0]:
            continue
        x1 = kk[0]/(diag[0]-x0)
        if not 0<x1<diag[1]:
            continue
        x2 = kk[1]/(diag[1]-x1)
        if not 0<x2<diag[2]:
            continue
        x_all = np.array([x0,x1,x2])
        candidate = np.sqrt(np.r_[x_all,diag-x_all])
        if max(abs(h_of_texture(candidate,angle)-rotated).ravel())<1.e-13:
            candidates.append(candidate)
    if not candidates:
        raise ValueError("cyclic inverse infeasible")
    return candidates[0], signs


def rotation_12(t):
    return np.array([[np.cos(t),np.sin(t),0.],[-np.sin(t),np.cos(t),0.],[0.,0.,1.]])


def fit_block(values, portal=None):
    if portal:
        d,m = portal
        # abc are the exact portal eigenvalues in the B B-dagger block.
        abc = values*(m*m+d*d-values)/(d*d-values)
    else:
        abc = values
    target_h = h_from_eigenvalues(abc).real
    def high(t):
        rotation = rotation_12(t)
        return rotation.T@target_h@rotation
    def height(t):
        flux_delta = -4*off_product(high(t))
        if portal:
            return portal_difference(abc, flux_delta, *portal)
        return height_from_delta(abc, flux_delta)
    grid = np.linspace(-np.pi/2,np.pi/2,1601)
    samples = np.array([off_product(high(t)) for t in grid])
    negative = np.flatnonzero(samples < 0)
    roots = []
    for left,right in zip(negative[:-1],negative[1:]):
        if right != left+1:
            continue
        a,b = grid[left],grid[right]
        if (height(a)-TARGET)*(height(b)-TARGET) < 0:
            roots.append(brentq(lambda t: height(t)-TARGET,a,b,xtol=4.e-15))
    # Select the fitted root with the smaller explicitly evaluated charged
    # threshold spurion. No selection credit is assigned.
    def spurion_size(t):
        h = high(t)
        e = rotation_12(t).T@np.diag(YE2)@rotation_12(t)
        hz = cyclic_h(h,0.)
        return abs(np.trace((hz@hz-h@h)@e))
    root = min(roots,key=spurion_size)
    h = high(root)
    texture, signs = inverse_texture(h)
    e = rotation_12(root).T@np.diag(YE2)@rotation_12(root)
    mask = signs[:,None]*signs[None,:]
    h *= mask
    e *= mask
    zero = cyclic_h(h,0.)
    assert np.max(abs(zero-h_of_texture(texture,0.))) < 1.e-12
    diff = zero-h
    assert abs(e[0,2])+abs(e[1,2])==0
    assert abs(np.trace(diff@e)) < 1.e-25
    weak_weight = abs(np.trace((zero@zero-h@h)@e))
    if not portal:
        assert abs(cw_difference(h,zero)-TARGET)<1.e-19
        osc = oscillation_observables(rotation_12(root)@(h*mask)@rotation_12(root).T)
        assert np.max(abs(osc-np.r_[ANGLES,SPLITTINGS[1:]])) < 1.e-12
        shifted = h_of_texture(texture,np.pi-.082)
        shifted_osc = oscillation_observables(rotation_12(root)@(shifted*mask)@rotation_12(root).T)
        log_test = None
    else:
        m_bare = np.linalg.eigvalsh(zero)
        at_zero = portal_light(m_bare,*portal)
        spectrum, basis = np.linalg.eigh(h)
        actual_light = portal_light(spectrum,*portal)
        physical = rotation_12(root)@(signs[:,None]*basis)
        osc = oscillation_observables((physical*actual_light)@physical.T)
        assert np.max(abs(osc-np.r_[ANGLES,SPLITTINGS[1:]])) < 1.e-12
        shifted_osc = None
        log_test = portal_wavefunction_response(h, zero, e, *portal)
    return dict(phi_rotation_deg=np.rad2deg(root), mass_parameters=texture.tolist(), height_eV4=height(root),
                solar_delta_to_zero=-4*off_product(h), E_trace_order_H2=weak_weight,
                E_off_diagonal=e[0,1], lab_masses_eV=np.sqrt(values).tolist(),
                at_zero_masses_eV=np.sqrt(np.linalg.eigvalsh(zero) if not portal else at_zero).tolist(),
                fitted_root_count=len(roots), lab_five_observables=osc,
                at_pi_minus_0p082_observables=shifted_osc,
                exact_one_log_wavefunction_response=log_test,
                leading_log_per_unit_eV4=3*weak_weight/LOOP**2/(portal[1]**2)*portal[0]**2 if portal else None)


def portal_light(b2,d,m):
    total = m*m+d*d+b2
    return 2*d*d*b2/(total+np.sqrt(total**2-4*d*d*b2))


def portal_parts(values, delta_det, d, m):
    s1,s2,d0 = invariants(values)
    def integrand(t):
        x = np.exp(t)
        z = x+d*d
        y = x*(x+m*m+d*d)/z
        denom = y*(y*(y+s1)+s2)+d0
        return x*x*np.log1p(delta_det/denom)
    return [quad(integrand, a,b, epsabs=1.e-19, epsrel=1.e-9)[0]/(8*np.pi**2)
            for a,b in [(-65,0),(0,np.log(m*m)),(np.log(m*m),np.log(m*m)+35)]]


def portal_difference(values, delta_det, d, m):
    return sum(portal_parts(values, delta_det, d, m))


def portal_wavefunction_response(hpi, h0, e, d, m):
    """Exact linear determinant response to delta(d^dagger d)=-3*d^2*E/LOOP."""
    spectra = []
    for h in (hpi,h0):
        values, rotation = np.linalg.eigh(h)
        spectra.append((values, np.diag(rotation.conj().T@e@rotation).real))

    def integrand(t):
        x = np.exp(t)
        z = x+d*d
        a = x*(x+m*m+d*d)
        moments = [np.dot(w, values**2/(a+z*values)) for values,w in spectra]
        return x**3*m*m*z/a**2*(moments[1]-moments[0])
    # The terms independent of C and linear in C were removed analytically.
    cuts = [-55., 0., np.log(m*m), np.log(m*m)+34.]
    integral = sum(quad(integrand,a,b,epsrel=1.e-9,epsabs=1.e-55)[0]
                   for a,b in zip(cuts[:-1],cuts[1:]))
    return 3*d*d/(8*np.pi**2*LOOP)*integral


def diagonal_and_generic():
    data = []
    for delta in (0.,np.pi):
        h = h_from_eigenvalues(SPLITTINGS,delta).real
        prod = off_product(h)
        min_m1_sq = max(0.,-np.linalg.eigvalsh(comparison(h))[0])
        lambdas = SPLITTINGS+min_m1_sq
        # For the reversed branch the lab data describe the positive triangle,
        # giving massless m1 on the opposite, maximum-energy phase at threshold.
        peak_eigs = np.linalg.eigvalsh(cyclic_h(h+min_m1_sq*np.eye(3),0.))
        reverse_height = height_from_delta(np.maximum(peak_eigs,0),4*prod)
        data.append(dict(delta_deg=np.rad2deg(delta), positive_triangle_eV6=prod,
                         reversed_minimum_lab_m1_eV=np.sqrt(min_m1_sq),
                         reversed_lab_sum_eV=np.sqrt(lambdas).sum(),
                         reversed_height_eV4=reverse_height))
    return data


def thermal_changes(texture):
    a = np.maximum(np.linalg.eigvalsh(h_of_texture(texture,np.pi)),0.)
    b = np.linalg.eigvalsh(h_of_texture(texture,0.))
    def warmer(x):
        q = x*TNU
        # Rationalized subtraction of the two relativistic dispersions.
        velocity = (b-a)/(np.sqrt(q*q+a)+np.sqrt(q*q+b))
        return x*x*expit(-x)*sum(velocity)
    value = TNU**3/np.pi**2*quad(warmer,0,55,epsabs=1.e-14)[0]
    return dict(relic_delta_eV4=value,relic_over_height=value/TARGET,
                sum_lab=np.sqrt(a).sum(),sum_vacuum=np.sqrt(b).sum())


def main():
    values = SPLITTINGS+(4.e-3)**2
    direct = fit_block(values)
    portal_cases = []
    m = 1.e12
    for eps in (.005,.01,.02):
        d = eps*m
        portal = fit_block(values,(d,m))
        abc = values*(m*m+d*d-values)/(d*d-values)
        portal.update(d_over_M=eps,M_eV=m,charged_Yukawa_diagonal=np.sqrt(2)*d/VEV,
                      decomposition=portal_parts(abc,portal["solar_delta_to_zero"],d,m),
                      active_norm_loss=eps**2/(1+eps**2))
        portal_cases.append(portal)
    # Off-block rotation of the charged leptons as an illustrative hard-leak
    # control at the same cyclic parameters. This is not an oscillation fit.
    h0 = h_of_texture(direct["mass_parameters"],0.)
    hpi = h_of_texture(direct["mass_parameters"],np.pi)
    t = .3
    o = np.array([[np.cos(t),0.,np.sin(t)],[0.,1.,0.],[-np.sin(t),0.,np.cos(t)]])
    e = o.T@np.diag(YE2)@o
    delta = np.trace((h0-hpi)@e).real
    projections = np.array([np.sqrt(.02029), np.sqrt(.407*(1-.02391)),
                            np.sqrt((1-.620)*(1-.02391))])
    solar_upper = np.array([np.sqrt(.344),1.,1.])
    relative = (8.03e-5/.002428)*solar_upper/projections
    triangle_arg_bound = sum(np.arcsin(relative[i]*solar_upper[j]/projections[j])
                             for i,j in ((0,1),(1,2),(2,0)))
    output = dict(target_exact_eV4=TARGET,target_density_equivalent_K=TARGET**.25*elementary_charge/Boltzmann,
                  determinants=symbolic(),ceiling=ceiling(),diagonal=diagonal_and_generic(),direct=direct,
                  full_marginal_NuFIT_box_triangle_arg_bound=triangle_arg_bound,
                  portal=portal_cases,unprotected_delta_Tr_H_E=delta,
                  generic_hard_size_eV4=2*HIGGS**2*abs(delta)/LOOP**2,
                  generic_portal_one_log_at_M_1keV=6*1.e6*abs(delta)/LOOP**2,
                  thermal=thermal_changes(direct["mass_parameters"]))
    print(json.dumps(output,indent=2,allow_nan=False))


if __name__ == "__main__":
    main()
