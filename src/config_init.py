import sys
from storage import Config

if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(1)
    config = Config(sys.argv[1])
    config.sync()

