"""Minimal Dirac portal, finite two-loop electroweak diagrams at fixed Higgs VEV.

Martin (hep-ph/0111209), equations 2.17-2.28, 4.4-4.5, 4.9, 4.14-4.15,
4.19. Landau gauge and MSbar. The compact phase is an external background.
All intermediate masses use GeV and the final potential uses eV**4.
"""

import mpmath as mp


VEV = "246.22"
HIGGS, W, Z = "125.25", "80.377", "91.1876"
CHARGED = (".00051099895", ".1056583755", "1.77686")


def loops(scale):
    q2 = mp.mpf(scale)**2
    def j(x):
        return x*(mp.log(x/q2)-1) if x else mp.mpf(0)

    def sunset(x,y,z):
        x,y,z=sorted((x,y,z))
        if not z:
            return mp.mpf(0)
        a = mp.log(z/q2)
        if not x:
            if not y:
                return z*(-a*a/2+2*a-mp.mpf("2.5")-mp.pi**2/6)
            b=mp.log(y/q2)
            if y==z:
                return z*(-a*a+4*a-5)
            return ((z-y)*(mp.polylog(2,y/z)-mp.log(z/y)*mp.log((z-y)/q2)
                            +a*a/2-mp.pi**2/6)-mp.mpf("2.5")*(y+z)
                    +2*z*a+2*y*b-z*a*b)
        b,c = mp.log(y/q2),mp.log(x/q2)
        discriminant=(z-x-y)**2-4*x*y
        r=mp.sqrt(discriminant)
        # Rationalized arguments for nearly massless neutrinos.
        arg1=2*x/(z+x-y+r)
        arg2=2*y/(z+y-x+r)
        xi=r*(2*mp.log(arg1)*mp.log(arg2)-mp.log(x/z)*mp.log(y/z)
              -2*mp.polylog(2,arg1)-2*mp.polylog(2,arg2)+mp.pi**2/3)
        return mp.re(((x-y-z)*b*a+(y-x-z)*c*a+(z-x-y)*c*b-xi)/2
                     +2*(x*c+y*b+z*a)-mp.mpf("2.5")*(x+y+z))

    def ffs(x,y,z):
        return j(x)*j(y)-j(z)*(j(x)+j(y))+(x+y-z)*sunset(x,y,z)

    def ffv(x,y,z):
        return (((x-y)**2-2*z*z+(x+y)*z)*sunset(x,y,z)
                -(x-y)**2*sunset(0,x,y)
                +(x-y-2*z)*j(x)*j(z)+(y-x-2*z)*j(y)*j(z))/z+(
                2*j(x)*j(y)+2*(-x-y+z/3)*j(z)-2*x*j(x)-2*y*j(y)
                +(x+y)**2-z*z)

    return sunset,ffs,ffv


def phase_terms(texture, flavor, theta, scale, singlet_mass, mixing, decoupled=False):
    v,h,w,z=map(mp.mpf,(VEV,HIGGS,W,Z))
    g,gz=2*w/v,2*z/v
    sunset,ffs,ffv=loops(scale)
    D = 0 if decoupled else singlet_mass*mixing
    # Passing through the universal portal changes the light masses by a
    # relative O(m_nu^2/d^2) at fixed texture. The full spectrum is used below.
    u1,u2,u3,y1,y2,y3 = [mp.mpf(str(value))*mp.sqrt(1+mixing**2)/mixing*mp.mpf("1e-9")
                          for value in texture]
    b=mp.matrix([[u1,y1,0],[0,u2,y2],[y3*mp.exp(1j*theta),0,u3]])
    spectrum, vectors=mp.eighe(b*b.H)
    lept=mp.matrix(flavor.tolist())
    lmass=[mp.mpf(m)**2 for m in CHARGED]
    photon_zero=mp.mpf(0)
    terms={key:mp.mpf(0) for key in ("W","G_charged","Z","h","G_neutral")}
    W2,Z2,H2=w*w,z*z,h*h

    def charged_sector(x,vector,frac):
        for i,y in enumerate(lmass):
            strength=abs(vector[i])**2*frac
            terms["W"] += g*g/2*strength*ffv(x,y,W2)
            # The two chiral pieces have opposite signs in the charged
            # Goldstone coupling. The mass-insertion term includes both.
            terms["G_charged"] += (2*(x+y)*ffs(x,y,photon_zero)
                              -8*x*y*sunset(x,y,photon_zero))*strength/(v*v)

    for i,C in enumerate(spectrum):
        total=singlet_mass**2+D**2+C
        heavy=(total+mp.sqrt(total**2-4*D*D*C))/2
        light=D*D*C/heavy
        active_light=(heavy-D*D)/(heavy-light)
        states=[(light,active_light),(heavy,1-active_light)]
        charged_vector=lept.H*vectors[:,i]
        for x,fraction in states:
            charged_sector(x,charged_vector,fraction)
            for y,other in states:
                weight=fraction*other
                terms["Z"] += gz*gz/8*weight*ffv(x,y,Z2)
                terms["h"] += weight*(y*ffs(x,y,H2)+2*x*y*sunset(x,y,H2))/(v*v)
                terms["G_neutral"] += weight*(y*ffs(x,y,0)-2*x*y*sunset(x,y,0))/(v*v)
    return terms


def finite_threshold(texture, charged_rotation, theta, decimal_places=82,
                     singlet_mass="1000", mixing=".01", scale="1000", decoupled=False):
    with mp.workdps(decimal_places):
        mass, eps = mp.mpf(singlet_mass), mp.mpf(mixing)
        # The exact planar orthogonality is important at a 50-decade
        # subtraction. Reconstruct it at working precision from the signed
        # nominal angle before evaluating the phase-dependent spectrum.
        alpha = mp.mpf(str(charged_rotation))
        ct,st=mp.cos(alpha),mp.sin(alpha)
        flavor=mp.matrix([[ct,-st,0],[st,ct,0],[0,0,1]])
        low=phase_terms(texture,flavor,mp.mpf(0),scale,mass,eps,decoupled)
        high=phase_terms(texture,flavor,mp.mpf(str(theta)),scale,mass,eps,decoupled)
        values={k:(high[k]-low[k])*mp.mpf("1e36")/(16*mp.pi**2)**2 for k in high}
        values["sum"]=sum(values.values())
        return {key:float(v) for key,v in values.items()}
