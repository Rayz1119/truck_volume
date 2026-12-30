import logging
import http.server
import multiprocessing
import queue
import sys
import threading
import time
from functools import partial

import numpy
import rclpy

import pcd_process
from lidar_listener_ros2 import PointCloud2Listener, PointCloudFrame
from websocket_async import WebsocketServerThread
class WebServerProcess(multiprocessing.Process):
    def __init__(self, name = None, daemon = None, port=10080, ws_port=10081, directory=''):
        super().__init__(name=name, daemon=daemon)
        self._port = port
        self._ws_port = ws_port
        self._q_in = multiprocessing.Queue()
        self._logger = None
        self._listener = None
        self._listener_thread = None
        self._ws_thread = None
        self._directory = directory
        self._httpd = None
        self._httpd_thread = None
        self._frame_queue = None
        self._flag_linster_stop = None
    def _log_init(self):
        logging.basicConfig(format='%(asctime)s: %(name)s->%(funcName)s [%(levelname)s] %(message)s', 
            level=self._loglevel)
        self._logger = logging.getLogger(self.__class__.__name__)
    def _init(self):
        self._frame_queue = queue.Queue()
        self._flag_linster_stop = threading.Event()
        self._log_init()
        rclpy.init()
        self._start_http_server()
        self._start_ws_server()
        self._start_listener_thread()
        pass
    def _deinit(self):
        self._stop_ws_server()
        self._stop_http_server()
        pass
    def _httpd_task(self):
        handler_cls = partial(http.server.SimpleHTTPRequestHandler, directory=self._directory)
        self._httpd = http.server.ThreadingHTTPServer(('', self._port), handler_cls)
        self._httpd.serve_forever()
    def _start_http_server(self):
        self._httpd_thread = threading.Thread(target=self._httpd_task)
        self._httpd_thread.start()
    def _stop_http_server(self):
        self._httpd.shutdown()
        self._httpd_thread.join()
    def _start_ws_server(self):
        self._ws_thread = WebsocketServerThread(addr='0.0.0.0', port=self._ws_port)
        self._ws_thread.start()
    def _stop_ws_server(self):
        self._ws_thread.stop()
    def _on_frame(self, frame:PointCloudFrame):
        arr_xyzi = frame.get_zyzi()
        arr_xyzi = arr_xyzi[~numpy.isnan(arr_xyzi[:, 0])]
        #arr_xyzi = arr_xyzi[(arr_xyzi[:, 2] > 1) & (arr_xyzi[:, 2] < 6)]
        pcd = pcd_process.create_pcd_from_xyzi(arr_xyzi)
        pcd_process.map_color_from_intensity(pcd)
        arr_positions = pcd.points.positions.numpy()
        arr_colors = pcd.points.colors.numpy()
        self._ws_thread.update_points_frame(frame_id=frame.seq, 
                timestamp=frame.timestamp, arr_positions=arr_positions, 
                arr_colors=arr_colors)
    def _listener_task(self):
        self._listener = PointCloud2Listener(topic='/xtsdk_ros/xtsdk_node/points', 
                on_frame=self._on_frame)
        self._listener.start()

        while rclpy.ok():
            try:
                rclpy.spin_once(self._listener)
                time.sleep(0.01)
            except:
                break
            if self._flag_linster_stop.is_set():
                break

    def _start_listener_thread(self):
        self._listener_thread = threading.Thread(target=self._listener_task)
        self._listener_thread.start()
    def _stop_listener_thread(self):
        self._flag_linster_stop.set()
        self._listener_thread.join()
    def _loop(self):
        pass
    def run(self):
        self._init()
        self._logger.info('start')
        try:
            self._loop()
        except:
            self._logger.error('error', exc_info=sys.exc_info())
        self._deinit()
