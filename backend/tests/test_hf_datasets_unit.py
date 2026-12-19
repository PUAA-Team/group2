from types import SimpleNamespace

import httpx
import pytest

from model_platform.errors import Problem
from model_platform.services.hf_datasets import fetch_hf_file, source_url


def test_source_url_accepts_only_dataset_repo_and_safe_file_path():
    assert source_url('team/samples', 'data/train.csv', 'main') == 'https://huggingface.co/datasets/team/samples/resolve/main/data/train.csv'
    for repo, path in [('bad', 'train.csv'), ('team/samples', '../secret'), ('team/samples', '/etc/passwd'), ('team/samples', 'data\\train.csv')]:
        with pytest.raises(Problem) as error:
            source_url(repo, path, 'main')
        assert error.value.status == 422


def test_fetch_hf_file_records_source_and_enforces_size():
    content = b'text,label\nhello,yes\n'
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=content, headers={'x-repo-commit': 'abc123'}))
    settings = SimpleNamespace(hf_proxy_url=None)
    downloaded, source = fetch_hf_file(settings, 'team/samples', 'train.csv', 'main', 100, transport=transport)
    assert downloaded == content and source['commit'] == 'abc123'
    assert source['file_path'] == 'train.csv' and len(source['sha256']) == 64
    with pytest.raises(Problem) as error:
        fetch_hf_file(settings, 'team/samples', 'train.csv', 'main', 5, transport=transport)
    assert error.value.status == 413


def test_fetch_hf_file_reports_missing_file_and_network_failure():
    settings = SimpleNamespace(hf_proxy_url=None)
    missing = httpx.MockTransport(lambda request: httpx.Response(404))
    with pytest.raises(Problem) as error:
        fetch_hf_file(settings, 'team/samples', 'missing.csv', 'main', 100, transport=missing)
    assert error.value.code == 'HF_FILE_NOT_FOUND'
    private = httpx.MockTransport(lambda request: httpx.Response(403))
    with pytest.raises(Problem) as error:
        fetch_hf_file(settings, 'team/samples', 'private.csv', 'main', 100, transport=private)
    assert error.value.code == 'HF_FILE_PRIVATE'
    broken = httpx.MockTransport(lambda request: (_ for _ in ()).throw(httpx.ConnectError('offline')))
    with pytest.raises(Problem) as error:
        fetch_hf_file(settings, 'team/samples', 'train.csv', 'main', 100, transport=broken)
    assert error.value.code == 'HF_CONNECTION_ERROR'
