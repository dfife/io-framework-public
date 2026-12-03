"""Forward entropy readout, constant-neutrino scalar profiles and early control."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from math import acos, asinh, cos, exp, pi, sin, sqrt, tanh
from multiprocessing import get_context
import json

import numpy as np
from scipy.constants import G, c, hbar, Boltzmann, elementary_charge, parsec, Stefan_Boltzmann
from scipy.integrate import quad, solve_ivp
from scipy.interpolate import CubicSpline
from scipy.optimize import brentq

from kerr_route_a_einstein_cosine_thaw_2026_12_01 import EARLY, GIGAYEAR, Cosine, NoObserver, Scores, profile
from kerr_route_a_vcdm_regular_width_2026_12_01 import DistanceModel
from kerr_nieh_yan_neutrino_screen_2026_12_01 import WIDTH, GAMMA, MASS, T0, Q, Q2, W2

K = .0002
PL_LENGTH = sqrt(hbar*G/c**3)
PL_DENSITY = c**7/(hbar*G**2)
PL_ENERGY_EV = sqrt(hbar*c**5/G)/elementary_charge
NU_NUMBER = float(np.sum(W2))
NU_REL = len(MASS)*float(np.sum(W2*Q))
NU_REST = NU_NUMBER*sum(MASS)/T0
N_GRID = np.linspace(-30,30,8193)
M2 = (MASS[:,None]/T0)**2
COLD = 1e-6
SCORE = None


def neutrino_moments(a):
    """Massive FD moments with the massless part subtracted (rescaled by a^4)."""
    scale = np.asarray(a)
    x = scale[...,None,None]**2*M2
    eps = np.sqrt(Q2+x)
    delta = x/(eps+Q)
    rho = np.sum(W2*delta,axis=(-2,-1))
    pressure = -np.sum(W2*delta*Q/eps,axis=(-2,-1))/3
    pseudo = -np.sum(W2*delta*Q*(eps**2+eps*Q+Q2)/eps**3,axis=(-2,-1))/3
    return rho,pressure,pseudo


NU_SPLINE=CubicSpline(N_GRID,neutrino_moments(np.exp(N_GRID))[0])


class Model(Cosine):
    def __init__(self, source, H0, matter, wb, f, theta, shape, k=K, *, physical_top=None, initial_v=0.):
        DistanceModel.__init__(self,source,H0,wb)
        self.H_SI=c/self.hubble_length
        self.critical=3*self.H_SI**2*c*c/(8*pi*G)
        rho_ev4=self.critical*(hbar*c)**3/elementary_charge**4
        self.nu_norm=T0**4/(pi*pi*rho_ev4)
        self.mass_nu=self.nu_norm*NU_REST
        self.matter,self.k,self.curvature=matter,k,k
        self.dust=matter-self.mass_nu
        self.a_i,self.n_i=EARLY,np.log(EARLY)
        self.shape,self.f,self.theta_i=shape,f,theta
        self.initial_v=initial_v
        self.fast_distance=None
        if shape=='flat':
            self.top=1-self.dust-self.radiation-self.nu_energy(1.)
            self.theta_now,self.v_now,self.E_now=0.,0.,1.
            return
        if physical_top is None:
            estimate=(1-self.dust-self.radiation+k-self.nu_energy(1.))/self.shape_value(theta)
            left,right=.94*estimate,1.24*estimate
            if self.residual_top(left)*self.residual_top(right)>0:
                points=np.linspace(left,2*estimate,21)
                residuals=[self.residual_top(x) for x in points]
                roots=[(x,y) for x,y,r,s in zip(points,points[1:],residuals,residuals[1:]) if r<0<=s]
                if not roots:
                    raise NoObserver('No upward H0 amplitude bracket in the scan')
                left,right=roots[0]
            self.top=brentq(self.residual_top,left,right,xtol=1e-12)
        else:
            self.top=physical_top/self.critical
        self.history=self.solve_past(dense=True)
        assert self.history.success
        self.theta_now,self.v_now=self.history.y[:,-1]
        self.E_now=sqrt(self.e2(1.,self.theta_now,self.v_now))
        n=np.linspace(self.n_i,0.,1537)
        y,v=self.history.sol(n)
        self.scalar=CubicSpline(n,self.potential(y)+self.f**2*v*v/6)

    def shape_value(self,y):
        return np.sin(y/2)**2 if self.shape=='cosine' else np.tanh(y)**2

    def potential(self,y):
        if self.shape=='flat':
            return self.top
        return self.top*self.shape_value(y)

    def p_slope(self,y):
        if self.shape=='flat':
            return 0.
        if self.shape=='cosine':
            return self.top*sin(y)/2
        t=tanh(y)
        return 2*self.top*t*(1-t*t)

    def nu_energy(self,a):
        return self.nu_norm*NU_SPLINE(np.clip(np.log(a),-30.,30.))/a**4

    def e2(self,a,theta,v):
        return self.dust/a**3+self.radiation/a**4+self.nu_energy(a)-self.k/a**2+self.potential(theta)+self.f**2*v*v/6

    def residual_top(self,top):
        self.top=top
        sol=self.solve_past()
        return self.e2(1.,*sol.y[:,-1])-1

    def solve_past(self,*,dense=False):
        def rhs(n,y):
            theta,v=y
            h=sqrt(max(1e-6,self.e2(exp(n),theta,v)))
            return v/h,-3*v-3*self.p_slope(theta)/(self.f**2*h)
        return solve_ivp(rhs,(self.n_i,0.),(self.theta_i,self.initial_v),rtol=4e-9,atol=1e-11,method='DOP853',
                         dense_output=dense)

    def expansion(self,a):
        scalar = self.top if self.shape=='flat' else self.scalar(np.clip(np.log(a),self.n_i,0.))
        return np.sqrt(self.dust/a**3+self.radiation/a**4+self.nu_energy(a)-self.k/a**2+scalar)

    def prepare_fast_distance(self,samples=1025):
        z=np.linspace(0.,2.5,samples)
        a=1/(1+z)
        if self.shape=='flat':
            h=self.expansion(a)
        else:
            y,v=self.history.sol(np.log(a))
            h=np.sqrt(self.e2(a,y,v))
        self.fast_distance=CubicSpline(z,1/h).antiderivative()

    def rates(self,a,y,v,h=None):
        if h is None:
            h=sqrt(max(0.,self.e2(a,y,v)))
        correction=self.nu_norm*np.asarray(neutrino_moments(a))/a**4
        rad=self.radiation/a**4
        kin=self.f**2*v*v/6
        pot=self.potential(y)
        dust=self.dust/a**3
        density=dust+rad+correction[0]+kin+pot
        pressure=rad/3+correction[1]+kin-pot
        Qh=3*(1+pressure/density)
        pressure_dot=h*(-4*rad/3+correction[2]-5*correction[1]-6*kin)-2*self.p_slope(y)*v
        density_dot=-h*Qh*density
        Q_dot=3*(pressure_dot-pressure*density_dot/density)/density
        hdot=self.k/a**2-1.5*(density+pressure)
        Snorm=pi*(self.hubble_length/PL_LENGTH)**2
        ca=1+2*self.p_slope(y)/(self.f**2*h*v) if h*v!=0 else None
        result=dict(a=a,z=1/a-1,S=Snorm/density,Q=Qh,Q_dot=Q_dot,phi_fraction=(kin+pot)/density,
                    H_Href=h,Hdot_Href2=hdot,ca2_phi=ca)
        result['S_a']=result['S']*Qh/a
        result['Sdot_Href']=result['S']*Qh*h
        result['Sddot_Href2']=result['S']*(Qh*hdot+h*Q_dot+h*h*Qh**2)
        result['S_aa']=result['S']*(Q_dot/h+Qh**2-Qh)/a**2 if h!=0 else None
        return result

    def rates_at(self,a):
        y,v=self.history.sol(np.log(a)) if self.shape!='flat' else (0.,0.)
        return self.rates(a,float(y),float(v))

    def future(self):
        omega=sqrt((1.5 if self.shape=='cosine' else 6)*self.top)/self.f
        def rhs(_,state):
            n,y,v,h=state
            a=exp(n)
            rho,p,_=self.nu_norm*np.asarray(neutrino_moments(a))/a**4
            hdot=-1.5*self.dust/a**3-2*self.radiation/a**4+self.k/a**2-self.f**2*v*v/2-1.5*(rho+p)
            return h,v,-3*h*v-3*self.p_slope(y)/self.f**2,hdot
        def cut(level):
            def event(_,state):
                _,y,v,_=state
                return .5*(v/omega)**2+3*self.potential(y)/(self.f*omega)**2-level
            event.direction=-1
            event.terminal=level==COLD
            return event
        orbit=solve_ivp(rhs,(0.,2500.),(0.,self.theta_now,self.v_now,self.E_now),dense_output=True,
                        rtol=2e-11,atol=2e-13,method='DOP853',max_step=.35,events=[cut(1e-5),cut(COLD)])
        assert orbit.success and all(len(t) for t in orbit.t_events)
        B=self.radiation-self.nu_norm*NU_REL
        answers=[]
        for ts,ys in zip(orbit.t_events,orbit.y_events):
            n,y,v,_=ys[0]
            a=exp(n)
            h=sqrt(self.e2(a,y,v))
            if self.shape=='cosine':
                y=(y+pi)%(2*pi)-pi
            C=self.matter+self.f**2*a**3*((v+1.5*h*y)**2+omega**2*y*y)/6
            b=C/(2*self.k)
            d=sqrt(b*b+B/self.k)
            turn=b+d
            psi=acos((a-b)/d)
            t=ts[0]+(b*psi+d*sin(psi))/sqrt(self.k)
            answers.append((turn,t,C))
        turn,t,C=answers[-1]
        radius=self.hubble_length*turn/sqrt(self.k)
        S=pi*(radius/PL_LENGTH)**2
        F=self.k/turn**2
        frac=B/turn**4/F
        # Oscillation-averaged entropy derivatives only at the upper turn.
        q=3+frac
        ca_slope=-frac*(1-frac)
        turn_rates=dict(a=turn,z=1/turn-1,S=S,S_a=S*q/turn,
                        S_aa=S*(ca_slope+q*q-q)/turn**2,Sdot_Href=0.,
                        Sddot_Href2=S*q*(F-1.5*F*(1+frac/3)))
        late_fraction=(self.nu_norm*np.asarray(neutrino_moments(exp(orbit.y[0,-1])))[0]/exp(orbit.y[0,-1])**4
                     + self.potential(orbit.y[1,-1])+self.f**2*orbit.y[2,-1]**2/6)
        late_a=exp(orbit.y[0,-1])
        late_H_cap=sqrt(self.dust/late_a**3+self.radiation/late_a**4+late_fraction)
        future_samples=[]
        for a_tag in (2.,4.,10.,100.):
            if a_tag<late_a:
                tau=brentq(lambda t:orbit.sol(t)[0]-np.log(a_tag),0.,orbit.t[-1])
                _,y,v,_=orbit.sol(tau)
                future_samples.append(self.rates(a_tag,y,v))
        residual=max(abs(self.e2(exp(n),y,v)-h*h) for n,y,v,h in orbit.y.T)
        return dict(a_turn=turn,after_today_Gyr=t/(GIGAYEAR*self.H_SI),Rturn_Gly=radius/(c*GIGAYEAR),
                    Mmin=c*c*radius/(2*G),turn_rates=turn_rates,turn_cut_delta=abs(turn/answers[0][0]-1),
                    late_a=late_a,late_energy_fraction=late_fraction,max_residual=residual,
                    max_future_H_over_omega=late_H_cap/omega,future_samples=future_samples)

    def survey(self):
        inflections=[]
        if self.shape=='flat':
            n=np.linspace(-2,0,65)
        else:
            n=np.linspace(-3,0,81)
        vals=[self.rates_at(exp(v))['S_aa'] for v in n]
        for left,right,fl,fr in zip(n,n[1:],vals,vals[1:]):
            if fl*fr<0:
                inflections.append(exp(brentq(lambda q:self.rates_at(exp(q))['S_aa'],left,right)))
        samples=[self.rates_at(a) for a in (EARLY,1/1091,*inflections,1.)]
        def e_folds(k):
            length=self.hubble_length/(1e6*parsec)
            def growth(n):
                r=self.rates_at(exp(n))
                return k*length*sqrt(max(0.,-r['ca2_phi']))/(r['a']*r['H_Href'])
            return quad(growth,np.log(.5),0.,epsabs=1e-8)[0]
        return dict(samples=samples,inflections=[1/a-1 for a in inflections],
                    gradient_efolds={str(k):e_folds(k) for k in (.01,.05,.1)} if self.shape!='flat' else {})


def fit(spec):
    name,f,theta,shape=spec
    def family(h,m,w):
        return Model(SCORE.source,h,m,w/100,f,theta,shape,0 if shape=='flat' else K)
    optimum=profile(SCORE,family,[68.5,.306,2.25])
    try:
        m=family(*optimum.x)
    except NoObserver:
        for initial in ([67.4,.4,2.26],[67.4,.48,2.25]):
            try:
                family(*initial)
            except NoObserver:
                continue
            optimum=profile(SCORE,family,initial)
            m=family(*optimum.x)
            break
        else:
            return dict(name=name,f=f,theta_initial=theta,shape=shape,
                        reason='No present-H0 root in the amplitude brackets and starts tested')
    m.prepare_fast_distance(3073)
    score=SCORE(m)
    diagnostics=dict(name=name,f=f,theta_initial=theta,theta0=m.theta_now,shape=shape,
                     top=m.top,top_SI=m.top*m.critical,nu_omega=m.mass_nu*(m.H0/100)**2,
                     omega_dust=m.dust*(m.H0/100)**2,Omega_r=m.radiation,converged=bool(optimum.success))
    if shape!='flat':
        kin=m.f*m.f*m.v_now*m.v_now/6
        pot=m.potential(m.theta_now)
        diagnostics.update(m.future(),w0=(kin-pot)/(kin+pot),rho_phi0_SI=(kin+pot)*m.critical)
    return score|diagnostics|m.survey()


def bounce(row):
    gamma=GAMMA
    rho_c=sqrt(3)/(32*pi*pi*gamma**3)
    gb=106.75
    gB=10.75
    T_B=1e6/PL_ENERGY_EV
    Tgamma0=2.7255*Boltzmann/elementary_charge
    gs0=3.909
    gR=3.383
    gsR=3.909
    def t_b(r):
        return (30*rho_c*r/((1+r)*pi*pi*gb))**.25
    def radiation_to_kinetic(r,T,g,gs):
        return r*(g/gb)*(t_b(r)/T)**2*(gb/gs)**2
    r_min=exp(brentq(lambda log_r:radiation_to_kinetic(exp(log_r),T_B,gB,gB)-99,-110,-10))
    a_T1=Tgamma0/1e6*(gs0/gB)**(1/3)
    radT1=pi*pi*gB*T_B**4*PL_DENSITY/30
    v_frac=row['top_SI']/radT1
    x_recomb=1091*Tgamma0/PL_ENERGY_EV
    r_at_recomb=radiation_to_kinetic(r_min,x_recomb,gR,gsR)
    results=[]
    for r in (r_min,.01):
        tb=t_b(r)
        a_b=Tgamma0/(tb*PL_ENERGY_EV)*(gs0/gb)**(1/3)
        radius=a_b*c/((row['H0']*1000/(1e6*parsec))*sqrt(K))
        # Early flat effective LQC kinetic+radiation control, constant high-T g.
        # ln(a/a_b)=u² regularizes the integrable singularity at the bounce.
        def shape(n):
            return (exp(-6*n)+r*exp(-4*n))/(1+r)
        def integrand(u):
            n=u*u
            if n<1e-14:
                return 2*sqrt(6/(6+4*r))
            return 2*u*sqrt(6)/sqrt((1+r*exp(2*n))*(1-shape(n)))
        shift,error=quad(integrand,0,sqrt(max(10.,-.5*np.log(r)+22)),epsabs=2e-9)
        n_max=brentq(lambda n:shape(n)-.5,0.,1.)
        def dt_integrand(u):
            if u*u<1e-14:
                return 2*sqrt((1+r)/(6+4*r))
            F=shape(u*u)
            return 2*u/sqrt(F*(1-F))
        elapsed=quad(dt_integrand,0,sqrt(n_max),epsabs=1e-10)[0]/sqrt(8*pi*rho_c/3)
        holonomy_length=PL_LENGTH*sqrt(4*sqrt(3)*pi*GAMMA)
        D=holonomy_length/radius
        # Stable leading curvature term. Relative error is O(D²/gamma²).
        rho1_fraction=GAMMA**2*D**2
        Hdot=(8*pi/3)*rho_c*(3+2*r)/(1+r)
        inverse_radius2=(PL_LENGTH/radius)**2
        results.append(dict(r_b=r,T_b_eV=tb*PL_ENERGY_EV,a_b=a_b,R_b_m=radius,
                            area_S_b=pi*(radius/PL_LENGTH)**2,kin_fraction_at_BBN=1/(1+radiation_to_kinetic(r,T_B,gB,gB)),
                            closed_rho1_over_rho_c=rho1_fraction,
                            bounce_Hdot_in_Planck_units=Hdot,
                            bounce_geometric_Sddot_over_S_in_Planck_units=-2*Hdot*(Hdot-inverse_radius2)/inverse_radius2,
                            kin_over_r_at_recomb=1/radiation_to_kinetic(r,x_recomb,gR,gsR),
                            tuning_theta_b=float((row['theta_initial']-shift/row['f'])%(2*pi)),
                            displacement_reduced_Mpl=shift,age_to_Hmax_Planck_t=elapsed,
                            effective_Hmax_flat_area_S=3/(2*rho_c)))
    return dict(rho_c_over_unreduced_Planck=rho_c,GR_density_extrapolated_area=3/(8*rho_c),
                r_b_min=r_min,BBN_potential_fraction=v_frac,a_1MeV=a_T1,
                recomb_kin_over_r_at_min=1/r_at_recomb,
                thermo_29K_SI=4*Stefan_Boltzmann*29**4/c,benchmarks=results,
                BBN_density_over_rhoc=radT1/(rho_c*PL_DENSITY),
                reheating_constant_g_ratio_min={str(T):99*(1e6/T)**2 for T in (1e7,1e8,1e11)})


def run(workers):
    global SCORE
    SCORE=Scores()
    SCORE.prepare_sn()
    angle=asinh(1/GAMMA)
    spec=[('H1',sqrt(1.5),angle,'cosine'),('H2',sqrt(1.5),angle,'tanh'),
          ('Flat',1.,0.,'flat')]+[(f'NY{str(off)}',WIDTH,pi-off,'cosine') for off in (.02,.05,.10,.20,.35)]
    with ProcessPoolExecutor(workers,mp_context=get_context('fork')) as pool:
        rows=list(pool.map(fit,spec))
    best=min((r for r in rows if r['name'].startswith('NY') and 'total' in r),key=lambda r:r['total'])
    fixed_height=PL_DENSITY*exp(-16/GAMMA**2)
    locked=[]
    for factor in (1/(1+GAMMA**2),1.,1+GAMMA**2,best['top_SI']/fixed_height):
        m=Model(SCORE.source,best['H0'],best['Omega_m'],best['omega_b'],WIDTH,best['theta_initial'],'cosine',
                physical_top=factor*fixed_height)
        m.prepare_fast_distance(3073)
        score=SCORE(m)
        score.update(factor=factor,H0_actual=m.H0*m.E_now,Omega_m_actual=m.matter/m.E_now**2,
                     Omega_k_actual=-K/m.E_now**2,top_SI=factor*fixed_height,theta_today=m.theta_now)
        locked.append(score)
    early=bounce(best)
    # Continue the explicit hot witness with the residual canonical momentum
    # implied by the abundance, rather than resetting the field velocity.
    k_over_rad=early['benchmarks'][1]['kin_fraction_at_BBN']/(1-early['benchmarks'][1]['kin_fraction_at_BBN'])
    kin_at_join=k_over_rad*(early['a_1MeV']/EARLY)**2
    common=Model(SCORE.source,best['H0'],best['Omega_m'],best['omega_b'],WIDTH,best['theta_initial'],
                 'cosine',physical_top=best['top_SI'])
    v_i=sqrt(6*kin_at_join*common.radiation/EARLY**4)/WIDTH
    joined=Model(SCORE.source,best['H0'],best['Omega_m'],best['omega_b'],WIDTH,best['theta_initial'],
                 'cosine',physical_top=best['top_SI'],initial_v=v_i)
    joined.prepare_fast_distance(3073)
    early['matched_hot_witness']=dict(kin_over_rad_at_join=kin_at_join,
        initial_v_over_H=v_i/sqrt(joined.e2(EARLY,joined.theta_i,v_i)),
        theta_today_change=joined.theta_now-common.theta_now,
        fractional_H0_change=joined.E_now/common.E_now-1.,
        early_phi_fraction=joined.rates_at(EARLY)['phi_fraction'],
        CMB_phi_fraction=joined.rates_at(1/1091)['phi_fraction'],
        score=SCORE(joined)['total'])
    return dict(rows=rows,locked=locked,instant_exponent=16/GAMMA**2,fixed_height=fixed_height,bounce=early)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--workers',type=int,default=5)
    print(json.dumps(run(cli.parse_args().workers),indent=2,allow_nan=False))
