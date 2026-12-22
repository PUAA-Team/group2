from dataclasses import replace

from sqlalchemy import update

from ..administration_models import PlatformSetting
from ..administration_schemas import EffectivePlatformLimits, PlatformConfig
from ..config import MAX_DATASET_SAMPLES, MAX_DATASET_UPLOAD_MIB
from ..errors import Problem
from ..models import UserGroup
from .common import audit, commit, revision_update
from .image_files import MAX_IMAGE_ARCHIVE_ENTRIES


def platform_config(db):
    record = db.get(PlatformSetting, "platform")
    return PlatformConfig(**(record.value if record else {}))


def config_view(db, settings):
    record = db.get(PlatformSetting, "platform")
    config = platform_config(db)
    limits = EffectivePlatformLimits(
        max_upload_bytes=min(settings.max_upload_bytes, config.max_upload_mib * 1024 * 1024),
        max_samples=min(settings.max_samples, config.max_samples),
        sample_ceiling=min(settings.max_samples, MAX_DATASET_SAMPLES),
        upload_ceiling_mib=min(settings.max_upload_bytes // (1024 * 1024), MAX_DATASET_UPLOAD_MIB),
        archive_entry_ceiling=MAX_IMAGE_ARCHIVE_ENTRIES,
        password_reset_code_minutes=password_reset_minutes(config, settings),
        worker_credential_days=credential_days(config, settings),
    )
    return {**config.model_dump(), "effective": limits.model_dump(), "revision": record.revision if record else 1}


def password_reset_minutes(config, settings):
    return config.password_reset_code_minutes if config.password_reset_code_minutes is not None else settings.password_reset_code_minutes


def credential_days(config, settings):
    return config.worker_credential_days if config.worker_credential_days is not None else settings.worker_credential_days


def lock_platform_settings(db):
    """锁定平台配置行并刷新当前值；提交限流与 Worker 领取使用同一把平台锁。"""
    record = db.get(PlatformSetting, "platform")
    if record is None:
        return None
    db.execute(update(PlatformSetting).where(PlatformSetting.id == "platform")
        .values(revision=PlatformSetting.revision).execution_options(synchronize_session=False))
    db.refresh(record)
    return record


def save_config(db, settings, actor, payload, expected):
    current = platform_config(db)
    changes = payload.model_dump(exclude_unset=True)
    if "default_group_id" in changes and payload.default_group_id and not db.get(UserGroup, payload.default_group_id):
        raise Problem(422, "VALIDATION_ERROR", "默认用户组不存在")
    if "max_samples" in changes and payload.max_samples != current.max_samples and payload.max_samples > settings.max_samples:
        raise Problem(422, "SETTINGS_RUNTIME_LIMIT", f"当前运行时最多允许 {settings.max_samples:,} 条样本")
    if "max_upload_mib" in changes and payload.max_upload_mib != current.max_upload_mib and payload.max_upload_mib * 1024 * 1024 > settings.max_upload_bytes:
        raise Problem(422, "SETTINGS_RUNTIME_LIMIT", "单文件配置超过当前运行时接收限制")
    record = db.get(PlatformSetting, "platform")
    revision_update(db, record, {"value": {**current.model_dump(), **changes}}, expected)
    audit(db, actor, "settings.update", "platform")
    commit(db)
    return config_view(db, settings)


def dataset_limits(db, settings):
    config = platform_config(db)
    return replace(settings, max_upload_bytes=min(settings.max_upload_bytes, config.max_upload_mib * 1024 * 1024),
                   max_samples=min(settings.max_samples, config.max_samples))
