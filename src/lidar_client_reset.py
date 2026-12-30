import argparse
import logging
import sys
from datetime import datetime

import grpc
import volume_pb2
import volume_pb2_grpc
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

def reset(logger):
    addr = "localhost:10000"
    channel = grpc.insecure_channel(addr)
    stub = volume_pb2_grpc.LidarServiceStub(channel=channel)
    req = volume_pb2.Emptypb()
    resp = stub.Reset(req)
    logger.info('resp:{}'.format(resp))


if __name__ == '__main__':
    logger = get_logger()
    reset(logger)