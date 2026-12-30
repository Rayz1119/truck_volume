import argparse
import logging
import time
import math
import numpy
import rospy
from lidar_listener import PointCloud2Listener
class Calculator():
    def __init__(self, logger=None, frame_id=None, hrange=(-1,1), vrange=(-0.5,0.5), max_count=10):
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._frame_id = frame_id
        self._max_count = max_count
        self._listener = PointCloud2Listener(logger=logger, topic='/xtsdk_ros/xtsdk_node/points', on_frame=self._on_frame)
        self._frame_cache = []
        self._hrange = hrange if hrange else (-1, 1)
        self._vrange = vrange if vrange else (-0.5, 0.5)
    def _on_frame(self, frame):
        self._logger.debug('frame:%s-%d'%(frame.frame_id, frame.seq))
        self._frame_cache.append(frame)
            
    def data_ready(self):
        return len(self._frame_cache) == self._max_count
    def start(self, timeout=10):
        self._frame_cache = []
        self._listener.start()
        ts = time.time()
        last_len = 0
        while len(self._frame_cache) < self._max_count:
            if len(self._frame_cache) == last_len and time.time() - ts > timeout:
                return None
            time.sleep(0.1)
        self._listener.stop()
        return self._cal_frames()
    def _cal_degree(self, arr_coor, val_range, field='x'):
        mask = (arr_coor[field] > val_range[0]) & (arr_coor[field] < val_range[1])
        arr_range = numpy.sort(arr_coor[mask], order=field)
        x1, y1, x2, y2 = arr_range[0][field], -arr_range[0]['z'], arr_range[-1][field], -arr_range[-1]['z']
        return math.degrees(math.atan((y2 - y1)/(x2 - x1)))
    
    def _cal_frames(self):
        arr_deg_h = numpy.zeros(len(self._frame_cache), dtype=float)
        arr_deg_v = numpy.zeros(len(self._frame_cache), dtype=float)
        for idx, frame in enumerate(self._frame_cache):
            arr_coor = frame.get_data().reshape((frame.height, frame.width))
            arr_h = arr_coor[int(frame.height / 2)]
            arr_v = arr_coor[:, int(frame.width/2)]
            arr_deg_h[idx] = self._cal_degree(arr_h, self._hrange, field='x')
            arr_deg_v[idx] = self._cal_degree(arr_v, self._vrange, field='y')
        return numpy.average(arr_deg_h), numpy.average(arr_deg_v)
            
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
if __name__ == '__main__':
    
    parser = argparse.ArgumentParser('cal_degree')
    parser.add_argument('count', type=int)
    parser.add_argument('--hrange', nargs=2, type=float)
    parser.add_argument('--vrange', nargs=2, type=float)
    args = parser.parse_args()
    
    rospy.init_node('lidar_client', anonymous=True)
    logger = get_logger()
    logger.debug('start ...')

    calculator = Calculator(logger=logger, max_count=args.count, hrange=args.hrange, vrange=args.vrange)
    deg = calculator.start()
    print('degree:{}'.format(deg))
    rospy.signal_shutdown('exit')

