# -*- coding: utf-8 -*-
"""Integration smoke test for analyser2 + volume_engine (no Open3D/ROS).

Stubs the heavy third-party modules so the analysis path can run on a plain
numpy machine.  Verifies:
  * the engine path replaces the legacy loop,
  * the front-board points are removed from the displayed cloud,
  * the extended result fields are populated,
  * the legacy fallback still works when [volume] enabled = false.
"""
import os
import sys
import types

import numpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'src'))


def _stub_modules():
    # --- scipy -------------------------------------------------------
    scipy = types.ModuleType('scipy')
    signal = types.ModuleType('scipy.signal')
    signal.find_peaks = lambda *a, **k: (numpy.array([], dtype=int), {})
    stats = types.ModuleType('scipy.stats')
    def zscore(a):
        a = numpy.asarray(a, dtype=float)
        s = a.std()
        return (a - a.mean()) / s if s > 1e-12 else numpy.zeros_like(a)
    stats.zscore = zscore
    interp = types.ModuleType('scipy.interpolate')
    interp.griddata = lambda *a, **k: numpy.array([])
    ndimage = types.ModuleType('scipy.ndimage')
    ndimage.distance_transform_edt = lambda *a, **k: (numpy.zeros((1, 1)),)
    spatial = types.ModuleType('scipy.spatial')
    spatial.cKDTree = object
    scipy.signal = signal
    scipy.stats = stats
    scipy.interpolate = interp
    scipy.ndimage = ndimage
    scipy.spatial = spatial
    for name, mod in [('scipy', scipy), ('scipy.signal', signal),
                      ('scipy.stats', stats), ('scipy.interpolate', interp),
                      ('scipy.ndimage', ndimage), ('scipy.spatial', spatial)]:
        sys.modules[name] = mod

    # --- pcd_process --------------------------------------------------
    pcd_process = types.ModuleType('pcd_process')
    pcd_process.align_from_z = lambda pcd: pcd
    pcd_process.align_from_zpeak_lines = lambda pcd, l, r: pcd
    pcd_process.create_pcd_from_xyz = lambda xyz: None
    sys.modules['pcd_process'] = pcd_process

    # --- pubsub -------------------------------------------------------
    pubsub = types.ModuleType('pubsub')

    class _Pub():
        def sendMessage(self, *a, **k):
            pass

        def subscribe(self, *a, **k):
            pass

        def unsubscribe(self, *a, **k):
            pass
    pubsub.pub = _Pub()
    sys.modules['pubsub'] = pubsub


_stub_modules()
import analyser2  # noqa: E402
import synth_scene  # noqa: E402
import volume_engine  # noqa: E402


class _Tensor():
    def __init__(self, arr):
        self._arr = arr

    def numpy(self):
        return self._arr


class _Points():
    def __init__(self, arr):
        self.positions = _Tensor(arr)


class _Cloud():
    def __init__(self, arr):
        self.point = _Points(arr)
        self.n = len(arr)

    def select_by_mask(self, mask):
        return _Cloud(self.point.positions.numpy()[mask])


def _make_frame(pts):
    return {'timestamp': 0.0, 'name': 'test', 'idx': 0,
            'data': _Cloud(pts), 'cluster': _Cloud(pts),
            'boundaries': _Cloud(pts[:10]), 'yaw_deg': 0.0}


def main():
    truth = synth_scene.make_scene(fill=0.5, plate_h=0.8, seed=5)
    pts = truth['points'].copy()
    cfg = {'rim_height': synth_scene.RIM, 'floor_height': synth_scene.FLOOR,
           'box_height': synth_scene.BOX_H, 'wall_margin': 0.10,
           'output_mode': 'deficit'}

    a = analyser2.Analyser(volume_config=cfg)
    frame = _make_frame(pts)
    a._prepare = lambda *args, **kwargs: [frame]
    sess = {'name': 's1', 'plate': 'TEST', 'direction': 'out',
            'box_length': synth_scene.L, 'frames': [{'dummy': 1}]}
    res = a.analyse(sess, ref_distance=3.7)
    assert res, 'analyse returned False'
    print('engine result: vol=%.3f load=%s cap=%s q=%.2f plate=%s used=%d/%d' % (
        res.volume, res.volume_load, res.capacity, res.quality,
        res.plate_detected, res.n_used, res.n_frames))
    assert abs(res.volume - truth['volume_empty'] * -1.0) < 1.0
    assert res.plate_detected
    assert res.volume_load is not None
    assert frame['cluster'].n < len(pts), 'plate points not removed from UI cloud'

    # legacy fallback
    a2 = analyser2.Analyser(volume_config={'enabled': False})
    frame2 = _make_frame(pts)
    a2._prepare = lambda *args, **kwargs: [frame2]
    a2._volume = lambda *args, **kwargs: -12.5
    res2 = a2.analyse(sess, ref_distance=3.7)
    print('legacy fallback: vol=%.3f frames=%d' % (res2.volume, res2.n_frames))
    assert abs(res2.volume + 12.5) < 1e-9
    print('OK')


if __name__ == '__main__':
    main()
