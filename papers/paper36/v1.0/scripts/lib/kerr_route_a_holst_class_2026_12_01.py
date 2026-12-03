from pathlib import Path
import re
import numpy as np
from scipy.constants import c
from scipy.integrate import simpson
from paper36_inputs import LITE
T_CMB=2.7255
CONVERSION=(T_CMB*1e6)**2
GROWTH=(0.,.07,.38,.51,.61,1.,1.5)
STEP=.004

def growth_grid():
    grid=[]
    for z in GROWTH:
        n=-np.log1p(z)
        shifts=(0.,-STEP,-2*STEP) if z==0 else (0.,-STEP,STEP)
        grid.append([np.expm1(-(n+s)) for s in shifts])
    return np.array(grid)

def parse_growth(root):
    grid=growth_grid()
    z_values=np.unique(grid)
    table={}
    for i,z in enumerate(z_values,1):
        path=Path(str(root)+f'00_z{i}_pk.dat')
        with path.open() as stream:
            redshift=float(stream.readline().split('z=')[-1])
        assert abs(redshift-z)<5.1e-6
        k,p=np.loadtxt(path,unpack=True)
        x=8*k
        window=3*(np.sin(x)-x*np.cos(x))/x**3
        table[z]=np.sqrt(simpson(k**3*p*window**2/(2*np.pi*np.pi),x=np.log(k)))
    growth=[]
    for z,three in zip(GROWTH,grid):
        own, minus, other = (table[i] for i in three)
        derivative=(3*own-4*minus+other)/(2*STEP) if z==0 else (other-minus)/(2*STEP)
        growth.append(dict(z=z,sigma8=own,fsigma8=derivative))
    return growth
