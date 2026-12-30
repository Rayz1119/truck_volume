import argparse
import pathlib
import logging
import os
import sys
import tarfile
import time 

from datetime import datetime
from io import BytesIO

import numpy

import pcd_process
from analyser2 import Analyser
from apputils import StopWatch
def get_logger(format='%(asctime)s: %(funcName)s [%(levelname)s] %(message)s', level=logging.DEBUG):
    formatter = logging.Formatter(format)
    formatter.default_msec_format = '%s,%07.3f'
    handler = logging.StreamHandler()
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(formatter)
    logger = logging.getLogger('main')
    logger.addHandler(handler)
    logger.setLevel(level)
    return logger
def read_tarfile(file):
    frames = []
    fp = tarfile.open(file)
    for info in fp:
        if not info.name.endswith('pcd'):
            continue
        timestamp = datetime.strptime(os.path.splitext(info.name)[0], '%Y%m%d_%H%M%S_%f').timestamp()
        file = fp.extractfile(info)
        data = pcd_process.read_pcd_from_fp(file)
        frames.append({'timestamp':timestamp, 'data':data})
    return frames

def read_frames(file):
    if not os.path.exists(file):
        return None
    ext = os.path.splitext(file)[1]
    if ext == '.tar':
        return read_tarfile(file)
    return None

def read_pcd(path):
    if not os.path.exists(path):
        return None
    pcd_list = []
    for root, dirs, filenames in os.walk(path):
        for filename in filenames:
            name, ext = os.path.splitext(filename)
            if ext =='.pcd':
                try:
                    ts = datetime.strptime(name, '%Y%m%d_%H%M%S_%f').timestamp()
                except:
                    ts = time.time()
                pcd = pcd_process.read_pcd(os.path.join(root, filename))
                if not pcd:
                    continue
                pcd_list.append({'timestamp':ts, 'data':pcd, 'name':name})
    return pcd_list

def perform_analyse(path, min_width=2.0, min_height=1.0, min_length=2.0, 
            ref_len = 0, ref_distance=0, ref_width=0, ref_height=0,
            volume_config=None):
    if not os.path.exists(path):
        logger.error('file not exist')
        return None
    logger.debug('read data ...')
    tar_filename = os.path.join(path, 'frames.tar')
    if os.path.exists(tar_filename):
        frames = read_tarfile(tar_filename)
    else:
        frames = read_pcd(path)
    if not frames:
        return None
    logger.debug('analyse ...')
    analyser = Analyser(logger=logger, min_height=min_height, 
            min_length=min_length, volume_config=volume_config)
    sess = {
        'name': os.path.split(os.path.normpath(path))[1],
        'frames':frames,
        'result':None,
        'timecost':0,
        'box_length':ref_len,
        'box_width':ref_width,
        'box_height':ref_height,
    }
    watch = StopWatch()
    watch.start()
    result = analyser.analyse(sess, min_width=min_width, ref_distance=ref_distance)
    watch.stop()
    sess['timecost'] = watch.time_cost
    if result:
        sess['result'] = result
    return sess
        

if __name__ == '__main__':
    parser = argparse.ArgumentParser('data_ananlyse')
    parser.add_argument('path', type=pathlib.Path)
    parser.add_argument('--ref-len', type=float, dest='ref_len', default=0)
    parser.add_argument('--ref-width', type=float, dest='ref_width', default=0)
    parser.add_argument('--ref-height', type=float, dest='ref_height', default=0)
    parser.add_argument('--ref-distance', type=float, dest='ref_distance', default=7.0)
    parser.add_argument('--min-height', type=float, dest='min_height', default=1.0)
    parser.add_argument('--min-length', type=float, dest='min_length', default=2.0)
    parser.add_argument('--min-width', type=float, dest='min_width', default=2.0)
    parser.add_argument('--floor-height', type=float, dest='floor_height', default=0)
    parser.add_argument('--rim-height', type=float, dest='rim_height', default=0)
    parser.add_argument('--box-height', type=float, dest='box_height', default=0)
    parser.add_argument('--roi-x', type=float, nargs=2, dest='roi_x', default=None)
    parser.add_argument('--roi-y', type=float, nargs=2, dest='roi_y', default=None)
    parser.add_argument('--output-mode', type=str, dest='output_mode',
            default='deficit', choices=['deficit', 'empty', 'load'])
    args = parser.parse_args()

    volume_config = {}
    if args.floor_height > 0:
        volume_config['floor_height'] = args.floor_height
    if args.rim_height > 0:
        volume_config['rim_height'] = args.rim_height
    if args.box_height > 0:
        volume_config['box_height'] = args.box_height
    if args.roi_x:
        volume_config['roi_x'] = tuple(args.roi_x)
    if args.roi_y:
        volume_config['roi_y'] = tuple(args.roi_y)
    volume_config['output_mode'] = args.output_mode
    
    
    logger = get_logger()
    logger.debug('start ...')
    sess_list = []
    if not os.path.exists(args.path):
        sys.exit(0)
    for root, dirs, filenames in os.walk(args.path):
        ext_list = [os.path.splitext(name)[1] for name in filenames]
        if 'frames.tar' not in filenames and '.pcd' not in ext_list:
            continue
        sess = perform_analyse(root, min_width=args.min_width, 
                min_length=args.min_length, min_height=args.min_height,
                ref_len=args.ref_len, ref_distance=args.ref_distance,
                ref_width=args.ref_width, ref_height=args.ref_height,
                volume_config=volume_config)
        if sess:
            sess_list.append(sess)
    for sess in sess_list:
        if not sess['result']:
            logger.info('sess:%s, timecost:%f, failed'%(sess['name'],sess['timecost']))
        else:
            result = sess['result']
            logger.info('sess:%s, timecost:%f, width:%f, height:%f, length:%f, volume:%f'%(
                    sess['name'],
                    sess['timecost'], result.box_width,
                    result.box_height, result.box_length, result.volume))
            logger.info('sess:%s, load:%s, capacity:%s, empty:%.3f, quality:%.2f, '
                    'coverage:%.2f, plate:%s(%.2f)'%(
                    sess['name'], result.volume_load, result.capacity,
                    result.volume_empty, result.quality, result.coverage,
                    result.plate_detected, result.plate_height))
    
    