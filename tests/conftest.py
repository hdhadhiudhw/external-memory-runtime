import os
import sys

# 让 tests/ 能在不安装的情况下 import runtime
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
