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
        # 算法内部接口（docs/04 §8）：共享头 X-Internal-Token 与健康检查展示的 GPU 名称
        self.internal_token: str = os.getenv("INTERNAL_TOKEN", "campusguard-internal-dev-token")
        self.app_gpu_name: str | None = os.getenv("APP_GPU_NAME") or None
        # WebSocket 超时扫描间隔（秒，docs/04 §9）：默认 5，非正数/非法回退 5
        try:
            scan_sec = float(os.getenv("WS_TIMEOUT_SCAN_SEC", "5"))
        except ValueError:
            scan_sec = 5.0
        self.ws_timeout_scan_sec: float = scan_sec if scan_sec > 0 else 5.0
        # 摄像头心跳超时与扫描间隔（docs/04 §8）：非法或非正数回退默认 90/10
        try:
            hb_timeout = float(os.getenv("CAMERA_HEARTBEAT_TIMEOUT_SEC", "90"))
        except ValueError:
            hb_timeout = 90.0
        try:
            hb_scan = float(os.getenv("CAMERA_HEARTBEAT_SCAN_SEC", "10"))
        except ValueError:
            hb_scan = 10.0
        self.camera_heartbeat_timeout_sec: float = hb_timeout if hb_timeout > 0 else 90.0
        self.camera_heartbeat_scan_sec: float = hb_scan if hb_scan > 0 else 10.0


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
