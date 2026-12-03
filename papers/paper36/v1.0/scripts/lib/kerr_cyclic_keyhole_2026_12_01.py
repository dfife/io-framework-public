"""Inverse cyclic texture at today's PMNS data and a stationary vacuum height."""
from math import acos, cos, pi, sin, sqrt
import numpy as np
from scipy.optimize import brentq, root, minimize
from scipy.interpolate import CubicSpline

from kerr_cyclic_dirac_cw_background_2026_12_01 import Background, Cycle, SCALE, SHAPES, SPLITS

S12, S13, S23 = np.sqrt([.307,.02203,.572])
C12, C13, C23 = np.sqrt(1-np.array([.307,.02203,.572]))
J_SCALE = C12*S12*C23*S23*C13*C13*S13
ROTATOR = np.array([[0.,-1.,0.],[1.,0.,0.],[0.,0.,0.]])
BASE = np.array([[C12*C13,S12*C13,0],[-S12*C23,C12*C23,S23*C13],
                 [S12*S23,-C12*S23,C23*C13]])
PLUS = np.array([[0.,0.,0.],[-C12*S23*S13,-S12*S23*S13,0.],
                 [-C12*C23*S13,-S12*C23*S13,0.]])
MINUS = np.zeros((3,3))
MINUS[0,2]=S13


def pmns(delta):
    phase=np.exp(1j*delta)
    return BASE+PLUS*phase+MINUS*phase.conjugate(),1j*(PLUS*phase-MINUS*phase.conjugate())


def rotation(alpha):
    return np.array([[cos(alpha),-sin(alpha),0.],[sin(alpha),cos(alpha),0.],[0.,0.,1.]])


def hermitian(alpha,delta):
    u,du=pmns(delta)
    r=rotation(alpha)
    weights=np.diag(SPLITS)
    h=u@weights@u.conj().T
    dh=du@weights@u.conj().T+u@weights@du.conj().T
    # Choose the unobservable lepton phases so H01 is real before
    # applying the specified real rotation in the cyclic texture basis.
    z=h[0,1]/abs(h[0,1])
    phases=np.diag([1,z,1])
    dphases=np.diag([0,1j*z*(dh[0,1]/h[0,1]).imag,0])
    q=r@phases
    dq=r@dphases
    result=q@h@q.conj().T
    derivative=dq@h@q.conj().T+q@dh@q.conj().T+q@h@dq.conj().T
    return result, ROTATOR@result-result@ROTATOR, derivative


def cartesian(alpha,delta):
    h,ha,hd=hermitian(alpha,delta)
    i,j=(0,1,2),(1,2,0)
    edges=h[i,j]
    common=np.roll(edges,1)*np.roll(edges,2)
    product=np.prod(edges)
    return product,np.array([common@ha[i,j],common@hd[i,j]])


def selected_peak(theta):
    """Constrained maximization on the positively oriented phase branch."""
    phase=np.exp(-1j*theta)

    def objective(a):
        p,g=cartesian(*a)
        return -1e4*(p*phase).real, -1e4*(g*phase).real

    def constraint(a):
        p,g=cartesian(*a)
        return 1e4*(p*phase).imag,1e4*(g*phase).imag

    limits=[(-pi/2,pi/2),(-2*pi,2*pi)]
    solutions=[]
    for alpha in np.linspace(-1.48,1.48,7):
        for delta in np.linspace(-pi,pi,7,endpoint=False):
            opt=minimize(lambda x:objective(x)[0], (alpha,delta),
              jac=lambda x:objective(x)[1], bounds=limits,method='SLSQP',
              constraints=[dict(type='eq',fun=lambda x:constraint(x)[0],jac=lambda x:constraint(x)[1])],
              options=dict(maxiter=90,ftol=6e-13))
            if opt.success and abs(constraint(opt.x)[0])<2e-9 and opt.fun<0:
                solutions.append(opt.x)
    if not solutions:
        raise ValueError('No positively oriented charged-lepton rotation branch',theta)
    best=min(solutions,key=lambda x:objective(x)[0])

    def stationary(u):
        p,g=cartesian(*u)
        return np.array([(p*phase).imag*1e4,(g[0]*g[1].conjugate()).imag*1e8])

    corrected=root(stationary,best,tol=1e-11)
    a,d=corrected.x
    p,g=cartesian(a,d)
    if np.max(abs(stationary((a,d))))>5e-9 or abs(g[1].imag*phase.real+g[1].real*phase.imag)<1e-9:
        raise ValueError('No regular interior differentiable keyhole maximum',theta,corrected.x)
    a=(a+pi/2)%pi-pi/2
    if a>=pi/4 or a<-pi/4:
        a=(a+pi)%pi-pi/2
        d=-d
    return a, d%(2*pi), 2*abs(p)


def independent_peak(theta, intervals=4096):
    """Enumerate both real-rotation roots at every scanned PDG phase."""
    from scipy.optimize import minimize_scalar

    def options(delta):
        h,_,_=hermitian(0.,delta)
        pair=h[1,2]*h[2,0]
        c0,c1=pair.real,(abs(h[0,2])**2-abs(h[1,2])**2)/2
        amplitude=np.hypot(c0,c1)
        projected=pair.imag*cos(theta)/(amplitude*sin(theta))
        if abs(projected)>1:
            return np.full(2,-np.inf)
        phi=np.arctan2(c1,c0)
        alpha=(phi+np.array([-1,1])*np.arccos(projected))/2
        r=h[0,1].real*np.cos(2*alpha)+(h[0,0].real-h[1,1].real)*np.sin(2*alpha)/2
        return 2*r*pair.imag/sin(theta)

    grid=np.linspace(-pi,pi,intervals+1)
    samples=np.array([options(d) for d in grid])
    maxima=[]
    for k in range(2):
        for i in range(1,intervals):
            if samples[i,k]>0 and samples[i,k]>=max(samples[i-1,k],samples[i+1,k]):
                r=minimize_scalar(lambda d:-options(d)[k],bounds=(grid[i-1],grid[i+1]),method='bounded',
                                  options={'xatol':2e-12})
                maxima.append((-r.fun,r.x))
    return sorted(maxima,reverse=True)


class Keyhole:
    def __init__(self):
        self.samples={}
        # The inverse maps are continuous on the actual two benchmark windows.
        for name, (f,theta,_) in SHAPES.items():
            domain=(1.73,2.152) if name=='N-H1' else (2.80,3.128)
            grid=np.linspace(*domain,37)
            peak=np.array([selected_peak(x) for x in grid])
            self.samples[name]=CubicSpline(grid,peak[:,2],extrapolate=False)

    @staticmethod
    def cycle(m1_meV,theta,cross):
        lam=SPLITS+(m1_meV/(1000*SCALE))**2
        dmin=np.prod(lam)-cross*(1+cos(theta))
        return Cycle([sum(lam),lam[0]*lam[1]+lam[0]*lam[2]+lam[1]*lam[2],dmin,cross])

    def solve(self, source, name, wb,wc,m1,*, exact=False):
        def at(z):
            hub,theta=z
            coeff=(selected_peak(theta)[2] if exact else float(self.samples[name](theta)))
            cycle=self.cycle(m1,theta,coeff)
            model=Background(source,name,hub,(wb+wc)/(hub/100)**2,wb,cycle)
            return model,[model.e2(1.,model.today,model.velocity)-1,model.today-theta]

        potential_peak=self.samples[name](SHAPES[name][1])
        initial=self.cycle(m1,SHAPES[name][1],potential_peak)
        suggested=67.*sqrt((wb+wc+.31*initial.top/2.54e-11)/.451)
        previous=root(lambda z:at(z)[1], (suggested, SHAPES[name][1]-(.115 if name=='N-H1' else .07)),tol=5e-10)
        model,res=at(previous.x)
        if max(abs(np.array(res)))>3e-8:
            raise ValueError('No coupled present solution',name,m1,res)
        return model


def texture(model, angle):
    """Factor the charged-basis Hermitian witness into a cyclic Dirac mass."""
    alpha,delta,b=selected_peak(angle)
    h,ha,hd=hermitian(alpha,delta)
    h+=np.eye(3)*model.cycle.roots(angle)[0]
    diag=np.diag(h).real
    edges=abs(h[(0,1,2),(1,2,0)])
    product=lambda u: u[0]*u[1]*u[2]
    # Right-column diagonal masses squared, solving the three cycle ratios.
    def remaining(x):
        u2=diag[0]-x
        v=edges[0]**2/u2
        w=edges[1]**2/(diag[1]-v)
        if v>=diag[1] or w>=diag[2]:
            return np.nan
        return x - edges[2]**2/(diag[2]-w)

    high=diag[0]-edges[0]**2/(diag[1]-edges[1]**2/diag[2])
    from scipy.optimize import minimize_scalar
    peak=minimize_scalar(lambda x:-remaining(x),bounds=(0.,high),method='bounded',
                         options={'xatol':1e-15}).x
    if remaining(peak)<0:
        raise ValueError('Hermitian texture lacks a real cyclic factorization')
    u0=brentq(remaining,0,peak,xtol=1e-16)
    u1=edges[0]**2/(diag[0]-u0)
    u2=edges[1]**2/(diag[1]-u1)
    u=np.sqrt([u0,u1,u2])
    y=edges/np.roll(u,-1)
    matrix=np.diag(u).astype(complex)
    matrix[0,1],matrix[1,2],matrix[2,0]=y*np.array([1.,1.,np.exp(1j*angle)])
    vals,V=np.linalg.eigh(matrix@matrix.conj().T)
    # Align the explicitly reconstructed texture back to the lepton rotation
    # frame before extracting observables. The removed row phases are supplied.
    phases=np.array([1.,np.exp(-1j*np.angle(h[0,1])),
                     np.exp(-1j*(np.angle(h[0,1])+np.angle(h[1,2])))])
    actual=rotation(alpha).T@np.diag(phases)@V
    assert np.max(abs(actual)-abs(pmns(delta)[0]))<1e-8
    sa=abs(actual[0,2])**2
    sb=abs(actual[0,1])**2/(1-sa)
    sc=abs(actual[1,2])**2/(1-sa)
    j=(actual[0,0]*actual[1,1]*actual[0,1].conjugate()*actual[1,0].conjugate()).imag
    cdelta=(abs(actual[1,0])**2-S12**2*C23**2-C12**2*S23**2*S13**2)/(2*C12*S12*C23*S23*S13)
    phase=2*pi+np.arctan2(j/J_SCALE,cdelta) if j<0 else np.arctan2(j/J_SCALE,cdelta)
    p,grad=cartesian(alpha,delta)
    tangent_residual=(grad[0]*grad[1].conjugate()).imag
    real_alpha=alpha if h[0,1].real>0. else -alpha
    direct=rotation(real_alpha).T@V
    assert np.max(abs(abs(direct)-abs(actual)))<1e-8
    direct_j=(direct[0,0]*direct[1,1]*direct[0,1].conjugate()*direct[1,0].conjugate()).imag
    assert abs(direct_j-j)<1e-8
    def neighboring_peak(shift):
        a=alpha+shift
        constraint=lambda d:(cartesian(a,d)[0]*np.exp(-1j*angle)).imag
        d=brentq(constraint,delta-.04,delta+.04,xtol=1e-14)
        return 2*abs(cartesian(a,d)[0])
    eps=1e-4
    determinant_curvature=(neighboring_peak(-eps)+neighboring_peak(eps)-2*b)/eps**2
    assert determinant_curvature<0
    return dict(alpha=real_alpha,inverse_rotation_alpha=alpha,delta_pdg_rad=phase,delta_pdg_deg=180*phase/pi,J_CP=j,
        conjugate_peak_alpha=(alpha+pi)%pi-pi/2,
        conjugate_peak_delta_deg=360-180*phase/pi,conjugate_peak_J_CP=-j,
        today_mass_meV=1000*SCALE*np.sqrt(vals),squared_splittings=SCALE**2*(vals[1:]-vals[0]),
        mixing_angles_squared=[sb,sa,sc],texture_meV=1000*SCALE*np.r_[u,y],phase_check=np.angle(p),
        row_alignment_phases_rad=np.angle(phases),
        peak_jacobian_residual=tangent_residual,peak_determinant_amplitude=b,
        peak_determinant_curvature=determinant_curvature)


if __name__=='__main__':
    from kerr_cyclic_dirac_cw_background_2026_12_01 import Scores
    for t in (1.95,2.036,2.144,2.90,3.057,3.121):
        print(t,selected_peak(t),flush=True)
    keys=Keyhole()
    for name in SHAPES:
        for mass in (7.5,8.7,10.5,12.):
            try:
                model=keys.solve(Scores().source,name,.0224,.12,mass)
                print(name,mass,model.today, model.H0,model.cycle.top,texture(model,model.today),flush=True)
            except ValueError as err:
                print(name,mass,err,flush=True)
