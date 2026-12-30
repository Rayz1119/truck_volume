# -*- coding: utf-8 -*-
"""Single unified volume core for online and offline use.

This module is the common entry point for both the production ``Analyser``
and the offline ``run_day.py`` batch driver.  It keeps the two pieces that
were previously separate in tools/ (bulk v2 + low-cargo grid) behind one
configuration and one result shape:

    analyse_arrays(arrays, cfg)        # raw x/y/z frames (online / in-memory)
    analyse_raw_session(session_dir, cfg)  # frames.tar session (offline)

The high-load path is the v2 geometry model; when it reports kind=empty the
low-cargo 2-D height-grid model automatically re-checks the same frames.
All values are plain Python floats / NumPy only, so production can run it
inside the original Python/conda environment.
"""
import os
import sys

import numpy

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import batch_box_volume_v2 as _v2
import low_cargo_volume as _low


DEFAULTS = {
    'box_height': 1.2,
    'box_length': 5.6,
    'w_min': 2.1,
    'w_max': 2.3,
    'board_rise': 0.15,
    'max_frames': 3,
    'legacy': True,
}


def _cfg(base=None):
    out = dict(DEFAULTS)
    if base:
        for k in DEFAULTS:
            if base.get(k) is not None:
                out[k] = base[k]
    return out


def capacity(cfg=None):
    """Capacity from the same fixed box model used by the offline driver."""
    c = _cfg(cfg)
    H = float(c['box_height'])
    return float(c['box_length']) * _v2.integral_w(
        H, 0.0, H, float(c['w_min']), float(c['w_max']))


def _sample_indices(n, max_frames):
    if n <= 0:
        return []
    k = min(int(max_frames), n)
    idx = numpy.linspace(0, n - 1, k)
    return sorted(set(int(round(v)) for v in idx))


def _aggregate_v2_rows(rows):
    """Same multi-frame aggregation as batch_box_volume_v2.run_path()."""
    med = lambda k: float(numpy.median([r[k] for r in rows]))
    kinds = [r.get('kind', '?') for r in rows]
    kind = max(set(kinds), key=kinds.count)
    return {
        'frames': len(rows), 'length': med('length'), 'width': med('width'),
        'auto_length': med('auto_length'), 'z_top': med('z_top'),
        'capacity': med('capacity'), 'loaded': med('loaded'),
        'fill_volume': med('fill_volume'), 'fill_visual': med('fill_visual'),
        'coverage': med('coverage'), 'empty_depth': med('empty_depth'),
        'box_height_est': med('box_height_est'), 'kind': kind,
        'details': rows,
    }


def _run_v2_arrays(arrays, cfg):
    c = _cfg(cfg)
    rows = []
    for i in _sample_indices(len(arrays), c['max_frames']):
        try:
            r, _info = _v2.frame_volume(arrays[i], c)
        except Exception:
            r = None
        if r:
            r['frame'] = 'frame_%d' % i
            rows.append(r)
    if not rows:
        return None
    return _aggregate_v2_rows(rows)


def _run_low_arrays(arrays, cfg):
    c = _cfg(cfg)
    lc = _low._cfg(cfg)
    vals = []
    details = []
    for i in _sample_indices(len(arrays), c['max_frames']):
        try:
            r = _low.frame_volume(arrays[i], lc)
        except Exception:
            r = None
        if not r:
            continue
        details.append({'frame': 'frame_%d' % i, 'volume': float(r['volume']),
                        'reason': r.get('reason', ''), 'q25': r.get('q25'),
                        'floor_z': r.get('floor_z')})
        if r.get('reason', '') == '':
            vals.append(float(r['volume']))
    if not vals:
        return {'ok': False, 'volume': 0.0, 'raw_max': 0.0, 'capacity': capacity(c),
                'fill_volume': 0.0, 'frame_volumes': [], 'details': details,
                'reason': 'no_measureable_frame'}
    raw_max = max(vals)
    min_volume = float(lc['min_volume'])
    scale = float(lc.get('calib_scale', 1.0))
    vol = raw_max * scale if raw_max >= min_volume else 0.0
    cap = capacity(c)
    return {'ok': True, 'volume': vol, 'raw_max': raw_max,
            'capacity': cap, 'fill_volume': vol / cap if cap > 0 else 0.0,
            'frame_volumes': vals, 'details': details,
            'reason': '' if vol > 0 else 'below_min_volume'}


def analyse_arrays(arrays, cfg=None):
    """Unified volume estimate from a list of raw x/y/z frames.

    Returns a dict shaped like v2.run_path's result.  If v2 reports empty,
    the low-cargo grid is tried; a positive grid volume replaces loaded and
    marks kind='paperbox'.  If v2 finds no box at all, returns None.
    """
    c = _cfg(cfg)
    if not arrays:
        return None
    r = _run_v2_arrays(arrays, c)
    if r is None:
        return None
    lowcargo = None
    if r.get('kind') == 'empty':
        lowcargo = _run_low_arrays(arrays, c)
        if lowcargo.get('volume', 0.0) > 0:
            r = dict(r)
            r['loaded'] = float(lowcargo['volume'])
            r['fill_volume'] = float(lowcargo['fill_volume'])
            r['fill_visual'] = float(lowcargo['fill_volume'])
            r['kind'] = 'paperbox'
    out = dict(r)
    out['capacity'] = float(r.get('capacity') or capacity(c))
    out['volume_load'] = float(r.get('loaded', 0.0) or 0.0)
    out['box_height'] = float(c['box_height'])
    if lowcargo is not None:
        out['lowcargo_raw_max'] = float(lowcargo.get('raw_max', 0.0) or 0.0)
        out['lowcargo_reason'] = lowcargo.get('reason', '')
    return out


def analyse_raw_session(session_dir, cfg=None):
    """Unified volume estimate for a session containing frames.tar."""
    c = _cfg(cfg)
    r = _v2.run_path(session_dir, c)
    if r is None:
        return None
    lowcargo = None
    if r.get('kind') == 'empty':
        lowcargo = _low.estimate_session(session_dir, max_frames=c['max_frames'])
        if lowcargo.get('volume', 0.0) > 0:
            r = dict(r)
            r['loaded'] = float(lowcargo['volume'])
            r['fill_volume'] = float(lowcargo['fill_volume'])
            r['fill_visual'] = float(lowcargo['fill_volume'])
            r['kind'] = 'paperbox'
    out = dict(r)
    out['capacity'] = float(r.get('capacity') or capacity(c))
    out['volume_load'] = float(r.get('loaded', 0.0) or 0.0)
    out['box_height'] = float(c['box_height'])
    if lowcargo is not None:
        out['lowcargo_raw_max'] = float(lowcargo.get('raw_max', 0.0) or 0.0)
        out['lowcargo_reason'] = lowcargo.get('reason', '')
    return out
