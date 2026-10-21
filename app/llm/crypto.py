"""API Key 加密：用环境变量里的主密钥（Fernet）加密存储，只在运行时解密，不写日志。"""

import base64
import os

from cryptography.fernet import Fernet, InvalidToken


class EncryptionError(RuntimeError):
    pass


def _fernet() -> Fernet:
    raw = os.environ.get("MODEL_SECRET_KEY", "").strip()
    if not raw:
        raise EncryptionError("未设置 MODEL_SECRET_KEY 环境变量")
    try:
        key = base64.urlsafe_b64decode(raw + "==")
        if len(key) != 32:
            raise ValueError
    except Exception:
        raise EncryptionError("MODEL_SECRET_KEY 格式无效（应为 base64url 编码的 32 字节）")
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(ciphertext: str) -> str:
    try:
        return _fernet().decrypt(ciphertext.encode()).decode()
    except InvalidToken as exc:
        raise EncryptionError("解密失败：主密钥不匹配或数据已损坏") from exc


def generate_key() -> str:
    """生成一个随机主密钥；只在初次部署时调用一次。"""
    return base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode()
