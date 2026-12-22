"""Public, commit-pinned Hugging Face intake for experiment workflows."""
from pathlib import PurePosixPath
from urllib.parse import urlsplit
import re
from time import monotonic

import httpx

from ..database import new_id
from ..errors import Problem
from ..models import Dataset
from .common import audit
from .dataset_mapping import normalize_upload
from .datasets import store_versions
from .hf_datasets import source_url


def allowed_redirect(url):
    host = (url.host or "").lower()
    allowed = host in {
        "huggingface.co", "cdn-lfs.huggingface.co", "cdn-lfs.hf.co", "cas-bridge.xethub.hf.co",
    } or bool(re.fullmatch(r"cdn-lfs-(?:us|eu)-[0-9]+\.hf\.co", host))
    parts = urlsplit(str(url))
    return url.scheme == "https" and url.port in (None, 443) and allowed and not (
        parts.username or parts.password or parts.fragment
    )


def fetch_public(settings, payload, max_bytes, *, transport=None):
    # Never follow arbitrary redirects, accept credentials, or forward a token.
    initial = source_url(payload.repo_id, payload.file_path, payload.revision)
    url = httpx.URL(initial)
    seen_commit = None
    deadline = monotonic() + 45
    options = {"proxy": settings.hf_proxy_url, "trust_env": False,
               "headers": {"Accept-Encoding": "identity"},
               "timeout": httpx.Timeout(15.0, connect=8.0)}
    if transport is not None:
        options.update(transport=transport, proxy=None)
    try:
        with httpx.Client(**options) as client:
            for _ in range(5):
                if monotonic() >= deadline:
                    break
                if not allowed_redirect(url):
                    raise Problem(422, "HF_DESTINATION_UNSAFE", "远端重定向不属于允许的 Hugging Face 服务")
                with client.stream("GET", url) as response:
                    commit = response.headers.get("x-repo-commit")
                    if commit and commit != payload.revision:
                        raise Problem(409, "HF_SOURCE_CHANGED", "文件所处提交与确认的版本不一致")
                    seen_commit = commit or seen_commit
                    if response.is_redirect:
                        if not response.headers.get("location"):
                            break
                        url = url.join(response.headers["location"])
                        continue
                    if response.status_code in {401, 403, 404}:
                        raise Problem(422, "HF_FILE_UNAVAILABLE", "文件不可访问，请检查公开仓库、提交和路径")
                    response.raise_for_status()
                    if response.headers.get("content-encoding", "identity").lower() not in {"", "identity"}:
                        raise Problem(422, "INVALID_HF_SOURCE", "公开文件响应不能使用未预期的传输编码")
                    if seen_commit != payload.revision:
                        raise Problem(422, "HF_COMMIT_UNVERIFIED", "远端未确认文件所属的提交")
                    if int(response.headers.get("content-length", "0")) > max_bytes:
                        raise Problem(413, "FILE_TOO_LARGE", "远程文件超过当前上传上限")
                    data = bytearray()
                    for chunk in response.iter_bytes():
                        if monotonic() >= deadline:
                            raise Problem(502, "HF_CONNECTION_ERROR", "Hugging Face 下载超时，请稍后重试")
                        if len(data) + len(chunk) > max_bytes:
                            raise Problem(413, "FILE_TOO_LARGE", "远程文件超过当前上传上限")
                        data.extend(chunk)
                    if not data:
                        raise Problem(422, "INVALID_HF_SOURCE", "远程文件为空")
                    return bytes(data), {"repo_id": payload.repo_id, "file_path": payload.file_path,
                                         "revision": payload.revision, "commit": seen_commit, "url": initial}
    except (ValueError, httpx.HTTPError):
        raise Problem(502, "HF_CONNECTION_ERROR", "无法读取 Hugging Face 文件，请检查网络和代理") from None
    raise Problem(502, "HF_CONNECTION_ERROR", "远程文件未能通过允许的地址下载")


def import_public(db, settings, actor, workspace_id, payload, content, source, *, finalize):
    filename, normalized, mapping, _, _ = normalize_upload(
        content, payload.task_type, PurePosixPath(payload.file_path).name, settings.max_samples, payload.column_mapping)
    provenance = {"operation": "huggingface_import", "source": source}
    if mapping:
        provenance.update(column_mapping=mapping["columns"], ignored_columns=mapping["ignored_columns"])
    dataset = Dataset(id=new_id("dat"), workspace_id=workspace_id, name=payload.name,
                      task_type=payload.task_type, description=payload.description)
    db.add(dataset)
    audit(db, actor, "datasets.create", dataset.id, workspace_id)
    db.flush()
    return store_versions(db, settings, actor, dataset, [(filename, normalized, provenance)], finalize=finalize)
