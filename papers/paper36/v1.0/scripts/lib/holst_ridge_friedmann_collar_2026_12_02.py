"""Kinetic-normalized cyclic Dirac ridge, first homogeneous turn and DEC slice.

Natural densities are eV^4, normalized by the exact H0 trial critical density.
Time is H0*t, theta is the dimensionless Holst angle, and kappa=-Omega_k0.
"""
import json
from math import exp, log, pi, sqrt

import numpy as np
from numba import njit
from scipy.constants import Boltzmann, elementary_charge
from scipy.integrate import quad, solve_ivp
from scipy.interpolate import CubicSpline
from scipy.optimize import root
from scipy.special import expit, roots_legendre

import schwarzschild_zero_cosine_collar_slice_2026_12_01 as collar
from nieh_yan_ocean_keyhole_2026_12_01 import (
    F_HOLST, THETA_INIT, angle_solutions, jarlskog, physical_texture, potential,
)
from nieh_yan_cyclic_neutrino_audit_2026_12_01 import SPLITTINGS, TNU, h_of_texture
from schwarzschild_cosine_core_containment_2026_12_01 import A_LAST_SCATTER, C, G, GYR, MPC
from schwarzschild_post_equator_vaidya_2026_12_01 import step as smooth_step
from horizon_entropy_relaxation_audit_2026_12_01 import CRITICAL_TODAY
from nieh_yan_ocean_keyhole_2026_12_01 import RHO_CRIT


OMEGA_M = .310
KG = F_HOLST**2/6
THETA_GRID = np.linspace(0., pi, 1201)
PHOTON = pi*pi/15*(Boltzmann*2.7255/elementary_charge)**4
q, dq = roots_legendre(96)
q, dq = 27.5*(q+1), 27.5*dq
FERMI = dq*q*q*expit(-q)/pi**2


class Background:
    def __init__(self, hubble, kappa, theta0, m1):
        self.hubble = hubble*1000/MPC
        self.critical = RHO_CRIT*(hubble/68)**2
        self.kappa = kappa
        self.photon = PHOTON/self.critical
        self.theta0, self.m1 = theta0, m1
        self.spectrum = SPLITTINGS+m1*m1
        self.product = np.prod(self.spectrum)/(2*(1+np.cos(theta0)))
        values, vacuum, self.det0 = potential(theta0, m1, self.product)
        spectrum_on_grid = np.array([values(t) for t in THETA_GRID])
        endpoints = ((1, np.zeros(3)), (1, np.zeros(3)))
        self.spectral = CubicSpline(THETA_GRID, spectrum_on_grid, bc_type=endpoints)
        self.v2, self.v4, self.m2, self.m24 = self.well_coefficients(spectrum_on_grid[0])
        # The independent integral coefficients avoid subtracting large, almost
        # equal spectral logarithms when the field crosses the minimum.
        self.vacuum = CubicSpline(THETA_GRID, [vacuum(t)/self.critical for t in THETA_GRID],
                                  bc_type=((1, 0.), (1, 0.)))
        assert abs(self.value_force(.019)[0]-self.vacuum(.019)) < 2.e-11
        self.dust = OMEGA_M-self.relic(1., theta0)[0]

    def well_coefficients(self, eig):
        self.mass_minimum = np.sqrt(eig)
        d = 2*self.product
        def integral(power):
            return quad(lambda t: exp(2*t)/np.prod(exp(t)+eig)**power,
                        -58, 45, epsabs=1.e-11, epsrel=2.e-12)[0]/(8*pi*pi*self.critical)
        first, second = integral(1), integral(2)
        slopes = np.array([1/np.prod(e-np.delete(eig,i)) for i,e in enumerate(eig)])
        curvature = -d/2*slopes
        slopes2 = np.array([-2*(3*e-eig.sum())*s**3 for e,s in zip(eig,slopes)])
        fourth = d/24*slopes+d*d/8*slopes2
        return d*first/2, -d*first/24+d*d*second/8, curvature, fourth

    def value_force(self, theta):
        if abs(theta) < .02:
            t2 = theta*theta
            return t2*(self.v2+self.v4*t2), theta*(2*self.v2+4*self.v4*t2)
        unsigned = abs(theta)
        return self.vacuum(unsigned), np.copysign(1.,theta)*self.vacuum(unsigned,1)

    def relic(self, a, theta):
        t = TNU/a
        if abs(theta) < .02:
            t2 = theta*theta
            eig = self.mass_minimum**2+t2*(self.m2+self.m24*t2)
            derivative = theta*(2*self.m2+4*self.m24*t2)
        else:
            eig = np.maximum(self.spectral(abs(theta)),0.)
            derivative = np.copysign(1.,theta)*self.spectral(abs(theta),1)
        e = np.sqrt((q*t)[:,None]**2+eig)
        prefactor = t**3/self.critical
        rho = prefactor*np.dot(FERMI,e.sum(axis=1))
        pressure = prefactor*t*t/3*np.dot(FERMI*q*q,(1/e).sum(axis=1))
        force = prefactor/2*np.dot(FERMI,(1/e)@derivative)
        return rho,pressure,force

    def friedmann(self, a, theta, velocity):
        v, _ = self.value_force(theta)
        return (self.dust/a**3+self.photon/a**4+KG*velocity**2+v
                +self.relic(a,theta)[0]-self.kappa/a**2)

    def past(self, tolerance):
        def rhs(n,state):
            theta,velocity,_ = state
            a = exp(n)
            h = sqrt(self.friedmann(a,theta,velocity))
            force = self.value_force(theta)[1]+self.relic(a,theta)[2]
            return velocity/h, -3*velocity-force/(2*KG*h), sqrt(self.kappa)/(a*h)
        return solve_ivp(rhs,(log(1.e-4),0.),(THETA_INIT,0.,0.),method="DOP853",
                         rtol=tolerance,atol=tolerance/100,max_step=.12,dense_output=True)

    def future(self, today):
        def ode(_,state):
            a,ah,theta,velocity,_ = state
            h = ah/a
            v,force = self.value_force(theta)
            rho,p,source = self.relic(a,theta)
            ah_dot = -a/2*(self.dust/a**3+2*self.photon/a**4+
                            rho+3*p+4*KG*velocity**2-2*v)
            return ah,ah_dot,velocity,-3*h*velocity-(force+source)/(2*KG),sqrt(self.kappa)/a

        def reach_small_amplitude(_, state):
            a,_,theta,velocity,_ = state
            return KG*velocity**2+self.value_force(theta)[0]-self.v2*(.002)**2
        reach_small_amplitude.terminal = True
        reach_small_amplitude.direction = -1

        theta,velocity,_ = today
        cut = solve_ivp(ode,(0.,4000.),[1.,1.,theta,velocity,0.],
                        events=reach_small_amplitude,method="DOP853",
                        rtol=3.e-12,atol=3.e-14,max_step=.30)
        assert cut.status==1
        a,ah,theta,velocity,chi = cut.y[:,-1]
        defect = np.max(np.abs(np.array([self.friedmann(a,t,v)-ah**2/a**2
                                         for a,ah,t,v,_ in cut.y.T])*cut.y[0]**3))
        v = self.value_force(theta)[0]
        jp = np.copysign(sqrt(v),theta)
        jq = sqrt(KG)*velocity
        action = a**3*(jp*jp+jq*jq)
        state = np.array([log(a),ah*sqrt(a),action,np.arctan2(jp,jq),chi])
        density = np.dot(FERMI,np.ones_like(q))*TNU**3/self.critical
        moment = np.dot(FERMI,q*q)*TNU**5/(2*self.critical)
        mass_derivative = np.sum(self.m2/(2*self.mass_minimum))
        # Late relic expansion in T/m and theta. The retained terms all
        # derive from the same rho_nu(a,theta) so work/pressure are consistent.
        pars = np.array([self.kappa,self.photon,self.dust,
                         sqrt(self.v2/KG),self.v4/self.v2**2,
                         density*self.mass_minimum.sum(),density*mass_derivative/self.v2,
                         moment*np.sum(1/self.mass_minimum),
                         -moment*np.sum(self.m2/(2*self.mass_minimum**3))/self.v2])
        mass = max((self.friedmann(a,t,v)+self.kappa/a**2)*a**3
                   for a,_,t,v,_ in cut.y.T)
        return cut.t[-1],state,pars,defect,mass,float(TNU/(a*self.mass_minimum.min()))


@njit
def late_rhs(state, pars):
    ell, p, action, phase, _ = state
    kappa, photon, _, omega, anharmonic, _, mass_v, moment, moment_v = pars
    inv = np.exp(-ell)
    decay = inv*np.sqrt(inv)
    h = p*decay
    s, c = np.sin(phase), np.cos(phase)
    co = c*c-s*s
    v = s*s*action*decay**2
    # V'(theta)/(2*sqrt(KG)*sign(theta)*sqrt(V)) to the retained well order.
    local_omega = omega*(1+1.5*anharmonic*v)
    coupling = (mass_v+moment_v*inv*inv)*decay**2
    pressure3 = photon*inv+2*inv*inv*(moment+moment_v*v)
    return np.array((h, -.5*decay*(kappa/inv+pressure3+3*action*co),
                     -action*(3*h*co+2*s*c*local_omega*coupling),
                     local_omega*(1+s*s*coupling)+3*h*s*c, np.sqrt(kappa)*inv))


@njit
def advance(state, pars, dt):
    k1 = late_rhs(state, pars)
    k2 = late_rhs(state+(.5*dt)*k1, pars)
    k3 = late_rhs(state+(.5*dt)*k2, pars)
    k4 = late_rhs(state+dt*k3, pars)
    return state+(dt/6)*(k1+2*k2+2*k3+k4)


@njit
def phase_turn(state, pars, dt, ray_targets):
    kappa, photon, dust, freq, _, rest, mass_v, moment, moment_v = pars
    residual = 0.
    ray_events = np.zeros((len(ray_targets),2))
    ray = 0
    for i in range(int(2.e8/dt)):
        next_state = advance(state,pars,dt)
        while ray < len(ray_targets) and next_state[4] >= ray_targets[ray]:
            fraction = (ray_targets[ray]-state[4])/(next_state[4]-state[4])
            ray_events[ray,0] = (i+fraction)*dt
            ray_events[ray,1] = np.exp(state[0]+fraction*(next_state[0]-state[0]))
            ray += 1
        if next_state[1] <= 0:
            lo, hi = 0., dt
            for _ in range(35):
                mid = (lo+hi)*.5
                if advance(state,pars,mid)[1] > 0:
                    lo = mid
                else:
                    hi = mid
            final = advance(state,pars,(lo+hi)*.5)
            return final, (i*dt+(lo+hi)*.5), residual, ray_events
        if i % 2048 == 0:
            ell,p,action,phase,_ = next_state
            inv = np.exp(-ell)
            v = action*inv**3*np.sin(phase)**2
            total = dust+photon*inv+action+rest+mass_v*v+inv**2*(moment+moment_v*v)
            residual = max(residual,abs(p*p+kappa/inv-total))
        next_state[3] %= 2*pi
        state = next_state
    raise ValueError("late phase never reaches first turn")


def solve_today(hubble,kappa,tol=7.e-12):
    def simultaneous(x):
        theta0, m1_mev = x
        test = Background(hubble,kappa,theta0,m1_mev/1000)
        theta,v,_ = test.past(tol).y[:,-1]
        return theta-theta0,test.friedmann(1.,theta,v)-1
    solution = root(simultaneous,[2.032,1.7],tol=2.e-10)
    assert solution.success and max(abs(np.array(simultaneous(solution.x)))) < 1.e-10
    theta0,m1_mev = solution.x
    data = Background(hubble,kappa,theta0,m1_mev/1000)
    return data,data.past(tol)


def collar_witness(model,today,chi_cmb,mu_parent):
    theta,vel,_ = today
    scale = min(1.,sqrt(model.kappa/.002))
    saved = collar.DUST_TAPER, collar.MATTER_EDGE
    # Within this separate run the inherited mass-taper construction is
    # rescaled with the curvature radius, then its defaults are restored.
    collar.DUST_TAPER, collar.MATTER_EDGE = np.array(saved)*scale
    try:
        data = collar.run((1.,F_HOLST*theta,F_HOLST*vel,chi_cmb,0.),
                          lambda phi: model.value_force(phi/F_HOLST)[0],
                          radiation=model.photon,kappa=model.kappa,parent_mu=mu_parent)
    finally:
        collar.DUST_TAPER, collar.MATTER_EDGE = saved
    # Subtract a positive tapered isotropic collisionless distribution from
    # the previously-computed dust slot. The taper uses the momentum weight.
    # Where that weight is nonzero the field is at theta_today exactly.
    nu = model.relic(1.,theta)[0]
    data["dust_margin_with_relic_E8"] = data["dust_margin_in_8pi_units"]-3*nu/model.kappa
    data["parent_mass_kg"] = mu_parent*C**3/(2*G*model.hubble*sqrt(model.kappa))
    assert data["dust_margin_with_relic_E8"]>0
    return data


def flavor(model):
    outcomes = []
    for delta,alpha,_ in angle_solutions(model.theta0,model.product):
        texture,_ = physical_texture(model.theta0,model.m1,delta,alpha)
        # Algebraic construction at pi has one null right-handed direction.
        u1,u2,u3,y1,y2,y3 = texture
        null = np.array([1.,-u1/y1,u1*u2/(y1*y2)])
        null /= np.linalg.norm(null)
        zero_mass = np.linalg.eigvalsh(h_of_texture(texture,pi))[0]
        assert abs(zero_mass)<2.e-15
        outcomes.append(dict(delta_deg=np.rad2deg(delta),J=jarlskog(delta),alpha_deg=np.rad2deg(alpha),
                             pi_null_phase_derivative_norm_eV=abs(y3*null[0])))
    assert len(outcomes)==8
    assert min(abs(a["J"]-b["J"]) for i,a in enumerate(outcomes) for b in outcomes[:i])>1.e-5
    return sorted(outcomes,key=lambda x:x["delta_deg"])


def run(hubble,kappa,steps):
    model,past = solve_today(hubble,kappa)
    theta,v,chi = past.y[:,-1]
    chi_cmb = chi-past.sol(log(A_LAST_SCATTER))[2]
    vacuum, _ = model.value_force(theta)
    nn,pn,_=model.relic(1.,theta)
    kinetic = KG*v*v
    time,state,pars,defect,max_mass,late_temperature = model.future(past.y[:,-1])
    unit = C**3/(2*G*model.hubble*sqrt(kappa))
    core_edge = pi-np.arcsin(collar.CORE_EDGE)
    ray_targets = np.array([core_edge-chi_cmb,core_edge,pi])
    rows = []
    for dt in steps:
        final,elapsed,late_defect,ray_events = phase_turn(state,pars,dt,ray_targets)
        a = exp(final[0])
        inv = 1/a
        v_final = final[2]*inv**3*np.sin(final[3])**2
        rho_nu_a3 = pars[5]+pars[6]*v_final+inv**2*(pars[7]+pars[8]*v_final)
        hdot = late_rhs(final,pars)[1]*inv**1.5
        assert hdot<0
        terminal_constraint = abs(kappa*a-model.dust-model.photon/a-final[2]-rho_nu_a3)
        constraint = max(defect,late_defect,terminal_constraint)
        assert constraint/max_mass < 1.e-5
        assert np.all(ray_events[:,0] > 0.)
        follow = solve_ivp(lambda _,y: late_rhs(y,pars),(0.,16*pi/pars[3]),final,
                           method="DOP853",rtol=2.e-12,atol=2.e-14,max_step=dt)
        recross = np.max(follow.y[1,1:]) > 0
        rows.append(dict(dt_H0=dt,a_turn=a,chi_future=final[4],chi_LSS_to_turn=chi_cmb+final[4],
                         radius_floor_kg=unit*a,proper_time_Gyr=(time+elapsed)/(model.hubble*GYR),
                         dH_H0_at_first_turn=hdot,scaled_constraint_abs=constraint,
                         positive_H_in_first_eight_periods=bool(recross),
                         ray_arrival_Gyr=((ray_events[:,0]+time)/(model.hubble*GYR)).tolist(),
                         ray_arrival_a=ray_events[:,1].tolist()))
    mu_parent = 1.02*max(max_mass/kappa,rows[-1]["a_turn"])
    return dict(H0=hubble,kappa=kappa,theta0=theta,m1_meV=1000*model.m1,
                sum_mass_eV=np.sqrt(model.spectrum).sum(),
                w_theta0=(kinetic-vacuum)/(kinetic+vacuum),w_total0=(kinetic-vacuum+pn+model.photon/3)/(1+kappa),
                Omega_V0=vacuum,Omega_K_theta0=kinetic,Omega_theta0=vacuum+kinetic,
                rho_theta0_J_m3=(kinetic+vacuum)*CRITICAL_TODAY*(hubble/68)**2,
                H2_today_minus_one=model.friedmann(1.,theta,v)-1,
                chi_LSS=chi_cmb,a_late=exp(state[0]),chi_late=state[4],late_T_over_m=late_temperature,
                equatorial_peak_mass_today_to_turn_kg=unit*max_mass/kappa,
                turns=rows,flavor=flavor(model),collar=collar_witness(model,past.y[:,-1],chi_cmb,mu_parent))


if __name__ == "__main__":
    import sys

    parameters = [(h,k) for h in (67.4,68.) for k in (.002,.0002)]
    if len(sys.argv)>1:
        parameters = [parameters[int(sys.argv[1])]]
    for h,k in parameters:
        print(json.dumps(run(h,k,(.8,.4)),allow_nan=False,default=lambda x: x.tolist()),flush=True)
