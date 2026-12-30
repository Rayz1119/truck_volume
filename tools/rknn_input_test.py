# -*- coding: utf-8 -*-
"""Diagnose RKNNLite input dtype/layout for state4_v3.rknn.

Usage on board:
  PYTHONPATH=/opt/lidar_app/rknnlibs:/opt/lidar_app/pylibs \
    python3 /root/lidar_app/tools/rknn_input_test.py \
      --model /root/lidar_app/models/state4_v3.rknn \
      --image /root/20260624/.../image/xxx.jpg
"""
import argparse
import os
import sys

import numpy as np
from rknnlite.api import RKNNLite

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vision_classify import CLASSES, preprocess  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', required=True)
    ap.add_argument('--image', required=True)
    args = ap.parse_args()

    x = preprocess(args.image).astype(np.float32)  # [1,3,384,384], 0..1 RGB
    x255 = x * 255.0
    x255u8 = np.clip(x255 + 0.5, 0, 255).astype(np.uint8)

    variants = [
        ('float32_nchw_0-1_auto', x, {}),
        ('float32_nchw_0-1_explicit', x,
         dict(data_type='float32', data_format='nchw')),
        ('float32_nchw_0-255_explicit', x255,
         dict(data_type='float32', data_format='nchw')),
        ('float32_nchw_0-255_bgr', x255[:, ::-1],
         dict(data_type='float32', data_format='nchw')),
        ('uint8_nchw_0-255_explicit', x255u8,
         dict(data_type='uint8', data_format='nchw')),
        ('uint8_nchw_0-255_auto', x255u8, {}),
        ('uint8_nhwc_0-255_explicit', np.transpose(x255u8, (0, 2, 3, 1)),
         dict(data_type='uint8', data_format='nhwc')),
        ('float32_nhwc_0-255_explicit', np.transpose(x255, (0, 2, 3, 1)),
         dict(data_type='float32', data_format='nhwc')),
    ]

    rknn = RKNNLite()
    print('load:', rknn.load_rknn(args.model))
    print('init:', rknn.init_runtime(core_mask=RKNNLite.NPU_CORE_0))
    for name, arr, kw in variants:
        try:
            out = rknn.inference(inputs=[arr], **kw)
            if not out:
                print('%-34s -> no output' % name)
                continue
            o = np.asarray(out[0]).reshape(-1)
            print('%-34s -> %-10s %s' % (
                name, CLASSES[int(np.argmax(o))],
                np.round(o.astype(float), 4).tolist()))
        except Exception as e:
            print('%-34s -> ERR %r' % (name, e))


if __name__ == '__main__':
    main()
