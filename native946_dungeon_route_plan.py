"""副本战斗阵容（纯数据）。服务端与工作台共用同一份定义。

这里只读 json，不碰网络、数据库和 codec，工作台的「任务管理」可以直接加载
本模块，看到的就是服务端真正在打的 waves。

工作台把改动写进 native946_dungeon_route_overrides.json，加载时按场次叠加，
本文件里的默认阵容不动；覆盖文件不存在时行为与之前完全一致。

wave  = (场景, 场次名, lineup, 法术间隔)
unit  = (名称, 造型, 血量倍数, 铃铛积分[, 技能编号[, 数量]])
        血量 = max(15, 主角攻击 × 血量倍数)
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OVERRIDES = ROOT / 'native946_dungeon_route_overrides.json'

_RULES = json.loads((ROOT / 'native946_activity_rules.json').read_text('utf8'))
try:
    TIANPENG = _RULES['special']['天蓬问情']
except KeyError:  # 规则表被改动时退到只认场景，不让副本入口整体崩掉
    TIANPENG = {'BaseConfig': {'Scenes': [8627, 8628, 8634]}, 'MonsterConfig': []}

# 本机已装的副本场景，和 native946_world.INSTANCE_SCENES 读的是同一份数据
try:
    SCENES = {int(key) for key in json.loads(
        (ROOT / 'native946_dungeon_scenes.json').read_text('utf8'))['scenes']}
except (OSError, ValueError, KeyError):
    SCENES = {8627, 8628, 8634}

# 天蓬问情原版阶段：GroupConfig 里 Type=2 的 7 组按 NextGroups 排下来依次是
# 天涯妖魔 / 天涯妖王 / 天兵 / 昔日天蓬 / 鬼差 / 拘魂陆判 / 终章。
# 主怪和小怪的造型、名字、技能全部取自 MonsterConfig（1 起编号），
# 工作台改这两张表后热更即可生效。
TIANPENG_PLAN = (
    ('天涯妖魔', 5, (6, 7), 3, 1),
    ('天涯妖王', 1, (8, 9), 4, 2),
    ('天兵', 10, (11, 13), 4, 2),
    ('昔日天蓬', 2, (12, 14), 5, 3),
    ('鬼差', 15, (16, 18), 5, 3),
    ('拘魂陆判', 3, (17, 19), 6, 4),
    ('终章·神秘老人', 4, (5, 6, 7), 7, 5),
)


def monster(index):
    rows = TIANPENG['MonsterConfig']
    if not 1 <= index <= len(rows):
        return None
    return rows[index - 1]


def tianpeng_waves():
    """把原版 7 场战斗排进本机已安装的副本场景（按 Scenes 顺序循环）。"""
    scenes = [s for s in TIANPENG['BaseConfig'].get('Scenes', ()) if s in SCENES]
    if not scenes:
        scenes = [8627, 8628, 8634]
    waves = []
    for order, (label, boss, minions, blows, credit) in enumerate(TIANPENG_PLAN):
        lineup = []
        main = monster(boss)
        if main is not None:
            lineup.append((main.get('Name') or label, main['Type'], blows, credit,
                           main.get('Skills') or ()))
        for index in minions:
            row = monster(index)
            if row is None:
                continue
            lineup.append((row.get('Name') or '妖魔', row['Type'], max(1, blows // 2), 0,
                           row.get('Skills') or ()))
        if not lineup:  # 规则表被清空时至少留一场能打的
            lineup = [(label, 2108, blows, credit, ())]
        waves.append((scenes[order % len(scenes)], label, tuple(lineup), 3 if order % 2 else 0))
    return tuple(waves)


# Locally authored encounters on preinstalled scenes. The battle roster entries
# describe display shape, health in ordinary attacks, and bell credit.
ROUTES = {
    25: dict(level=180, cultivation='ascension', grade='飞升180级', experience=3800, gold=480,
             waves=(
                 (8716, '巡阵', (('寻隙阵灵', 2108, 2, 1), ('护阵阵灵', 2107, 2, 1)), 0),
                 (8717, '破阵', (('回响阵灵', 2052, 3, 2), ('护阵阵灵', 2107, 2, 1)), 3),
                 (8718, '镇阵', (('镇阵幻影', 2090, 6, 4), ('回响阵灵', 2108, 2, 2)), 2),
             )),
    26: dict(level=165, cultivation='sanctification', grade='封圣165级', experience=4200, gold=520,
             waves=tianpeng_waves()),
}


def _unit(unit):
    """把覆盖文件里的数组还原成 lineup 元组，字段缺省时用默认值。"""
    if not isinstance(unit, (list, tuple)) or len(unit) < 2:
        raise ValueError('阵容条目至少要有名称和造型')
    name = str(unit[0] or '')
    shape = int(unit[1])
    blows = max(1, int(unit[2])) if len(unit) > 2 and unit[2] is not None else 1
    credit = int(unit[3]) if len(unit) > 3 and unit[3] is not None else 0
    skills = ()
    if len(unit) > 4 and unit[4]:
        skills = tuple(int(sid) for sid in unit[4])
    count = 1
    if len(unit) > 5 and unit[5]:
        count = max(1, min(int(unit[5]), 10))
    if not skills and count == 1:
        return (name, shape, blows, credit)
    return (name, shape, blows, credit, skills, count)


def apply_overrides(routes=None):
    """把工作台写出的阵容覆盖叠加上去；文件不存在或损坏时原样返回。"""
    routes = ROUTES if routes is None else routes
    try:
        doc = json.loads(OVERRIDES.read_text('utf8'))
    except (OSError, ValueError):
        return routes
    patches = (doc or {}).get('routes') or {}
    if not isinstance(patches, dict):
        return routes
    for raw_key, waves in patches.items():
        try:
            route = routes[int(raw_key)]
        except (KeyError, TypeError, ValueError):
            continue
        current = list(route['waves'])
        for raw_index, patch in (waves or {}).items():
            try:
                position = int(raw_index)
            except (TypeError, ValueError):
                continue
            if not 0 <= position < len(current) or not isinstance(patch, dict):
                continue
            scene, label, lineup, interval = current[position]
            if isinstance(patch.get('scene'), int):
                scene = patch['scene']
            if isinstance(patch.get('label'), str) and patch['label']:
                label = patch['label']
            if isinstance(patch.get('interval'), int):
                interval = patch['interval']
            rows = patch.get('lineup')
            if isinstance(rows, list) and rows:
                try:
                    lineup = tuple(_unit(unit) for unit in rows)
                except (TypeError, ValueError):
                    pass          # 手改坏的覆盖只丢这一场，不拖垮整个副本
            current[position] = (scene, label, lineup, interval)
        route['waves'] = tuple(current)
    return routes


ROUTES = apply_overrides(ROUTES)
