from types import SimpleNamespace

import httpx
import pytest

from model_platform.config import Settings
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

@pytest.mark.parametrize("configured", [None, "", "http://127.0.0.1:7890"])
def test_import_client_uses_only_the_explicit_hf_proxy(monkeypatch, tmp_path, configured):
    from model_platform.services import hf_datasets

    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:7891")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:7891")
    if configured is None:
        monkeypatch.delenv("MT_HF_PROXY_URL", raising=False)
    else:
        monkeypatch.setenv("MT_HF_PROXY_URL", configured)
    content = b"text,label\nhello,yes\n"
    client = httpx.Client
    options = []

    def make_client(**kwargs):
        options.append((kwargs.pop("proxy"), kwargs["trust_env"]))
        return client(**kwargs, transport=httpx.MockTransport(lambda request:
            httpx.Response(200, content=content)))

    monkeypatch.setattr(hf_datasets.httpx, "Client", make_client)
    data, _ = fetch_hf_file(Settings(runtime_dir=tmp_path, database_url=None), "team/samples", "train.csv", "main", 100)
    assert data == content
    assert options == [(configured or None, False)]
