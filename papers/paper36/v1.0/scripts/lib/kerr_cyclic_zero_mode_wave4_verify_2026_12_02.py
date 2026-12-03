"""Reconstruct retained textures and compare crossed NuFIT release profiles."""
from pathlib import Path
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import lzma
from math import acos,atan2,cos,pi,sin,sqrt,tan
import tempfile
import numpy as np

from kerr_cyclic_zero_mode_wave4_2026_12_02 import Release, mass_splits, splits_from_lab, SCALE, phases
from kerr_cyclic_zero_mode_wave4_2026_12_02 import WAVE3, Calibration, sky
from kerr_cyclic_zero_mode_wave2_2026_12_01 import make_matrix
from kerr_cyclic_keyhole_2026_12_01 import rotation

def pmns(angles,phase):
    x,y,z = np.sqrt(angles)
    X,Y,Z = np.sqrt(1-np.array(angles))
    e = np.exp(1j*phase)
    return np.array([[X*Y,x*Y,y*e.conjugate()],
                     [-x*Z-X*z*y*e,X*Z-x*z*y*e,z*Y],
                     [x*z-X*Z*y*e,-X*z-x*Z*y*e,Z*Y]])

def verify(row):
    lab=row['terrestrial']['lab']
    value=row['terrestrial']['delta']
    delta=np.deg2rad(value)
    theta=row['cosmo']['theta0']
    b=row['cosmo']['b']
    angles=np.asarray(lab[:3])
    masses=np.array(row['cosmo']['masses_meV'])/1e3
    splits=mass_splits(*splits_from_lab(lab))
    assert np.allclose(masses[1:]**2-masses[0]**2,splits[1:]*SCALE**2,rtol=0,atol=2e-12)
    U=pmns(angles,delta)
    H=(U*splits)@U.conj().T
    rephase=np.diag([1,H[0,1]/abs(H[0,1]),1])
    hp=rephase@H@rephase.conj().T
    pair=hp[1,2]*hp[2,0]
    p,q=pair.real,(abs(hp[0,2])**2-abs(hp[1,2])**2)/2
    alpha=(atan2(q,p)+np.array([-1.,1.])*acos(pair.imag/(tan(theta)*np.hypot(p,q))))/2
    E=(0,1,2),(1,2,0)
    z=[]
    for a in alpha:
        g=rotation(a)@hp@rotation(a).T
        error=abs(np.prod(g[E])*np.exp(-1j*theta)-b/2)
        z.append((error,a,g))
    error,alpha,g=min(z,key=lambda x:x[0])
    assert error<3e-12
    g=g*SCALE**2+masses[0]**2*np.eye(3)
    edges=abs(g[E])
    Hpi=np.diag(np.diag(g).real)
    Hpi[0,1]=Hpi[1,0]=edges[0]
    Hpi[1,2]=Hpi[2,1]=edges[1]
    Hpi[0,2]=Hpi[2,0]=-edges[2]
    eig,vec=np.linalg.eigh(Hpi)
    aps=np.abs(vec[:,0])
    links=np.sqrt(edges[[2,0,1]]*aps[[2,0,1]]/aps)
    corners=edges/np.roll(links,-1)
    entries=np.r_[links,corners]
    M=make_matrix(entries,theta)
    a=alpha if g[0,1].real>0 else -alpha
    lam,V=np.linalg.eigh(M@M.conj().T)
    p=rotation(a).T@V
    fitted=np.array([abs(p[0,1])**2/(1-abs(p[0,2])**2),abs(p[0,2])**2,abs(p[1,2])**2/(1-abs(p[0,2])**2)])
    j0=(U[0,0]*U[1,1]*U[0,1].conj()*U[1,0].conj()).imag
    j=(p[0,0]*p[1,1]*p[0,1].conj()*p[1,0].conj()).imag
    # Equality of all moduli and signed J verifies physical PDG cosine and sine.
    mix_error=float(np.max(abs(abs(p)**2-abs(U)**2)))
    j_error=float(abs(j-j0))
    kernel_error=float(abs(np.prod(links)-np.prod(corners)))
    m_error=float(np.max(abs(lam-masses**2)))
    assert max(mix_error,j_error)<5e-8 and kernel_error<3e-13 and m_error<2e-12
    return dict(positive_texture_entries_meV=(1000*entries).tolist(),mixing_moduli_max_error=mix_error,
                J_CP=float(j),J_CP_error=j_error,mass_squared_max_error_eV2=m_error,ridge_det_abs_eV3=kernel_error,
                degrees_dense=phases(theta,b/2,np.array(lab),dense=True).tolist())


def factorization_checks(directory):
    out={}
    for tag in ('SKoff','SKyes'):
        path=directory/f'{tag}.xz'
        release=Release(path)
        direct={'T23':[],'DMA':[]}
        active=None
        with lzma.open(path,'rt') as raw:
            for line in raw:
                if line.startswith('#'):
                    active=direct.get(line[2:].split(' projection:',1)[0])
                elif line.strip() and active is not None:
                    active.append(line)
        direct={key:np.loadtxt(lines).T for key,lines in direct.items()}
        results=[]
        for key in ('T13/T23','T13/DMA','DMS/T23','DMS/DMA'):
            p=release.tables[key]
            x,y=key.split('/')
            # Use only public 2D grid knots with score <=4 and within matching
            # 1D support. Read 1D T23 and DMA by minimizing the released cube.
            u,v=np.meshgrid(*p.grid,indexing='ij')
            def one_d(label, query):
                if label in release.tables:
                    z=release.tables[label]
                    return np.interp(query,z.grid[0],z.values,left=np.nan,right=np.nan)
                x,y=direct[label]
                return np.interp(query,x,y,left=np.nan,right=np.nan)
            score=one_d(x,u)+one_d(y,v)
            delta=p.values-score
            pick=np.where((p.values<=4)&np.isfinite(delta),abs(delta),0.)
            ind=np.unravel_index(pick.argmax(),p.values.shape)
            results.append(dict(projection=key,coords=[float(u[ind]),float(v[ind])],cube_or_1d_sum=float(score[ind]),
                                released_2d=float(p.values[ind]),difference=float(delta[ind])))
        out[tag]=results
    return out


def unchanged_wave3_objective(executable):
    row=json.loads(WAVE3.read_text())['rows']['Z-H1-free']
    center=np.array(row['weights'])
    last=np.array(row['probes'][-3]['weights'])-center
    vectors={
        'short_forward':center+.10*last,
        'short_reverse':center-.20*last,
        'curvature_interior':center+np.array([0.,0.,-.000645,0.,0.,0.,1.5e-6]),
    }
    likelihood=sky.Likelihood()
    with tempfile.TemporaryDirectory(prefix='wave4-fixed-lab-class-') as scratch:
        def run(parameters):
            calibration=Calibration('Z-H1',parameters[6],7.41e-5,2.511e-3)
            return sky.run_class(executable,Path(scratch),likelihood,parameters,'closed',
                                 key=calibration,precise=True)[1]
        with ThreadPoolExecutor(3) as workers:
            rows=dict(zip(vectors,workers.map(run,vectors.values())))
    return dict(wave3_reference=row['chi2'],trials=rows,
                max_improvement=row['chi2']-min(v['chi2'] for v in rows.values()))

if __name__=='__main__':
    cli=argparse.ArgumentParser(description='Independent release factorization and positive texture checks.')
    arg=cli.add_mutually_exclusive_group(required=True)
    arg.add_argument('--release-dir',type=Path)
    arg.add_argument('--results',type=Path)
    arg.add_argument('--wave3-sky',type=Path)
    args=cli.parse_args()
    if args.release_dir:
        print(json.dumps(factorization_checks(args.release_dir),indent=2))
    elif args.wave3_sky:
        print(json.dumps(unchanged_wave3_objective(args.wave3_sky),indent=2))
    else:
        d=json.loads(args.results.read_text())
        out={key:verify(r['best']) for key,r in d['rows'].items() if key.split('|')[0]!='flat'}
        print(json.dumps(out,indent=2))
