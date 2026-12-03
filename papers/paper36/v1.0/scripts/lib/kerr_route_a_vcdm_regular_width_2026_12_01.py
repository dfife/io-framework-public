from scipy.constants import G, c, Stefan_Boltzmann
from scipy.integrate import quad
import numpy as np
from paper36_inputs import Scores

class DistanceModel:
    def __init__(self, source, H0, omega_b):
        self.source, self.H0, self.omega_b = source, H0, omega_b
        self.hubble_length = c*source.k.Mpc_km/H0
        self.radiation = source.C_r*(self.hubble_length/source.r_s_m)**2
        unit_density = 3*c*c*(100/source.k.Mpc_km)**2/(8*np.pi*G)
        omega_gamma = 4*Stefan_Boltzmann*2.7255**4/(c*unit_density)
        self.beta = 3*omega_b/(4*omega_gamma)

    def dc(self, z, order=64):
        nodes, width, weights = nodes_for(z, order)
        return width*((1/self.expansion(1/(1+nodes)))@weights)

    def dm(self, z, order=64):
        dc = self.dc(z, order)
        if self.curvature:
            return np.sin(np.sqrt(self.curvature)*dc)/np.sqrt(self.curvature)
        return dc

    def sound_horizon(self, redshift):
        def sound(s):
            if s == 0:
                return 1/np.sqrt(3*self.radiation)
            return 1/(s*s*self.expansion(s)*np.sqrt(3*(1+self.beta*s)))

        return quad(sound, 0., 1/(1+redshift), epsabs=2e-13, epsrel=3e-12)[0]

    def compressed(self):
        dc = quad(lambda s: 1/(s*s*self.expansion(s)), 1/(1+ZSTAR), 1.,
                  epsabs=3e-11, epsrel=3e-12)[0]
        dm = dc if not self.curvature else np.sin(dc*np.sqrt(self.curvature))/np.sqrt(self.curvature)
        rs = self.sound_horizon(ZSTAR)
        r_cmb, ell = np.sqrt(self.matter)*dm, np.pi*dm/rs
        return dict(theta100=100*rs/dm, R_CMB=r_cmb, ell_A=ell,
                    chi_CMB=np.sqrt(self.curvature)*dc, CMB=compressed(r_cmb, ell, self.omega_b))

from schwarzschild_q161_geometric_deficit_2026_11_30 import nodes_for

class Flat(DistanceModel):
    def __init__(self, source, H0, matter, omega_b):
        super().__init__(source, H0, omega_b)
        self.curvature, self.matter = 0., matter

    def expansion(self, s):
        return np.sqrt(self.matter/s**3+self.radiation/s**4+1-self.matter-self.radiation)
