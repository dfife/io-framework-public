"""Reproduce the Spin-1, oscillation and one-harmonic diagnostic examples."""
import json

import numpy as np
from scipy.linalg import expm
import sympy as sp


def row_bounds():
    table = {
        'SKoff': ((.407, .620), (.02029, .02391), .572, .02203, .002511, .002409),
        'SKyes': ((.411, .606), (.02047, .02397), .454, .02224, .002505, .002407),
    }
    a = .0000741
    rows = {}
    for release, ((tlo, thi), (_, rhi), t0, r0, b, io_min) in table.items():
        ylo, yhi = .275, .344
        upper_mu1 = (np.sqrt(yhi*(1-tlo)) + np.sqrt((1-ylo)*thi*rhi))**2
        upper_tau1 = (np.sqrt(yhi*thi) + np.sqrt((1-ylo)*(1-tlo)*rhi))**2
        m = np.sqrt(a*a/(b-2*a) + np.array([0, a, b]))
        rows[release] = {
            'e_P1_lower_minus_P3_upper': (1-yhi)*(1-rhi)-rhi,
            'mu_P3_lower_minus_P1_upper': tlo*(1-rhi)-upper_mu1,
            'tau_P3_lower_minus_P1_upper': (1-thi)*(1-rhi)-upper_tau1,
            'tau_P3_central': (1-t0)*(1-r0),
            'NO_reciprocal_masses_meV': (1000*m).tolist(),
            'IO_b_minus_2a_upper_eV2': .0000803-io_min,
        }
        assert min(rows[release][k] for k in ('e_P1_lower_minus_P3_upper',
                                             'mu_P3_lower_minus_P1_upper',
                                             'tau_P3_lower_minus_P1_upper')) > 0
    return rows


def cyclic_and_rank_checks():
    d1, d2, d3, c1, c2, c3 = sp.symbols('d1 d2 d3 c1 c2 c3', positive=True)
    u, v, w, p, z, scale = sp.symbols('u v w p z scale', nonzero=True)
    M = sp.Matrix([[d1,-z*c1,0],[0,d2,-z*c2],[-z*c3,0,d3]])
    P = sp.Matrix([[u,v,0],[v,w,0],[0,0,p]])
    E = M.T*P*M-scale*P
    assert sp.simplify(E[1,0]+d1*E[1,1].subs(w,z*c1*v/d2)/(z*c1)+scale*v*(1+d1/d2)) == 0
    assert sp.expand(E[0,2]+z*(d1*c2*v+c3*d3*p)) == 0
    assert sp.expand(E[1,2]-z*c2*(z*c1*v-d2*w)) == 0

    # Regular coefficient root at a fixed nondegenerate orthogonal anchor.
    eig = np.array([.5,1,2.])
    H = np.diag(eig)
    omega = np.exp(2j*np.pi/3)
    D = np.diag([1,omega,omega**2])
    alpha = np.trace(H@D)
    epsilon = .001
    w0 = 2*epsilon**2/(1+np.sqrt(1-12*epsilon**2/abs(alpha)**2))
    K = -w0/alpha*D
    K[0,1] = epsilon
    def equations(K):
        v = np.array([np.trace(K),np.trace(K@K),np.trace((H+K+K.conj().T)@K)])
        return np.r_[v.real,v.imag]
    basis = np.eye(9,dtype=complex).reshape(9,3,3)
    step = 1e-6
    jac = np.stack([(equations(K+step*b)-equations(K-step*b))/(2*step)
                    for b in np.r_[basis,1j*basis]],axis=-1)
    singular = np.linalg.svd(jac,compute_uv=False)
    assert np.max(np.abs(equations(K)))<1e-16 and singular[-1]>1e-6
    return {'regular_coefficient_residual':float(np.max(np.abs(equations(K)))),
            'jacobian_smallest_singular_value':float(singular[-1])}


def pdg(s12_2, s23_2, s13_2, delta):
    s12,s23,s13 = np.sqrt([s12_2,s23_2,s13_2])
    c12,c23,c13 = np.sqrt(1-np.array([s12_2,s23_2,s13_2]))
    phase = np.exp(1j*delta)
    return np.array([[c12*c13,s12*c13,s13/phase],
        [-s12*c23-c12*s23*s13*phase,c12*c23-s12*s23*s13*phase,s23*c13],
        [s12*s23-c12*c23*s13*phase,-c12*s23-s12*c23*s13*phase,c23*c13]])


def endpoint_witness():
    # A comparative witness with supplied phase endpoints, not the cosmological clock.
    a,b = .0000741,.002505
    masses2 = a*a/(b-2*a)+np.array([0,a,b]); unit = b
    H0 = np.diag(masses2/unit)
    Vd = pdg(.307,.454,.02224,np.deg2rad(232))
    today_row = Vd[2,:].conj()
    target_row = np.sqrt([.2,.6,.2]).astype(complex)
    overlap = np.vdot(today_row,target_row)
    target_row *= overlap.conjugate()/abs(overlap)
    v = today_row-target_row
    v /= np.linalg.norm(v)
    Q = np.outer(v,v.conj())
    F = np.eye(3)-2*Q
    assert np.max(abs(F@today_row-target_row)) < 1e-14
    Ha = F@H0@F
    A,B = (H0+Ha)/2, (H0-Ha)/2
    # Trace-preserving deformation of a circle on a unitary orbit.
    C = 1j*(Q@H0-H0@Q)
    adj = np.linalg.det(H0)*np.linalg.inv(H0)
    def inner(X,Y):
        return np.vdot(X,Y).real
    modes = [np.eye(3),A,B,C]
    gram = np.array([[inner(x,y) for y in modes] for x in modes])
    coeff = np.linalg.solve(gram,[inner(x,adj) for x in modes])
    normal = adj-sum(k*x for k,x in zip(coeff,modes))
    assert np.linalg.norm(normal)>1e-6
    normal *= np.linalg.norm(C)/np.linalg.norm(normal)
    epsilon = .1*min(np.linalg.eigvalsh(H0))/np.linalg.norm(C)
    Ct = np.cos(epsilon)*C+np.sin(epsilon)*normal
    d_det = inner(adj,Ct)
    pos_floor = min(np.linalg.eigvalsh(H0))-np.linalg.norm(Ct-C)
    assert pos_floor>0 and abs(d_det)>1e-9
    errs=[]
    for phase in np.linspace(0,2*np.pi,121):
        H = A+np.cos(phase)*B+np.sin(phase)*Ct
        errs.append(abs(np.trace(H@H)-np.trace(H0@H0)))
    assert max(errs) < 2e-15

    # Block-unitary change from the PDG representation to Cartesian at the anchor.
    s0 = np.sqrt(.6)
    normal_axis = np.array([np.sqrt(1-s0*s0),0,s0])
    rotation = np.array([[s0,0,normal_axis[0]],[0,1,0],[-normal_axis[0],0,s0]])
    sph_low_mid_high = np.array([[1/np.sqrt(2),0,1/np.sqrt(2)],
                      [-1j/np.sqrt(2),0,1j/np.sqrt(2)],[0,1,0]])
    Va = Vd@F
    Vs = rotation@sph_low_mid_high
    phases = Vs[2,:]/Va[2,:]
    left = Vs@np.diag(phases.conj())@Va.conj().T
    assert max(abs(left[2,:]-[0,0,1]))<1e-14
    corrected_Ha = left@Vd@Ha@Vd.conj().T@left.conj().T
    anchor_root = (Vs*np.sqrt(masses2/unit))@Vs.conj().T
    scale = masses2[1]/unit
    assert np.linalg.norm(anchor_root@anchor_root-corrected_Ha)<1e-14
    assert np.linalg.norm(anchor_root.T@anchor_root-scale*np.eye(3))<1e-14
    # Noncollinear logarithms still live on the same three-dimensional Hermitian orbit.
    T1 = np.array([[0,0,0],[0,0,-1],[0,1,0]],float)
    T2 = np.array([[0,0,1],[0,0,0],[-1,0,0]],float)
    test = expm(.47*T1+.39j*T2)
    G = test@test.conj().T
    assert np.linalg.norm(np.linalg.inv(G)-G.conj())<1e-14
    return {'witness_masses_meV': (1000*np.sqrt(masses2)).tolist(),
            'today_mix_angles_sine_squared':[.307,.454,.02224], 'today_delta_CP_deg':232,
            'model_phase_today_rad':0.,'model_phase_anchor_rad':float(np.pi),
            'guaranteed_min_gram_eigenvalue_eV2': float(unit*pos_floor),
            'phase_derivative_det_at_today_eV6': float(d_det*unit**3),
            'trace_square_residual_scaled':float(max(errs)),
            'anchor_transpose_residual_scaled':float(np.linalg.norm(anchor_root.T@anchor_root-scale*np.eye(3)))}


if __name__ == '__main__':
    print(json.dumps({'nufit':row_bounds(),'algebra':cyclic_and_rank_checks(),
                      'generalized_phase_witness':endpoint_witness()},indent=2))
