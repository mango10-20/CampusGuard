"""密码哈希与 JWT 签发/解析（docs/01：bcrypt + PyJWT HS256）。"""

from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from app.core.config import settings


def hash_password(plain: str) -> str:
    """生成 bcrypt 哈希（$2b$ 前缀），入库前调用。"""
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    """比对明文与 bcrypt 哈希；bcrypt 5.x 对超过 72 字节的输入会抛 ValueError，按不匹配处理。"""
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user_id: int) -> str:
    """签发访问 token：claims 只放 sub/iat/exp，权限每次从数据库实时取。"""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(seconds=settings.jwt_expire_seconds),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict:
    """校验签名与过期时间；过期抛 jwt.ExpiredSignatureError，其他非法抛 jwt.InvalidTokenError。"""
    return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
