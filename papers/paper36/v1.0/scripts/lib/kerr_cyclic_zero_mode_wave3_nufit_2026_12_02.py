"""Compare fixed Wave 2 PDG witnesses with the NuFIT 5.3 NO public grids."""
import argparse
import hashlib
import itertools
import json
import lzma
from pathlib import Path

import numpy as np
from scipy.interpolate import RegularGridInterpolator
from scipy.optimize import brentq

from kerr_cyclic_keyhole_2026_12_01 import SPLITS


NO_SK = np.array([[.296, .307, .319], [.02145, .02203, .02259], [.549, .572, .590]])
WITH_SK = np.array([[.296, .307, .319], [.02167, .02224, .02280], [.438, .454, .473]])
LABELS = ('DCP', 'T23/DCP', 'T23/DMA/DCP')


def read_nufit(path):
    rows = {key: [] for key in LABELS}
    with lzma.open(path, 'rt') as source:
        for line in source:
            if line.startswith('#'):
                key = line[2:].split(' projection:', 1)[0]
                table = rows.get(key)
            elif line.strip() and table is not None:
                table.append(line)
    columns = {key: np.loadtxt(lines) for key, lines in rows.items()}
    return {key: grid(value) for key, value in columns.items()}


def grid(rows):
    axes = [np.unique(rows[:, j]) for j in range(rows.shape[1] - 1)]
    values = np.empty(tuple(map(len, axes)))
    indices = tuple(np.searchsorted(a, rows[:, j]) for j, a in enumerate(axes))
    values[indices] = rows[:, -1]
    assert np.prod(values.shape) == len(rows)
    return RegularGridInterpolator(axes, values)


def periodic(profile, degree, *coordinates):
    phase = (np.asarray(degree) + 180.) % 360. - 180.
    values = np.broadcast_arrays(*coordinates, phase)
    return profile(np.stack(values, axis=-1))


def orientation(delta, theta, sin2):
    sin2 = np.asarray(sin2)
    s12, s13, s23 = np.sqrt(sin2)
    c12, c13, c23 = np.sqrt(1. - sin2)
    e = np.exp(1j * np.asarray(delta))
    u = np.empty(e.shape + (3, 3), dtype=complex)
    u[..., 0, 0] = c12*c13
    u[..., 0, 1] = s12*c13
    u[..., 0, 2] = s13*e.conj()
    u[..., 1, 0] = -s12*c23-c12*s23*s13*e
    u[..., 1, 1] = c12*c23-s12*s23*s13*e
    u[..., 1, 2] = s23*c13
    u[..., 2, 0] = s12*s23-c12*c23*s13*e
    u[..., 2, 1] = -c12*s23-s12*c23*s13*e
    u[..., 2, 2] = c23*c13
    h = (u*SPLITS) @ u.conj().swapaxes(-1, -2)
    # Same charged-lepton rephasing and pair orientation as Wave 2.
    h01 = abs(h[..., 0, 1])
    pair = h[..., 1, 2]*h[..., 2, 0]*h[..., 0, 1]/h01
    p = pair.real
    q = (abs(h[..., 0, 2])**2-abs(h[..., 1, 2])**2)/2
    argument = pair.imag/(np.tan(theta)*np.hypot(p, q))
    with np.errstate(invalid='ignore'):
        twice_angle = np.arctan2(q, p)[..., None] + np.arccos(argument)[..., None]*[-1., 1.]
    rotated = h01[..., None]*np.cos(twice_angle)
    rotated += (h[..., 0, 0]-h[..., 1, 1]).real[..., None]*np.sin(twice_angle)/2
    return rotated*pair.imag[..., None]/np.sin(theta)


def phases(theta, target, angles, samples=4097):
    line = np.linspace(0., 2*np.pi, samples)
    values = orientation(line, theta, angles)-target
    result = []
    for k in range(2):
        for j in np.flatnonzero(values[:-1, k]*values[1:, k] < 0):
            x = brentq(lambda d: orientation(d, theta, angles)[k]-target,
                       line[j], line[j+1], xtol=3.e-15)
            result.append(x*180/np.pi)
    return np.array(sorted(result))


def box_sensitivity(theta, target, box, profiles, count):
    points = [np.r_[np.linspace(a,b,count)[:-1],np.linspace(b,c,count)] for a,b,c in box]
    samples = list(itertools.product(*points))
    results = [phases(theta, target, v) for v in samples]
    counts, occurrences = np.unique([len(v) for v in results], return_counts=True)
    shape = {int(n):int(m) for n,m in zip(counts, occurrences)}
    eight = np.array([v for v in results if len(v) == 8])
    if not len(eight):
        return dict(branch_counts=shape)
    s23 = np.array([v[2] for v,r in zip(samples,results) if len(r)==8])[:,None]
    def ranges(values):
        return np.stack([values.min(axis=0),values.max(axis=0)],axis=-1).tolist()
    return dict(branch_counts=shape,
                degrees=ranges(eight),
                score_ranges={label:ranges(periodic(p['DCP'],eight))
                              for label,p in profiles.items()},
                constrained_score_ranges={label:ranges(periodic(p['T23/DMA/DCP'],eight,s23,2.511))
                                          for label,p in profiles.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('previous',type=Path)
    parser.add_argument('SKoff',type=Path)
    parser.add_argument('SKyes',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    profiles = {label:read_nufit(getattr(args,label)) for label in ['SKoff','SKyes']}
    previous = json.loads(args.previous.read_text())['wave2']
    out = {'source':{label:{'sha256':hashlib.sha256(getattr(args,label).read_bytes()).hexdigest(),
                            'phase_grid_deg':p['DCP'].grid[0].tolist(),
                            'profile_delta_chi2':p['DCP'].values.tolist(),
                            'minimum_grid_phase_deg':float(p['DCP'].grid[0][np.argmin(p['DCP'].values)]%360),
                            'minimum_grid_score':float(p['DCP'].values.min())}
                     for label,p in profiles.items()}}
    for label in ['H1-small','NY-small']:
        row=previous[label]
        theta=row['theta0']
        scale=(2.511e-3/SPLITS[-1])**.5
        target=row['determinant_amplitude_eV6']/(2*scale**6)
        old=np.array([b['delta_CP_deg'] for b in row['CP_branches']])
        new=phases(theta,target,NO_SK[:,1],8193)
        assert np.max(abs(new-old))<1e-5, (new,old)
        frozen={}
        for lab,p in profiles.items():
            frozen[lab]={key:periodic(p[key],old,*fixed).tolist() for key,fixed in
                         [('DCP',()),('T23/DCP',(.572,)),('T23/DMA/DCP',(.572,2.511))]}
        out[label]=dict(degrees=old.tolist(),frozen=frozen,
                        no_SK_angles=box_sensitivity(theta,target,NO_SK,profiles,4),
                        with_SK_angles=box_sensitivity(theta,target,WITH_SK,profiles,4))
    args.output.write_text(json.dumps(out,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
