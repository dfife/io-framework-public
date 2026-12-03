"""Conditional collisionless Einstein–scalar–neutrino test and phase-space benchmarks."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from itertools import product
import json
from math import acos, cos, exp, pi, sin, sqrt
from multiprocessing import get_context

import numpy as np
from scipy.constants import G, c, hbar, Boltzmann, elementary_charge, parsec
from scipy.integrate import quad, solve_ivp
from scipy.optimize import brentq
from scipy.interpolate import CubicSpline
from scipy.special import roots_laguerre

from kerr_route_a_einstein_cosine_thaw_2026_12_01 import EARLY, GIGAYEAR, Cosine, NoObserver, Scores, profile
from kerr_route_a_vcdm_regular_width_2026_12_01 import DistanceModel

GAMMA = .237532958
WIDTH = sqrt(1.5)*GAMMA/sqrt(1+GAMMA**2)
MASS = np.sqrt([7.41e-5, 2.511e-3])
T0 = 2.7255*(4/11)**(1/3)*Boltzmann/elementary_charge
Q, LAG = roots_laguerre(64)
W = LAG/(1+np.exp(-Q))
Q = Q[None, :]
Q2 = Q**2
W2 = W*Q2
FLOOR = .0002
SCORE = None


class Screen(Cosine):
    def __init__(self, source, H0, matter, wb, f, offset, curvature, *, masses=MASS):
        DistanceModel.__init__(self,source,H0,wb)
        self.H_SI = c/self.hubble_length
        self.critical_si = 3*self.H_SI**2*c**2/(8*pi*G)
        self.critical_ev4 = self.critical_si*(hbar*c)**3/elementary_charge**4
        self.nu_norm = T0**4/(pi**2*self.critical_ev4)
        self.masses = np.array(masses)
        self.mass_factor = (self.masses[:, None]/T0)**2
        self.matter, self.curvature = matter, curvature
        self.f, self.offset = f, offset
        self.a_i, self.n_i = EARLY, np.log(EARLY)
        self.theta_i = pi-offset
        self.rtol = 5e-9
        self.fast_distance = None
        guess = 1-matter-self.radiation+curvature
        start = .85*guess
        end = 1.4*guess
        if self.residual(start) * self.residual(end) > 0:
            trial = np.unique(np.r_[np.linspace(.85*guess,1.4*guess,8), np.geomspace(1.45*guess,4.,12)])
            residuals=[self.residual(t) for t in trial]
            crossings=[(x,y) for x,y,rx,ry in zip(trial,trial[1:],residuals,residuals[1:]) if rx<0<=ry]
            if not crossings:
                raise NoObserver('No upward H0 normalization crossing in the scanned amplitude bracket')
            start,end = crossings[0]
        self.top = brentq(self.residual,start,end,xtol=8e-11)
        self.history = self.solve_past(dense=True)
        assert self.history.success and self.history.t[-1] == 0
        self.theta_now,self.v_now = self.history.y[:,-1]
        self.E_now = sqrt(self.e2(1.,self.theta_now,self.v_now))
        grid = np.linspace(self.n_i,0.,1153)
        y,v = self.history.sol(grid)
        a = np.exp(grid)[:, None,None]
        energies = self.neutrinos(a,y[:,None,None])[0]
        self.past_scalar = CubicSpline(grid,self.potential(y)+f*f*v*v/6+energies,extrapolate=False)

    def neutrinos(self, a, theta, *, full=False):
        """Correction to densities of the massless thermal eigenstates and derivatives."""
        u = a*a*self.mass_factor
        mass2 = u*np.cos(theta/2)**2
        eps = np.sqrt(Q2+mass2)
        change = mass2/(eps+Q)
        aa = np.asarray(a).reshape(-1) if np.ndim(a) else a
        norm = self.nu_norm/aa**4
        rho = norm*np.sum(W2*change,axis=(-2,-1))
        if not full:
            return rho,
        pressure = -norm*np.sum(W2*change*Q/eps,axis=(-2,-1))/3
        first = -.5*u*np.sin(theta)
        second = -.5*u*np.cos(theta)
        drho = norm*np.sum(W2*.5*first/eps,axis=(-2,-1))
        ddrho = norm*np.sum(W2*(.5*second/eps-.25*first**2/eps**3),axis=(-2,-1))
        return rho,pressure,drho,ddrho

    def e2(self,a,theta,v):
        return self.matter/a**3+self.radiation/a**4-self.curvature/a**2+self.potential(theta)+self.f**2*v*v/6+self.neutrinos(a,theta)[0]

    def set_top(self,top):
        self.top = top

    def prepare_fast_distance(self, samples=1025):
        z = np.linspace(0.,2.5,samples)
        a = 1/(1+z)
        y,v = self.history.sol(np.log(a))
        nu = self.neutrinos(a[:,None,None],y[:,None,None])[0]
        energy = self.matter/a**3+self.radiation/a**4-self.curvature/a**2+self.potential(y)+self.f**2*v*v/6+nu
        self.fast_distance = CubicSpline(z,1/np.sqrt(energy)).antiderivative()

    def potential(self,theta):
        return self.top*np.sin(theta/2)**2

    def solve_past(self, *, dense=False):
        def rhs(n,state):
            theta,v = state
            a = exp(n)
            rho,_,derivative,_ = self.neutrinos(a,theta,full=True)
            h = sqrt(self.matter/a**3+self.radiation/a**4-self.curvature/a**2+self.potential(theta)+self.f**2*v*v/6+rho)
            return v/h,-3*v-3*(.5*self.top*sin(theta)+derivative)/(self.f**2*h)
        return solve_ivp(rhs,(self.n_i,0.),(self.theta_i,0.),method='DOP853',
                         rtol=self.rtol,atol=1e-11,dense_output=dense)

    def diagnostics(self,z, wavenumbers=(.001,.01,.1,1.)):
        a = 1/(1+z)
        theta,v = self.history.sol(np.log(a))
        _,_,_,ddrho = self.neutrinos(a,theta,full=True)
        h = float(self.expansion(a))
        meff2 = 3*(.5*self.top*cos(theta)+ddrho)/self.f**2
        u = a*a*self.mass_factor
        x = np.cos(theta/2)
        eps = np.sqrt(Q2+u*x*x)
        mass2_deriv = -.5*u*np.sin(theta)/self.f
        response = 3*self.nu_norm/a**4*float(np.sum(W2*(1-1/(np.exp(Q)+1))*.25*mass2_deriv**2/(eps*Q)))
        result = []
        for k in wavenumbers:
            kp = self.hubble_length/1e6/parsec*k/a
            def equation(lam):
                ratio = lam/(kp*(Q/eps))
                kernel = np.maximum(0,1-ratio*np.arctan2(1,ratio))
                integral = 3*self.nu_norm/a**4*np.sum(W2*(1-1/(np.exp(Q)+1))*.25*mass2_deriv**2*kernel/(eps*Q))
                return lam*lam+kp*kp+meff2-integral
            margin = equation(0.)
            root = brentq(equation,0.,sqrt(abs(meff2)+response)+1) if margin < 0 else 0.
            result.append(dict(k_Mpc=k,k_over_aH=kp/h,growth_over_H=root/h))
        rho = self.nu_norm/a**4*np.sum(W2*eps,axis=1)
        p = self.nu_norm/a**4*np.sum(W2*Q2/eps,axis=1)/3
        return dict(z=z,theta=float(theta),offset=float(pi-theta),beta=float(-np.tan(theta/2)/(2*self.f)),
                    ratio_m_T=list(abs(x)*self.masses/(T0/a)),w_nu=list(p/rho),
                    sum_nu_eV=float(abs(x)*sum(self.masses)),H=h,meff2_over_H2=meff2/h**2,
                    susceptibility_over_H2=response/h**2,
                    unstable_k_max_Mpc=sqrt(max(0.,response-meff2))*a/(self.hubble_length/(1e6*parsec)),
                    modes=result)

    def future(self):
        # Oscillatory scalar energy and rest mass of the massive relics have distinct dust coefficients.
        def rhs(_,state):
            n,theta,v,h = state
            a=exp(n)
            rho,p,derivative,_=self.neutrinos(a,theta,full=True)
            return h,v,-3*h*v-3*(.5*self.top*sin(theta)+derivative)/self.f**2,(
                -1.5*self.matter/a**3-2*self.radiation/a**4+self.curvature/a**2
                -self.f**2*v*v/2-1.5*(rho+p))
        omega = sqrt(1.5*self.top)/self.f
        def cut(level):
            def event(_,state):
                _,y,v,_=state
                return .5*(v/omega)**2+2*sin(y/2)**2-level
            event.direction=-1
            event.terminal=level==1e-5
            return event
        def stop(_, state):
            return state[-1]
        stop.direction=-1
        stop.terminal=True
        integration=solve_ivp(rhs,(0.,2000.),(0.,self.theta_now,self.v_now,self.E_now),
                              events=[cut(1e-4),cut(1e-5),stop],method='DOP853',
                              max_step=.3,rtol=2e-11,atol=1e-13)
        assert integration.success, (self.f,self.offset,integration.message)
        kinetic=self.f**2*self.v_now**2/6
        potential=self.potential(self.theta_now)
        common=dict(top=self.top,w0=(kinetic-potential)/(kinetic+potential),
                    theta_top_spinodal_z=critical_temperature(self)/T0-1,
                    theta_now=float(self.theta_now),masstoday_scale=float(abs(cos(self.theta_now/2))))
        if len(integration.t_events[2]):
            n,y,v,h=integration.y_events[2][0]
            a_t=exp(n)
            R=self.hubble_length*a_t/sqrt(self.curvature)
            return common|dict(direct=True,a_turn=a_t,R_turn_Gly=R/(c*GIGAYEAR),M_min=c**2*R/(2*G),
                               time_to_turn_Gyr=integration.t_events[2][0]/(self.H_SI*GIGAYEAR),
                               residual=float(self.e2(a_t,y,v)),hdot=float(rhs(0,(n,y,v,h))[-1]))
        assert all(len(t) for t in integration.t_events[:2]), (self.f,self.offset,integration.t[-1],integration.y[:,-1])
        Mnu = self.nu_norm*float(np.sum(W2))*sum(self.masses)/T0
        # Remove the subtracted massless baseline of the now nonrelativistic eigenstates.
        B = self.radiation-len(self.masses)*self.nu_norm*float(np.sum(W2*Q))
        values = []
        for ts,ys in zip(integration.t_events[:2],integration.y_events[:2]):
            n,y,v,_=ys[0]
            y=(y+pi)%(2*pi)-pi
            a=exp(n)
            h=sqrt(self.e2(a,y,v))
            dust = self.matter+Mnu+self.f**2*a**3*((v+1.5*h*y)**2+omega**2*y*y)/6
            middle=dust/(2*self.curvature)
            half=sqrt(middle**2+B/self.curvature)
            turn=middle+half
            angle=acos((a-middle)/half)
            duration=ts[0]+(middle*angle+half*sin(angle))/sqrt(self.curvature)
            values.append((turn,duration))
        a_t,t_t=values[-1]
        R=self.hubble_length*a_t/sqrt(self.curvature)
        residual=max(abs(self.e2(exp(n),y,v)-h*h) for n,y,v,h in integration.y.T)
        return common|dict(direct=False,a_turn=a_t,R_turn_Gly=R/(c*GIGAYEAR),M_min=c**2*R/(2*G),
                    time_to_turn_Gyr=t_t/(self.H_SI*GIGAYEAR),early_residual=residual,
                    turn_switch_fraction=abs(a_t/values[0][0]-1))


def critical_temperature(model):
    return sqrt(24*model.top*model.critical_ev4/float(np.sum(model.masses**2)))


def fit(spec):
    width,offset,curvature=spec
    def family(h,m,w):
        return Screen(SCORE.source,h,m,w/100,width,offset,curvature)
    minimum=profile(SCORE,family,[68.5,.306,2.25])
    try:
        model=family(*minimum.x)
    except NoObserver:
        return dict(f=width,offset=offset,converged=False,reason='No normalization in the profiled amplitude basin')
    model.prepare_fast_distance(2049)
    score = SCORE(model)
    model.prepare_fast_distance(4097)
    refined = SCORE(model)
    return refined|model.future()|dict(f=width,offset=offset,converged=bool(minimum.success),
             score_refinement=abs(refined['total']-score['total']),
             samples=[model.diagnostics(z) for z in (1090.,5.,3.,2.,1.,.5,.25,0.)])


def relic_numbers():
    density=93.14*.120
    smin=sum(MASS)
    beta_limit=.45
    masses=[.06,.45,11.1768/3,11.1768]
    free={}
    for mass in masses:
        def distance(loga):
            a=exp(loga)
            velocity=float(np.sum(W2*Q/np.sqrt(Q2+(a*mass/T0)**2))/np.sum(W2))
            return velocity*a/sqrt(9.16e-5+.31*a+(1-.31-9.16e-5)*a**4)
        d=quad(distance,np.log(1e-12),0,epsabs=1e-10)[0]*c/68000
        instantaneous = 3.151374*T0/mass
        free[str(mass)]=dict(horizon_Mpc=d,mean_momentum_speed_kms=instantaneous*c/1000,
            mass_inside_half_length_Msun=4*pi/3*(d/2)**3*.31*(3*(68000/(1e6*parsec))**2/(8*pi*G))*(1e6*parsec)**3/1.98847e30)
    dwarf={}
    for name,vel,rc in [('small/cold',3.,100.),('intermediate',5.,200.),('large/warm',9.,300.),
                        ('Leo IV scale',3.3,116.),('Draco scale',9.5,221.),('Segue 1 scale',3.7,29.)]:
        # Isothermal King core convention, density and dark-matter dispersion tied by model.
        rho=9*(vel*1000)**2/(4*pi*G*(rc*parsec)**2)
        mass=(rho*(2*pi*hbar)**3/((2*pi)**1.5*(vel*1000)**3))**.25*c**2/elementary_charge
        dwarf[name]=dict(velocity_kms=vel,core_pc=rc,density_Msun_pc3=rho*parsec**3/1.98847e30,
                         thermal_bound_eV=mass,Pauli_only_bound_eV=mass/2**.25)
    return dict(sum_needed=density,normal_min=smin,density_normal_min=smin/93.14,
                lab_sum_limit_quasidegenerate=3*beta_limit,
                lab_sum_limit_conservative=3*sqrt(beta_limit**2+sum(MASS**2)),
                mass_ratio_cosmology=density/.0642,
                mass_ratio_lab=density/(3*beta_limit),free_streaming=free,phase_space=dwarf)


def endpoint_checks(top_ev4):
    """Stationary collisionless endpoints and a formal meV-width control."""
    def differences(T):
        eps=np.sqrt(Q2+(MASS[:,None]/T)**2)
        scale=T**4/pi**2
        return scale*np.sum(W2*(eps-Q)), scale*np.sum(W2*(eps-Q2/eps))
    critical=sqrt(24*top_ev4/sum(MASS**2))
    crossing=brentq(lambda T:differences(T)[0]-top_ev4,1e-6,.1,xtol=1e-16)
    minimum=brentq(lambda T:differences(T)[1]-2*top_ev4,1e-6,.1,xtol=1e-16)
    f_ev=.001
    mass2=(sum(MASS**2)*T0**2/48-top_ev4/2)/f_ev**2
    h0_ev=hbar*(68e3/(1e6*parsec))/elementary_charge
    return dict(T_spinodal_eV=critical,z_spinodal=critical/T0-1,T_equal_eV=crossing,
                z_equal=crossing/T0-1,T_zero_well_spinodal_eV=minimum,
                z_zero_well_spinodal=minimum/T0-1,
                meV_max_yukawa=max(MASS)/(2*f_ev),meV_hilltop_growth_over_H0=sqrt(-mass2)/h0_ev,
                meV_hilltop_kcut_Mpc=sqrt(-mass2)*elementary_charge/(hbar*c)*1e6*parsec)


def run(workers,quick):
    global SCORE
    SCORE=Scores(); SCORE.prepare_sn()
    grid=list(product((WIDTH,2*WIDTH),(.02,.05,.10,.20,.35),(FLOOR,)))
    if quick:
        rows=[fit(grid[0])]
    else:
        with ProcessPoolExecutor(workers,mp_context=get_context('fork')) as pool:
            rows=list(pool.map(fit,grid))
    H_SI=rows[0]['H0']*1000/(1e6*parsec)
    density=3*H_SI**2*c**2/(8*pi*G)*(hbar*c)**3/elementary_charge**4
    return dict(rows=rows,relics=relic_numbers(),stationary=endpoint_checks(rows[0]['top']*density))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workers',type=int,default=3)
    parser.add_argument('--quick',action='store_true')
    parser.add_argument('--relic-only',action='store_true')
    args=parser.parse_args()
    print(json.dumps(relic_numbers() if args.relic_only else run(args.workers,args.quick),indent=2,allow_nan=False))
