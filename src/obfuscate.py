import argparse
import concurrent.futures
import pathlib
import logging
import os
import sys
import subprocess
import shutil
import time

import pyarmor.cli.hdinfo as hdinfo
from pyarmor.cli.core import Pytransform3

def execute_cmd(args):
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, 
            stderr=subprocess.PIPE
        )
    try: 
        out, err = proc.communicate()
    except:
        proc.kill()
        out, err = proc.communicate()
    return proc.returncode, out, err

def obfuscate(path, outpath='dist', bind=False, mcid='', platform='', max_workers=None):
    ts_start = time.time()
    if bind and not mcid:
        mcid = Pytransform3.get_hd_info(hdinfo.GROUP_LICENSE_MACHINE_FLAG).decode('utf-8')
    print('start, bind:{}, mcid:{}, platform:{}'.format(bind, mcid, platform))
    path = os.path.abspath(os.path.normpath(path))
    outpath = os.path.abspath(os.path.normpath(outpath))
    if not os.path.exists(outpath):
        os.makedirs(outpath, exist_ok=True)
    print('generate runtime ...')
    cmd_args = ['pyarmor', 'gen']
    if bind:
        cmd_args += ['-b', mcid]
    if platform:
        cmd_args += ['--platform', platform]
    cmd_args += ['runtime', '-O', outpath]
    execute_cmd(cmd_args)

    print('handle scripts ...')
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=max_workers)
    future_list = []
    file_cnt = 0
    for root, dirs, files in os.walk(path):
        
        if root.find('__pycache__') >= 0:
            print('skip %s'%root)
            continue
        cnt = 0
        for name in files:
            fullname = os.path.join(root, name)
            size = os.stat(fullname).st_size
            if os.path.splitext(name)[1] == '.py' and size > 0:
                print('handle %s ...'%fullname)
                # if platform:
                #     cmd = 'pyarmor gen --platform %s %s -O %s --use-runtime=%s'%(
                #         platform, fullname, root.replace(path, outpath), 
                #         outpath)
                # else:
                #     cmd = 'pyarmor gen %s -O %s --use-runtime=%s'%(
                #         fullname, root.replace(path, outpath), 
                #         outpath)
                cmd = 'pyarmor gen %s -O %s --use-runtime=%s'%(
                        fullname, root.replace(path, outpath), 
                        outpath)
                # print(cmd)
                future = executor.submit(execute_cmd, cmd.split(' '))
                future_list.append((fullname, future))
                # res = execute_cmd(cmd.split(' '))
                # if res[0]:
                #     print('failed:%s'%res[2])
                file_cnt += 1
                continue
            dest = fullname.replace(path, outpath)
            dest_dir = os.path.dirname(dest)
            if not os.path.exists(dest_dir):
                os.makedirs(dest_dir, exist_ok=True)
            print('copy %s ...'%fullname)
            shutil.copy(fullname, dest)
        # if cnt > 0:
        #     print('handle scripts in %s'%root)
        #     cmd = 'pyarmor gen %s -O %s --use-runtime=%s'%(os.path.join(root, '*.py'),
        #         root.replace(path, outpath), outpath)
        #     print(cmd)
        #     execute_cmd(cmd)
    failed = 0
    for filename, future in future_list:
        res = future.result()
        if res[0]:
            print('%s, failed:%s'%(filename, res[2]))
            failed += 1
        else:
            print('%s, finish'%(filename))
    executor.shutdown()
    print('total:%d, failed:%d, timecost:%f'%(file_cnt, failed, time.time() - ts_start))

if __name__ == '__main__':
    parser = argparse.ArgumentParser('data_ananlyse')
    parser.add_argument('path', type=pathlib.Path)
    parser.add_argument('out', type=pathlib.Path)
    parser.add_argument('-b', action='store_true', dest='bind')
    parser.add_argument('--mcid', type=str)
    parser.add_argument('--platform', type=str, default='')
    parser.add_argument('-j', type=int, help='max workers', dest='max_workers', default=0)
    args = parser.parse_args()
    max_workers = args.max_workers if args.max_workers > 0 else None
    obfuscate(args.path, args.out, bind=args.bind, mcid=args.mcid,
              platform=args.platform, max_workers=max_workers)