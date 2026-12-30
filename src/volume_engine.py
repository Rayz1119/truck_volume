# -*- coding: utf-8 -*-
"""Robust cargo-volume engine for dump trucks (pure numpy).

Why this module exists
----------------------
The original ``Analyser._volume`` builds the reference surface from the
*topmost* points found near both side walls.  A raised front board
(前挡板/前板) is the topmost structure of the whole truck, so it

* pulls the virtual "rim plane" upwards at the front,
* makes the OBB / yaw estimate rotate around a wrong principal axis,
* hides the cargo right behind it (geometric shadow of the ToF camera),
* and is itself deleted by ``height_diff > 0.2`` which leaves a hole that
  nearest-neighbour filling then fills with whatever is convenient.

This module replaces that geometry stage with a small, explicit model:

1. ``estimate_rim_plane``   - robust plane through the two side-wall rims
                              (RANSAC + trimmed least squares, plate safe).
2. ``detect_front_board``   - finds the raised board as a thin, steep,
                              full-width slab at one end of the box, using
                              the straightness of its top edge.
3. ``build_surface``        - 2.5D height field of the cargo, with flying
                              pixel rejection and wall exclusion.
4. ``inpaint_surface``      - visibility-aware filling of cells the ToF
                              camera could not see (plate shadow, specular
                              dropouts), along the longitudinal direction.
5. ``integrate_volume``     - empty volume above the cargo, loaded volume
                              (when the box height is known), coverage and
                              quality metrics.
6. ``aggregate``            - robust multi-frame fusion (weighted median +
                              MAD rejection instead of z-score mean).

All functions take/return plain numpy arrays so they can be unit-tested
without Open3D, ROS or a live sensor.  ``analyser2.py`` is the only caller
inside the application.
"""

import math
import warnings

import numpy

# ---------------------------------------------------------------------------
# Defaults.  Every value can be overridden from the [volume] section of the
# application config file (see storage.Config) or from the ``cfg`` argument.
# ---------------------------------------------------------------------------
DEFAULT_CFG = {
    # --- grid -----------------------------------------------------------
    'resolution': 0.08,          # m, 8 cm cells
    'wall_margin': 0.10,         # ignore this band inside the outer hull
    'height_range': (0.7, 3.0),  # same pre-filter as the legacy pipeline

    # --- rim plane ------------------------------------------------------
    'rim_band': 0.12,            # width of the side-wall sampling band (m)
    'rim_slice': 0.20,           # x slice used to extract one rim sample (m)
    'rim_inlier_tol': 0.045,     # RANSAC inlier threshold (m)
    'rim_max_slope': 0.10,       # reject planes steeper than this
    'rim_min_samples': 12,

    # --- front board ----------------------------------------------------
    'plate_end': 'front',        # front | back | auto
    'plate_min_rise': 0.10,      # point must be this far above the rim (m)
    'plate_min_height': 0.15,    # minimum detected board height (m)
    'plate_min_points': 25,
    'plate_zone': 1.10,          # search window from the box end (m)
    'plate_max_depth': 1.00,     # maximum slab thickness along x (m)
    'plate_min_width_frac': 0.50,# board must span this fraction of width
    'plate_leaning_max': 0.80,   # |n_z| above this => not a vertical board

    # --- surface / volume ----------------------------------------------
    'max_height_above_rim': 1.50,
    'despike_dist': 0.20,
    'max_gap_fill': 0.90,        # max distance a gap may be extrapolated (m)
    'max_depth': 2.20,           # clamp of a single cell's empty depth (m)
    'max_unobserved_ratio': 0.35,

    # --- truck priors ---------------------------------------------------
    'default_width': 2.30,
    'width_range': (1.60, 2.90),
    'default_box_height': 1.40,
    'box_height_range': (0.80, 2.20),
    # Site calibration (metres, in the same reference frame as the point
    # cloud height).  When set they make the measurement independent of the
    # (often invisible) side-wall rims - see docs/算法改进说明.md.
    'floor_height': None,
    'rim_height': None,
    'box_height': None,
    # Fixed measurement bay (same frame as the point cloud).  When set, the
    # truck is expected to stop at the same place every time, which removes
    # footprint jitter and background contamination.
    'roi_x': None,
    'roi_y': None,

    # --- output ---------------------------------------------------------
    # deficit : legacy sign, negative of the empty volume (what the old code
    #           emitted, kept as default for platform compatibility)
    # empty   : positive remaining (empty) volume
    # load    : positive loaded volume, requires a known/estimated box height
    'output_mode': 'deficit',
    'refine_yaw': True,
}

_OUTPUT_MODES = ('deficit', 'empty', 'load')


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def cfg_merge(cfg=None):
    out = dict(DEFAULT_CFG)
    if cfg:
        for key, val in cfg.items():
            if val is not None:
                out[key] = val
    return out


def _pct(arr, q):
    if len(arr) == 0:
        return 0.0
    return float(numpy.percentile(arr, q))


def _mad(arr):
    if len(arr) == 0:
        return 0.0
    med = numpy.median(arr)
    return float(numpy.median(numpy.abs(arr - med)))


def _finite_xyz(xyz):
    arr = numpy.asarray(xyz, dtype=numpy.float64)
    if arr.ndim != 2 or arr.shape[1] < 3:
        raise ValueError('xyz must be an (N, 3) array')
    return arr[numpy.isfinite(arr[:, :3]).all(axis=1)]


def _fit_plane_ls(x, y, z):
    """Least squares fit of z = a*x + b*y + c."""
    if len(x) < 3:
        return 0.0, 0.0, float(numpy.median(z)) if len(z) else 0.0
    A = numpy.column_stack((x, y, numpy.ones(len(x), dtype=numpy.float64)))
    try:
        sol, _, rank, _ = numpy.linalg.lstsq(A, z, rcond=None)
    except Exception:
        return 0.0, 0.0, float(numpy.median(z))
    if rank < 3:
        return 0.0, 0.0, float(numpy.median(z))
    return float(sol[0]), float(sol[1]), float(sol[2])


def _fit_plane_tls(points):
    """Total least squares plane (normal + offset) through points."""
    pts = numpy.asarray(points, dtype=numpy.float64)
    if len(pts) < 3:
        return None
    center = pts.mean(axis=0)
    u, s, vt = numpy.linalg.svd(pts - center, full_matrices=False)
    normal = vt[-1]
    norm = numpy.linalg.norm(normal)
    if norm < 1e-9:
        return None
    normal = normal / norm
    offset = -float(normal.dot(center))
    return normal, offset


def plane_z(plane, x, y):
    """z = a*x + b*y + c for arrays x, y."""
    a, b, c = plane
    return a * numpy.asarray(x, dtype=numpy.float64) + \
        b * numpy.asarray(y, dtype=numpy.float64) + c


def _weighted_median(values, weights):
    values = numpy.asarray(values, dtype=numpy.float64)
    weights = numpy.asarray(weights, dtype=numpy.float64)
    order = numpy.argsort(values)
    values = values[order]
    weights = weights[order]
    total = weights.sum()
    if total <= 0:
        return float(numpy.median(values))
    acc = numpy.cumsum(weights)
    idx = int(numpy.searchsorted(acc, total * 0.5))
    return float(values[min(idx, len(values) - 1)])


# ---------------------------------------------------------------------------
# 1. Rim plane
# ---------------------------------------------------------------------------
def estimate_rim_plane(xyz, box_width=0.0, cfg=None):
    """Estimate the plane through the top edges of both side walls.

    A dump truck's side-wall rims form two long, nearly horizontal lines.
    Taking a high percentile inside two narrow bands next to those lines
    gives candidate rim points.  A 3-point RANSAC (fit as a height field
    z = a*x + b*y + c) then ignores the front board, the cab and any cargo
    that pokes above the rim.

    Returns a dict with ``ok``, ``plane`` (a, b, c), ``y_lo``/``y_hi``,
    ``width`` and quality diagnostics.
    """
    cfg = cfg_merge(cfg)
    xyz = _finite_xyz(xyz)
    n = len(xyz)
    result = {
        'ok': False, 'plane': numpy.array([0.0, 0.0, 0.0]),
        'y_lo': -1.0, 'y_hi': 1.0, 'width': 2.0,
        'inlier_ratio': 0.0, 'method': 'none', 'quality': 0.0,
        'n_points': n, 'n_samples': 0, 'residual': 99.0,
    }
    if n < 120:
        return result

    x, y, z = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    y_lo = _pct(y, 2.0)
    y_hi = _pct(y, 98.0)
    width = y_hi - y_lo
    roi_y = cfg.get('roi_y', None)
    if roi_y is not None and len(roi_y) == 2:
        y_lo, y_hi = float(roi_y[0]), float(roi_y[1])
        width = y_hi - y_lo

    # Sanity: truck boxes are 1.6 .. 2.9 m wide.  If the point cloud is
    # wider (cab mirrors, adjacent objects) recenter on the robust width.
    w_min, w_max = cfg['width_range']
    if not (w_min <= width <= w_max):
        if box_width and box_width > 0:
            width = float(box_width)
        elif width > w_max:
            width = cfg['default_width']
            yc = float(numpy.median(y))
            y_lo, y_hi = yc - width / 2.0, yc + width / 2.0
        else:
            width = cfg['default_width']
            yc = float(numpy.median(y))
            y_lo, y_hi = yc - width / 2.0, yc + width / 2.0
    elif box_width and box_width > 0:
        yc = (y_lo + y_hi) / 2.0
        width = float(box_width)
        y_lo, y_hi = yc - width / 2.0, yc + width / 2.0

    band = min(cfg['rim_band'], width * 0.20)
    left = y <= (y_lo + band)
    right = y >= (y_hi - band)
    slice_w = max(cfg['rim_slice'], 0.12)
    x_min = float(numpy.percentile(x, 1.0))
    x_max = float(numpy.percentile(x, 99.0))
    if (x_max - x_min) < 1.0:
        return result

    edges = numpy.arange(x_min, x_max + slice_w, slice_w)
    samples = []
    for i in range(len(edges) - 1):
        lo, hi = edges[i], edges[i + 1]
        xm = (lo + hi) / 2.0
        for side_mask, y_ref in ((left, y_lo + band / 2.0),
                                 (right, y_hi - band / 2.0)):
            zs = z[side_mask & (x >= lo) & (x < hi)]
            if len(zs) < 4:
                continue
            z_top = _pct(zs, 88.0)
            if not (0.3 < z_top < 4.5):
                continue
            samples.append((xm, y_ref, z_top))
    result['n_samples'] = len(samples)
    prior = cfg.get('rim_height', None)
    if prior is not None:
        try:
            prior = float(prior)
        except (TypeError, ValueError):
            prior = None

    if len(samples) < cfg['rim_min_samples']:
        # With a calibrated rim height the (often invisible) rim is not
        # needed: fall back to a horizontal plane at the calibrated height.
        if prior is not None:
            plane = numpy.array([0.0, 0.0, float(prior)])
            result.update({
                'ok': True, 'plane': plane, 'y_lo': float(y_lo),
                'y_hi': float(y_hi), 'width': float(max(0.0, y_hi - y_lo)),
                'inlier_ratio': 0.0, 'method': 'prior', 'quality': 0.40,
                'residual': 0.0, 'rim_z_center': float(prior),
                'resid_std': 0.0, 'prior': prior,
            })
        return result

    s = numpy.asarray(samples, dtype=numpy.float64)
    sx, sy, sz = s[:, 0], s[:, 1], s[:, 2]

    # Calibrated prior: on many sites the side-wall rim itself is barely
    # visible (thin top edge, grazing incidence), while the height of the
    # rim is fixed by the sensor installation.  A prior makes the result
    # stable instead of letting the plane jump to the cargo surface.
    if prior is not None:
        near_prior = numpy.abs(sz - prior) <= 0.35
        if near_prior.sum() >= 4:
            sx, sy, sz = sx[near_prior], sy[near_prior], sz[near_prior]
        else:
            x_mid = float(numpy.median(x))
            y_mid = float(numpy.median(y))
            plane = numpy.array([0.0, 0.0, prior])
            result.update({
                'ok': True, 'plane': plane, 'y_lo': float(y_lo),
                'y_hi': float(y_hi), 'width': float(max(0.0, y_hi - y_lo)),
                'inlier_ratio': 0.0, 'method': 'prior', 'quality': 0.45,
                'residual': 0.0, 'rim_z_center': float(prior),
                'resid_std': 0.0, 'prior': prior,
                'n_samples': len(samples),
            })
            return result

    # Initial height: histogram mode of the candidate heights.  The two
    # side rims are by far the most repeated height; a raised board only
    # covers a short x range and cannot win the vote.
    lo, hi = _pct(sz, 5.0), _pct(sz, 95.0)
    if hi - lo < 0.05:
        z0 = float(numpy.median(sz))
    else:
        bins = max(8, int((hi - lo) / 0.05))
        hist, hedges = numpy.histogram(sz, bins=bins, range=(lo, hi))
        z0 = float((hedges[numpy.argmax(hist)] + hedges[numpy.argmax(hist) + 1]) / 2.0)
    if prior is not None:
        z0 = float(prior)

    near = numpy.abs(sz - z0) <= 0.60
    sx, sy, sz = sx[near], sy[near], sz[near]
    if len(sx) < cfg['rim_min_samples']:
        if prior is not None:
            plane = numpy.array([0.0, 0.0, float(prior)])
            result.update({
                'ok': True, 'plane': plane, 'y_lo': float(y_lo),
                'y_hi': float(y_hi), 'width': float(max(0.0, y_hi - y_lo)),
                'inlier_ratio': 0.0, 'method': 'prior', 'quality': 0.40,
                'residual': 0.0, 'rim_z_center': float(prior),
                'resid_std': 0.0, 'prior': prior,
                'n_samples': len(samples),
            })
            return result
        sx, sy, sz = s[:, 0], s[:, 1], s[:, 2]

    # 3-point RANSAC on the height-field plane.
    rng = numpy.random.RandomState(7)
    m = len(sx)
    best = None
    best_score = -1
    iters = 300 if m < 400 else 200
    for _ in range(iters):
        idx = rng.choice(m, 3, replace=False)
        px, py, pz = sx[idx], sy[idx], sz[idx]
        # exact plane through 3 points
        A = numpy.array([[px[0], py[0], 1.0],
                         [px[1], py[1], 1.0],
                         [px[2], py[2], 1.0]], dtype=numpy.float64)
        try:
            a, b, c = numpy.linalg.solve(A, pz)
        except numpy.linalg.LinAlgError:
            continue
        if abs(a) > cfg['rim_max_slope'] or abs(b) > cfg['rim_max_slope']:
            continue
        resid = numpy.abs(sz - (a * sx + b * sy + c))
        score = int(numpy.sum(resid < cfg['rim_inlier_tol']))
        if score > best_score:
            best_score = score
            best = (float(a), float(b), float(c))
            if score > 0.85 * m:
                break

    if best is None or best_score < max(8, int(0.10 * m)):
        # Fallback: horizontal plane at the robust rim height.
        a, b, c = 0.0, 0.0, float(numpy.median(sz))
        method = 'horizontal'
        inlier_ratio = 0.0
    else:
        a, b, c = best
        # Refine on inliers, then two MAD rejection rounds.
        for _ in range(2):
            resid = sz - (a * sx + b * sy + c)
            keep = numpy.abs(resid) < max(cfg['rim_inlier_tol'], 2.5 * _mad(resid))
            if keep.sum() < 6:
                break
            a, b, c = _fit_plane_ls(sx[keep], sy[keep], sz[keep])
        a = float(numpy.clip(a, -cfg['rim_max_slope'], cfg['rim_max_slope']))
        b = float(numpy.clip(b, -cfg['rim_max_slope'], cfg['rim_max_slope']))
        resid = sz - (a * sx + b * sy + c)
        inliers = numpy.abs(resid) < cfg['rim_inlier_tol']
        best_score = int(inliers.sum())
        inlier_ratio = float(best_score) / max(1, m)
        method = 'ransac'

    plane = numpy.array([a, b, c], dtype=numpy.float64)
    if prior is not None:
        # Keep the calibrated height, allow the fitted slopes.
        xc = float(numpy.median(x))
        yc = float(numpy.median(y))
        c = prior - (a * xc + b * yc)
        plane = numpy.array([a, b, c], dtype=numpy.float64)
    resid_all = z - plane_z(plane, x, y)
    # Robust residual scale of the candidate samples only.
    sample_resid = sz - plane_z(plane, sx, sy)
    residual = float(numpy.median(numpy.abs(sample_resid))) if len(sx) else 99.0

    quality = max(0.0, min(1.0, inlier_ratio / 0.75)) * \
        max(0.0, 1.0 - residual / 0.15)
    result.update({
        'ok': True, 'plane': plane, 'y_lo': float(y_lo), 'y_hi': float(y_hi),
        'width': float(max(0.0, y_hi - y_lo)),
        'inlier_ratio': inlier_ratio, 'method': method,
        'quality': float(quality), 'residual': residual,
        'rim_z_center': float(plane_z(plane, float(numpy.median(x)),
                                      float(numpy.median(y)))),
        'resid_std': float(numpy.std(resid_all)) if len(resid_all) else 0.0,
    })
    return result


# ---------------------------------------------------------------------------
# 2. Footprint and front board
# ---------------------------------------------------------------------------
def _footprint(x, y, rim, box_length, cfg):
    """Axis aligned box footprint in the already-aligned cloud.

    ``roi_x``/``roi_y`` are only a *filter* (background rejection), never the
    footprint: the truck does not always stop at exactly the same x, so the
    footprint is anchored at the tail (``x_tail - box_length``).  Using the
    ROI as the footprint shifts the box when the driver stops 0.5 m early or
    late and silently turns a full truck into a 75% truck.
    """
    x_tail = _pct(x, 99.7)
    if box_length and box_length > 2.0:
        x_front = x_tail - float(box_length)
    else:
        x_front = _pct(x, 0.3)
    length = x_tail - x_front
    if not (2.0 <= length <= 13.0):
        x_tail = _pct(x, 99.5)
        x_front = _pct(x, 0.5)
        length = x_tail - x_front
    if length <= 0.5:
        return None
    return {
        'x_front': float(x_front), 'x_tail': float(x_tail),
        'y_lo': float(rim['y_lo']), 'y_hi': float(rim['y_hi']),
        'length': float(length), 'width': float(rim['width']),
    }


def _plate_zone_bins(x, y, z, resid, footprint, end, cfg):
    """Candidate front-board points inside the search window of one end."""
    x0, x1 = footprint['x_front'], footprint['x_tail']
    y0, y1 = footprint['y_lo'], footprint['y_hi']
    width = max(0.5, y1 - y0)
    zone = cfg['plate_zone']
    if end == 'front':
        lo, hi = x0 - 0.50, x0 + zone
    else:
        lo, hi = x1 - zone, x1 + 0.50
    in_zone = (x >= lo) & (x <= hi) & (y >= y0 - 0.15) & (y <= y1 + 0.15)
    above = in_zone & (resid > cfg['plate_min_rise'])
    n = int(above.sum())
    if n < cfg['plate_min_points']:
        return None

    # Histogram along x.  A raised board is a narrow, full-width slab.
    bin_w = 0.05
    b_lo = float(min(lo, x[above].min()))
    b_hi = float(max(hi, x[above].max()))
    nb = max(1, int(math.ceil((b_hi - b_lo) / bin_w)))
    ix = numpy.clip(((x - b_lo) / bin_w).astype(numpy.int64), 0, nb - 1)
    slab = numpy.zeros(nb, dtype=bool)
    counts = numpy.zeros(nb, dtype=numpy.int64)
    for i in range(nb):
        mask = above & (ix == i)
        c = int(mask.sum())
        counts[i] = c
        if c < 8:
            continue
        yy = y[mask]
        span = _pct(yy, 95.0) - _pct(yy, 5.0)
        top = _pct(resid[mask], 90.0)
        if span >= cfg['plate_min_width_frac'] * width and \
                top >= cfg['plate_min_height'] * 0.8:
            slab[i] = True

    if not slab.any():
        return None

    # Keep the contiguous run with most points, close to the box end.
    runs = []
    start = None
    for i in range(nb):
        if slab[i] and start is None:
            start = i
        if start is not None and (not slab[i] or i == nb - 1):
            stop = i if (slab[i] and i == nb - 1) else i - 1
            runs.append((start, stop))
            start = None
    best = None
    for a, b in runs:
        run_w = (b - a + 1) * bin_w
        if run_w > cfg['plate_max_depth']:
            continue
        cnt = int(counts[a:b + 1].sum())
        xc = b_lo + (a + b + 1) * 0.5 * bin_w
        dist = abs(xc - (x0 if end == 'front' else x1))
        score = cnt - 80.0 * dist
        if best is None or score > best[0]:
            best = (score, a, b)
    if best is None:
        return None
    _, a, b = best
    px_lo = b_lo + a * bin_w
    px_hi = b_lo + (b + 1) * bin_w

    mask = above & (x >= px_lo - bin_w) & (x <= px_hi + bin_w)
    if int(mask.sum()) < cfg['plate_min_points']:
        return None
    yy = y[mask]
    span = _pct(yy, 98.0) - _pct(yy, 2.0)
    if span < cfg['plate_min_width_frac'] * width:
        return None
    height = _pct(resid[mask], 90.0)
    if height < cfg['plate_min_height']:
        return None

    # Top-edge straightness: a board's upper edge is a straight line in
    # x(y).  A heap is a surface and fails this test badly.
    rr = resid[mask]
    top_sel = rr >= 0.55 * max(rr.max(), 1e-6)
    if int(top_sel.sum()) >= 10:
        tx, ty = x[mask][top_sel], y[mask][top_sel]
        A = numpy.column_stack((ty, numpy.ones(len(ty))))
        try:
            coef, _, _, _ = numpy.linalg.lstsq(A, tx, rcond=None)
            edge_rms = float(numpy.sqrt(numpy.mean(
                (tx - (coef[0] * ty + coef[1])) ** 2)))
        except Exception:
            edge_rms = 99.0
        if edge_rms > 0.14:
            return None
    else:
        edge_rms = 99.0

    return {
        'mask': mask, 'x_lo': px_lo, 'x_hi': px_hi,
        'height': height, 'width_frac': span / width,
        'n_points': int(mask.sum()), 'edge_rms': edge_rms,
        'end': end,
    }


def detect_front_board(xyz, rim, footprint, cfg=None):
    """Detect the raised front board (前挡板) and return its point mask."""
    cfg = cfg_merge(cfg)
    out = {
        'detected': False, 'mask': numpy.zeros(len(xyz), dtype=bool),
        'height': 0.0, 'x_lo': 0.0, 'x_hi': 0.0, 'width_frac': 0.0,
        'n_points': 0, 'lean_deg': 0.0, 'edge_rms': 99.0, 'end': 'front',
    }
    if len(xyz) < 50:
        return out
    x, y, z = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    resid = z - plane_z(rim['plane'], x, y)

    ends = []
    if cfg['plate_end'] in ('front', 'auto'):
        ends.append('front')
    if cfg['plate_end'] in ('back', 'auto'):
        ends.append('back')
    candidates = []
    for end in ends:
        cand = _plate_zone_bins(x, y, z, resid, footprint, end, cfg)
        if cand:
            candidates.append(cand)
    if not candidates:
        return out
    # auto: prefer the taller, better supported slab
    cand = max(candidates, key=lambda c: c['height'] * c['width_frac'] *
               min(1.0, c['n_points'] / 200.0))

    mask = cand['mask']
    # Add the lower part of the board that is close to its fitted plane:
    # those points sit near the rim and would otherwise be mistaken for
    # cargo touching the front wall.
    plate_pts = xyz[mask]
    tls = _fit_plane_tls(plate_pts)
    if tls is not None:
        normal, offset = tls
        if abs(normal[2]) > cfg['plate_leaning_max']:
            return out
        dist = numpy.abs(xyz.dot(normal) + offset)
        band = (dist < 0.07) & (x >= cand['x_lo'] - 0.20) & \
            (x <= cand['x_hi'] + 0.20) & \
            (y >= footprint['y_lo'] - 0.10) & (y <= footprint['y_hi'] + 0.10) & \
            (z > rim['plane'][2] + 0.02)
        # Do not grow the mask into the cargo body (>0.35 m inside the box).
        depth_limit = 0.35
        if cand['end'] == 'front':
            band &= x <= footprint['x_front'] + depth_limit
        else:
            band &= x >= footprint['x_tail'] - depth_limit
        mask = mask | band
        lean = math.degrees(math.acos(min(1.0, abs(normal[2]))))
    else:
        lean = 90.0

    if int(mask.sum()) < cfg['plate_min_points']:
        return out
    out.update({
        'detected': True, 'mask': mask,
        'height': float(cand['height']),
        'x_lo': float(cand['x_lo']), 'x_hi': float(cand['x_hi']),
        'width_frac': float(cand['width_frac']),
        'n_points': int(mask.sum()),
        'lean_deg': float(lean), 'edge_rms': float(cand['edge_rms']),
        'end': cand['end'],
    })
    return out


# ---------------------------------------------------------------------------
# 3. Surface grid
# ---------------------------------------------------------------------------
def _shift_stack(arr, fill=numpy.nan):
    """Stack the 8 neighbours of every cell (3x3 without the centre)."""
    ny, nx = arr.shape
    stack = numpy.full((8, ny, nx), fill, dtype=numpy.float64)
    k = 0
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            if di == 0 and dj == 0:
                continue
            src_i = slice(max(0, -di), ny - max(0, di))
            dst_i = slice(max(0, di), ny - max(0, -di))
            src_j = slice(max(0, -dj), nx - max(0, dj))
            dst_j = slice(max(0, dj), nx - max(0, -dj))
            stack[k, dst_i, dst_j] = arr[src_i, src_j]
            k += 1
    return stack


def _nanmedian_stack(stack):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        return numpy.nanmedian(stack, axis=0)


def build_surface(xyz, rim, footprint, plate_mask, cfg=None):
    """Project cargo points into a 2.5D height field.

    Per cell the topmost return wins (a ToF camera measures the first
    surface).  Isolated high/low returns ("flying pixels" at depth
    discontinuities, multipath on the metal board) are removed by comparing
    a low-support cell with its 3x3 neighbourhood.
    """
    cfg = cfg_merge(cfg)
    res = float(cfg['resolution'])
    x0, x1 = footprint['x_front'], footprint['x_tail']
    y0, y1 = footprint['y_lo'], footprint['y_hi']
    nx = max(3, int(round((x1 - x0) / res)))
    ny = max(3, int(round((y1 - y0) / res)))
    nx, ny = max(nx, 3), max(ny, 3)

    out = {
        'ok': False, 'nx': nx, 'ny': ny, 'res': res,
        'x0': float(x0), 'y0': float(y0),
        'grid': numpy.full((ny, nx), numpy.nan),
        'count': numpy.zeros((ny, nx), dtype=numpy.int64),
        'observed': numpy.zeros((ny, nx), dtype=bool),
        'interior': numpy.zeros((ny, nx), dtype=bool),
        'plane': rim['plane'],
    }

    x, y, z = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    keep = (~plate_mask) & (x >= x0) & (x <= x1) & (y >= y0) & (y <= y1)
    # Keep the wall band out of the cargo surface.  It is still used for the
    # rim plane, just not integrated as cargo.
    mx = float(cfg['wall_margin'])
    margin_x = min(max(0.04, mx * 0.6), 0.12)
    keep &= (x >= x0 + margin_x) & (x <= x1 - margin_x)
    keep &= (y >= y0 + mx) & (y <= y1 - mx)
    if keep.sum() < 30:
        return out

    ix = numpy.clip(((x[keep] - x0) / res).astype(numpy.int64), 0, nx - 1)
    iy = numpy.clip(((y[keep] - y0) / res).astype(numpy.int64), 0, ny - 1)
    zz = z[keep]

    grid = numpy.full((ny, nx), -numpy.inf, dtype=numpy.float64)
    count = numpy.zeros((ny, nx), dtype=numpy.int64)
    numpy.maximum.at(grid, (iy, ix), zz)
    numpy.add.at(count, (iy, ix), 1)
    grid[~numpy.isfinite(grid)] = numpy.nan

    interior = numpy.zeros((ny, nx), dtype=bool)
    xs = x0 + (numpy.arange(nx) + 0.5) * res
    ys = y0 + (numpy.arange(ny) + 0.5) * res
    interior[:, :] = True
    interior &= (xs[None, :] >= x0 + margin_x) & (xs[None, :] <= x1 - margin_x)
    interior &= (ys[:, None] >= y0 + mx) & (ys[:, None] <= y1 - mx)

    # --- despike -------------------------------------------------------
    valid = numpy.isfinite(grid)
    nb_med = _nanmedian_stack(_shift_stack(grid))
    nb_cnt = numpy.sum(numpy.isfinite(_shift_stack(grid)), axis=0)
    high = valid & (nb_cnt >= 4) & (count <= 2) & \
        (grid - nb_med > cfg['despike_dist'])
    if high.any():
        grid[high] = nb_med[high]
    low = valid & (nb_cnt >= 4) & (count <= 2) & \
        (nb_med - grid > 0.45)
    if low.any():
        valid[low] = False

    # Anything far above the rim is not cargo (leftover board / cab).
    rim_max = float(numpy.nanmedian(plane_z(rim['plane'], xs[None, :], ys[:, None])))
    too_high = valid & (grid > rim_max + cfg['max_height_above_rim'])
    valid[too_high] = False

    grid[~valid] = numpy.nan
    observed = valid & interior
    out.update({
        'ok': int(observed.sum()) >= 20,
        'grid': grid, 'count': count, 'observed': observed,
        'interior': interior, 'rim_max': rim_max,
    })
    return out


# ---------------------------------------------------------------------------
# 4. Inpainting
# ---------------------------------------------------------------------------
def inpaint_surface(surf, cfg=None):
    """Fill cells the sensor did not see, along the driving direction.

    Dump-truck loads vary smoothly along y (cross-section) and more strongly
    along x (front-back).  Interpolating each row along x therefore follows
    the load profile, and also reconstructs the cargo hidden by the raised
    front board.  Extrapolation is capped by ``max_gap_fill`` and recorded.
    """
    cfg = cfg_merge(cfg)
    grid = surf['grid'].copy()
    observed = surf['observed'] & surf['interior']
    interior = surf['interior']
    ny, nx = grid.shape
    res = surf['res']
    max_cells = max(1, int(math.ceil(cfg['max_gap_fill'] / res)))
    source = numpy.zeros((ny, nx), dtype=numpy.int8)  # 0 empty, 1 obs, 2 fill
    source[observed] = 1

    # ---- row-wise (along x) ------------------------------------------
    for r in range(ny):
        cols = numpy.flatnonzero(observed[r])
        row = grid[r]
        if len(cols) >= 2:
            all_cols = numpy.arange(nx)
            filled = numpy.interp(all_cols, cols, row[cols])
            dist = numpy.min(numpy.abs(all_cols[:, None] - cols[None, :]), axis=1)
            take = (~observed[r]) & interior[r] & (dist <= max_cells)
            row[take] = filled[take]
            source[r, take] = 2
        elif len(cols) == 1:
            c0 = cols[0]
            all_cols = numpy.arange(nx)
            take = (~observed[r]) & interior[r] & \
                (numpy.abs(all_cols - c0) <= max_cells)
            row[take] = row[c0]
            source[r, take] = 2

    # ---- column-wise (along y) for rows still empty ------------------
    filled_now = source > 0
    for c in range(nx):
        rows = numpy.flatnonzero(filled_now[:, c] & interior[:, c])
        if len(rows) == 0:
            continue
        need = interior[:, c] & (~filled_now[:, c])
        if not need.any():
            continue
        all_rows = numpy.arange(ny)
        if len(rows) >= 2:
            vals = numpy.interp(all_rows, rows, grid[rows, c])
            dist = numpy.min(numpy.abs(all_rows[:, None] - rows[None, :]), axis=1)
            take = need & (dist <= max_cells)
            grid[take, c] = vals[take]
        else:
            r0 = rows[0]
            take = need & (numpy.abs(all_rows - r0) <= max_cells)
            grid[take, c] = grid[r0, c]
        source[take, c] = 2

    remaining = interior & (source == 0)
    if remaining.any():
        vals = grid[interior & (source > 0)]
        if len(vals):
            grid[remaining] = float(numpy.median(vals))
            source[remaining] = 2

    valid = interior & (source > 0) & numpy.isfinite(grid)
    n_interior = max(1, int((interior).sum()))
    out = dict(surf)
    out.update({
        'grid': grid, 'source': source, 'valid': valid,
        'filled_ratio': float(((source == 2) & interior).sum()) / n_interior,
        'observed_ratio': float(((source == 1) & interior).sum()) / n_interior,
        'unobserved_ratio': float(remaining.sum()) / n_interior,
    })
    return out


# ---------------------------------------------------------------------------
# 5. Volume integration
# ---------------------------------------------------------------------------
def integrate_volume(surf, floor_height=None, rim_height=None, box_height=0.0,
                     cfg=None):
    """Integrate empty / loaded volume over the box footprint.

    ``floor_height`` and ``rim_height`` are site-calibrated heights in the
    same frame as the point cloud.  When they are known the result no longer
    depends on seeing the thin side-wall rim, which is the dominant error
    source on real installations.
    """
    cfg = cfg_merge(cfg)
    res = surf['res']
    xs = surf['x0'] + (numpy.arange(surf['nx']) + 0.5) * res
    ys = surf['y0'] + (numpy.arange(surf['ny']) + 0.5) * res
    rim = plane_z(surf['plane'], xs[None, :], ys[:, None])
    grid = surf['grid']
    valid = surf['valid']
    interior = surf.get('interior')
    if interior is None:
        interior = valid

    max_depth = float(cfg['max_depth'])
    if box_height and box_height > 0:
        max_depth = min(max_depth, float(box_height) + 0.05)
    depth = numpy.clip(rim - grid, 0.0, max_depth)

    area = res * res
    n_valid = int(valid.sum())
    n_interior = int(interior.sum())
    empty = float(numpy.sum(depth[valid]) * area)
    mean_depth = float(numpy.mean(depth[valid])) if n_valid else 0.0
    max_d = float(numpy.max(depth[valid])) if n_valid else 0.0

    floor = None
    if floor_height is not None:
        try:
            floor = float(floor_height)
        except (TypeError, ValueError):
            floor = None
    if floor is None and rim_height is not None and box_height and box_height > 0:
        floor = float(rim_height) - float(box_height)
    if floor is None and box_height and box_height > 0 and n_valid:
        floor = float(numpy.median(rim[valid])) - float(box_height)

    capacity = None
    load = None
    if floor is not None and n_interior > 0:
        rim_ref = float(numpy.median(rim[interior]))
        box_h = max(0.0, rim_ref - floor)
        capacity = float(n_interior * area * box_h)
        # Material above the rim also counts; integrate (surface - floor)
        # directly so an over-filled load is not lost.
        max_load = box_h + float(cfg['max_height_above_rim'])
        h_above = numpy.clip(grid[valid] - floor, 0.0, max_load)
        load = float(numpy.sum(h_above) * area)
        if n_interior > n_valid and n_valid > 0:
            # Unreachable cells: keep the mean fill rather than shrinking
            # the result.
            load *= float(n_interior) / float(n_valid)

    return {
        'volume_empty': empty,
        'volume_load': load,
        'capacity': capacity,
        'volume_deficit': -empty,
        'floor_height': floor,
        'mean_empty_depth': mean_depth,
        'max_empty_depth': max_d,
        'n_valid_cells': n_valid,
        'n_interior_cells': n_interior,
        'valid_area': n_valid * area,
        'box_height_used': float(box_height) if box_height else 0.0,
    }


# ---------------------------------------------------------------------------
# 6. One frame
# ---------------------------------------------------------------------------
def analyse_frame(xyz, box_length=0.0, box_width=0.0, box_height=0.0,
                  intensity=None, cfg=None):
    """Full per-frame pipeline.  Returns a plain dict (JSON friendly)."""
    cfg = cfg_merge(cfg)
    out = {
        'ok': False, 'reason': '', 'volume_empty': 0.0, 'volume_deficit': 0.0,
        'volume_load': None, 'coverage': 0.0, 'filled_ratio': 0.0,
        'quality': 0.0, 'plate_detected': False, 'plate_height': 0.0,
        'plate_lean_deg': 0.0, 'box_width': 0.0, 'box_length': 0.0,
        'box_height': 0.0, 'n_points': 0, 'x_front': 0.0, 'x_tail': 0.0,
        'rim_z': 0.0, 'rim_quality': 0.0, 'volume': 0.0,
    }
    try:
        xyz = _finite_xyz(xyz)
    except ValueError as exc:
        out['reason'] = str(exc)
        return out
    out['n_points'] = int(len(xyz))
    roi_x = cfg.get('roi_x', None)
    roi_y = cfg.get('roi_y', None)
    if (roi_x is not None and len(roi_x) == 2) or (roi_y is not None and len(roi_y) == 2):
        keep = numpy.ones(len(xyz), dtype=bool)
        if roi_x is not None and len(roi_x) == 2:
            keep &= (xyz[:, 0] >= roi_x[0]) & (xyz[:, 0] <= roi_x[1])
        if roi_y is not None and len(roi_y) == 2:
            keep &= (xyz[:, 1] >= roi_y[0]) & (xyz[:, 1] <= roi_y[1])
        xyz = xyz[keep]
        out['n_points'] = int(len(xyz))
    if len(xyz) < 150:
        out['reason'] = 'too few points'
        return out

    rim = estimate_rim_plane(xyz, box_width=box_width, cfg=cfg)
    out['rim_quality'] = rim['quality']
    if not rim['ok']:
        out['reason'] = 'rim plane not found'
        return out
    out['rim_z'] = rim.get('rim_z_center', 0.0)

    x = xyz[:, 0]
    y = xyz[:, 1]
    fp = _footprint(x, y, rim, box_length, cfg)
    if fp is None:
        out['reason'] = 'footprint invalid'
        return out
    out.update({'x_front': fp['x_front'], 'x_tail': fp['x_tail'],
                'box_length': fp['length'], 'box_width': fp['width']})

    plate = detect_front_board(xyz, rim, fp, cfg=cfg)
    surf = build_surface(xyz, rim, fp, plate['mask'], cfg=cfg)
    if not surf['ok']:
        out['reason'] = 'surface grid empty'
        return out
    surf = inpaint_surface(surf, cfg=cfg)
    try:
        cols = numpy.where(surf['valid'].any(axis=0))[0]
        observed_length = float((cols[-1] - cols[0] + 1) * surf['res']) if len(cols) else 0.0
    except Exception:
        observed_length = 0.0

    # Box height prior: explicit argument > config > none.
    bh = float(box_height) if box_height and box_height > 0 else 0.0
    if not bh and cfg.get('box_height'):
        try:
            bh = float(cfg['box_height'])
        except (TypeError, ValueError):
            bh = 0.0
    lo, hi = cfg['box_height_range']
    if bh and not (lo <= bh <= hi):
        bh = 0.0
    vol = integrate_volume(surf, floor_height=cfg.get('floor_height'),
                           rim_height=cfg.get('rim_height'),
                           box_height=bh, cfg=cfg)

    coverage = surf['observed_ratio']
    quality = 0.55 * rim['quality'] + 0.45 * min(1.0, coverage / 0.75)
    if plate['detected']:
        quality *= 0.97
    if surf['unobserved_ratio'] > cfg['max_unobserved_ratio']:
        quality *= 0.6
    quality = float(max(0.0, min(1.0, quality)))

    out.update({
        'ok': True,
        'volume_empty': vol['volume_empty'],
        'volume_deficit': vol['volume_deficit'],
        'volume_load': vol['volume_load'],
        'capacity': vol['capacity'],
        'floor_height': vol['floor_height'],
        'coverage': float(coverage),
        'filled_ratio': float(surf['filled_ratio']),
        'unobserved_ratio': float(surf['unobserved_ratio']),
        'quality': quality,
        'plate_detected': bool(plate['detected']),
        'plate_height': float(plate['height']),
        'plate_lean_deg': float(plate['lean_deg']),
        'plate_x_lo': float(plate['x_lo']),
        'plate_x_hi': float(plate['x_hi']),
        'plate_mask': plate['mask'],
        'box_height': float(bh),
        'observed_length': observed_length,
        'mean_empty_depth': vol['mean_empty_depth'],
        'max_empty_depth': vol['max_empty_depth'],
        'n_valid_cells': vol['n_valid_cells'],
        'plane': rim['plane'],
        'footprint': fp,
        'surf': surf,
        'rim': rim,
    })
    mode = cfg['output_mode']
    if mode not in _OUTPUT_MODES:
        mode = 'deficit'
    if mode == 'deficit':
        out['volume'] = vol['volume_deficit']
    elif mode == 'empty':
        out['volume'] = vol['volume_empty']
    else:
        out['volume'] = vol['volume_load'] if vol['volume_load'] is not None \
            else vol['volume_deficit']
    return out


# ---------------------------------------------------------------------------
# 7. Multi-frame fusion
# ---------------------------------------------------------------------------
def aggregate(results, cfg=None):
    """Robust fusion of per-frame results.

    The old code used a z-score band and an unweighted mean.  With only a
    handful of frames and one bad frame (board up / partial view) that mean
    is not robust.  We use a quality weighted median, then a MAD gate and a
    weighted mean of the inliers.
    """
    cfg = cfg_merge(cfg)
    out = {
        'volume': 0.0, 'volume_empty': 0.0, 'volume_load': None,
        'capacity': None, 'floor_height': None,
        'n_frames': len(results), 'n_used': 0, 'std': 0.0, 'mad': 0.0,
        'coverage': 0.0, 'quality': 0.0, 'plate_frames': 0,
        'plate_height': 0.0, 'box_width': 0.0, 'box_length': 0.0,
        'box_height': 0.0, 'empty_depth': 0.0, 'observed_length': 0.0,
        'frames': results,
    }
    valid = [r for r in results if r.get('ok') and
             math.isfinite(float(r.get('volume', 0.0)))]
    if not valid:
        return out
    vals = numpy.array([float(r['volume']) for r in valid])
    weights = numpy.array([max(0.05, float(r.get('quality', 0.5))) for r in valid])
    med = _weighted_median(vals, weights)
    mad = _mad(vals)
    if mad > 1e-9:
        keep = numpy.abs(vals - med) <= 3.0 * mad
    else:
        keep = numpy.ones(len(vals), dtype=bool)
    if keep.sum() == 0:
        keep = numpy.ones(len(vals), dtype=bool)
    used = [r for r, k in zip(valid, keep) if k]
    w = weights[keep]
    v = vals[keep]
    mean = float(numpy.sum(v * w) / numpy.sum(w)) if w.sum() > 0 else float(numpy.mean(v))

    plate = [r for r in used if r.get('plate_detected')]
    loads = [r['volume_load'] for r in used if r.get('volume_load') is not None]
    caps = [r['capacity'] for r in used if r.get('capacity') is not None]
    floors = [r['floor_height'] for r in used if r.get('floor_height') is not None]
    depths = [r['mean_empty_depth'] for r in used
              if r.get('mean_empty_depth') is not None]
    obs_lens = [r.get('observed_length', 0.0) for r in used]
    out.update({
        'volume': mean,
        'volume_empty': float(numpy.mean([r['volume_empty'] for r in used])),
        'volume_load': float(numpy.mean(loads)) if loads else None,
        'capacity': float(numpy.mean(caps)) if caps else None,
        'floor_height': float(numpy.mean(floors)) if floors else None,
        'n_used': len(used),
        'std': float(numpy.std(v)) if len(v) > 1 else 0.0,
        'mad': float(mad),
        'coverage': float(numpy.mean([r.get('coverage', 0.0) for r in used])),
        'quality': float(numpy.mean([r.get('quality', 0.0) for r in used])),
        'plate_frames': len(plate),
        'plate_height': float(numpy.mean([r.get('plate_height', 0.0) for r in plate])) if plate else 0.0,
        'box_width': float(numpy.mean([r.get('box_width', 0.0) for r in used])),
        'box_length': float(numpy.mean([r.get('box_length', 0.0) for r in used])),
        'box_height': float(numpy.mean([r.get('box_height', 0.0) for r in used])),
        'empty_depth': float(numpy.mean(depths)) if depths else 0.0,
        'observed_length': float(numpy.mean(obs_lens)) if obs_lens else 0.0,
    })
    return out


# ---------------------------------------------------------------------------
# 8. Yaw refinement
# ---------------------------------------------------------------------------
def estimate_yaw_correction(xyz, cfg=None):
    """Refine residual yaw from the two side-wall lines.

    OBB based alignment (``pcd_process.align_from_z``) is sensitive to the
    raised board and to a heaped load.  The side walls, however, are long
    straight lines parallel to the driving direction, so their PCA
    direction gives a much cleaner yaw.

    Returns (R, center, angle_rad) or (None, None, 0.0).
    """
    cfg = cfg_merge(cfg)
    xyz = _finite_xyz(xyz)
    if len(xyz) < 200:
        return None, None, 0.0
    x, y, z = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    y_lo, y_hi = _pct(y, 5.0), _pct(y, 95.0)
    band = min(0.15, max(0.06, (y_hi - y_lo) * 0.06))
    masks = [y <= y_lo + band, y >= y_hi - band]

    dirs, weights = [], []
    for mask in masks:
        if int(mask.sum()) < 80:
            continue
        pts = xyz[mask, :2]
        # A side wall must be long; a small cluster (board edge) is ignored.
        if (pts[:, 0].max() - pts[:, 0].min()) < 1.5:
            continue
        pts = pts - pts.mean(axis=0)
        try:
            _, sv, vt = numpy.linalg.svd(pts, full_matrices=False)
        except numpy.linalg.LinAlgError:
            continue
        d = vt[0]
        if d[0] < 0:
            d = -d
        dirs.append(d)
        weights.append(float(sv[0]))
    if not dirs:
        return None, None, 0.0
    w = numpy.asarray(weights, dtype=numpy.float64)
    w /= w.sum()
    avg = numpy.zeros(2, dtype=numpy.float64)
    for wi, di in zip(w, dirs):
        avg += wi * di
    norm = numpy.linalg.norm(avg)
    if norm < 1e-9:
        return None, None, 0.0
    avg /= norm
    angle = float(math.atan2(avg[1], avg[0]))
    if abs(angle) < math.radians(0.2) or abs(angle) > math.radians(6.0):
        return None, None, 0.0
    c, s = math.cos(-angle), math.sin(-angle)
    R = numpy.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
    center = xyz.mean(axis=0)
    return R, center, angle


# ---------------------------------------------------------------------------
# 9. Diagnostics
# ---------------------------------------------------------------------------
def format_diag(res):
    if not res.get('ok'):
        return 'engine[fail:%s]' % res.get('reason', '?')
    return ('engine[vol:%.3f empty:%.3f load:%s cov:%.2f fill:%.2f q:%.2f '
            'plate:%s h:%.2f yawless]' % (
                res.get('volume', 0.0), res.get('volume_empty', 0.0),
                ('%.3f' % res['volume_load']) if res.get('volume_load') is not None else 'na',
                res.get('coverage', 0.0), res.get('filled_ratio', 0.0),
                res.get('quality', 0.0),
                'Y' if res.get('plate_detected') else 'N',
                res.get('plate_height', 0.0)))
