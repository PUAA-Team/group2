"""从 Hugging Face 数据集仓库导入单个受支持文件。"""
import hashlib
import re
from pathlib import PurePosixPath
from urllib.parse import quote

import httpx

from ..errors import Problem


REPO_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}\Z')
REVISION = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,99}\Z')


def source_url(repo_id, file_path, revision):
    path = PurePosixPath(file_path)
    if not REPO_ID.fullmatch(repo_id) or not REVISION.fullmatch(revision):
        raise Problem(422, 'INVALID_HF_SOURCE', '请填写数据集仓库名和版本，例如 org/name、main')
    if (path.is_absolute() or not file_path or '\\' in file_path or ':' in file_path or
            any(part in {'', '.', '..'} for part in file_path.split('/')) or len(file_path) > 240):
        raise Problem(422, 'INVALID_HF_SOURCE', '请填写仓库内的文件路径，例如 data/train.csv')
    return f'https://huggingface.co/datasets/{repo_id}/resolve/{quote(revision)}/{quote(file_path, safe="/")}'


def fetch_hf_file(settings, repo_id, file_path, revision, max_bytes, *, transport=None):
    url = source_url(repo_id, file_path, revision)
    options = {'proxy': settings.hf_proxy_url, 'trust_env': False, 'follow_redirects': True,
               'timeout': httpx.Timeout(30.0, connect=10.0)}
    if transport is not None:
        options['transport'] = transport
        options['proxy'] = None
    try:
        with httpx.Client(**options) as client, client.stream('GET', url) as result:
            if result.status_code == 404:
                raise Problem(422, 'HF_FILE_NOT_FOUND', '找不到仓库文件，请检查仓库名、版本和文件路径')
            if result.status_code in {401, 403}:
                raise Problem(422, 'HF_FILE_PRIVATE', '仓库文件不可访问，请选择公开数据集文件')
            result.raise_for_status()
            if int(result.headers.get('content-length', '0')) > max_bytes:
                raise Problem(413, 'FILE_TOO_LARGE', '远程文件超过当前上传上限，请选择较小的文件')
            chunks, size = [], 0
            for chunk in result.iter_bytes():
                size += len(chunk)
                if size > max_bytes:
                    raise Problem(413, 'FILE_TOO_LARGE', '远程文件超过当前上传上限，请选择较小的文件')
                chunks.append(chunk)
            content = b''.join(chunks)
            commit = next((item.headers['x-repo-commit'] for item in (result, *result.history)
                           if 'x-repo-commit' in item.headers), None)
    except Problem:
        raise
    except (httpx.HTTPError, ValueError):
        raise Problem(502, 'HF_CONNECTION_ERROR', '无法读取 Hugging Face 文件，请联系管理员检查网络或代理设置') from None
    if not content:
        raise Problem(422, 'INVALID_HF_SOURCE', '远程文件为空，请选择包含样本的文件')
    return content, {'repo_id': repo_id, 'file_path': file_path, 'revision': revision,
                     'commit': commit, 'sha256': hashlib.sha256(content).hexdigest(), 'url': url}
