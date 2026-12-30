# -*- coding: utf-8 -*-
"""Board-side 4-class vision inference for the licence-free (non-board) state model.

Model: D:\\kengmai\\runs\\state4_v3\\weights\\best.onnx (state4_v3.onnx)
Classes: board, empty, loaded, no_vehicle

Preprocessing mirrors the training data pipeline:
  1. crop top 11% (removes the burned-in date/time overlay),
  2. resize to 1280 px wide,
  3. classification transform: resize shortest edge to 384, center-crop 384,
  4. RGB / 255, NCHW float32.

Backends:
  onnx - onnxruntime CPU (works on the board with onnxruntime wheelhouse)
  rknn - rknn-toolkit-lite2 (once an RKNN model is converted)
  auto - choose by file suffix: .rknn -> rknn, otherwise onnx.

CLI:
  PYTHONPATH=/opt/lidar_app/onnxlibs:/opt/lidar_app/pylibs python3 \
      tools/vision_classify.py --model models/state4_v3.onnx --image xxx.jpg
"""
import argparse
import json
import os
import sys
import time

import numpy as np
from PIL import Image

CLASSES = ['board', 'empty', 'loaded', 'no_vehicle']
DEFAULT_MODEL = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'models', 'state4_v3.onnx')


def clean_image(im, crop_top=0.11, width=1280):
    """Same as make_dataset_v3.clean_image: remove timestamp + normalize width."""
    w, h = im.size
    top = int(round(h * crop_top))
    im = im.crop((0, top, w, h))
    w, h = im.size
    nh = int(round(h * width / w))
    return im.resize((width, nh), Image.BICUBIC)


def preprocess(image, imgsz=384, crop_top=0.11, clean_width=1280):
    """image: path string or PIL.Image; returns float32 [1,3,H,W] in 0..1."""
    if isinstance(image, (str, os.PathLike)):
        im = Image.open(image).convert('RGB')
    else:
        im = image.convert('RGB')
    im = clean_image(im, crop_top=crop_top, width=clean_width)
    w, h = im.size
    s = imgsz / float(min(w, h))
    nw, nh = max(imgsz, int(round(w * s))), max(imgsz, int(round(h * s)))
    im = im.resize((nw, nh), Image.BILINEAR)
    left = (nw - imgsz) // 2
    top = (nh - imgsz) // 2
    im = im.crop((left, top, left + imgsz, top + imgsz))
    a = np.asarray(im, dtype=np.float32) / 255.0
    return a.transpose(2, 0, 1)[None, ...]


def _softmax(logits):
    a = np.asarray(logits, dtype=np.float32)
    a = a - a.max()
    e = np.exp(a)
    return e / e.sum()


class OnnxClassifier:
    def __init__(self, model_path, threads=2):
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = int(threads)
        so.inter_op_num_threads = 1
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.sess = ort.InferenceSession(
            model_path, sess_options=so, providers=['CPUExecutionProvider'])
        self.input_name = self.sess.get_inputs()[0].name

    def predict(self, image, imgsz=384):
        t0 = time.perf_counter()
        x = preprocess(image, imgsz=imgsz)
        t1 = time.perf_counter()
        out = self.sess.run(None, {self.input_name: x})[0]
        t2 = time.perf_counter()
        return _result(out[0], (t1 - t0) * 1000, (t2 - t1) * 1000)


class RknnClassifier:
    def __init__(self, model_path, core_mask=None):
        from rknnlite.api import RKNNLite
        self.rknn = RKNNLite()
        if self.rknn.load_rknn(model_path) != 0:
            raise RuntimeError('load_rknn failed')
        if self.rknn.init_runtime(core_mask=core_mask or RKNNLite.NPU_CORE_0) != 0:
            raise RuntimeError('init_runtime failed')

    def predict(self, image, imgsz=384):
        t0 = time.perf_counter()
        # RKNN model was configured with mean=0/std=255 and expects NHWC input.
        # data_type/data_format must be explicit; the auto default misreads
        # float32/NCHW buffers as uint8/NCHW.
        x = preprocess(image, imgsz=imgsz)
        x = np.clip(x * 255.0 + 0.5, 0, 255).astype(np.uint8)
        x = x.transpose(0, 2, 3, 1)          # NCHW -> NHWC
        t1 = time.perf_counter()
        out = self.rknn.inference(
            inputs=[x], data_type='uint8', data_format='nhwc')[0]
        t2 = time.perf_counter()
        return _result(np.asarray(out).reshape(-1), (t1 - t0) * 1000, (t2 - t1) * 1000)


def _result(out, pre_ms, infer_ms):
    out = np.asarray(out, dtype=np.float32).reshape(-1)
    if out.min() < -1e-6 or abs(float(out.sum()) - 1.0) > 1e-3:
        probs = _softmax(out)
    else:
        probs = out
    idx = int(np.argmax(probs))
    return {
        'class': CLASSES[idx],
        'confidence': float(probs[idx]),
        'probs': {CLASSES[i]: float(probs[i]) for i in range(min(len(CLASSES), len(probs)))},
        'preprocess_ms': round(pre_ms, 2),
        'inference_ms': round(infer_ms, 2),
    }


def load_classifier(model_path=None, backend='auto', threads=2):
    model_path = model_path or DEFAULT_MODEL
    if backend == 'auto':
        backend = 'rknn' if str(model_path).lower().endswith('.rknn') else 'onnx'
    if backend == 'onnx':
        return OnnxClassifier(model_path, threads=threads)
    if backend == 'rknn':
        return RknnClassifier(model_path)
    raise ValueError('unknown backend: %s' % backend)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', default=DEFAULT_MODEL)
    ap.add_argument('--image', required=True)
    ap.add_argument('--backend', choices=['auto', 'onnx', 'rknn'], default='auto')
    ap.add_argument('--imgsz', type=int, default=384)
    ap.add_argument('--threads', type=int, default=2)
    args = ap.parse_args()
    clf = load_classifier(args.model, args.backend, args.threads)
    r = clf.predict(args.image, imgsz=args.imgsz)
    r['model'] = args.model
    print(json.dumps(r, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
