'''
Created on 2023年4月10日

@author: Ray Zhang
'''
import logging
import time
class StopWatch():
    def __init__(self):
        self.ts = 0
        self.time_cost = 0
    def start(self):
        self.ts = time.time()
    def stop(self):
        self.time_cost = time.time() - self.ts
    def time_used(self):
        return time.time() - self.ts

def get_logger(format='%(asctime)s: %(name)s->%(funcName)s [%(levelname)s] %(message)s', level=logging.DEBUG):
    formatter = logging.Formatter(format)
    formatter.default_msec_format = '%s,%07.3f'
    handler = logging.StreamHandler()
    handler.setLevel(level)
    handler.setFormatter(formatter)
    logger = logging.getLogger('main')
    logger.addHandler(handler)
    logger.setLevel(level)
    return logger
