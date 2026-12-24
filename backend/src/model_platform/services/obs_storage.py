"""私有 OBS 副本。仅接受服务端配置，SDK 异常与密钥均留在进程内。"""
from contextlib import closing
from dataclasses import dataclass, field
from hashlib import sha256
import os
import re

from ..errors import Problem


@dataclass(frozen=True)
class ObsStorage:
    bucket: str
    region: str
    ak: str = field(repr=False)
    sk: str = field(repr=False)

    @classmethod
    def configured(cls):
        bucket = os.getenv("MT_OBS_BUCKET", "").strip()
        region = os.getenv("MT_OBS_REGION", "cn-north-4").strip()
        ak = os.getenv("MT_OBS_AK", "").strip()
        sk = os.getenv("MT_OBS_SK", "").strip()
        if (ak and sk and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket)
                and re.fullmatch(r"[a-z][a-z0-9-]{1,30}", region)):
            return cls(bucket, region, ak, sk)
        return None

    @property
    def audit_action(self):
        # 换桶后不沿用其他桶的校验记录。
        scope = sha256(f"{self.region}/{self.bucket}".encode()).hexdigest()[:16]
        return f"dataset_versions.obs_backup.{scope}"

    def _client(self):
        from obs import ObsClient
        import certifi
        client = ObsClient(access_key_id=self.ak, secret_access_key=self.sk,
                           server=f"https://obs.{self.region}.myhuaweicloud.com",
                           ssl_verify=certifi.where(), is_signature_negotiation=False, signature="obs",
                           timeout=10, max_retry_count=1)
        client.context.check_hostname = True
        return client

    def verified_copy(self, key, size, digest, *, upload=None):
        """可选上传，然后按期望长度限制读回量，校验原始字节。"""
        try:
            with closing(self._client()) as client:
                if upload is not None:
                    _check(client.putContent(self.bucket, key, upload))
                result = client.getObject(self.bucket, key)
                _check(result)
                with closing(result.body.response) as stream:
                    data = stream.read(size + 1)
        except Problem:
            raise
        except Exception:
            raise Problem(502, "OBS_UNAVAILABLE", "连接华为云 OBS 失败，请检查服务配置和网络后重试") from None
        if len(data) != size or sha256(data).hexdigest() != digest:
            raise Problem(502, "OBS_INTEGRITY", "云端副本校验失败，请重新备份")
        return data


def _check(result):
    if result.status in (401, 403):
        raise Problem(502, "OBS_DENIED", "OBS 拒绝访问，请管理员检查访问密钥和桶策略")
    if result.status == 404:
        raise Problem(502, "OBS_MISSING", "云端副本或桶不存在，请核对桶配置后重新备份")
    if not 200 <= result.status < 300:
        raise Problem(502, "OBS_UNAVAILABLE", "OBS 请求失败，请稍后重试")
