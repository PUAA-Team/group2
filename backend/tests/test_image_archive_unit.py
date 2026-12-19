import hashlib
import io
import tarfile
import zipfile

import pytest

from model_platform.errors import Problem
from model_platform.services.dataset_mapping import inspect_columns, normalize_upload
from model_platform.services.presets import preset_content


def image_tar(mode='w:gz', renamed=False):
    _, source = preset_content('image_classification')
    result = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(source)) as original, tarfile.open(fileobj=result, mode=mode) as archive:
        for name in original.namelist():
            content = original.read(name)
            if renamed and name == 'labels.csv':
                content = content.replace(b'filename,label', b'path,category')
            entry = tarfile.TarInfo(name)
            entry.size = len(content)
            archive.addfile(entry, io.BytesIO(content))
    return result.getvalue()


@pytest.mark.parametrize('filename,mode', [('images.tar', 'w'), ('images.tar.gz', 'w:gz'), ('images.tgz', 'w:gz')])
def test_tar_image_import_becomes_valid_zip_with_source_record(filename, mode):
    source = image_tar(mode)
    inspected = inspect_columns(source, 'image_classification', filename, 100)
    assert inspected['columns'] == ['filename', 'label']
    assert inspected['source_sha256'] == hashlib.sha256(source).hexdigest()
    name, converted, provenance, rows, metadata = normalize_upload(source, 'image_classification', filename, 100)
    assert name == 'converted.zip' and metadata['format'] == 'zip'
    assert rows and provenance['source']['filename'] == filename
    assert provenance['source']['sha256'] == inspected['source_sha256']
    with zipfile.ZipFile(io.BytesIO(converted)) as archive:
        assert archive.read('labels.csv').startswith(b'filename,label')


def test_tar_field_mapping_preserves_original_source():
    source = image_tar(renamed=True)
    name, _, provenance, rows, _ = normalize_upload(source, 'image_classification', 'raw.tar.gz', 100,
                                                     {'filename': 'path', 'label': 'category'})
    assert name == 'mapped.zip' and rows
    assert provenance['source']['filename'] == 'raw.tar.gz'
    assert provenance['archive_conversion'] is True


@pytest.mark.parametrize('name,kind', [('../outside.png', 'file'), ('link.png', 'symlink')])
def test_tar_rejects_traversal_and_links(name, kind):
    result = io.BytesIO()
    with tarfile.open(fileobj=result, mode='w:gz') as archive:
        entry = tarfile.TarInfo(name)
        if kind == 'symlink':
            entry.type = tarfile.SYMTYPE
            entry.linkname = 'labels.csv'
            archive.addfile(entry)
        else:
            entry.size = 1
            archive.addfile(entry, io.BytesIO(b'x'))
    with pytest.raises(Problem) as error:
        normalize_upload(result.getvalue(), 'image_classification', 'bad.tar.gz', 100)
    assert error.value.code == 'INVALID_IMAGE_DATASET'
