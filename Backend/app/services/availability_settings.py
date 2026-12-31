from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.stock_control import SystemSetting

OUT_OF_STOCK_DISPLAY_KEY = "out_of_stock_display"
DEFAULT_OUT_OF_STOCK_DISPLAY = "show_badge"
VALID_OUT_OF_STOCK_DISPLAY_MODES = ("show_badge", "hide")


def get_availability_setting_record(db: Session) -> SystemSetting | None:
    return (
        db.query(SystemSetting)
        .filter(SystemSetting.key == OUT_OF_STOCK_DISPLAY_KEY)
        .first()
    )


def get_out_of_stock_display(db: Session) -> str:
    setting = get_availability_setting_record(db)
    if setting and setting.value in VALID_OUT_OF_STOCK_DISPLAY_MODES:
        return setting.value
    return DEFAULT_OUT_OF_STOCK_DISPLAY


def set_out_of_stock_display(db: Session, mode: str) -> SystemSetting:
    if mode not in VALID_OUT_OF_STOCK_DISPLAY_MODES:
        raise ValueError(
            f"Unsupported display mode '{mode}'. Choose 'show_badge' or 'hide'."
        )
    now = datetime.now(timezone.utc)
    setting = get_availability_setting_record(db)
    if setting is None:
        setting = SystemSetting(
            key=OUT_OF_STOCK_DISPLAY_KEY,
            value=mode,
            updated_at=now,
            sync_status="pending",
        )
        db.add(setting)
    else:
        setting.value = mode
        setting.updated_at = now
        setting.sync_status = "pending"
        db.add(setting)
    db.flush()
    return setting
