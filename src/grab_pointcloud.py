import argparse
import logging
import math
import sys
import time
from data_collector import FrameStorage
import rospy
from lidar_listener import PointCloud2Listener
from storage import Config
class PointCloudGrabber():
    def __init__(self, logger=None, frame_id=None, filename=None, init_degree=0):
        self._logger = logger if logger else logging.getLogger(self.__class__.__name__)
        self._storage = FrameStorage(filename=filename, render_chart=True, angle_range=(-45, 45))
        self._frame_id = frame_id
        self._init_degree = init_degree
        self._listener = PointCloud2Listener(logger=logger, 
                topic='lslidar_point_cloud', on_frame=self._on_frame)
    def _on_frame(self, frame):
        self._logger.debug('frame:%s-%d'%(frame.frame_id, frame.seq))
        if self._frame_id and frame.frame_id == self._frame_id:
            self._storage.feed(frame)
    def start(self):
        self._listener.start()
    def stop(self):
        self._listener.stop()
        self._storage.save()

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
    args = parser.parse_args()
    
    rospy.init_node('lidar_client', anonymous=True)
    logger = get_logger()
    logger.debug('start ...')
    grabber = PointCloudGrabber(logger=logger, frame_id=args.frame_id, init_degree=args.init_degree)
    grabber.start()
    try:
        while not rospy.is_shutdown():
            time.sleep(1)
    except:
        print('call signal_shutdown ...')
        rospy.signal_shutdown('exit')
    logger.debug('exit ...')
    grabber.stop()