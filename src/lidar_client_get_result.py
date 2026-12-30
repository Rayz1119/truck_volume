import sys
from datetime import datetime

import grpc
import volume_pb2
import volume_pb2_grpc

def run(req_id):
    addr = "localhost:10000"
    channel = grpc.insecure_channel(addr)
    stub = volume_pb2_grpc.LidarServiceStub(channel=channel)
    resp = stub.Status(volume_pb2.StatusReq(req_id=req_id))
    
    print('resp:{}'.format(resp))

if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(0)
    run(sys.argv[1])