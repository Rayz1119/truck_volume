# -*- coding: utf-8 -*-
"""Regression / accuracy tests for volume_engine against the legacy math."""
import os
import sys

import numpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'src'))
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))

import synth_scene
import volume_engine
import legacy_volume


SCENARIOS = [
    dict(name='normal', fill=0.50, heap=0.0, plate_h=0.0, rim=True),
    dict(name='plate', fill=0.50, heap=0.0, plate_h=0.80, rim=True),
    dict(name='plate_sparse_rim', fill=0.50, heap=0.0, plate_h=0.80, rim=False),
    dict(name='heap_plate', fill=0.55, heap=0.55, plate_h=0.80, rim=False),
    dict(name='low_plate_noisy', fill=0.25, heap=0.0, plate_h=1.00, rim=False,
         noise=0.012, dropout=0.05),
    dict(name='yaw_plate', fill=0.50, heap=0.0, plate_h=0.80, rim=False,
         yaw=4.0),
]


def run_one(sc, seed=3):
    rim_points = sc.get('rim', True)
    wall_z = None if rim_points else 1.55
    truth = synth_scene.make_scene(
        fill=sc.get('fill', 0.5), heap=sc.get('heap', 0.0),
        plate_h=sc.get('plate_h', 0.0), rim_points=rim_points,
        wall_z=wall_z, noise=sc.get('noise', 0.008),
        dropout=sc.get('dropout', 0.02), yaw=sc.get('yaw', 0.0), seed=seed)
    pts = truth['points'].copy()
    true_plate = truth['plate_mask']

    yaw = sc.get('yaw', 0.0)
    if yaw:
        R, c, ang = volume_engine.estimate_yaw_correction(pts)
        if R is not None:
            pts = (pts - c).dot(R.T) + c

    cfg = {'rim_height': synth_scene.RIM, 'floor_height': synth_scene.FLOOR,
           'plate_end': 'front', 'output_mode': 'deficit',
           'wall_margin': 0.10}
    res = volume_engine.analyse_frame(
        pts, box_length=synth_scene.L, box_width=synth_scene.W, cfg=cfg)
    leg = legacy_volume.legacy_volume(pts, box_length=synth_scene.L)

    true_empty = truth['volume_empty']
    true_load = truth['volume_load']
    old_empty = leg['volume_empty']
    new_empty = res.get('volume_empty', 0.0)
    new_load = res.get('volume_load') or 0.0
    old_cap = true_empty + true_load
    new_cap = res.get('capacity') or 0.0

    plate_mask = res.get('plate_mask')
    if plate_mask is not None and true_plate.sum() > 0:
        inter = numpy.logical_and(plate_mask, true_plate).sum()
        union = numpy.logical_or(plate_mask, true_plate).sum()
        iou = float(inter) / max(1, union)
    else:
        iou = float('nan')
    return {
        'name': sc['name'],
        'old_err': (old_empty - true_empty) / true_empty * 100.0,
        'new_err': (new_empty - true_empty) / true_empty * 100.0,
        'new_load_err': (new_load - true_load) / max(true_load, 1e-6) * 100.0,
        'cap_err': (new_cap - old_cap) / old_cap * 100.0 if new_cap else float('nan'),
        'plate': res.get('plate_detected'),
        'plate_iou': iou,
        'coverage': res.get('coverage'),
        'quality': res.get('quality'),
    }


def main():
    print('%-18s %9s %9s %9s %9s %6s %6s' % (
        'scenario', 'old_err%', 'new_err%', 'load_err%', 'cap_err%',
        'plate', 'iou'))
    rows = []
    for sc in SCENARIOS:
        r = run_one(sc)
        rows.append(r)
        print('%-18s %9.1f %9.1f %9.1f %9.1f %6s %6.2f' % (
            r['name'], r['old_err'], r['new_err'], r['new_load_err'],
            r['cap_err'], 'Y' if r['plate'] else 'N', r['plate_iou']))
    old = numpy.array([abs(r['old_err']) for r in rows])
    new = numpy.array([abs(r['new_err']) for r in rows])
    print('\nmean |empty error|: legacy %.1f%%  new %.1f%%  (x%.1f better)' % (
        old.mean(), new.mean(), old.mean() / max(new.mean(), 1e-6)))
    return rows


if __name__ == '__main__':
    main()
