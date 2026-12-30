import argparse
import logging
import math
import sys
import time
from pcdstorage import PCDStorage, PCDTarStorage
import rclpy
from lidar_listener_ros2 import PointCloud2Listener
from storage import Config
class DataGrabber():
    def __init__(self, logger=None, frame_id=None, filename=None, init_degree=0, reverse=False, tar=False):
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        if not tar:
            self._storage = PCDStorage(path='.')
        else:
            self._storage = PCDTarStorage(filename=filename)
        self._frame_id = frame_id
        self._init_degree = init_degree
        self._reverse = reverse
        self._max_count = 0
        self._count = 0
        self._listener = PointCloud2Listener(logger=logger, topic='/xtsdk_ros/xtsdk_node/points', on_frame=self._on_frame)
        self._flag_finish = False
    def _on_frame(self, frame):
        # self._logger.debug('frame:%s-%d'%(frame.frame_id, frame.seq))
        if self._frame_id and frame.frame_id == self._frame_id:
            if self._frame_id == 'laser_link':
                frame.arr_angle -= math.radians(90)
            self._storage.feed(frame)
            self._count += 1
            if self._max_count and self._count >= self._max_count:
                self.stop()
                self._flag_finish = True
    def start(self, count=0):
        self._max_count = count
        self._listener.start()
    def stop(self):
        self._logger.debug('stop listener ...')
        self._listener.stop()
        self._logger.debug('save ...')
        self._storage.save()
    def is_finish(self):
        return self._flag_finish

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
    parser = argparse.ArgumentParser('grab_data')
    parser.add_argument('frame_id', type=str)
    parser.add_argument('init_degree', type=float, default=0)
    parser.add_argument('--reverse', action='store_true')
    parser.add_argument('--tar', action='store_true')
    parser.add_argument('-n', type=int, default=0, dest='number')
    args = parser.parse_args()
    
    rclpy.init()
    logger = get_logger()
    logger.debug('start ...')
    grabber = DataGrabber(logger=logger, frame_id=args.frame_id, init_degree=args.init_degree, reverse=args.reverse, tar=args.tar)
    grabber.start(args.number)
    try:
        while rclpy.ok():
            if grabber.is_finish():
                break
            rclpy.spin_once(grabber._listener)
            time.sleep(0.01)
    except:
        logger.error('error', exc_info=sys.exc_info())
        grabber.stop()
    try:
        if rclpy.ok():
            rclpy.shutdown()
    except:
        pass
    logger.debug('exit ...')