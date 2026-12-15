"""应用配置：统一从 server/.env 读取，不把连接串和密钥写死在代码里。"""

from functools import lru_cache
import os
from pathlib import Path

from dotenv import load_dotenv

# server/ 目录（app/core/config.py 的上两级）
SERVER_DIR = Path(__file__).resolve().parents[2]
# load_dotenv 默认不覆盖已存在的系统环境变量，便于运行时临时覆盖
load_dotenv(SERVER_DIR / ".env")


class Settings:
    """业务后端运行参数（默认值与 docs/01、docs/04 保持一致）。"""

    def __init__(self) -> None:
        self.database_url: str = os.getenv(
            "DATABASE_URL",
            "mysql+pymysql://root:campusguard@127.0.0.1:3306/campusguard?charset=utf8mb4",
        )
        self.jwt_secret: str = os.getenv("JWT_SECRET", "dev-secret-change-me")
        self.jwt_algorithm: str = "HS256"
        self.jwt_expire_seconds: int = int(os.getenv("JWT_EXPIRE_SECONDS", "28800"))
        self.app_host: str = os.getenv("APP_HOST", "0.0.0.0")
        self.app_port: int = int(os.getenv("APP_PORT", "8000"))
        # 登录锁定规则（docs/05 §3）：连续失败 5 次锁 10 分钟
        self.login_max_fail: int = 5
        self.login_lock_minutes: int = 10


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
