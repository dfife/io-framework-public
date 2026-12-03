"""Closed Einstein--Klein--Gordon forward scan with common distance scores."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from itertools import product
import json
from math import cos, exp, pi, sin, sqrt
from multiprocessing import get_context

import numpy as np
from scipy.constants import c, G, Julian_year, hbar, elementary_charge
from scipy.integrate import solve_ivp
from scipy.interpolate import CubicSpline
from scipy.optimize import brentq, minimize

from kerr_route_a_vcdm_regular_width_2026_12_01 import DistanceModel, Flat, Scores

F_VALUES = (.7, 1., 1.3)
ANGLES = (.15, .35, .65, .90, 1.15)
DEPTHS = (-.05, -.15, -.50)
CURVATURES = (.002, .001, .0002)
BOUNDS = ((67.4, 70.), (.20, .50), (2., 2.6))
EARLY = 1/(1+4e9)
GIGAYEAR = 1e9*Julian_year
PS_DENSITY = 1.80900097e-9


class NoObserver(RuntimeError):
    """No first expanding H0 crossing within the bound of the shooting search."""


class Cosine(DistanceModel):
    def __init__(self, source, H0, matter, wb, f, theta_i, trough, K, *,
                 a_i=EARLY, top=None, rtol=3e-9):
        super().__init__(source, H0, wb)
        self.matter, self.curvature = matter, K
        self.f, self.theta_i, self.trough = f, theta_i, trough
        self.a_i, self.n_i, self.rtol = a_i, np.log(a_i), rtol
        self.H_SI = c/self.hubble_length
        self.critical_si = 3*self.H_SI**2*c*c/(8*pi*G)
        if top is None:
            # For an expanding canonical scalar, rho_phi only decreases.
            target = 1-matter-self.radiation+K
            frac = (1+cos(theta_i))/2
            lower = trough+(target-trough)/frac
            upper = lower*1.20
            while upper <= 8.:
                if self.residual(upper) > 0:
                    break
                upper *= 1.20
            else:
                for upper in np.geomspace(lower*1.01, 8., 36):
                    if self.residual(upper) > 0:
                        break
                else:
                    raise NoObserver('No expanding H0 normalization bracket through top=8')
            top = brentq(self.residual, lower, upper, xtol=4e-12)
        self.set_top(top)
        self.history = self.solve_past(dense=True)
        if self.history.t[-1] != 0.:
            raise NoObserver('Upper turn occurred before a=1')
        self.theta_now, self.v_now = self.history.y[:, -1]
        self.E_now = sqrt(self.e2(1., self.theta_now, self.v_now))
        self.alpha_PS = self.top*self.critical_si/PS_DENSITY
        grid = np.linspace(self.n_i, 0., 1281)
        theta, v = self.history.sol(grid)
        energy = self.potential(theta)+self.f**2*v*v/6
        self.past_scalar = CubicSpline(grid, energy, extrapolate=False)
        self.fast_distance = None

    def prepare_fast_distance(self):
        z = np.linspace(0., 2.5, 385)
        self.fast_distance = CubicSpline(z, 1/self.expansion(1/(1+z))).antiderivative()

    def dc(self, z, order=64):
        if self.fast_distance is None:
            return super().dc(z, order)
        assert np.max(z) <= 2.5
        return self.fast_distance(z)

    def set_top(self, top):
        self.top = top
        self.amplitude = (top-self.trough)/2

    def potential(self, theta):
        return self.trough+self.amplitude*(1+np.cos(theta))

    def e2(self, a, theta, v):
        return (self.matter/a**3+self.radiation/a**4-self.curvature/a**2
                + self.trough+self.amplitude*(1+cos(theta))+self.f**2*v*v/6)

    def solve_past(self, *, dense=False):
        def rhs(n, state):
            theta, v = state
            a = exp(n)
            h = sqrt(max(self.e2(a, theta, v), .005))
            return v/h, -3*v+3*self.amplitude*sin(theta)/(self.f**2*h)

        def floor(n, state):
            return self.e2(exp(n), *state)-.01

        floor.direction = -1
        floor.terminal = True
        return solve_ivp(rhs,(self.n_i,0.),(self.theta_i,0.), method='DOP853',
                         events=floor, rtol=self.rtol,atol=1e-12,dense_output=dense)

    def residual(self, top):
        self.set_top(top)
        trajectory = self.solve_past()
        assert trajectory.success
        if trajectory.t[-1]<0:
            return -.99
        return self.e2(1., *trajectory.y[:, -1])-1

    def expansion(self, a):
        n = np.clip(np.log(a), self.n_i, 0.)
        return np.sqrt(self.matter/a**3+self.radiation/a**4-self.curvature/a**2+self.past_scalar(n))

    def future(self):
        def rhs(_, state):
            n, theta, v, h = state
            a = exp(n)
            return (h, v, -3*h*v+3*self.amplitude*sin(theta)/self.f**2,
                    -1.5*self.matter/a**3-2*self.radiation/a**4+self.curvature/a**2-self.f**2*v*v/2)

        def turn(_, state):
            return state[-1]

        turn.direction = -1
        turn.terminal = True
        result = solve_ivp(rhs,(0.,50.),(0.,self.theta_now,self.v_now,self.E_now),
                           events=turn, method='DOP853',rtol=2e-11,atol=1e-13,max_step=.12)
        assert result.success
        if len(result.t_events[0]) != 1:
            return dict(turn=False)
        n, theta, v, h = result.y[:, -1]
        a_turn = exp(n)
        hdot = rhs(0., result.y[:, -1])[-1]
        residual = max(abs(self.e2(exp(n_i),t_i,v_i)-h_i*h_i)
                       for n_i,t_i,v_i,h_i in result.y.T)
        assert hdot<0 and residual<3e-8 and abs(h)<2e-13
        radius = self.hubble_length/sqrt(self.curvature)
        minimum_mass = c*c*a_turn*radius/(2*G)
        kinetic = self.f**2*self.v_now**2/6
        w = (kinetic-self.potential(self.theta_now))/(kinetic+self.potential(self.theta_now))
        age = result.t[-1]/self.H_SI/GIGAYEAR
        beta = self.f**2*self.v_now**2/2
        dH = -1.5*self.matter-2*self.radiation+self.curvature-beta
        scale = (radius/(2*G*4.5e53/c**2))**3*(4.5e53/minimum_mass)**2
        return dict(turn=True, w0=float(w), q0=float(-1-dH), top=self.top,
                    V0=(self.top+self.trough)/2, V1=self.amplitude, alpha_PS=self.alpha_PS,
                    mass_eV=hbar*self.H_SI/elementary_charge*sqrt(3*self.amplitude)/self.f,
                    a_turn=a_turn, after_today_Gyr=age, R0_Gly=radius/(c*GIGAYEAR),
                    Rturn_Gly=a_turn*radius/(c*GIGAYEAR), minimum_mass=minimum_mass,
                    turn_Hdot=float(hdot), max_friedmann_residual=float(residual),
                    max_H0_error=abs(self.E_now-1), shear_dilution=a_turn**-6,
                    BBN_product=1.04111e-11*scale, CMB_shear_product=2.41414e-9*scale,
                    today_MS_over_turn=(1+self.curvature)/(self.curvature*a_turn),
                    dust_MS_over_turn=self.matter/(self.curvature*a_turn),
                    BBN_MS_over_turn=(self.matter+self.radiation/EARLY
                                      + EARLY**3*self.potential(self.theta_i))/(self.curvature*a_turn))


def profile(scores, family, initial, *, prior='curved', fast=True):
    lower = np.array(BOUNDS)[:,0]
    span = np.diff(np.array(BOUNDS),axis=1).ravel()

    def function(unit):
        p = lower+span*unit
        try:
            model = family(*p)
            if isinstance(model, Cosine) and fast:
                model.prepare_fast_distance()
            row = scores(model)
        except NoObserver:
            return 1e12
        return row['SN']+row['BAO']+row['CMB'][prior]

    result = minimize(function,(initial-lower)/span,method='L-BFGS-B',
                      jac='2-point',bounds=[(0.,1.)]*3,
                      options={'ftol':5e-12,'gtol':2e-5,'maxiter':65,
                               'finite_diff_rel_step':2e-6})
    result.x = lower+span*result.x
    return result


SCAN_SCORES = None


def scan_shape(shape):
    f, angle, trough, K = shape
    labels = dict(f=f, angle=angle, trough=trough, Omega_k=-K)
    scores = SCAN_SCORES

    def family(h,m,w):
        return Cosine(scores.source,h,m,w/100,f,angle,trough,K)

    for m in (.305,.25,.35,.40,.45,.50,.20):
        try:
            family(68.5,m,2.25)
            break
        except NoObserver:
            continue
    else:
        return dict(**labels, reason='No bracket for H0 on starting matter seeds')

    fit = profile(scores,family,[68.5,m,2.25])
    model = family(*fit.x)
    row = scores(model)
    optical_delta = abs(row['total']-fit.fun)
    if optical_delta > 2e-5:
        refined = profile(scores,family,fit.x,fast=False)
        if refined.fun <= row['total']:
            fit = refined
            model = family(*fit.x)
            row = scores(model)
    row.update(**labels, converged=bool(fit.success), fast_optical_delta=optical_delta,
               **model.future())
    return row


def run(quick=False, workers=1):
    scores = Scores()
    scores.prepare_sn()
    source = scores.source
    check = []
    for a_i in (1e-4, EARLY):
        model = Cosine(source,68.,.31,.02237,1.,.30,-.10,.001,a_i=a_i,rtol=2e-11)
        check.append(dict(a_i=a_i, **model.future(), **scores(model)))
    flat = {}
    for prior in ('curved','flat'):
        make_flat = lambda h,m,w:Flat(source,h,m,w/100)
        fit = profile(scores,make_flat,[68.5,.305,2.25],prior=prior)
        flat[prior] = dict(**scores(make_flat(*fit.x)), converged=bool(fit.success))
    if quick:
        return dict(benchmark=check, flat=flat)

    global SCAN_SCORES
    SCAN_SCORES = scores
    grid = list(product(F_VALUES,ANGLES,DEPTHS,CURVATURES))
    if workers == 1:
        results = list(map(scan_shape, grid))
    else:
        with ProcessPoolExecutor(max_workers=workers, mp_context=get_context('fork')) as pool:
            results = list(pool.map(scan_shape, grid))
    rows = [r for r in results if 'total' in r]
    unnormalized = [r for r in results if 'reason' in r]

    # Independently target-lock the PS height in the best f=1 shape, before
    # profiling H0 and baryon density. This removes one continuous calibration.
    best = min((r for r in rows if r['f']==1), key=lambda r:r['total'])

    def anchored(h, w):
        f, angle, trough, K = (best[k] for k in ('f','angle','trough','Omega_k'))
        H_si = c/(c*source.k.Mpc_km/h)
        rho = 3*H_si**2*c*c/(8*pi*G)
        top = .30*PS_DENSITY/rho

        def factory(m):
            return Cosine(source,h,m,w/100,f,angle,trough,-K,top=top)

        m = brentq(lambda m:factory(m).E_now-1,.15,.6,xtol=1e-11)
        if not .20<=m<=.50:
            raise NoObserver('anchored matter outside box')
        return factory(m)

    def locked_cost(p):
        try:
            return scores(anchored(*p))['total']
        except NoObserver:
            return 1e12

    fit = minimize(locked_cost,[68.5,2.25],bounds=(BOUNDS[0],BOUNDS[2]),
                   method='L-BFGS-B',options={'ftol':4e-12,'gtol':5e-6,'eps':3e-6})
    locked = anchored(*fit.x)
    return dict(benchmark=check, flat=flat, rows=rows, unnormalized=unnormalized,
                PS_anchored=dict(**scores(locked), **locked.future(),
                                 angle=locked.theta_i, f=locked.f,
                                 trough=locked.trough, converged=bool(fit.success)))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--quick',action='store_true',help='Run the benchmark and flat control alone.')
    parser.add_argument('--workers',type=int,choices=(1,2,3),default=1)
    args = parser.parse_args()
    print(json.dumps(run(args.quick,args.workers),indent=2,allow_nan=False))
