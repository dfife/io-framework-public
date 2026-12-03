"""Spherical Einstein–scalar–dust on a shrinking ingoing-null radial domain.

Proper time and radius use the initial curvature radius as unit. The scalar
uses reduced Planck units and the inherited cyclic one-loop potential.
Non-scalar matter is cold dust, including the initial relic and photon energy.
"""
import argparse
import json
from math import asin, pi, sqrt

import numpy as np
from numba import njit
from scipy.integrate import DOP853, solve_ivp
from scipy.interpolate import CubicSpline

from holst_ridge_friedmann_collar_2026_12_02 import F_HOLST, phase_turn, solve_today
from holst_ridge_friedmann_collar_2026_12_02 import advance as phase_step
from schwarzschild_post_equator_vaidya_2026_12_01 import step as smooth
from schwarzschild_zero_cosine_collar_slice_2026_12_01 import run as matched_slice

DOP_A=DOP853.A.copy()
DOP_B=DOP853.B.copy()


@njit(inline="always")
def potential(phi, coeff, v2, v4, h0):
    theta = phi/F_HOLST
    signed = (theta+np.pi)%(2*np.pi)-np.pi
    x = abs(signed)
    if x < .02:
        v = x*x*(v2+v4*x*x)
        g = (2*v2+4*v4*x*x)*signed
    else:
        dx = np.pi/coeff.shape[1]
        i = min(int(x/dx),coeff.shape[1]-1)
        xx = x-i*dx
        a,b,c,d = coeff[:,i]
        v = ((a*xx+b)*xx+c)*xx+d
        g = np.copysign(1.,signed)*((3*a*xx+2*b)*xx+c)
    return 3*h0*h0*v,3*h0*h0*g/F_HOLST


@njit(inline="always")
def rest_at(x, z):
    q = x*(len(z)-1)/np.pi
    i = int(q)
    w = q-i
    a,b,c,d = z[i]
    return ((a*w+b)*w+c)*w+d


@njit(inline="always")
def derivative(q,i,j,coef,dr):
    n = len(q)-1
    if coef == 0.:
        return 0.
    if coef > 0.:
        if i <= n-2:
            return coef*(-3*q[i,j]+4*q[i+1,j]-q[i+2,j])/(2*dr)
        return coef*(q[i+1,j]-q[i,j])/dr
    if i >= 2:
        return coef*(3*q[i,j]-4*q[i-1,j]+q[i-2,j])/(2*dr)
    return coef*(q[i,j]-q[i-1,j])/dr


@njit
def rhs(state, edge, h0, coeff, v2, v4, rest):
    n = len(state)-1
    ds=1./n
    edot = -1/state[n,0]
    output = np.empty_like(state)
    sx0 = (4*(state[1,6]-state[1,7])-(state[2,6]-state[2,7]))/(4*edge*ds)
    for i in range(n+1):
        a,b,r,u,g,phi,w_plus,w_minus = state[i]
        x = i*ds*edge
        p = (w_plus+w_minus)/2
        s = (w_plus-w_minus)/2
        rnormal = 1+x*x*g
        dust = rest_at(x,rest)/(a*r*r)
        value,force = potential(phi,coeff,v2,v4,h0)
        pres = (p*p+s*s)/2-value
        md = (u*u-2*g-x*x*g*g)/(2*r*r)
        if i==0:
            md = (dust+p*p/2+value)/6
        s_over_x = sx0 if i==0 else s/x
        scalar_source = 2*rnormal*s_over_x/r-(b/a+2*u/r)*p-force
        beta = i*ds*edot/edge
        speed = 1/(edge*a)
        output[i,0]=b
        output[i,1]=a*(2*md-(dust+p*p-s*s)/2)
        output[i,2]=u
        output[i,3]=-r*(md+pres/2)
        output[i,4]=-r*p*s_over_x/2
        output[i,5]=p
        if i==0:
            output[i,0]=output[i,2]
            output[i,1]=output[i,3]
            output[i,6]=scalar_source+sx0/a
            output[i,7]=output[i,6]
        else:
            incoming = speed+beta if i<n else 0.
            output[i,6]=scalar_source-b*s/a+derivative(state,i,6,incoming,ds)
            output[i,7]=scalar_source+b*s/a+derivative(state,i,7,-speed+beta,ds)
            for j in range(6):
                output[i,j]+=derivative(state,i,j,beta,ds)
    return output,edot


@njit
def take(state,e,dt,h0,coeff,v2,v4,rest):
    f1,g1=rhs(state,e,h0,coeff,v2,v4,rest)
    f2,g2=rhs(state+.5*dt*f1,e+.5*dt*g1,h0,coeff,v2,v4,rest)
    f3,g3=rhs(state+.5*dt*f2,e+.5*dt*g2,h0,coeff,v2,v4,rest)
    f4,g4=rhs(state+dt*f3,e+dt*g3,h0,coeff,v2,v4,rest)
    return state+dt/6*(f1+2*f2+2*f3+f4),e+dt/6*(g1+2*g2+2*g3+g4)


@njit
def evolve(state,edge,h0,coeff,v2,v4,rest,stop,limit,cfl):
    t=0.
    min_ratio=1.
    max_density=0.
    n=len(state)-1
    for i in range(limit):
        minimum=np.min(state[:,0])
        max_density=max(max_density,np.max(np.abs(state[:,1]/state[:,0])))
        min_ratio=min(min_ratio,minimum/max(state[0,0],1.e-15))
        if minimum < .015 or np.min(state[:,2]) < 1.e-4:
            return t,state,edge,i,min_ratio,max_density,2
        if edge < .015:
            return t,state,edge,i,min_ratio,max_density,3
        dt=min(cfl*edge/n*min(minimum,state[-1,0]), .24/h0, stop-t)
        if dt <= 1.e-12:
            return t,state,edge,i,min_ratio,max_density,4
        new,new_edge=take(state,edge,dt,h0,coeff,v2,v4,rest)
        if not np.all(np.isfinite(new)):
            return t,state,edge,i,min_ratio,max_density,5
        if new[0,3] <= 0 and state[0,3] > 0:
            lo,hi=0.,dt
            for _ in range(30):
                mid=(lo+hi)/2
                trial,_=take(state,edge,mid,h0,coeff,v2,v4,rest)
                if trial[0,3] > 0: lo=mid
                else: hi=mid
            d=(lo+hi)/2
            finish,final_edge=take(state,edge,d,h0,coeff,v2,v4,rest)
            return t+d,finish,final_edge,i+1,min_ratio,max_density,1
        t+=dt
        state,edge=new,new_edge
    return t,state,edge,limit,min_ratio,max_density,6


def sources(x,theta,vel,core_radius,width):
    sine=np.sin(x)
    f=np.ones_like(x)
    df=np.zeros_like(x)
    p=np.ones_like(x)
    begin,end=width
    mask=x>pi-asin(core_radius)
    for i in np.flatnonzero(mask):
        f[i],df[i]=smooth((sine[i]-begin)/(end-begin))
        p[i]=smooth((sine[i]-end)/(core_radius-end))[0]
    return F_HOLST*theta*f,F_HOLST*vel*p,F_HOLST*theta*df*np.cos(x)/(end-begin)


def initial_metric(x,h0,stretch):
    rr=np.sin(x)
    if stretch==0.:
        return np.ones_like(x),-.5*np.sinc(x/(2*pi))**2,np.full_like(x,3*(1+h0*h0))
    # Compact proper-distance stretch on the descending branch. The
    # geometry rejoins the original Cauchy data before the outer dust taper.
    # Parameters are in the inherited outward label, not areal radius.
    rising=np.array([smooth((z-1.75)/.40) for z in x])
    falling=np.array([smooth((3.01-z)/.31) for z in x])
    bump=rising[:,0]*falling[:,0]
    db=rising[:,1]/.40*falling[:,0]-falling[:,1]/.31*rising[:,0]
    s=1-stretch*bump
    changed=bump>0.
    gamma=np.cos(x)*s
    g=-.5*np.sinc(x/(2*pi))**2
    e=np.full_like(x,3*(1+h0*h0))
    g[changed]-=np.cos(x[changed])*stretch*bump[changed]/x[changed]**2
    # E=3 H_i^2+(1-Gamma^2)/R^2-2 d_l Gamma/R.
    e[changed]=(3*h0*h0+s[changed]**2
                +(1-s[changed]**2)/rr[changed]**2+2*s[changed]**2
                +2*np.cos(x[changed])*s[changed]*stretch*db[changed]/rr[changed])
    return 1/s,g,e

def homogeneous(model, theta, vel, limit=2.e7):
    h0=1/sqrt(model.kappa)
    initial_dust=1+model.kappa-model.value_force(theta)[0]-theta_kin(vel)

    def ode(_,state):
        a,ah,th,v,_ = state
        value,force=model.value_force(th)
        return (ah,-a/2*(initial_dust/a**3+4*theta_kin(v)-2*value),
                v,-3*ah/a*v-2*force,sqrt(model.kappa)/a)
    def small(_,s):
        return theta_kin(s[3])+model.value_force(s[2])[0]-model.v2*.002**2
    small.terminal=True
    small.direction=-1
    ans=solve_ivp(ode,(0.,limit),(1.,1.,theta,vel,0.),method="DOP853",
                  max_step=.3,rtol=2.e-12,atol=5.e-14,events=small,dense_output=True)
    assert ans.status==1
    a,ah,th,v,chi=ans.y[:,-1]
    vp=np.copysign(sqrt(model.value_force(th)[0]),th)
    vk=np.sqrt(theta_kin(1.))*v
    state=np.array([np.log(a),ah*sqrt(a),a**3*(vp*vp+vk*vk),np.arctan2(vp,vk),chi])
    pars=np.array([model.kappa,0.,initial_dust,sqrt(model.v2/theta_kin(1.)),
                   model.v4/model.v2**2,0.,0.,0.,0.])
    final, elapsed, residual, _=phase_turn(state,pars,.35,np.empty(0))
    return (float(ans.t[-1]+elapsed),float(np.exp(final[0])),float(final[4])),(ans,state,pars)


def theta_kin(v):
    return F_HOLST**2*v*v/6


def diagnostics(state,e,h0,coeff,v2,v4,rest):
    x=np.linspace(0,e,len(state))
    a,b,r,u,g,phi,plus,minus=state.T
    gamma=1+x*x*g
    mass1=r*(u*u-2*g-x*x*g*g)/2
    p=(plus+minus)/2
    s=(plus-minus)/2
    pot=np.array([potential(x,coeff,v2,v4,h0)[0] for x in phi])
    density=(p*p+s*s)/2+pot+np.array([rest_at(z,rest) for z in x])/(a*r*r)
    gradient=lambda y:np.gradient(y,x,edge_order=2)
    R=x*r
    outputs=[]
    for term in ((gradient(R)/a,-gamma),
                 (gradient(x*u)/a,-b/a*gamma,R*p*s/2),
                 (x*x*(3*mass1+x*gradient(mass1))/a,-R*R*density*gamma/2,R*R*p*s*x*u/2),
                 (gradient(phi)/a,-s)):
        outputs.append(float(np.max((abs(sum(term))/(1+sum(map(abs,term))))[3:-3])))
    return outputs,float(min(density)),float(np.max(abs(p*s))),float(min(a)),float(max(R)),float(max(abs(mass1/r**3)))


def attach(model,theta,vel,core_radius,mass,width,normalization=1.):
    h0=1/sqrt(model.kappa)
    energy=3*(1+h0*h0)
    height=lambda t:float(model.value_force(t)[0])/normalization**2
    def taper(radius):
        phi, p, s = sources(np.array([pi-asin(radius)]),theta,vel*h0,core_radius,width)
        scalar=(p[0]**2+s[0]**2)/2+3*h0*h0*height(phi[0]/F_HOLST)
        return scalar,0.,energy-scalar,0.
    bound=3*h0*h0*height(theta)+(F_HOLST*vel*h0)**2/2
    grid=np.linspace(0.,1.,513)
    begin,end=width
    for lo,hi in zip(grid[:-1],grid[1:]):
        if lo>=.25 and hi<=.75:
            nearest=min(max(.5,smooth(lo)[0]),smooth(hi)[0])
            derivative=nearest*(1-nearest)*(lo**-2+(1-hi)**-2)
        else:
            u=1/(hi if hi<=.25 else 1-lo)
            derivative=np.exp(2-u)*(u*u+4)
        v=3*h0*h0*height(theta*smooth(hi)[0])
        g2=(F_HOLST*theta/(end-begin)*derivative)**2*(1-(begin+(end-begin)*lo)**2)
        bound=max(bound,v+g2/2)
    margin=energy-bound-1.e-13*energy
    assert margin>0.
    return matched_slice((1.,F_HOLST*theta,vel*F_HOLST,None,None),
                         lambda x:height(x/F_HOLST),radiation=0.,
                         kappa=model.kappa,parent_mu=mass,core_edge=core_radius,
                         custom_sources=(taper,margin))


@njit
def fixed_rhs(q,dx,h0,coeff,v2,v4,rest):
    out=np.empty_like(q)
    for i in range(len(q)):
        a,b,r,u,g,phi,p=q[i]
        x=(i+.5)*dx
        left=max(0,i-1)
        right=min(i+1,len(q)-1)
        s=(q[right,5]-q[left,5])/(2*dx*a)
        value,force=potential(phi,coeff,v2,v4,h0)
        rho=rest[i]/(a*r*r)
        md=(u*u-2*g-x*x*g*g)/(2*r*r)
        pr=(p*p+s*s)/2-value
        lf=(i*dx*(q[left,2]+r)/2)**2*(phi-q[left,5])/(dx*(a+q[left,0])/2)
        rf=((i+1)*dx*(q[right,2]+r)/2)**2*(q[right,5]-phi)/(dx*(a+q[right,0])/2)
        out[i,0]=b
        out[i,1]=a*(2*md-(rho+p*p-s*s)/2)
        out[i,2]=u
        out[i,3]=-r*(md+pr/2)
        out[i,4]=-r*p*s/(2*x)
        out[i,5]=p
        out[i,6]=(rf-lf)/(a*r*r*dx*(x*x+dx*dx/12))-(b/a+2*u/r)*p-force
    return out


@njit
def fixed_step(q,dt,dx,h0,coeff,v2,v4,rest):
    k1=fixed_rhs(q,dx,h0,coeff,v2,v4,rest)
    k2=fixed_rhs(q+dt*k1/2,dx,h0,coeff,v2,v4,rest)
    k3=fixed_rhs(q+dt*k2/2,dx,h0,coeff,v2,v4,rest)
    k4=fixed_rhs(q+dt*k3,dx,h0,coeff,v2,v4,rest)
    return q+dt*(k1+2*k2+2*k3+k4)/6


@njit
def dop_step(q,dt,dx,h0,coeff,v2,v4,rest):
    stages=np.empty((len(DOP_B),q.shape[0],q.shape[1]))
    for i in range(len(DOP_B)):
        interim=q.copy()
        for j in range(i):
            w=dt*DOP_A[i,j]
            if w!=0.:
                interim+=w*stages[j]
        stages[i]=fixed_rhs(interim,dx,h0,coeff,v2,v4,rest)
    final=q.copy()
    for i in range(len(DOP_B)):
        if DOP_B[i]!=0.:
            final+=dt*DOP_B[i]*stages[i]
    return final


@njit
def fixed_evolve(q,edge,dx,h0,coeff,v2,v4,rest,stop,limit,phase_dt,dop):
    t=0.
    center=lambda y:(9*y[0]-y[1])/8
    minimum_a_relative=1.
    max_radial_expansion=0.
    for i in range(limit):
        if len(q) < 19:
            return t,q,edge,i,minimum_a_relative,max_radial_expansion,3
        a=q[:,0]
        minimum=np.min(a)
        max_radial_expansion=max(max_radial_expansion,np.max(np.abs(q[:,1]/a)))
        minimum_a_relative=min(minimum_a_relative,minimum/center(a))
        if minimum < .015 or np.min(q[:,2])<1.e-4:
            return t,q,edge,i,minimum_a_relative,max_radial_expansion,2
        dt=min(.26*dx*minimum,phase_dt/h0,stop-t)
        if dt<=1.e-12:
            return t,q,edge,i,minimum_a_relative,max_radial_expansion,4
        new=dop_step(q,dt,dx,h0,coeff,v2,v4,rest) if dop else fixed_step(q,dt,dx,h0,coeff,v2,v4,rest)
        if not np.all(np.isfinite(new)):
            return t,q,edge,i,minimum_a_relative,max_radial_expansion,5
        end_dt=dt
        turning=center(new[:,3])<=0<center(q[:,3])
        if turning:
            lo,hi=0.,dt
            for j in range(26):
                trial=(lo+hi)/2
                s=(dop_step(q,trial,dx,h0,coeff,v2,v4,rest) if dop
                   else fixed_step(q,trial,dx,h0,coeff,v2,v4,rest))
                if center(s[:,3])>0: lo=trial
                else: hi=trial
            end_dt=(lo+hi)/2
            new=(dop_step(q,end_dt,dx,h0,coeff,v2,v4,rest) if dop
                 else fixed_step(q,end_dt,dx,h0,coeff,v2,v4,rest))
        j=min(len(q)-2,max(0,int(edge/dx-.5)))
        weight=edge/dx-.5-j
        midpoint=(q[:,0]+new[:,0])/2
        edge -= end_dt/(midpoint[j]+weight*(midpoint[j+1]-midpoint[j]))
        t += end_dt
        if turning:
            return t,new,edge,i+1,minimum_a_relative,max_radial_expansion,1
        q=new[:min(len(q),int(edge/dx)+5)]
    return t,q,edge,limit,minimum_a_relative,max_radial_expansion,6


def fixed_control(ns,ext,h0,args,coeff,model,zz,ref,limit,stretch,
                  initial_expansion=None,phase_dt=.22,dop=False):
    dx=ext/ns
    x=(np.arange(ns)+.5)*dx
    r=np.sinc(x/pi)
    phi,p,_=sources(x,*args)
    h_i=h0 if initial_expansion is None else initial_expansion
    A,g,_=initial_metric(x,h_i,stretch)
    initial=np.column_stack((A,h_i*A,r,h_i*r,g,phi,p))
    rest=np.array([rest_at(z,zz) for z in x])
    t,q,e,n,minr,maxexp,status=fixed_evolve(initial,ext,dx,h0,coeff,model.v2,model.v4,
                                          rest,1.1*ref[0]/h0,limit,phase_dt,dop)
    center=lambda a:(9*a[0]-a[1])/8
    rate=fixed_rhs(q,dx,h0,coeff,model.v2,model.v4,rest)
    x=(np.arange(len(q))+.5)*dx
    A,B,r,u,g,p,v=q.T
    gamma=1+x*x*g
    S=np.gradient(p,dx)/A
    R=x*r
    md=r*(u*u-2*g-x*x*g*g)/2
    rho=(v*v+S*S)/2+rest[:len(q)]/(A*r*r)+np.array([
        potential(f,coeff,model.v2,model.v4,h0)[0] for f in p])
    use=(x>3*dx)&(x<e-5*dx)
    conditions=((np.gradient(R,dx)/A,-gamma),
                (np.gradient(x*u,dx)/A,-B/A*gamma,R*v*S/2),
                (x*x*(3*md+x*np.gradient(md,dx))/A,-R*R*rho*gamma/2,R**2*v*S*x*u/2))
    defects=[float(np.max((abs(sum(c))/(1+sum(map(abs,c))))[use])) if any(use) else None
             for c in conditions]
    P0=center(v)
    pressure=P0**2/2-potential(center(p),coeff,model.v2,model.v4,h0)[0]
    E0=center(rho)
    curvature=(5*E0**2+6*E0*pressure+9*pressure**2)/3
    return dict(t_H0=t*h0,a_center=center(r),center_velocity=center(u),
                center_acceleration=center(rate[:,3]),edge=e,min_A_over_center=minr,
                max_abs_Krad=maxexp,steps=n,stop=status,defects=defects,
                center_kretschmann_R0_units=curvature,center_density=E0,
                maximum_radial_flux_inside=float(max(abs(v[use]*S[use]))) if any(use) else None)


@njit
def phase_cut(state,pars,log_a,step):
    time=0.
    while state[0]<log_a:
        old=state
        state=phase_step(state,pars,step)
        if state[0]>=log_a:
            lo,hi=0.,step
            for _ in range(36):
                mid=(lo+hi)/2
                if phase_step(old,pars,mid)[0]<log_a: lo=mid
                else: hi=mid
            d=(lo+hi)/2
            return phase_step(old,pars,d),time+d
        state[3]%=2*pi
        time+=step
    return state,time


def late_run(kappa,ns,ext,core_radius,width,fraction,limit,phase_dt,uniform):
    model,past=solve_today(68.,.002)
    model.kappa=kappa
    theta,vel,_=past.y[:,-1]
    ref,(early,state,pars)=homogeneous(model,theta,vel)
    a=fraction*ref[1]
    cut,elapsed=phase_cut(state,pars,np.log(a),.35)
    action,phase=cut[2:4]
    theta0=np.sin(phase)*sqrt(action/(model.v2*a**3))
    def match(field):
        return np.copysign(sqrt(model.value_force(field)[0]*a**3),field)-sqrt(action)*np.sin(phase)
    from scipy.optimize import brentq
    theta0=brentq(match,theta0-.0005,theta0+.0005,xtol=2.e-16)
    vel0=np.cos(phase)*sqrt(action/(theta_kin(1.)*a**3))
    h=sqrt((pars[2]+action)/a**3-kappa/a**2)
    h0=a/sqrt(kappa)
    initial_expansion=h0*h
    coeff=model.vacuum.c.copy()
    shifted_cut=cut.copy()
    shifted_cut[1]=h*a**1.5
    turn, late_duration, _, _=phase_turn(shifted_cut,pars,.35,np.empty(0))
    local_ref=(late_duration,float(np.exp(turn[0])),float(turn[4]-cut[4]))
    model.kappa=1/initial_expansion**2
    parent_mu=1.03*max(ref[1]/a,1+initial_expansion**2)
    geo=attach(model,theta0,vel0/h,core_radius,parent_mu,width,h) if not uniform else None
    if geo is not None:
        geo["parent_mass_kg"]/=h
    model.kappa=kappa
    label=np.linspace(0,pi,16385)
    args=(theta0,vel0*h0,0. if uniform else core_radius,width)
    field,velocity,gradient=sources(label,*args)
    v=np.array([potential(f,coeff,model.v2,model.v4,h0)[0] for f in field])
    dust=3*(1+initial_expansion**2)-(velocity**2+gradient**2)/2-v
    assert min(dust)>0.
    sp=CubicSpline(np.arange(len(label),dtype=float),dust*np.sinc(label/pi)**2)
    rest=np.vstack([sp.c.T,sp.c.T[-1]]).copy()
    result=fixed_control(ns,ext,h0,args,coeff,model,rest,local_ref,limit,0.,initial_expansion,phase_dt,True)
    return dict(kappa=kappa,n=ns,extent=ext,core=pi-asin(core_radius),profile_width=width,
                parent_mu=parent_mu,initial_slice=geo,reference=ref,init_a=a,
                init_time_H0=early.t[-1]+elapsed,init_theta=theta0,init_theta_vel=vel0,
                init_expansion=initial_expansion,init_remaining_theta_horizon=local_ref[2],
                local_ref=local_ref,phase_dt_H0=phase_dt,uniform=uniform,
                max_coordinate_a_historical=result["a_center"]*a,
                fraction_a_difference=result["a_center"]*a/local_ref[1]-1,
                fraction_time_difference=result["t_H0"]/late_duration-1,**result)


def run(kappa,ns,ext,core_radius,stop=None,limit=300000,width=(.35,.80),method="moving",
        stretch=0.,use_dop=False,phase_dt=.40):
    model,past=solve_today(68.,.002)
    theta,vel,chi=past.y[:,-1]
    model.kappa=kappa
    h0=1/sqrt(kappa)
    args=(theta,vel*h0,core_radius,width)
    x=np.linspace(0,ext,ns+1)
    r=np.sinc(x/pi)
    phi,p,s=sources(x,*args)
    A,g,_=initial_metric(x,h0,stretch)
    state=np.column_stack((A,h0*A,r,h0*r,g,phi,p+s/A,p-s/A))
    xx=np.linspace(0,pi,16385)
    pp,vv,ss=sources(xx,*args)
    aa,gg,ee=initial_metric(xx,h0,stretch)
    density=ee-.5*(vv*vv+(ss/aa)**2)-3*h0*h0*model.vacuum(pp/F_HOLST)
    assert min(density)>0
    rest = density*aa*np.sinc(xx/pi)**2
    spl=CubicSpline(np.arange(len(xx),dtype=float),rest)
    zz=np.vstack([spl.c.T,spl.c.T[-1]]).copy()
    ref=homogeneous(model,theta,vel)[0] if stop is None else (stop,None,None)
    coeff=model.vacuum.c.copy()
    init=diagnostics(state,ext,h0,coeff,model.v2,model.v4,zz)
    mass=1.02*max(10.,1+1/kappa,ref[1] or 0.)
    geo=attach(model,theta,vel,core_radius,mass,width)
    info=dict(kappa=kappa,n=ns,extent=ext,core=pi-asin(core_radius),profile_width=width,
              parent_mu=mass,initial_slice=geo,reference=ref,method=method,
              stretch=stretch,minimum_sampled_initial_dust=float(min(density)))
    if method=="fixed":
        return info|fixed_control(ns,ext,h0,args,coeff,model,zz,ref,limit,stretch,
                                  phase_dt=phase_dt if use_dop else .22,dop=use_dop)
    # Make the edge follow the ingoing radial light cone instead of sending
    # information from the truncated synchronous collar back into the core.
    t,q,e,n,minr,maxexp,status=evolve(state,ext,h0,coeff,model.v2,model.v4,zz,1.1*ref[0]/h0,limit,.30)
    result=diagnostics(q,e,h0,coeff,model.v2,model.v4,zz)
    acceleration=rhs(q,e,h0,coeff,model.v2,model.v4,zz)[0][0,3]
    return info|dict(t_H0=t*h0,a_center=q[0,2],
                center_phi=q[0,5],center_velocity=q[0,3],center_acceleration=acceleration,
                edge=e,steps=n,stop=status,min_A_over_center=minr,max_abs_Krad=maxexp,
                init_constraints=init,out_constraints=result)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--kappa",type=float,default=.02)
    p.add_argument("--cells",type=int,default=256)
    p.add_argument("--extent",type=float,default=3.05)
    p.add_argument("--core-radius",type=float,default=.90)
    p.add_argument("--stop",type=float)
    p.add_argument("--limit",type=int,default=300000)
    p.add_argument("--profile",type=float,nargs=2,default=(.35,.80))
    p.add_argument("--method",choices=("fixed","moving"),default="moving")
    p.add_argument("--stretch",type=float,default=0.)
    p.add_argument("--late-fraction",type=float)
    p.add_argument("--phase-step",type=float,default=.40)
    p.add_argument("--uniform",action="store_true")
    p.add_argument("--present-dop",action="store_true")
    a=p.parse_args()
    if a.late_fraction is None:
        result=run(a.kappa,a.cells,a.extent,a.core_radius,a.stop,a.limit,a.profile,a.method,
                   a.stretch,a.present_dop,a.phase_step)
    else:
        result=late_run(a.kappa,a.cells,a.extent,a.core_radius,a.profile,a.late_fraction,
                        a.limit,a.phase_step,a.uniform)
    print(json.dumps(result,allow_nan=False,default=lambda x:x.tolist()),flush=True)
