"""Windows 零黑框静默后台运行包装器（配合 pythonw.exe 由任务计划程序调用）。"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import sys
import traceback


def main() -> int:
    project_root = Path(__file__).resolve().parent.parent
    src_dir = project_root / "src"
    os.chdir(project_root)
    if str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))

    log_path = project_root / "logs" / "automation.log"
    args = list(sys.argv[1:])
    if "--log-file" not in args:
        args.extend(["--log-file", str(log_path)])

    try:
        from daily_topics.__main__ import main as cli_main

        return int(cli_main(args))
    except Exception:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            filename=str(log_path),
            level=logging.ERROR,
            format="%(asctime)s [%(levelname)s] run_local_job: %(message)s",
            encoding="utf-8",
            force=True,
        )
        logging.error("静默任务执行异常 (args=%s):\n%s", args, traceback.format_exc())
        return 1


if __name__ == "__main__":
    raise SystemExit(main())