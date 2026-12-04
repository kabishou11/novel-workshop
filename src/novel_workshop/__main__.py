"""``python -m novel_workshop`` 等同于 ``novel-workshop``。"""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
