"""Daily lumped rainfall-runoff models plus a stage rating, compiled with numba.

GR4J (Perrin et al. 2003) and GR6J (Pushpalatha et al. 2011) are INRAE's standard
lumped conceptual models. GR6J adds an exponential store for long, slow recessions,
which is what groundwater-fed chalk streams do. Both turn rain and evaporation (mm/day)
into an outflow index Q (mm/day). We have no flow data for Steventon, only stage, so
Q is mapped to stage with a power-law rating fitted alongside the model:

    stage = h0 + a * Q ** b
"""
import numpy as np
from numba import njit


@njit(cache=True)
def _uh(x4):
    n1 = int(np.ceil(x4))
    n2 = int(np.ceil(2 * x4))
    s1 = np.zeros(n1 + 1)
    s2 = np.zeros(n2 + 1)
    for t in range(n1 + 1):
        s1[t] = 1.0 if t >= x4 else (t / x4) ** 2.5
    for t in range(n2 + 1):
        if t <= x4:
            s2[t] = 0.5 * (t / x4) ** 2.5
        elif t < 2 * x4:
            s2[t] = 1 - 0.5 * (2 - t / x4) ** 2.5
        else:
            s2[t] = 1.0
    return np.diff(s1), np.diff(s2)


@njit(cache=True)
def _production(P, E, S, X1):
    if P >= E:
        pn = P - E
        en = 0.0
        tw = np.tanh(min(pn / X1, 13.0))
        ps = X1 * (1 - (S / X1) ** 2) * tw / (1 + S / X1 * tw)
        es = 0.0
    else:
        pn = 0.0
        en = E - P
        tw = np.tanh(min(en / X1, 13.0))
        es = S * (2 - S / X1) * tw / (1 + (1 - S / X1) * tw)
        ps = 0.0
    S = S - es + ps
    perc = S * (1 - (1 + (4.0 / 9.0 * S / X1) ** 4) ** -0.25)
    S = S - perc
    return S, perc + (pn - ps)


@njit(cache=True)
def gr6j(P, E, X1, X2, X3, X4, X5, X6, S0, R0, A0):
    """Returns Q (mm/day) and the final states. X6 <= 0 turns it into GR4J-like (no exp store)."""
    n = P.shape[0]
    uh1, uh2 = _uh(X4)
    b1 = np.zeros(uh1.shape[0])
    b2 = np.zeros(uh2.shape[0])
    S, R, A = S0, R0, A0
    Q = np.empty(n)
    QR = np.empty(n)      # routing store outflow  (moderate)
    QE = np.empty(n)      # exponential store outflow (slow, groundwater-like)
    QD = np.empty(n)      # direct branch (fast)
    use_exp = X6 > 0
    for t in range(n):
        S, pr = _production(P[t], E[t], S, X1)
        for k in range(b1.shape[0] - 1):
            b1[k] = b1[k + 1] + uh1[k] * pr * 0.9
        b1[-1] = uh1[-1] * pr * 0.9
        for k in range(b2.shape[0] - 1):
            b2[k] = b2[k + 1] + uh2[k] * pr * 0.1
        b2[-1] = uh2[-1] * pr * 0.1
        q9 = b1[0]
        q1 = b2[0]
        F = X2 * (R / X3 - X5)
        if use_exp:
            R = max(0.0, R + 0.6 * q9 + F)
        else:
            R = max(0.0, R + q9 + F)
        qr = R * (1 - (1 + (R / X3) ** 4) ** -0.25)
        R -= qr
        qe = 0.0
        if use_exp:
            A = A + 0.4 * q9 + F
            ar = A / X6
            if ar > 33:
                qe = A + X6 / np.exp(ar)
            elif ar < -33:
                qe = X6 * np.exp(ar)
            else:
                qe = X6 * np.log(np.exp(ar) + 1)
            A -= qe
        qd = max(0.0, q1 + F)
        Q[t] = qr + qe + qd
        QR[t] = qr
        QE[t] = qe
        QD[t] = qd
    return Q, QR, QE, QD, S, R, A


def stage(Q, h0, a, b):
    return h0 + a * np.power(np.maximum(Q, 1e-6), b)


def inv_stage(h, h0, a, b):
    return np.power(np.maximum(h - h0, 1e-6) / a, 1.0 / b)


def storm_peak(hs, h0, P, Pprev, c0, c1, w, d):
    """Extra rise of the daily *maximum* above the daily-step stage.

    The brook peaks ~9 h after rain and is back down within a day, which a daily
    model smears out. Storm analysis showed the rise per mm grows with how high the
    brook already is (saturated valley floor), so the peak scales with wetness."""
    pq = np.maximum(P + w * Pprev, 0.0)
    return (c0 + c1 * np.maximum(hs - h0, 0.0)) * np.power(pq, d)


# parameter vector layout and bounds ---------------------------------------------------
NAMES = ["X1", "X2", "X3", "X4", "X5", "X6", "h0", "a", "b", "c0", "c1", "w", "d"]
_GR6 = [(50, 1500), (-5, 3), (5, 500), (0.5, 4), (-1, 1), (0.5, 80), (0.2, 0.6), (0.01, 2), (0.05, 1.5)]
BOUNDS = {
    "gr4j": [(50, 1500), (-5, 3), (5, 500), (0.5, 4), (0, 0), (0, 0), (0.2, 0.6), (0.01, 2), (0.05, 1.5),
             (0, 0), (0, 0), (0, 0), (1, 1)],
    "gr6j": _GR6 + [(0, 0), (0, 0), (0, 0), (1, 1)],
    "gr6j_peak": _GR6 + [(0, 0.05), (0, 0.3), (0, 1), (0.3, 1.5)],
}


def run(params, P, E, states=None, P_before=0.0):
    """Daily max stage. P_before = rain on the day before P[0] (for the storm-peak term)."""
    X1, X2, X3, X4, X5, X6, h0, a, b, c0, c1, w, d = params
    if states is None:
        states = (0.5 * X1, 0.4 * X3, 0.0)
    Q, QR, QE, QD, S, R, A = gr6j(P, E, X1, X2, X3, X4, X5, X6, *states)
    hs = stage(Q, h0, a, b)
    Pprev = np.concatenate([[P_before], P[:-1]])
    h = hs + storm_peak(hs, h0, P, Pprev, c0, c1, w, d)
    return h, Q, (S, R, A), (QR, QE, QD)
