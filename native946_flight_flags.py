"""946 inventory flags, their saved destinations, and native flight panels."""

from collections import Counter, defaultdict
import json

from native946_codec import packet, text_notice
from native946_inventory_locks import require_unlocked
from native946_mall_bags import pages as bag_pages
from native946_map import load_map
from native946_world import INSTANCE_SCENES, world


BASIC = frozenset((6007, 6008, 6009))
ADVANCED = 6213
DEPLETED = 6695
WORN = 6696
REFILL_MATERIAL = 47207
ADVANCED_TYPES = frozenset((ADVANCED, DEPLETED, WORN))
FLAGS = BASIC | ADVANCED_TYPES
TRADEABLE = BASIC | {REFILL_MATERIAL}
ITEMS = {
    str(kind): dict(name='高级飞行旗' if kind in ADVANCED_TYPES else '补灵旗', icon=icon,
                    desc=desc, max_stack=maximum, valid_days=0, days=0)
    for kind, icon, maximum, desc in (
        (DEPLETED, 6701, 1, '一面无法使用的破损小旗。#r用未使用过的高级飞行旗补充次数，最多补充到1000次。'),
        (WORN, 6702, 1, '一面经过法术加强的小旗，用的太多有些破损。#r用未使用过的高级飞行旗补充次数，最多补充到1000次。'),
        (REFILL_MATERIAL, 5208, 999, '一面经过法术加强的赤色小旗，能补充高级飞行旗的灵能。#r【获得途径】商业作坊5级。'),
    )
}

# 946's help gives the new flag five uses. The later 3.0.282 notice
# expanded its destinations to ten, and the current item rows cap refills at 1000.
INITIAL_USES = 5
MAX_USES = 1000
REFILL_USES = 25
REFILL_LIMIT = 200
QUICK_SUPPLY_CASH = 5000
MAX_POINTS = 10
FLIGHT_ACHIEVEMENT = 1120101
MERGE, MAP_POINTS, RESET_POINT, SELECT_POINT = 797, 1637, 1638, 1639
OPEN_MERGE, MAP_FLIGHT, QUICK_SUPPLY, NAME_POINTS, REMARK = 1640, 1641, 3399, 3632, 4998
REQUESTS = frozenset((MERGE, MAP_POINTS, RESET_POINT, SELECT_POINT, OPEN_MERGE,
                      MAP_FLIGHT, QUICK_SUPPLY, NAME_POINTS, REMARK))
WRITES = frozenset((MERGE, RESET_POINT, SELECT_POINT, MAP_FLIGHT, QUICK_SUPPLY, NAME_POINTS, REMARK))
TRAVEL = frozenset((SELECT_POINT, MAP_FLIGHT))


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_flight_flags (
        item_id INTEGER PRIMARY KEY REFERENCES inventory(id) ON DELETE CASCADE,
        remaining INTEGER NOT NULL CHECK(remaining BETWEEN 0 AND 1000),
        points TEXT NOT NULL,
        remark TEXT NOT NULL)''')


def flag_state(item):
    remaining = item['remaining']
    if remaining is None:
        remaining = initial_uses(item['type'])
    return remaining, json.loads(item['points']) if item['points'] else [], item['remark'] or ''


def initial_uses(kind):
    if kind == ADVANCED:
        return INITIAL_USES
    return int(kind in BASIC)


def display_packets(db, items):
    from native946_progression import numbers

    flags = {i['id']: i for i in items if i['type'] in ADVANCED_TYPES}
    if not flags:
        return ()
    ids = ','.join('?' for _ in flags)
    stored = {r['item_id']: r for r in db.execute(
        f'SELECT item_id, remaining, remark FROM native_flight_flags WHERE item_id IN ({ids})', tuple(flags))}
    replies = []
    for iid, item in flags.items():
        row = stored.get(iid)
        remaining = row['remaining'] if row else initial_uses(item['type'])
        replies.append(numbers(781, iid, remaining))
        if row and row['remark']:
            replies.append(packet(4997, ['number', 'string'], [iid, row['remark']]))
    return tuple(replies)


def allowed_scene(scene):
    return scene in world().scenes and scene not in INSTANCE_SCENES


def position(game):
    c = game.character
    return c['map_id'], c['x'], c['y']


def label(point):
    scene, x, y, _ = point
    return f"{world().scene(scene)['scene_name']}（{x}，{y}）"


def save(db, item, remaining, points, remark):
    db.execute('INSERT INTO native_flight_flags VALUES(?,?,?,?) ON CONFLICT(item_id) DO UPDATE SET '
               'remaining=excluded.remaining, points=excluded.points, remark=excluded.remark',
               (item['id'], remaining, json.dumps(points, ensure_ascii=False), remark))
    if item['type'] in ADVANCED_TYPES:
        kind = DEPLETED if remaining == 0 else WORN if remaining < 5 else ADVANCED
        if kind != item['type']:
            db.execute('UPDATE inventory SET type=? WHERE id=?', (kind, item['id']))


def text(raw, limit):
    value = raw.decode('gb18030')
    if len(raw) > limit or any(ord(ch) < 32 or ch == '#' for ch in value):
        raise ValueError('飞行旗备注包含不支持的字符，或长度超出限制。')
    return value


class FlightFlags:
    def __init__(self, game):
        self.game = game
        self.p = game.progression

    def rows(self, db):
        active = bag_pages(db, self.p.cid)
        return [row for row in db.execute(
            'SELECT i.*, f.remaining, f.points, f.remark FROM inventory i '
            'LEFT JOIN native_flight_flags f ON f.item_id=i.id '
            'WHERE i.character_id=? AND i.type IN (6007,6008,6009,6213,6695,6696,47207) ORDER BY i.id',
            (self.p.cid,)) if row['page'] in active]

    def owned(self, db, iid, types=FLAGS, *, unlocked=True):
        item = next((row for row in self.rows(db) if row['id'] == iid and row['type'] in types), None)
        if item is None or (item['type'] in FLAGS and item['amount'] != 1):
            raise ValueError('当前背包里没有这面可用的飞行旗。')
        if unlocked:
            require_unlocked(db, self.p.cid, iid)
        return item

    def require_idle(self):
        from native946_player_market import stall_open

        if self.game.battle is not None or self.p.cid in self.game.party_service.battles:
            raise ValueError('战斗中不能使用飞行旗。')
        if stall_open(self.game):
            raise ValueError('请先收摊再使用飞行旗。')

    def require_world(self):
        self.require_idle()
        if not allowed_scene(self.game.character['map_id']):
            raise ValueError('当前场景不能使用飞行旗。')

    def panel(self, item):
        remaining, points, _ = flag_state(item)
        add = len(points) < MAX_POINTS and allowed_scene(self.game.character['map_id'])
        labels = [p[3] or label(p) for p in points]
        names = [p[3] for p in points]
        if add:
            labels.append('记录当前位置')
            names.append('')
        return packet(1601, ['number'] * 4 + [('array', 'string')] * 2,
                      [item['id'], remaining, MAX_USES, int(add), labels, names])

    def markers(self, db, scene):
        from native946_progression import lua_data

        visible = {}
        if allowed_scene(scene):
            for item in self.rows(db):
                if item['type'] not in FLAGS:
                    continue
                remaining, points, _ = flag_state(item)
                if remaining:
                    marks = [[x, y, x, y, sid] for sid, x, y, _ in points if sid == scene]
                    if marks:
                        visible[item['id']] = marks
        return packet(1602, ['number', 'string'], [scene, lua_data(visible)])

    def open(self, target, iid):
        if target not in (0, self.p.cid):
            raise ValueError('请由人物使用飞行旗。')
        with self.p.transaction() as db:
            item = self.owned(db, iid, FLAGS | {REFILL_MATERIAL}, unlocked=False)
            if item['type'] == REFILL_MATERIAL:
                return text_notice('请在高级飞行旗的补充次数界面使用补灵旗。')
            if item['type'] in ADVANCED_TYPES:
                return self.panel(item)
            self.require_world()
            _, points, _ = flag_state(item)
            self.game.dialog_actions = [dict(kind='flight_flag', item=iid, fly=False)]
            if points:
                self.game.dialog_actions.insert(0, dict(kind='flight_flag', item=iid, fly=True))
                return self.game.menu(f'已记录{label(points[0])}。', ('飞往记录点', '重新记录坐标'), self.p.cid)
            return self.game.menu('将当前位置记入这面飞行旗。', ('记录当前坐标',), self.p.cid)

    def basic_choice(self, action):
        with self.p.transaction() as db:
            item = self.owned(db, action['item'], BASIC)
            _, points, _ = flag_state(item)
            if action['fly']:
                if not points:
                    raise ValueError('这面飞行旗还没有记录坐标。')
                return self.fly(db, item, points[0])
            self.record(db, item, 1, replace=bool(points))
            current = self.game.character['map_id']
            scenes = {current, *(p[0] for p in points)}
            return (self.game.close_npc_dialogue(), text_notice('已记录当前坐标。'),
                    *(self.markers(db, sid) for sid in sorted(scenes)))

    def record(self, db, item, index, *, replace=False):
        self.require_world()
        remaining, points, remark = flag_state(item)
        cap = 1 if item['type'] in BASIC else MAX_POINTS
        if not (1 <= index <= cap and (index <= len(points) if replace else index == len(points) + 1)):
            raise ValueError('飞行旗坐标位置已变化，请重新打开。')
        sid, x, y = position(self.game)
        if not load_map(sid).walkable(x, y):
            raise ValueError('当前位置不能作为飞行落点。')
        if any(i != index and p[:3] == [sid, x, y] for i, p in enumerate(points, 1)):
            raise ValueError('这面飞行旗已经记录了当前位置。')
        previous = points[index - 1] if replace else None
        points[index - 1:index] = [[sid, x, y, previous[3] if previous else '']]
        save(db, item, remaining, points, remark)
        return {sid, previous[0]} if previous else {sid}

    def fly(self, db, item, point):
        from native946_mall_uses import consume
        from native946_role_systems import save as save_role, state as role_state

        self.require_world()
        remaining, points, remark = flag_state(item)
        if remaining <= 0:
            raise ValueError('飞行旗次数已用完，请先补充。')
        scene, x, y, _ = point
        if not allowed_scene(scene):
            raise ValueError('记录点所在场景当前不能飞入。')
        if (scene, x, y) == position(self.game):
            return None
        party = self.game.party_service
        team = party.team(self.p.cid)
        if team and team['leader_id'] != self.p.cid:
            member = next(m for m in team['members'] if m['character_id'] == self.p.cid)
            if not member['away']:
                raise ValueError('正在跟随队长，请先暂离队伍再单独飞行。')
        old_scene = self.game.character['map_id']
        iid = item['id']
        if item['type'] in BASIC:
            consume(db, item)
            remaining = 0
        else:
            remaining -= 1
            save(db, item, remaining, points, remark)
        progress = role_state(db, self.p.cid, 'flight_flags')
        if not progress.get('used'):
            save_role(db, self.p.cid, 'flight_flags', {'used': 1})
        scene_packets = self.game.change_scene(dict(id='flight_flag', to=scene, arrival=(x, y)),
                                               ('flight_flag', iid, scene, x, y))
        if team and team['leader_id'] == self.p.cid:
            self.game._flight_follow_updates = party.stage_follow(team, previous_scene=old_scene)
        markers = {p[0] for p in points} if remaining == 0 else {scene}
        return (*scene_packets, *self.p.item_packets(item_ids={iid}),
                *(self.markers(db, sid) for sid in sorted(markers | {old_scene})))

    def map_flight(self, db, scene, candidates, x, y):
        rows = {r['id']: r for r in self.rows(db) if r['type'] in FLAGS and r['amount'] == 1}
        for ry, rx, iid, sid in candidates:
            item = rows.get(iid)
            if item is None or (sid, rx, ry) != (scene, x, y):
                continue
            remaining, points, _ = flag_state(item)
            if not remaining:
                continue
            for point in points:
                if point[:3] != [sid, rx, ry]:
                    continue
                require_unlocked(db, self.p.cid, iid)
                return self.fly(db, item, point)
        if (scene, x, y) == position(self.game):
            return None
        raise ValueError('没有可用的飞行旗记录点，请重新打开地图。')

    def refill(self, db, item, donors):
        from native946_mall_uses import consume

        selected = Counter(donors)
        if not 0 < len(donors) <= 9 or item['id'] in selected:
            raise ValueError('请选择一至九面补灵旗或空白高级飞行旗。')
        remaining, points, remark = flag_state(item)
        blanks, supplies = [], []
        for iid, count in selected.items():
            donor = self.owned(db, iid, {ADVANCED, REFILL_MATERIAL})
            if count > donor['amount']:
                raise ValueError('所选飞行旗数量不足，请重新选择。')
            if donor['type'] == REFILL_MATERIAL:
                supplies.append((donor, count))
                continue
            uses, marks, _ = flag_state(donor)
            if marks or uses != INITIAL_USES:
                raise ValueError('只能使用未记录坐标、未消耗过次数的高级飞行旗补充。')
            blanks.append(donor)
        remaining += INITIAL_USES * len(blanks)
        if remaining > MAX_USES:
            raise ValueError('补充后会超过1000次，请减少材料。')
        offered = sum(count for _, count in supplies)
        if blanks and offered and remaining + offered * REFILL_USES > REFILL_LIMIT:
            raise ValueError('本次混选会超过200次，请分开使用补灵旗和空白高级飞行旗。')
        needed = (max(0, REFILL_LIMIT - remaining) + REFILL_USES - 1) // REFILL_USES
        used = min(needed, offered)
        if not blanks and not used:
            raise ValueError('剩余次数已达到200次，无需使用补灵旗。')
        if used:
            remaining = min(REFILL_LIMIT, remaining + used * REFILL_USES)
        changed = {item['id']}
        for donor in blanks:
            consume(db, donor)
            changed.add(donor['id'])
        for donor, selected_count in supplies:
            if not used:
                break
            count = min(used, selected_count)
            consume(db, donor, count)
            used -= count
            changed.add(donor['id'])
        save(db, item, remaining, points, remark)
        return (*self.p.item_packets(item_ids=changed),
                self.panel(self.owned(db, item['id'], ADVANCED_TYPES)),
                *(self.markers(db, sid) for sid in sorted({p[0] for p in points})))

    def quick_supply(self, db, item, remaining, points, remark):
        from native946_progression import DATA, numbers

        if remaining + REFILL_USES > MAX_USES:
            raise ValueError('剩余次数无法再增加25次。')
        wallet = db.execute('UPDATE characters SET gold=gold-? WHERE id=? AND gold>=? RETURNING gold',
                            (QUICK_SUPPLY_CASH, self.p.cid, QUICK_SUPPLY_CASH)).fetchone()
        if wallet is None:
            raise ValueError('快速补充需要5000两现金。')
        save(db, item, remaining + REFILL_USES, points, remark)
        return (numbers(695, int(DATA['attributes']['Cash']), wallet['gold']),
                *self.p.item_packets(item_ids={item['id']}),
                *(self.markers(db, sid) for sid in sorted({p[0] for p in points})),
                text_notice('消耗5000两现金，补充了25次飞行次数。'))

    def receive(self, mid, reader):
        iid = reader.integer()
        if mid == MAP_POINTS:
            reader.finish()
            with self.p.transaction(write=False) as db:
                return self.markers(db, iid)
        if mid == MAP_FLIGHT:
            marks = [tuple(reader.integer() for _ in range(4)) for _ in range(reader.take(1)[0])]
            x, y = reader.integer(), reader.integer()
            reader.finish()
            with self.p.transaction() as db:
                return self.map_flight(db, iid, marks, x, y)
        with self.p.transaction(write=mid in WRITES) as db:
            self.require_idle()
            item = self.owned(db, iid, ADVANCED_TYPES)
            remaining, points, remark = flag_state(item)
            if mid in (RESET_POINT, SELECT_POINT):
                index = reader.integer()
                reader.finish()
                if mid == SELECT_POINT and 1 <= index <= len(points):
                    return self.fly(db, item, points[index - 1])
                scenes = self.record(db, item, index, replace=mid == RESET_POINT)
                return (self.panel(self.owned(db, iid, ADVANCED_TYPES)),
                        *(self.markers(db, sid) for sid in sorted(scenes)))
            if mid == MERGE:
                donors = [reader.integer() for _ in range(reader.take(1)[0])]
                reader.finish()
                return self.refill(db, item, donors)
            if mid == NAME_POINTS:
                names = [text(reader.string(), 14) for _ in range(reader.take(1)[0])]
                reader.finish()
                if len(names) not in (len(points), len(points) + 1):
                    raise ValueError('飞行旗坐标已变化，请重新打开。')
                for point, name in zip(points, names):
                    point[3] = name
                save(db, item, remaining, points, remark)
                return self.panel(self.owned(db, iid, ADVANCED_TYPES))
            if mid == REMARK:
                value = reader.string()
                reader.finish()
                if len(value) not in (0, 2, 4) or any(not (176 <= a <= 247 and 161 <= b <= 254)
                                                        for a, b in zip(value[::2], value[1::2])):
                    raise ValueError('飞行旗备注最多填写两个汉字。')
                remark = text(value, 4)
                save(db, item, remaining, points, remark)
                return packet(4997, ['number', 'string'], [iid, remark])
            reader.finish()
            if mid == OPEN_MERGE:
                return packet(778, ['number'], [iid])
            return self.quick_supply(db, item, remaining, points, remark)
