"""仓库根目录快捷启动脚本（无需手动配置 PYTHONPATH）。"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from sch_doctor.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
