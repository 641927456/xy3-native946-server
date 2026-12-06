"""本机副本（松风演练 / 回声试场）的阵容，纯数据。

和 native946_dungeon_route_plan 一样：只读 json，工作台「任务管理」直接加载，
看到的就是服务端真正在打的阵容。工作台改动写进
native946_local_dungeon_overrides.json，按场次叠加，文件不存在时行为不变。

wave  = (场次名, roster, 首个单位的法术间隔)
unit  = (名称, 造型, 血量倍数[, 数量])
        血量 = max(15, 主角攻击 × 血量倍数)
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OVERRIDES = ROOT / 'native946_local_dungeon_overrides.json'

# Each wave gives a title, a roster of (label, client shape, health in
# ordinary attacks), and the casting interval of the first actor.
DUNGEONS = {
    'pine_drill': {
        'name': '松风演练',
        'level': 1,
        'experience': 160,
        'gold': 40,
        'waves': (
            ('巡场', (('木牌阵兵', 2108, 1), ('木牌阵兵', 2107, 1)), 0),
            ('校阵', (('鸣哨阵兵', 2052, 3), ('护旗阵兵', 2107, 1)), 3),
            ('守旗', (('守旗阵兵', 2090, 5), ('持旗阵兵', 2108, 2)), 2),
        ),
    },
    'echo_court': {
        'name': '回声试场',
        'level': 30,
        'experience': 560,
        'gold': 100,
        'waves': (
            ('试音', (('引音兽', 3196, 2), ('回音兽', 2090, 2)), 3),
            ('稳阵', (('护铃兽', 3327, 3), ('循声兽', 3196, 2)), 0),
            ('止鸣', (('鸣阵兽', 2090, 6), ('回音兽', 3196, 2)), 2),
        ),
    },
}


def _unit(unit):
    if not isinstance(unit, (list, tuple)) or len(unit) < 2:
        raise ValueError('阵容条目至少要有名称和造型')
    name = str(unit[0] or '')
    shape = int(unit[1])
    blows = max(1, int(unit[2])) if len(unit) > 2 and unit[2] is not None else 1
    count = 1
    if len(unit) > 3 and unit[3]:
        count = max(1, min(int(unit[3]), 10))
    if count == 1:
        return (name, shape, blows)
    return (name, shape, blows, count)


def apply_overrides(dungeons=None):
    """把工作台写出的阵容覆盖叠加上去；文件不存在或损坏时原样返回。"""
    dungeons = DUNGEONS if dungeons is None else dungeons
    try:
        doc = json.loads(OVERRIDES.read_text('utf8'))
    except (OSError, ValueError):
        return dungeons
    patches = (doc or {}).get('dungeons') or {}
    if not isinstance(patches, dict):
        return dungeons
    for key, waves in patches.items():
        design = dungeons.get(key)
        if not isinstance(design, dict):
            continue
        current = list(design['waves'])
        for raw_index, patch in (waves or {}).items():
            try:
                position = int(raw_index)
            except (TypeError, ValueError):
                continue
            if not 0 <= position < len(current) or not isinstance(patch, dict):
                continue
            title, roster, interval = current[position]
            if isinstance(patch.get('title'), str) and patch['title']:
                title = patch['title']
            if isinstance(patch.get('interval'), int):
                interval = patch['interval']
            rows = patch.get('roster')
            if isinstance(rows, list) and rows:
                try:
                    roster = tuple(_unit(unit) for unit in rows)
                except (TypeError, ValueError):
                    pass          # 手改坏的覆盖只丢这一场，不拖垮整个副本
            current[position] = (title, roster, interval)
        design['waves'] = tuple(current)
    return dungeons


DUNGEONS = apply_overrides(DUNGEONS)
