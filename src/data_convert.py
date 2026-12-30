import argparse
import logging
import numpy
import pandas
import pathlib
import os
import sys
import tarfile
from datetime import datetime
from io import BytesIO

from framestorage import FrameTarStorage, FrameStorage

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
        if not info.name.endswith('npy'):
            continue
        timestamp = datetime.strptime(os.path.splitext(info.name)[0], '%Y%m%d_%H%M%S_%f').timestamp()
        file = fp.extractfile(info)
        data = numpy.load(BytesIO(file.read()))
        frames.append({'timestamp':timestamp, 'data':data})
    return frames

def read_excel(file):
    dtype = numpy.dtype({'names':['angle','x', 'y'], 'formats':[float, float, float]})
    df = pandas.read_excel(file, sheet_name = 'distance')
    frames = []
    for i in range(int(df.shape[0]/3)):
        frame = {
                'timestamp': datetime.strptime(df.loc[i*3][0], '%Y-%m-%d_%H:%M:%S.%f').timestamp(),
                'data': numpy.zeros(df.shape[1] - 2, dtype=dtype),
            }
        frame['data']['angle'] = numpy.array(df.loc[i * 3].values[2:], dtype=float)
        frame['data']['x'] = numpy.array(df.loc[i * 3 + 1].values[2:], dtype=float)
        frame['data']['y'] = numpy.array(df.loc[i * 3 + 2].values[2:], dtype=float)
        frames.append(frame)
    return frames

def read_frames(file):
    if not os.path.exists(file):
        return None
    ext = os.path.splitext(file)[1]
    if ext == '.xlsx':
        return read_excel(file)
    elif ext == '.tar':
        return read_tarfile(file)
    return None

if __name__ == '__main__':
    parser = argparse.ArgumentParser('data_ananlyse')
    parser.add_argument('path', type=pathlib.Path)
    args = parser.parse_args()
    logger = get_logger()
    logger.debug('start ...')
    if not os.path.exists(args.path):
        sys.exit(0)
    file = os.path.join(args.path, 'v.tar')
    if not os.path.exists(file):
        logger.error('file not exist')
        sys.exit(0)
    file_h = os.path.join(args.path, 'h.tar')
    if not os.path.exists(file_h):
        logger.error('file not exist')
        sys.exit(0)
    logger.debug('read data ...')
    frames_v = read_frames(file)
    frames_h = read_frames(file_h)
    logger.debug('storage data ...')
    storage_h = FrameStorage(logger=logger, render_chart=True,
            filename=os.path.join(args.path, 'h'))
    storage_h.feed_frames(frames_h)
    storage_v = FrameStorage(logger=logger, render_chart=True,
            filename=os.path.join(args.path, 'v'))
    storage_v.feed_frames(frames_v)

    storage_v.save()
    storage_h.save()
    logger.debug('finish')

        