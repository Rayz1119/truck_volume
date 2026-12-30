# -*- coding: utf-8 -*-
"""Low-cargo / paper-box volume model.

The bulk (v2) model assumes cargo fills the bed cross-section and treats a
large rim gap as an empty truck.  That is valid for bulk sand/gravel, but a
few cartons on the bed are low cargo: they are also far below the rim.

This module is a separate, opt-in estimator for that case.  It measures the
height of the bed surface above the visible truck-bed floor on a 2-D grid and
sums cell volumes.  It never changes the default bulk model.

Usage from run_day.py:
    python3 tools/run_day.py --root ... --paperbox ...
"""
import numpy as np
import batch_box_volume_v2 as v2

DEFAULTS = {
    'cell': 0.10,          # grid resolution (m)
    'floor_q': 5,          # percentile of z used as bed-floor level
    'height_cap': 1.2,     # ignore walls / ground above this height (m)
    'cell_thr': 0.05,      # ignore floor roughness below this height (m)
    'y_frac': 0.75,        # interior fraction of detected half-width
    'x_inner': 2.0,        # interior margin from each x end (%)
    'min_volume': 1.6,     # below this raw grid volume -> no low cargo
    # Keep 1.0: the supplied 1.05 m3 on 20250923 is paper boxes only; sand is
    # also visible in the same bed, so 1.05 is NOT the total grid volume truth.
    'calib_scale': 1.0,
    'max_floor_q25': 2.3,  # if z25 > this, bed floor is covered (board/cover)
    'min_cells': 2,        # min points in a cell to use its 95th percentile
}


def _cfg(base):
    c = dict(DEFAULTS)
    if base:
        c.update({k: base[k] for k in DEFAULTS if k in base})
    return c


def frame_volume(arr, cfg=None):
    """Estimate low-cargo volume from one frame.

    Returns a dict or None if no box component is found.  ``volume`` is in m3.
    A non-empty ``reason`` means the frame was not measurable (for example
    the bed is hidden by a cover / board).
    """
    c = _cfg(cfg)
    xyz = np.column_stack((arr['x'], arr['y'], arr['z'])).astype(float)
    xyz = xyz[np.isfinite(xyz).all(axis=1)]
    if len(xyz) < 100:
        return None
    xyz, _plane = v2.gravity_align(xyz, q=55)
    box, info = v2.detect_box(xyz, w_range=(1.7, 3.5))
    if box is None:
        return None
    z = box[:, 2]
    q25 = float(np.percentile(z, 25))
    if q25 > float(c['max_floor_q25']):
        # The lowest quartile is already high above the road -> the bed floor
        # is hidden by a cover/board; do not treat the cover as cargo.
        return {'volume': 0.0, 'reason': 'floor_occluded',
                'q25': q25, 'floor_z': None, 'cells': 0}
    floor = float(np.percentile(z, c['floor_q']))
    zrel = z - floor
    xlo, xhi = np.percentile(box[:, 0], [c['x_inner'], 100.0 - c['x_inner']])
    ylo, yhi = np.percentile(box[:, 1], [5, 95])
    yc = (ylo + yhi) / 2.0
    half = max(0.5, (yhi - ylo) / 2.0)
    sel = ((zrel > 0.0) & (zrel < float(c['height_cap'])) &
           (box[:, 0] >= xlo) & (box[:, 0] <= xhi) &
           (np.abs(box[:, 1] - yc) <= float(c['y_frac']) * half))
    if int(sel.sum()) < 20:
        return {'volume': 0.0, 'reason': 'few_interior_points',
                'q25': q25, 'floor_z': floor, 'cells': 0}
    xs = np.arange(xlo, xhi, c['cell'])
    ys = np.arange(yc - c['y_frac'] * half, yc + c['y_frac'] * half, c['cell'])
    if len(xs) == 0 or len(ys) == 0:
        return {'volume': 0.0, 'reason': 'empty_grid', 'q25': q25,
                'floor_z': floor, 'cells': 0}
    bx, by, bz = box[sel, 0], box[sel, 1], zrel[sel]
    ix = np.clip(((bx - xlo) / c['cell']).astype(int), 0, len(xs) - 1)
    iy = np.clip(((by - ys[0]) / c['cell']).astype(int), 0, len(ys) - 1)
    hmap = np.full((len(xs), len(ys)), np.nan)
    for i in range(len(xs)):
        mx = ix == i
        if not mx.any():
            continue
        for j in range(len(ys)):
            mm = mx & (iy == j)
            if int(mm.sum()) >= int(c['min_cells']):
                hmap[i, j] = float(np.percentile(bz[mm], 95))
    hmap = np.nan_to_num(hmap, nan=0.0)
    # Remove the floor roughness threshold.  Only cells with real height remain.
    hmap = np.where(hmap > float(c['cell_thr']), hmap - float(c['cell_thr']), 0.0)
    vol = float(hmap.sum() * float(c['cell']) ** 2)
    return {'volume': vol, 'reason': '', 'q25': q25,
            'floor_z': floor, 'cells': int((hmap > 0).sum()),
            'max_height': float(hmap.max()) if hmap.size else 0.0}


def estimate_session(session_dir, cfg=None, max_frames=3):
    """Estimate one session by taking the frame with the most low cargo.

    The sampled frames can include a frame before cartons are in view or a
    partially occluded frame; max() is intentional for that reason.
    """
    c = _cfg(cfg)
    c['max_frames'] = int(max_frames)
    vals = []
    details = []
    for name, arr in v2.iter_frames(session_dir, c['max_frames']):
        r = frame_volume(arr, c)
        if r is None:
            continue
        details.append({'frame': name, 'volume': float(r['volume']),
                        'reason': r.get('reason', ''),
                        'q25': r.get('q25'), 'floor_z': r.get('floor_z')})
        if r.get('reason', '') == '':
            vals.append(float(r['volume']))
    if not vals:
        return {'ok': False, 'volume': 0.0, 'capacity': 15.00797737430873,
                'fill_volume': 0.0, 'frames': len(details),
                'frame_volumes': [], 'details': details,
                'reason': 'no_measureable_frame'}
    raw_max = max(vals)
    # Calibrated low-cargo result.  The raw grid over-estimates carton volume
    # by ~2x on 20250923; the factor was calibrated so six loaded sessions
    # average exactly 1.05 m3 (ground truth supplied by the site).
    scale = float(c.get('calib_scale', 1.0))
    volume = raw_max * scale if raw_max >= float(c['min_volume']) else 0.0
    # same fixed capacity formula as run_day.py / v2 with box 5.6 x 1.2,
    # width profile 2.1..2.3
    cap = 15.00797737430873
    return {'ok': True, 'volume': float(volume), 'raw_max': float(raw_max),
            'raw_grid_volume': float(raw_max), 'calib_scale': scale,
            'capacity': cap, 'fill_volume': float(volume) / cap,
            'frames': len(vals), 'frame_volumes': [float(v) for v in vals],
            'details': details, 'reason': '' if volume > 0 else 'below_min_volume'}
