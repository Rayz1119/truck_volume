import logging
import time
import os

import rclpy

from apputils import get_logger
import lidar_service
import storage
# from slamtec import ROSLidar
# logging.basicConfig(format='%(asctime)s: %(name)s->%(funcName)s [%(levelname)s] %(message)s', level=logging.DEBUG)



    
if __name__ == '__main__':
    # if 'linux' == sys.platform:
    #     psutil.Process().rlimit(psutil.RLIMIT_AS, (1024 * 1048576, 2048 * 1048576))
    data_path = os.path.abspath(os.path.normpath(os.path.join(os.path.dirname(__file__), '..', 'data')))
    config_obj = storage.Config(os.path.join(data_path, 'config'))
    level_str = config_obj.get('common', 'loglevel')
    loglevel = logging.DEBUG
    if level_str == 'info':
        loglevel = logging.INFO
    elif level_str == 'warning':
        loglevel = logging.WARNING
    elif level_str == 'error':
        loglevel = logging.ERROR
    elif level_str == 'fatal':
        loglevel = logging.FATAL
    
    logging.basicConfig(format='%(asctime)s: %(name)s->%(funcName)s [%(levelname)s] %(message)s', level=loglevel)
    logger = logging.getLogger('main')
    logger.debug('start ...')
    rclpy.init()
    lidar_thread = lidar_service.LidarServiceThread(port=10000,
            data_path=data_path)
    lidar_thread.start()
    try:
        while rclpy.ok():
            time.sleep(0.1)
    except:
        pass
    
    lidar_thread.stop()
    try:
        if rclpy.ok():
            rclpy.shutdown()
    except:
        pass
    logger.debug('exit ...')