import io
import zipfile

from PIL import Image

from model_platform.services.data_processors import process_data
from model_platform.services.dataset_files import parse_samples


def test_contrast_and_rotation_create_labeled_valid_images():
    picture = Image.new('RGB', (8, 8))
    for y in range(8):
        for x in range(8):
            picture.putpixel((x, y), (20 + x * 20, 30 + y * 20, 40))
    png = io.BytesIO()
    picture.save(png, format='PNG')
    source = io.BytesIO()
    with zipfile.ZipFile(source, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('labels.csv', 'filename,label\nimages/example.png,cat\n')
        archive.writestr('images/example.png', png.getvalue())

    candidates = process_data('image_classification', [{'filename': 'images/example.png', 'label': 'cat'}],
                              source.getvalue(), 'augment', {'seed': 7, 'methods': ['contrast', 'rotate']},
                              lambda index, total: None, 3)
    name, content = candidates[0][1:]
    rows, metadata = parse_samples(content, 'image_classification', name, 3)
    assert metadata['sample_count'] == 3
    assert [row['label'] for row in rows] == ['cat', 'cat', 'cat']
    assert {row['filename'] for row in rows[1:]} == {'aug/0-contrast.png', 'aug/0-rotate.png'}
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        assert archive.read('images/example.png') == png.getvalue()
        assert all(Image.open(io.BytesIO(archive.read(row['filename']))).size == (8, 8) for row in rows)
