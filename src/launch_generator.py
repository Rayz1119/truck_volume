import os
import sys
def launch_generate(templete_file, sn_h, sn_v, outpath):
    if not os.path.exists(templete_file):
        return False
    with open(templete_file, mode='rt') as fp:
        templete = fp.read()
    fp = open(outpath, mode='wt')
    fp.write(templete.format(sn_h=sn_h, sn_v=sn_v))

if __name__ == '__main__':
    if len(sys.argv) < 5:
        print('launch_gentrator template_file sn_h sn_v outpath')
        exit(1)
    launch_generate(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4])

