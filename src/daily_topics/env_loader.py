"""零外部依赖 .env 文件轻量加载器（系统环境变量优先，绝不打印凭据）。"""

from __future__ import annotations

import os
from pathlib import Path


def load_dotenv_file(path: str | Path = ".env") -> bool:
    """加载本地 .env 到进程环境变量（仅填充当前未设置的键，绝不覆盖显式环境变量）。"""
    env_path = Path(path)
    if not env_path.is_file():
        return False

    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False

    loaded_any = False
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        if key not in os.environ or not os.environ[key].strip():
            os.environ[key] = value
            loaded_any = True
    return loaded_any