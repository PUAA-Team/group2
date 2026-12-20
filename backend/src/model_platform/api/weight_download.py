from fastapi import Response

from ..services.common import audit, commit
from ..services.file_storage import read_verified


def weight_response(request, db, actor, workspace_id, target_id, storage_key, expected_sha):
    """两个来源都校验实际返回的字节，成功记录表示控制端已批准并准备好文件。"""
    _, content, digest = read_verified(request.app.state.settings, storage_key, expected_sha,
                                       missing_message="模型权重文件缺失")
    audit(db, actor, "models.download", target_id, workspace_id, request_id=request.state.request_id)
    commit(db)
    return Response(content, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{target_id}.zip"',
        "X-Content-SHA256": digest,
    })
