"""半场内的量能状态和相邻窗口价格变化。"""

from statistics import median

from app.domain.volume_windows import (
    RECENT_WINDOW_MINUTES,
    VOLUME_RATIO_THRESHOLDS,
    classify_volume_ratio,
    volume_sample,
)


def half_minutes(times: list[str]) -> list[str]:
    return times if times[-1] <= "11:30" else [t for t in times if t >= "13:01"]


def flow_ranges(times: list[str]) -> dict[str, tuple[str, str]]:
    """以截止分钟为锚，取最近三个相邻完整五分钟段。"""
    half = half_minutes(times)
    return {half[i]: (half[i - 4], half[i]) for i in reversed(range(len(half) - 1, 3, -5)[:3])}


def _motion(data: dict, day: str, half: list[str], start: int, size: int) -> dict:
    minutes = half[start : start + size]
    sample = volume_sample(data, day, minutes)
    result = {"start": minutes[0], "end": minutes[-1], **sample}
    if "reason" in sample:
        return result
    rows = data["sessions"][day]
    p0 = rows.get(half[start - 1], {}).get("close") if start else rows[minutes[0]].get("open")
    if not p0:
        return {**result, "reason": "起点价格缺失"}
    change = (rows[minutes[-1]]["close"] / p0 - 1) * 10000
    return {
        **result,
        "change_bp": change,
        "speed": change / size,
        "bp_per_100m_cny": change * 1e8 / sample["amount_cny"],
    }


def price_motion(data: dict, day: str, times: list[str]) -> list[dict]:
    half = half_minutes(times)
    results = []
    for size in RECENT_WINDOW_MINUTES:
        start = len(half) - size
        if start < 0:
            results.append({"minutes": size, "reason": "本半场分钟不足"})
            continue
        current = _motion(data, day, half, start, size)
        previous = _motion(data, day, half, start - size, size) if start >= size else {}
        if "speed" in current and "speed" in previous:
            current["acceleration"] = (current["speed"] - previous["speed"]) / size
        else:
            current["acceleration_gap"] = previous.get("reason", "缺少相邻完整前窗")
        results.append({"minutes": size, **current, "previous_speed": previous.get("speed")})
    return results


def volume_phases(data: dict, day: str, previous: str | None, times: list[str]) -> list[dict]:
    """半场开盘锚定，按完整五分钟更新。缺口重置，回落沿用高量前基准。"""
    half = half_minutes(times)
    history: list[float] = []
    baseline = None
    direction = ""
    streak = 0
    cooling = False
    normal_count = 0
    sequence_start = 0
    result = []
    for start in range(0, len(half) - 4, 5):
        minutes = half[start : start + 5]
        sample = volume_sample(data, day, minutes)
        row = {"start": minutes[0], "end": minutes[-1], **sample}
        result.append(row)
        if "reason" in sample:
            history.clear()
            baseline, direction, streak, cooling, normal_count = None, "", 0, False, 0
            sequence_start = 0
            continue
        q = sample["volume_shares"]
        prior = volume_sample(data, previous, minutes) if previous else {}
        if prior and "reason" not in prior:
            row["yesterday_ratio"] = q / prior["volume_shares"]
            row["yesterday_label"] = classify_volume_ratio(row["yesterday_ratio"])
        else:
            row["yesterday_gap"] = prior.get("reason", "缺少上一交易日")
        ratio = q / history[-1] if history else None
        row["local_ratio"] = ratio
        row["local_label"] = classify_volume_ratio(ratio)
        if len(history) - sequence_start >= 2:
            if history[-2] < history[-1] < q:
                row["sequence"] = "连续三窗增加"
            elif history[-2] > history[-1] > q:
                row["sequence"] = "连续三窗减少"
        if len(history) >= 3:
            candidate = median(history[-3:])
            if (
                direction == "低量"
                and baseline is not None
                and q / baseline > VOLUME_RATIO_THRESHOLDS["shrink_max"]
            ):
                baseline = None
                cooling = False
            base = baseline or candidate
            level = q / base
            new_direction = ""
            if level >= VOLUME_RATIO_THRESHOLDS["expand_min"]:
                new_direction = "高量"
            elif level <= VOLUME_RATIO_THRESHOLDS["shrink_max"]:
                new_direction = "低量"
            cooling = new_direction == "高量" or (cooling and not new_direction)
            streak = (streak + 1 if direction == new_direction else 1) if new_direction else 0
            direction = new_direction
            normal_count = 0 if direction else normal_count + 1
            row.update(
                baseline_shares=base,
                baseline_ratio=level,
                streak=streak,
                level=("持续" if streak >= 3 else "") + (direction or "常量"),
                high_pullback=direction == "高量" and q < history[-1],
            )
            # 三个连续常量窗形成新的可比基准，结束上一轮高量回落。
            if cooling and normal_count == 1:
                sequence_start = len(history)
                row.pop("sequence", None)
            if normal_count >= 3:
                cooling = False
            baseline = base if direction or cooling else None
        history.append(q)
    return result
