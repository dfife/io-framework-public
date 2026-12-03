"""Free-streaming cyclic Dirac Coleman-Weinberg benchmarks and sky distances."""
from concurrent.futures import ProcessPoolExecutor
import json
from math import acos, asinh, cos, exp, pi, sin, sqrt
from multiprocessing import get_context

import mpmath as mp
import numpy as np
from scipy.constants import Boltzmann, elementary_charge, G, c, hbar
from scipy.integrate import solve_ivp
from scipy.interpolate import CubicSpline
from scipy.optimize import brentq, least_squares, minimize
from scipy.special import roots_laguerre, roots_legendre, expit

from kerr_entropy_curve_constant_neutrinos_2026_12_01 import K, GAMMA, WIDTH
from kerr_route_a_einstein_cosine_thaw_2026_12_01 import EARLY, GIGAYEAR, Cosine, Scores
from kerr_route_a_vcdm_regular_width_2026_12_01 import DistanceModel

SCALE = .05
TEMPERATURE = 1.94537*Boltzmann/elementary_charge
CW_FACTOR = SCALE**4/(16*pi*pi)
RAW = np.array([3.930, 5.185, 46.285, 4.978, 9.032, 17.194])/1000
SPLITS = np.array([0., 7.41e-5, 2.511e-3])/SCALE**2
SHAPES = {'N-H1': (sqrt(1.5), asinh(1/GAMMA), 3.29e-11),
          'N-NY': (WIDTH, pi-.02, 2.5393e-11)}
X, LAG = roots_laguerre(56)
WX2 = LAG*X**2/(1+np.exp(-X))
UR = float(np.sum(WX2*X))
P, WP = roots_legendre(96)
P, WP = (1+P)/2, WP/2
WP = WP/(1-P)**2
P = P/(1-P)
REDSHIFTS = (0,1,10,100,300,1090,1e4,1e6,1e9)
SCORE = None


def invariants(entries):
    u, y = np.asarray(entries).reshape(2, 3)/SCALE
    diagonal = u*u+np.roll(y*y, 1)
    a, b = np.prod(u), np.prod(y)
    pair = (sum(diagonal)**2 - sum(diagonal**2)-2*sum((u*y)**2))/2
    return np.array([sum(diagonal), pair, (a-b)**2, 2*a*b])


class Cycle:
    def __init__(self, values):
        self.s1, self.s2, self.dmin, self.b = values
        self.q = (self.s1**2-3*self.s2)/9
        self.center = self.s1/3
        self.shift = self.center*(self.s2-2*self.center**2)
        self.dmax = self.shift+2*self.q**1.5
        if self.dmin <= 0 or self.dmin+2*self.b >= self.dmax:
            raise ValueError("Spectrum must remain positive and simple on the full phase circle")
        self.ref = self.log_sum(self.roots(0.))
        self.top = self.v(0. if self.b == 0 else pi)[0]

    def roots(self, theta):
        d = self.dmin+2*self.b*np.cos(np.asarray(theta)/2)**2
        angle = np.arccos((d-self.shift)/(2*self.q**1.5))/3
        high = self.center+2*sqrt(self.q)*np.cos(angle)
        # Synthetic deflation avoids cancellation in the two light roots.
        light_sum = self.s1-high
        light_product = d/high
        mid = (light_sum+np.sqrt(light_sum**2-4*light_product))/2
        return np.stack([light_product/mid, mid, high], axis=-1)

    @staticmethod
    def log_sum(roots):
        return np.sum(roots**2*np.log(roots), axis=-1)

    def v(self, theta):
        roots = self.roots(theta)
        a, b, d = np.moveaxis(roots, -1, 0)
        derivative = ((d*np.log(d)-b*np.log(b))/(d-b)
                      -(b*np.log(b)-a*np.log(a))/(b-a))/(d-a)
        value = CW_FACTOR*(self.ref-self.log_sum(roots))
        return value, 2*CW_FACTOR*self.b*np.sin(theta)*derivative

    @staticmethod
    def kernel(momentum, roots):
        a, b, d = np.sqrt(momentum**2+roots[:, None])
        return (a+b+d)/(2*a*b*d*(a+b)*(a+d)*(b+d))

    def source(self, a, theta, degeneracy=2):
        ratio = TEMPERATURE/(SCALE*a)
        roots = self.roots(theta)
        if ratio < .08:
            p = ratio*X
            integral = ratio**3*np.sum(WX2*self.kernel(p, roots))
        else:
            integral = np.sum(WP*P**2*expit(-P/ratio)*self.kernel(P, roots))
        return -degeneracy*SCALE**4/(2*pi*pi)*self.b*sin(theta)*integral

    def neutrinos(self, a, theta, full=False):
        ratios = a[..., None, None]*SCALE/TEMPERATURE if isinstance(a, np.ndarray) else a*SCALE/TEMPERATURE
        e = np.sqrt(X**2+ratios**2*self.roots(theta)[..., None])
        correction = (ratios**2*self.roots(theta)[..., None])/(e+X)
        rho = np.sum(WX2*correction, axis=(-2, -1))
        if not full:
            return rho
        pressure = -np.sum(WX2*correction*X/e, axis=(-2, -1))/3
        return rho, pressure


RAW_CYCLE = Cycle(invariants(RAW))


def fixed_spectral_inputs(theta_today, height):
    # Lock the raw determinant minimum as the fourth spectral input. Derive
    # the present light mass from the two splittings, determinant and phase.
    def values(b):
        d = RAW_CYCLE.dmin+b*(1+cos(theta_today))
        lo = brentq(lambda l: l*(l+SPLITS[1])*(l+SPLITS[2])-d, 0., .03, xtol=1e-15)
        lam = lo+SPLITS
        return [sum(lam), lam[0]*lam[1]+lam[0]*lam[2]+lam[1]*lam[2], RAW_CYCLE.dmin, b]

    def margin(b):
        s1, s2, dmin, b = values(b)
        q = (s1*s1-3*s2)/9
        ctr = s1/3
        return ctr*(s2-2*ctr**2)+2*q**1.5-dmin-2*b

    end = brentq(margin, 0., .003, xtol=1e-16)*.99999
    b = brentq(lambda b: Cycle(values(b)).top-height, 0., end, xtol=5e-16)
    return Cycle(values(b))


class Background(Cosine):
    def __init__(self, source, name, H0, matter, wb, cycle, degeneracy=2):
        DistanceModel.__init__(self, source, H0, wb)
        self.H_SI = c/self.hubble_length
        self.critical = (3*self.H_SI**2*c*c/(8*pi*G))*(hbar*c)**3/elementary_charge**4
        self.nu_norm = degeneracy*TEMPERATURE**4/(2*pi*pi*self.critical)
        self.radiation += (degeneracy/2-1)*3*UR*TEMPERATURE**4/(pi*pi*self.critical)
        self.dust, self.matter, self.curvature = matter, matter, K
        self.f, self.theta_i, _ = SHAPES[name]
        self.cycle, self.degeneracy = cycle, degeneracy
        self.n_i = np.log(EARLY)
        self.fast_distance = None
        self.solve()

    def e2(self, a, theta, v):
        return (self.dust/a**3+self.radiation/a**4-self.curvature/a**2+
                self.cycle.v(theta)[0]/self.critical+self.f**2*v*v/6+
                self.nu_norm*self.cycle.neutrinos(a, theta)/a**4)

    def slope(self, a, theta):
        return (self.cycle.v(theta)[1]+self.cycle.source(a, theta, self.degeneracy))/self.critical

    def solve(self):
        def rhs(n, state):
            theta, v = state
            a = exp(n)
            h = sqrt(self.e2(a, theta, v))
            return v/h, -3*v-3*self.slope(a, theta)/(self.f**2*h)

        solution = solve_ivp(rhs, (self.n_i, 0.), (self.theta_i, 0.),
                             method='DOP853', rtol=4e-9, atol=8e-12, dense_output=True)
        if not solution.success:
            raise RuntimeError(solution.message)
        self.today, self.velocity = solution.y[:, -1]
        self.history = solution.sol
        self.mass_today = SCALE*np.sqrt(self.cycle.roots(self.today))
        self.matter = self.dust+self.nu_norm*np.sum(WX2)*sum(self.mass_today)/TEMPERATURE

    def expansion(self, a):
        a = np.asarray(a)
        theta, v = self.history(np.clip(np.log(a).ravel(), self.n_i, 0.)).reshape((2,)+a.shape)
        return np.sqrt(self.e2(a, theta, v))

    def prepare_fast_distance(self, samples=1540):
        z = np.linspace(0., 2.5, samples)
        self.fast_distance = CubicSpline(z, 1/self.expansion(1/(1+z))).antiderivative()

    def future(self):
        m2 = 3*(self.cycle.v(1e-4)[1]/1e-4)/self.critical/self.f**2
        def rhs(_, state):
            n, theta, v, h = state
            a = exp(n)
            rho, p = self.cycle.neutrinos(a, theta, full=True)
            dh = (-1.5*self.dust/a**3-2*self.radiation/a**4+self.curvature/a**2
                  -self.f**2*v*v/2-1.5*self.nu_norm*(rho+p)/a**4)
            return h, v, -3*h*v-3*self.slope(a, theta)/self.f**2, dh

        def level(energy):
            def event(_, state):
                _, theta, v, _ = state
                return .5*v*v/m2 + 3*self.cycle.v(theta)[0]/(self.critical*self.f**2*m2)-energy
            event.direction = -1
            event.terminal = energy == 1e-6
            return event
        sol = solve_ivp(rhs, (0., 3000.), (0.,self.today,self.velocity,1.), method='DOP853',
                        rtol=2e-11, atol=1e-13, max_step=.4, events=[level(1e-5),level(1e-6)])
        if not sol.success or not all(len(t) for t in sol.t_events):
            raise RuntimeError("Late oscillation averaging cuts not reached")
        b_rad = self.radiation-3*self.nu_norm*UR
        m_endpoint = SCALE*np.sqrt(self.cycle.roots(0.))
        d_matter = self.dust+self.nu_norm*np.sum(WX2)*sum(m_endpoint)/TEMPERATURE
        cuts = []
        for ts, ys in zip(sol.t_events,sol.y_events):
            n, theta, v, _ = ys[0]
            theta = (theta+pi)%(2*pi)-pi
            a = exp(n)
            h = sqrt(self.e2(a,theta,v))
            d = d_matter+self.f**2*a**3*((v+1.5*h*theta)**2+m2*theta**2)/6
            mid = d/(2*self.curvature)
            semi = sqrt(mid**2+b_rad/self.curvature)
            turn = mid+semi
            angle = acos((a-mid)/semi)
            t = ts[0]+(mid*angle+semi*sin(angle))/sqrt(self.curvature)
            cuts.append((turn,t,h/sqrt(m2)))
        a, t, adiabaticity = cuts[-1]
        radius = self.hubble_length*a/sqrt(self.curvature)
        m = c*c*radius/(2*G)
        return dict(a_turn=a, time_Gyr=t/(self.H_SI*GIGAYEAR), radius_Gly=radius/(c*GIGAYEAR),
                    M_schw=m, M_ext=sqrt(2)*m, adiabaticity=adiabaticity,
                    cut_fraction=abs(a/cuts[0][0]-1),
                    hdot=-.5*self.curvature/a**2-.5*b_rad/a**4,
                    residual=max(abs(self.e2(exp(n),y,v)-h*h) for n,y,v,h in sol.y.T))


def normalized(name, omega_cdmb, wb, calibrated=True):
    source = SCORE.source
    height = SHAPES[name][2]
    def evaluate(params):
        h, th = params
        cycle = fixed_spectral_inputs(th, height) if calibrated else RAW_CYCLE
        model = Background(source, name, h, omega_cdmb/(h/100)**2, wb, cycle)
        return model, [model.e2(1.,model.today,model.velocity)-1, model.today-th]
    from scipy.optimize import root
    result = root(lambda z: evaluate(z)[1], (68.,SHAPES[name][1]-.15), tol=1e-10)
    model, residual = evaluate(result.x)
    if max(abs(np.array(residual)))>1e-8:
        raise ValueError((name,result.message,residual))
    return model


def raw_matrix_match(cycle):
    target = np.array([cycle.s1, cycle.s2, cycle.dmin, cycle.b])
    # Two independent texture directions are held at their supplied values.
    def entries(x):
        return RAW*np.exp([x[0],x[1],x[2],0.,0.,x[3]])
    result = least_squares(lambda x: (invariants(entries(x))-target)/target,
                           np.zeros(4),xtol=1e-13,gtol=1e-13,ftol=1e-13)
    if max(abs(result.fun))>3e-9:
        raise ValueError("Calibrated spectrum lacks the chosen texture witness",result.fun)
    return entries(result.x)


def fit(job):
    name, calibrated = job
    def evaluate(omega_m, omega_b):
        model = normalized(name,omega_m/1000,omega_b/1000,calibrated)
        model.prepare_fast_distance()
        return model, SCORE(model)
    optimum = minimize(lambda x: evaluate(*x)[1]['total'], [142.,22.37],
                       bounds=[(110.,185.),(20.,25.)],method='L-BFGS-B',jac='3-point',
                       options=dict(ftol=1e-12,gtol=3e-6,maxiter=60))
    model, row = evaluate(*optimum.x)
    model.prepare_fast_distance(4096)
    row = SCORE(model)
    cp = model.cycle
    v = cp.v(model.today)[0]
    kin = model.f**2*model.velocity**2/6*model.critical
    mat = raw_matrix_match(cp) if calibrated else RAW
    return row|dict(name=name+('' if calibrated else '_raw'), f=model.f, theta_initial=model.theta_i,
                    theta_today=model.today, top_ev4=cp.top, top_dimensionless=cp.top/model.critical,
                    omega_dust=model.dust*(model.H0/100)**2, w0=(kin-v)/(kin+v),
                    invariant=[cp.s1,cp.s2,cp.dmin,cp.b], masses_today=model.mass_today.tolist(),
                    splittings_today=(model.mass_today[1:]**2-model.mass_today[0]**2).tolist(),
                    matrix_meV=(1000*mat).tolist(), optimizer_success=bool(optimum.success),
                    phase_grid=model.history(-np.log1p(REDSHIFTS))[0].tolist(),
                    critical_ev4=model.critical, future=model.future())


def precision(values, theta, trajectory=None):
    with mp.workdps(54):
        s1,s2,dmin,b = map(lambda x:mp.mpf(str(x)),values)
        q=(s1*s1-3*s2)/9
        mid=s1/3
        def roots(angle):
            determinant=dmin+b*(1+mp.cos(angle))
            h=mp.acos((determinant-mid*(s2-2*mid*mid))/(2*q**mp.mpf('1.5')))/3
            hi=mid+2*mp.sqrt(q)*mp.cos(h)
            su=s1-hi
            pr=determinant/hi
            m=(su+mp.sqrt(su*su-4*pr))/2
            return pr/m,m,hi
        t=mp.mpf(str(theta))
        ls=roots(t)
        coefficient=mp.mpf('0.05')**4/(mp.pi**2)
        def kernel(p):
            j,k,l=[mp.sqrt(p*p+x) for x in ls]
            return (j+k+l)/(2*j*k*l*(j+k)*(j+l)*(k+l))
        def vacuum():
            i0=mp.quad(lambda p:p*p*kernel(p),[0,.01,.1,1,10,mp.inf])
            i1=mp.quad(lambda p:p**3*kernel(p),[0,.01,.1,1,10,mp.inf])
            log_diff = ((ls[2]*mp.log(ls[2])-ls[1]*mp.log(ls[1]))/(ls[2]-ls[1])
                        -(ls[1]*mp.log(ls[1])-ls[0]*mp.log(ls[0]))/(ls[1]-ls[0]))/(ls[2]-ls[0])
            return i0, i1, abs(i0/(log_diff/8)-1), coefficient*b*mp.sin(t)*i0

        i0,i1,error,vac = vacuum()
        baseline=roots(0)
        largest=0.
        cycle=Cycle(values)
        grid=np.linspace(0,pi,1001)
        shape=float(max(abs(cycle.v(grid)[0]/cycle.top-(1-np.cos(grid))/2)))
        matrix=[]
        angles = trajectory if trajectory is not None else [theta]*len(REDSHIFTS)
        for z,angle in zip(REDSHIFTS, angles):
            t=mp.mpf(str(angle))
            ls=roots(t)
            i0,i1,check,vac=vacuum()
            error=max(error,check)
            T=mp.mpf(str(TEMPERATURE))*(1+z)/mp.mpf('.05')
            nodes=sorted({mp.mpf(0),T/10,T,10*T,50*T,mp.mpf('.01'),mp.mpf('.1'),mp.mpf(1),mp.mpf(10)})
            def fd(p):
                return 1/(1+mp.exp(p/T))
            th=mp.quad(lambda p:p*p*kernel(p)*fd(p),[*nodes,mp.inf])
            residual=mp.quad(lambda p:p*p*kernel(p)*mp.tanh(p/(2*T)),[*nodes,mp.inf])
            def rho_delta(p):
                return sum((l-r)/(mp.sqrt(p*p+l)+mp.sqrt(p*p+r)) for l,r in zip(ls,baseline))
            de=coefficient*mp.quad(lambda p:p*p*fd(p)*rho_delta(p),[*nodes,mp.inf])
            fast=cycle.source(1/(1+z),angle)
            exact=-coefficient*b*mp.sin(t)*th
            largest=max(largest,float(abs((fast-exact)/exact)))
            matrix.append(dict(z=z,theta=angle,CW_force=float(vac),FS_force_g2=float(exact),FS_force_g4=float(2*exact),
                               total_g2_over_CW=float(1-th/i0),total_g4_over_CW=float(residual/i0),
                               thermal_shift_g2_eV4=float(de)))
        return dict(rows=matrix, vacuum_integral_error=float(error),
                    high_T_limit_T_over_scale_times_ratio=float(i1/(2*i0)),
                    max_relative_fast_force_error=largest,max_cosine_departure=shape,
                    endpoint_m3_swing_meV=float(1000*SCALE*(np.sqrt(cycle.roots(0.)[2])-np.sqrt(cycle.roots(pi)[2]))),
                    max_present_force_fraction=float(max(abs(cycle.source(1.,p)/cycle.v(p)[1]) for p in grid[1:])) )


if __name__ == '__main__':
    SCORE=Scores()
    SCORE.prepare_sn()
    with ProcessPoolExecutor(4,mp_context=get_context('fork')) as pool:
        rows=list(pool.map(fit,[(n,mode) for mode in (True,False) for n in SHAPES]))
        quad=list(pool.map(precision,[r['invariant'] for r in rows],[r['theta_today'] for r in rows],[r['phase_grid'] for r in rows]))
    print(json.dumps(dict(rows=rows,quadrature=quad,raw_top=RAW_CYCLE.top),indent=2,allow_nan=False))
