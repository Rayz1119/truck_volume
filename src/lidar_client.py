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

def run(logger, sess_name = None, direction='in', plate=''):
    addr = "localhost:10000"
    channel = grpc.insecure_channel(addr)
    stub = volume_pb2_grpc.LidarServiceStub(channel=channel)
    req_id = sess_name
    if not req_id:
        req_id = datetime.now().strftime('%Y%m%d%H%M%S_%f')
    req = volume_pb2.StartReq(req_id=req_id, plate_number=plate,
            direction= 1 if direction == 'in' else 2)
    if logger:
        logger.debug('req_id:%s'%req_id)
    resp = stub.Start(req)
    logger.info('resp:{}'.format(resp))


if __name__ == '__main__':
    logger = get_logger()
    parser = argparse.ArgumentParser('lidar_client')
    parser.add_argument('name', nargs='?', type=str, default='')
    parser.add_argument('--plate', type=str, default='')
    parser.add_argument('--direction', type=str, default='in', metavar='in|out')
    args = parser.parse_args()
    if args.direction not in ['in', 'out']:
        print('invalid direction')
        sys.exit()
    run(logger, args.name, args.direction, plate=args.plate)