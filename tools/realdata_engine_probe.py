# -*- coding: utf-8 -*-
"""Run the new volume engine on a real raw frame (camera coords)."""
import os
import sys

import numpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'src'))

from realdata_probe import read_pcd
import volume_engine


def load(path, hmin=0.7, hmax=3.0):
    arr, w, h = read_pcd(path)
    xyz = numpy.column_stack((arr['x'], arr['y'], arr['z'])).astype(numpy.float64)
    intensity = arr['intensity'].astype(numpy.float64) if 'intensity' in arr.dtype.names else None
    m = numpy.isfinite(xyz).all(axis=1)
    xyz, intensity = xyz[m], (intensity[m] if intensity is not None else None)
    ref = float(numpy.mean(xyz[:, 2]))
    xyz[:, 2] = ref - xyz[:, 2]
    keep = (xyz[:, 2] > hmin) & (xyz[:, 2] < hmax)
    return xyz[keep], (intensity[keep] if intensity is not None else None), ref


def main(path, box_length=5.8):
    xyz, inten, ref = load(path)
    print('ref %.3f pts %d' % (ref, len(xyz)))
    R, c, ang = volume_engine.estimate_yaw_correction(xyz)
    print('yaw', None if R is None else numpy.degrees(ang), 'npts', len(xyz))
    if R is not None:
        xyz = (xyz - c).dot(R.T) + c
    rim = volume_engine.estimate_rim_plane(xyz)
    print('rim', rim['ok'], rim['plane'], 'y', rim['y_lo'], rim['y_hi'],
          'w', rim['width'], 'inl', rim['inlier_ratio'], 'q', rim['quality'])
    res = volume_engine.analyse_frame(xyz, box_length=box_length)
    for k in ('ok', 'reason', 'volume', 'volume_empty', 'volume_deficit',
              'volume_load', 'coverage', 'filled_ratio', 'quality',
              'plate_detected', 'plate_height', 'plate_lean_deg',
              'box_length', 'box_width', 'x_front', 'x_tail', 'rim_z',
              'mean_empty_depth', 'max_empty_depth', 'n_valid_cells'):
        print('  %-18s %s' % (k, res.get(k)))
    return res


if __name__ == '__main__':
    main(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 5.8)
