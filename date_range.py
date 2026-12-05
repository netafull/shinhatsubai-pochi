"""発売日（launch_date）として受け付ける範囲。aggregate.py（データの入口）と app.py（表示）で共有する。

書式（YYYY-MM-DD）が正しいだけでは 2099-12-31 のような誤った日付も通ってしまうため、
「2020-01-01 以上、かつ 今日（JST）+ 120日 以下」に限る。
"""
import datetime

JST = datetime.timezone(datetime.timedelta(hours=9))

# 発売日の下限（これより前は誤データとみなす）
MIN_LAUNCH_DATE = "2020-01-01"
# 発売日の上限は「今日 + この日数」。発売予定は先行発表で数週間〜数か月先まで入りうるので余裕を持たせる
MAX_FUTURE_DAYS = 120


def jst_today():
    return datetime.datetime.now(JST).date()


def launch_date_in_range(value, today=None):
    """value が実在する YYYY-MM-DD で、かつ範囲内なら True。today は date（省略時は日本時間の今日）。"""
    if not isinstance(value, str):
        return False
    try:
        d = datetime.date.fromisoformat(value)
    except ValueError:
        return False
    if d.isoformat() != value:
        return False
    today = today or jst_today()
    return datetime.date.fromisoformat(MIN_LAUNCH_DATE) <= d <= today + datetime.timedelta(days=MAX_FUTURE_DAYS)
