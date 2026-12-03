from paper36_inputs import q161, pantheon, checked_bao

import numpy as np
from scipy.linalg import solve

def nodes_for(z_hd, order):
    nodes, weights = roots_legendre(order)
    widths = z_hd / 2
    return widths[:, None] * (1 + nodes), widths, weights

def bao_diagnostic(history, released):
    observed, covariance, nodes = released
    z = np.array([node['z'] for node in nodes])
    prediction = (np.sin(history.angle(z))*np.sqrt(history.q_bracket(1/(1+z)))
                  / history.x)
    # Exactly linear contrast in the delivered DM/rd and DH/rd estimates.
    # This is a pointwise conditional diagnostic, not a template rerun.
    contrast = np.zeros((len(nodes), len(observed)))
    for i, node in enumerate(nodes):
        contrast[i, node['x_index']] = 1.
        contrast[i, node['y_index']] = -prediction[i]
    residual = contrast@observed
    score = float(residual@solve(contrast@covariance@contrast.T, residual, assume_a='pos'))
    return dict(z=z.tolist(), observed_ratio=[n['x']/n['y'] for n in nodes],
                predicted_ratio=prediction.tolist(), contrast_score=score)
