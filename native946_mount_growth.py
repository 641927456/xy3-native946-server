"""946 mount talismans, cultivation items, and spirit progression."""

import json
from pathlib import Path
from secrets import randbelow
from time import time

from native946_codec import packet, text_notice
from native946_mall_uses import consume, features
from native946_role_systems import day, save, state


WIRE_VERSION = 2
DATA = json.loads(Path(__file__).with_name('native946_mount_growth_data.json').read_text('utf8'))
LOCAL = DATA['local']
WATER_BEAST = 18
NPC = (2074, 3408)
SYSTEM = 'mount_lingfu'
SNOW = 45212
PURPLE = 45213
BEADS = {SNOW, PURPLE}
FEED = 6006
MOUNT_TYPES = {int(k): v for k, v in DATA['mount_types'].items()}
NAMES = {int(k): v for k, v in DATA['rune_names'].items()}
SKILLS = {int(k): v for k, v in DATA['normal_skills'].items()}
SPECIAL = {int(k): v for k, v in DATA['special_skills'].items()}
ADVANCED = {int(k): v for k, v in DATA['advanced'].items()}
ADVANCED_SKILLS = {int(k): v for k, v in DATA['advanced_skills'].items()}
SPECIAL_PRAC = {1: tuple(range(1301, 1306)), 2: tuple(range(2301, 2306)), 3: tuple(range(3301, 3306))}
START_SKILLS = {1: 802, 2: 804, 3: 809, 4: 803, 5: 806, 7: 802, 8: 809, 9: 804}
NORMAL_DIRECTIONS = {1: (1, 2, 3), 2: (4, 5)}
CLAIM_LEVELS = {1: (0, 60), 2: (0, 90), 3: (1, 70), 4: (1, 90), 5: (2, 60),
                7: (2, 90), 8: (2, 90), 9: (2, 90)}
WRITES = {2283, 2284, 2288, 2297, 2298, 2303, 2304, 2306, 2307, 2310, 2311}
REQUESTS = WRITES | {2290, 2291, 2292, 2293, 2294, 2295, 2313, 2315, 2318}


def progress(db, cid):
    return state(db, cid, SYSTEM, {'runes': {}, 'selected': {}, 'beads': {}})


def rune_key(mount, direction):
    return f'{mount}:{direction}'


def new_rune(direction, *, mount=0):
    if mount == WATER_BEAST:
        learned = list(SPECIAL_PRAC[direction])
    elif mount in ADVANCED:
        learned = [direction * 1000 + 301]
    else:
        learned = [START_SKILLS[direction]]
    return dict(grade=0, rei=0, exp=0, spirit=LOCAL['max_spirit'], learned=learned,
                active=[learned[0]], practice={}, opened=mount == WATER_BEAST or mount in ADVANCED)


def rune(record, mount, direction):
    current = record['runes'].get(rune_key(mount, direction))
    if current is None and (mount == WATER_BEAST or mount in ADVANCED) and direction in available(record, mount):
        return new_rune(direction, mount=mount)
    return current


def available(record, mount):
    if mount == WATER_BEAST:
        baseline = record['runes'].get(rune_key(mount, 1), {})
        return tuple(range(1, min(2, baseline.get('rei', 0)) + 2))
    if mount in ADVANCED:
        return (ADVANCED[mount],)
    return tuple(int(k.split(':')[1]) for k in record['runes'] if k.startswith(f'{mount}:'))


def selected(record, mount):
    directions = available(record, mount)
    choice = record['selected'].get(str(mount), directions[0] if directions else 0)
    return choice if choice in directions else 0


def possible(mount, race):
    if MOUNT_TYPES.get(mount) == 3:
        return (DATA['race_super_rune'].get(str(race), 7),)
    return NORMAL_DIRECTIONS.get(MOUNT_TYPES.get(mount), ())


def cap(record):
    return DATA['rebirth'].get(str(record['rei']), {}).get('grade', LOCAL['late_stage_level'])


def threshold(record):
    grade = record['grade']
    policy = LOCAL['experience_curve']
    base = policy['base'] + policy['linear'] * grade + policy['quadratic'] * grade * grade
    return base * (100 + policy['rebirth_percent'] * record['rei']) // 100


def add_experience(record, amount):
    gained = 0
    while amount and record['grade'] < cap(record):
        spend = min(amount, threshold(record) - record['exp'])
        record['exp'] += spend
        amount -= spend
        gained += spend
        if record['exp'] >= threshold(record):
            record['exp'] = 0
            record['grade'] += 1
    return gained


def add_practice(record, skill, amount):
    limit = DATA['rebirth'].get(str(record['rei']), {}).get('prac', 200000)
    credited = min(amount, max(0, limit - sum(record['practice'].values())))
    if credited:
        record['practice'][str(skill)] = record['practice'].get(str(skill), 0) + credited
    return credited


def store_rune(db, cid, record, mount, direction, fu):
    record['runes'][rune_key(mount, direction)] = fu
    save(db, cid, SYSTEM, record)


def pay_items(db, cid, costs):
    from native946_inventory_locks import require_unlocked
    from native946_mall_bags import pages

    allowed = pages(db, cid)
    for kind, remaining in costs:
        rows = list(db.execute('SELECT * FROM inventory WHERE character_id=? AND type=? ORDER BY page,slot',
                               (cid, kind)))
        for item in rows:
            if item['page'] not in allowed:
                continue
            try:
                require_unlocked(db, cid, item['id'])
            except ValueError:
                continue
            used = min(remaining, item['amount'])
            consume(db, item, used)
            remaining -= used
            if not remaining:
                break
        if remaining:
            name = DATA['materials'].get(str(kind), {}).get('name', str(kind))
            raise ValueError(f'有效背包内的{name}不足。')


def battle_progress(db, cid, scene, guardian):
    if not guardian or guardian['hp'] <= 0 or guardian.get('removed'):
        return None
    from native946_mount_stunts import load_controls

    link = load_controls(db, cid).get(guardian['id'])
    if not link:
        return None
    mount, direction = link['mount'], link['direction']
    record = progress(db, cid)
    fu = rune(record, mount, direction)
    if selected(record, mount) != direction or fu['spirit'] <= 0:
        return None
    opened = not fu['opened'] and scene == 2008
    if opened:
        fu['opened'] = True
        fu['initial'] = [4 + randbelow(7) for _ in range(3)]
    if not fu['opened']:
        return None
    xp = practice = 0
    if mount != WATER_BEAST:
        xp = add_experience(fu, LOCAL['wild_experience'])
        if fu['active']:
            practice = add_practice(fu, fu['active'][0], LOCAL['wild_practice'])
    fu['spirit'] -= 1
    store_rune(db, cid, record, mount, direction, fu)
    return dict(mount=mount, direction=direction, opened=opened, experience=xp, practice=practice)


def stats(fu, special=False):
    base = 12 if special else 6 if fu['opened'] else 0
    mag, strength, cor = (base + fu['grade'] // 8 + fu['rei'] * 3
                          for base in fu.get('initial', (base,) * 3))
    return dict(grade=fu['grade'], rei=fu['rei'], fly=0, tili=fu['spirit'],
                tili_max=LOCAL['max_spirit'], mag=mag, str=strength, cor=cor,
                exp=fu['exp'], exp_next=threshold(fu) if fu['grade'] < cap(fu) else -1,
                jingjie=fu.get('realm', 0), duanwei=fu.get('stars', 0))


def direction_name(mount, direction):
    if mount == WATER_BEAST:
        return ('怒吼', '撼山', '仙音')[direction - 1]
    if mount in ADVANCED:
        return skill_name(mount, direction, direction * 1000 + 301)
    return NAMES[direction]


def mount_colors(db, cid, owned, mount, dyes):
    if mount != WATER_BEAST:
        return dyes(owned, mount)
    direction = selected(progress(db, cid), mount)
    color = {1: 0, 2: 2, 3: 1}.get(direction, 0)
    return (color,) * 3


def control_rows(game, mount=None, direction=None):
    from native946_mount_stunts import load_controls

    with game.progression.transaction(write=False) as db:
        assigned = load_controls(db, game.progression.cid)
        pets = game.summons.snapshot()
    rows = []
    for pet in pets:
        link = assigned.get(pet['id'])
        if mount is not None and (not link or (link['mount'], link['direction']) != (mount, direction)):
            continue
        rows.append(dict(summon_id=pet['id'], summon_type=pet['type'], summon_name=pet['name'],
                         summon_honest=pet['honesty'], ctrl_zuoqi=link['mount'] if link else 0,
                         ctrl_lingfu=link['direction'] if link else 0))
    return rows


def skill_name(mount, direction, skill):
    if mount == WATER_BEAST:
        index = SPECIAL_PRAC[direction].index(skill)
        return SPECIAL[direction][index]['name']
    if mount in ADVANCED:
        return ADVANCED_SKILLS[skill].split('#c000000', 1)[0].removeprefix('#B')
    return SKILLS[skill].split('(', 1)[0].split(' (', 1)[0].strip()


def skill_text(mount, direction, skill):
    if mount == WATER_BEAST:
        index = SPECIAL_PRAC[direction].index(skill)
        return f"{SPECIAL[direction][index]['name']}，{SPECIAL[direction][index]['desc']}"
    if mount in ADVANCED:
        return ADVANCED_SKILLS[skill]
    return SKILLS[skill]


class MountGrowth:
    def __init__(self, game):
        self.game = game
        self.p = game.progression

    def owned(self, db, mount):
        owned = features(db, self.p.cid)
        if f'mount:{mount}' not in owned:
            raise ValueError('尚未拥有该坐骑或坐骑已经到期。')
        return owned

    def require(self, record, mount, direction):
        fu = rune(record, mount, direction)
        if fu is None or direction not in available(record, mount):
            raise ValueError('尚未领取或解锁此灵符。')
        return fu

    def panel(self, mount, direction=None):
        with self.p.transaction(write=False) as db:
            owned = self.owned(db, mount)
            record = progress(db, self.p.cid)
            active = selected(record, mount)
            from native946_mall_mounts import equipped_colors
            colors = mount_colors(db, self.p.cid, owned, mount, equipped_colors)
        if direction is None:
            riding = int(owned.get('ride', {}).get('value') == mount)
            return packet(2260, ['number', 'number', ('array', 'number'), 'number', 'byte', ('array', 'byte')],
                          [mount, riding, available(record, mount), active, 0, colors])
        fu = self.require(record, mount, direction)
        rows = [dict(act_skill=k, act_desc=skill_text(mount, direction, k)) for k in fu['active']]
        item = fu.get('gear', 0)
        gear = DATA['materials'].get(str(item), {})
        level = record.get('equipment', {}).get(str(item), 0)
        return packet(2261, ['number', 'number', 'number', 'fu_info', ('array', 'zq_skill_info'),
                             ('array', 'zq_ctrl_summon'), 'number', 'string', 'number', 'number', 'byte', 'number'],
                      [mount, direction, int(fu['opened']), stats(fu, mount == WATER_BEAST or mount in ADVANCED), rows,
                       control_rows(self.game, mount, direction), item, gear.get('name', ''), gear.get('icon', 0),
                       level * 100, int(level > 1),
                       2 + int(fu.get('extra_slot', False))])

    def old_panel(self, mount):
        with self.p.transaction(write=False) as db:
            self.owned(db, mount)
            record = progress(db, self.p.cid)
        directions = available(record, mount)
        return packet(2279, ['number', ('array', 'number'), ('array', 'number'), 'number', ('array', 'string')],
                      [mount, [], directions, selected(record, mount),
                       [direction_name(mount, n) for n in directions]])

    def old_fu(self, mount, direction):
        with self.p.transaction(write=False) as db:
            self.owned(db, mount)
            fu = self.require(progress(db, self.p.cid), mount, direction)
        return packet(2258, ['number', 'number', 'fu_info', ('array', 'number'), ('array', 'number')],
                      [mount, direction, stats(fu, mount == WATER_BEAST), fu['learned'], fu['active']])

    def master_list(self):
        with self.p.transaction(write=False) as db:
            owned = features(db, self.p.cid)
        return packet(2263, [('array', 'number')],
                      [[mount for mount in MOUNT_TYPES if f'mount:{mount}' in owned]])

    def master_detail(self, mount):
        from native946_progression import lua_data

        with self.p.transaction(write=False) as db:
            self.owned(db, mount)
            record = progress(db, self.p.cid)
            hero = self.p.snapshot()
        directions = available(record, mount) or possible(mount, hero['race'])
        rows = []
        for direction in directions:
            fu = rune(record, mount, direction)
            if fu is None:
                values = stats(new_rune(direction))
                values.update(index=direction, is_kaiguang=0, can_rei=0, skill_id='{}', skill_prac='{}')
            else:
                limit = DATA['rebirth'].get(str(fu['rei']))
                eligible = bool(limit and hero['rebirth'] > fu['rei'] and fu['grade'] >= limit['grade']
                                and sum(fu['practice'].values()) >= limit['prac'])
                values = stats(fu, mount == WATER_BEAST or mount in ADVANCED)
                values.update(index=direction, is_kaiguang=int(fu['opened']), can_rei=int(eligible),
                              skill_id=lua_data(fu['learned']),
                              skill_prac=lua_data({key: fu['practice'].get(str(key), 0) for key in fu['learned']}))
            rows.append(values)
        return packet(2262, ['number', ('array', 'zuoqi_fu_info')], [mount, rows])

    def menu(self, services):
        from native946_mall_uses import DATA as APPEARANCES

        with self.p.transaction(write=False) as db:
            record = progress(db, self.p.cid)
            active = features(db, self.p.cid)
            hero = self.p.snapshot()
        choices = []
        for mount in MOUNT_TYPES:
            if f'mount:{mount}' not in active:
                continue
            for direction in possible(mount, hero['race']):
                if direction in available(record, mount):
                    continue
                required = CLAIM_LEVELS[direction]
                if (hero['rebirth'], hero['level']) >= required:
                    name = APPEARANCES['mounts'][mount - 1]['name']
                    choices.append((f'领取{name}的{NAMES[direction]}',
                                    dict(kind='mount_growth', mount=mount, direction=direction)))
        if any(f'mount:{mount}' in active for mount in MOUNT_TYPES):
            choices.append(('打开灵符管理', dict(kind='mount_growth', op='list')))
        if hero['rebirth'] >= 2:
            choices.append(('购买驭风石', dict(kind='mount_growth', op='stone')))
        if f'mount:{WATER_BEAST}' in active:
            choices.append(('兑换坐骑装备', dict(kind='mount_growth', op='gear')))
        choices.append(('离开', dict(kind='close_dialogue')))
        return services._menu(NPC[1], '已拥有的坐骑可以在这里领取相应灵符。', choices, speaker=NPC[1])

    def master(self):
        from native946_npc_services import NpcServices
        if self.game.character['map_id'] != NPC[0]:
            raise ValueError('请到长安卦店找袁守诚。')
        return NpcServices(self.game).validate(NPC[1])

    def claim(self, mount, direction):
        self.master()
        hero = self.p.snapshot()
        if direction not in possible(mount, hero['race']):
            raise ValueError('该坐骑不能领取此灵符。')
        rei, grade = CLAIM_LEVELS[direction]
        if (hero['rebirth'], hero['level']) < (rei, grade):
            raise ValueError(f'人物须达到{rei}转{grade}级。')
        with self.p.transaction() as db:
            self.owned(db, mount)
            record = progress(db, self.p.cid)
            if direction in available(record, mount):
                raise ValueError('此灵符已经领取。')
            store_rune(db, self.p.cid, record, mount, direction, new_rune(direction))
        closed = self.game.close_npc_dialogue()
        return self.game.defer_packets(lambda: (closed, self.master_detail(mount), self.panel(mount), self.panel(mount, direction),
                                                 text_notice(f'已领取{NAMES[direction]}。')))

    def restore(self, mount, direction, cancel=False):
        self.master()
        if mount == WATER_BEAST or mount in ADVANCED:
            raise ValueError('此灵符的基础属性固定。')
        with self.p.transaction() as db:
            self.owned(db, mount)
            record = progress(db, self.p.cid)
            fu = self.require(record, mount, direction)
            start = fu.get('restore_after', 0)
            now = int(time())
            if cancel:
                if not start:
                    raise ValueError('当前没有待还原的申请。')
                fu.pop('restore_after')
                result = '已取消灵符还原。'
            elif not fu['opened']:
                raise ValueError('当前灵符尚未开光。')
            elif start > now:
                raise ValueError(f'请等待还原考虑期结束，剩余{(start - now + 59) // 60}分钟。')
            elif start or fu['grade'] <= 20:
                fu.update(opened=False)
                fu.pop('initial', None)
                fu.pop('restore_after', None)
                result = '灵符初值已还原，可到傲来国重新开光。'
            else:
                fu['restore_after'] = now + 8 * 3600
                result = '已申请还原灵符。八小时后可在袁守诚处再次确认。'
            store_rune(db, self.p.cid, record, mount, direction, fu)
        return self.game.defer_packets(lambda: (self.master_detail(mount), text_notice(result)))

    def activate(self, mount, direction, *, clear=False):
        with self.p.transaction() as db:
            self.owned(db, mount)
            record = progress(db, self.p.cid)
            self.require(record, mount, direction)
            if clear and selected(record, mount) != direction:
                raise ValueError('该灵符当前未装备。')
            record['selected'][str(mount)] = 0 if clear else direction
            save(db, self.p.cid, SYSTEM, record)
        from native946_cosmetics import Cosmetics
        return self.game.defer_packets(lambda: (packet(2255, ['number'] * 3, [mount, direction, int(not clear)]),
                                                 self.panel(mount), self.panel(mount, direction),
                                                 *Cosmetics(self.game).visual_packets(recreate=True)))

    def reborn(self, mount, direction):
        hero = self.p.snapshot()
        with self.p.transaction() as db:
            self.owned(db, mount)
            record = progress(db, self.p.cid)
            fu = self.require(record, mount, direction)
            required = DATA['rebirth'].get(str(fu['rei']))
            if required is None:
                raise ValueError('该灵符已经二转。')
            if hero['rebirth'] <= fu['rei']:
                raise ValueError('请先完成人物转生。')
            if fu['grade'] < required['grade'] or sum(fu['practice'].values()) < required['prac']:
                raise ValueError(f"需要灵符{required['grade']}级及累计熟练度{required['prac']}。")
            fu.update(grade=0, exp=0, rei=fu['rei'] + 1)
            store_rune(db, self.p.cid, record, mount, direction, fu)
        return self.game.defer_packets(lambda: (self.panel(mount), self.panel(mount, direction),
                                                 text_notice(f'灵符已升至{fu["rei"]}转。')))

    def choose(self, mount, direction, skills):
        if len(skills) > 2 or len(set(skills)) != len(skills):
            raise ValueError('最多装备两个不同的灵符技能。')
        with self.p.transaction() as db:
            self.owned(db, mount)
            record = progress(db, self.p.cid)
            fu = self.require(record, mount, direction)
            if not set(skills).issubset(fu['learned']):
                raise ValueError('请先学习该灵符技能。')
            fu['active'] = list(skills)
            store_rune(db, self.p.cid, record, mount, direction, fu)
        rows = [dict(act_skill=k, act_desc=skill_text(mount, direction, k)) for k in skills]
        return (packet(2277, ['number', 'number', ('array', 'zq_skill_info')], [mount, direction, rows]),
                self.panel(mount, direction))

    def learn(self, mount, direction, old_skill, skill):
        self.master()
        if mount == WATER_BEAST or mount in ADVANCED or skill not in SKILLS:
            raise ValueError('此灵符不能学习该技能。')
        with self.p.transaction() as db:
            self.owned(db, mount)
            record = progress(db, self.p.cid)
            fu = self.require(record, mount, direction)
            if not fu['opened']:
                raise ValueError('请先为灵符开光。')
            if skill in fu['learned'] or (old_skill and old_skill not in fu['learned']):
                raise ValueError('灵符技能状态已改变。')
            if not old_skill and len(fu['learned']) >= 3 + fu['rei']:
                raise ValueError('灵符技能栏已满，请选择要替换的技能。')
            cost = LOCAL['skill_fee']
            if not db.execute('UPDATE characters SET gold=gold-? WHERE id=? AND gold>=?',
                              (cost, self.p.cid, cost)).rowcount:
                raise ValueError(f'学习灵符技能需要{cost}两现金。')
            if old_skill:
                fu['learned'].remove(old_skill)
                fu['active'] = [skill if k == old_skill else k for k in fu['active']]
                fu['practice'][str(skill)] = fu['practice'].pop(str(old_skill), 0)
            fu['learned'].append(skill)
            store_rune(db, self.p.cid, record, mount, direction, fu)
        return self.game.defer_packets(lambda: (self.old_fu(mount, direction), self.panel(mount, direction),
                                                 *self.p.attribute_packets()))

    def bead(self, item_id, target):
        if self.game.battle or target not in (0, self.p.cid):
            raise ValueError('请在战斗外由人物使用培养珠。')
        from native946_mall_bags import pages

        with self.p.transaction() as db:
            item = db.execute('SELECT * FROM inventory WHERE id=? AND character_id=?',
                              (item_id, self.p.cid)).fetchone()
            if item is None or item['type'] not in BEADS or item['page'] not in pages(db, self.p.cid):
                raise ValueError('请把培养珠放入有效背包。')
            current = features(db, self.p.cid)
            mount = current.get('ride', {}).get('value', 0)
            if f'mount:{mount}' not in current:
                raise ValueError('请骑乘已拥有的坐骑。')
            record = progress(db, self.p.cid)
            direction = selected(record, mount)
            fu = self.require(record, mount, direction)
            kind = item['type']
            daily = record['beads']
            if daily.get('day') != day():
                daily = record['beads'] = {'day': day()}
            key = str(kind)
            if daily.get(key, 0) >= LOCAL['daily_beads']:
                raise ValueError('今日该培养珠的使用次数已用完。')
            if kind == SNOW:
                gained = add_experience(fu, DATA['bead_experience'])
                label = '灵符经验'
            else:
                preferred = getattr(self.game, '_mount_practice_target', ())
                if preferred[:2] == (mount, direction) and preferred[2] in fu['learned']:
                    skill = preferred[2]
                elif fu['active']:
                    skill = fu['active'][0]
                else:
                    raise ValueError('请先选择灵符技能。')
                gained = add_practice(fu, skill, DATA['bead_practice'])
                label = '灵符熟练度'
            if not gained:
                raise ValueError(f'当前{label}已达上限，培养珠已保留。')
            daily[key] = daily.get(key, 0) + 1
            consume(db, item)
            store_rune(db, self.p.cid, record, mount, direction, fu)
        return self.game.defer_packets(lambda: (*self.p.item_packets(), self.panel(mount, direction),
                                                 text_notice(f'获得{gained}点{label}。')))

    def feed(self, mount, direction):
        from native946_inventory_locks import require_unlocked
        from native946_mall_bags import pages

        with self.p.transaction() as db:
            self.owned(db, mount)
            record = progress(db, self.p.cid)
            fu = self.require(record, mount, direction)
            missing = LOCAL['max_spirit'] - fu['spirit']
            if missing <= 0:
                raise ValueError('灵符灵气已满。')
            unit = LOCAL['feed_spirit']
            remaining = min(LOCAL['max_feed'], (missing + unit - 1) // unit)
            used = 0
            backpack = pages(db, self.p.cid)
            rows = list(db.execute('SELECT * FROM inventory WHERE character_id=? AND type=? ORDER BY page,slot',
                                   (self.p.cid, FEED)))
            for item in rows:
                if item['page'] not in backpack:
                    continue
                try:
                    require_unlocked(db, self.p.cid, item['id'])
                except ValueError:
                    continue
                count = min(remaining, item['amount'])
                consume(db, item, count)
                remaining -= count
                used += count
                if not remaining:
                    break
            if not used:
                raise ValueError('有效背包内没有可使用的坐骑口粮。')
            fu['spirit'] = min(LOCAL['max_spirit'], fu['spirit'] + unit * used)
            store_rune(db, self.p.cid, record, mount, direction, fu)
        return self.game.defer_packets(lambda: (*self.p.item_packets(), self.panel(mount, direction),
            packet(2259, ['number'] * 3, [mount, direction, fu['spirit']])))

    def skill_info(self, mid, mount, direction, skill):
        with self.p.transaction(write=False) as db:
            self.owned(db, mount)
            fu = self.require(progress(db, self.p.cid), mount, direction)
        if skill not in fu['learned']:
            raise ValueError('尚未学习该灵符技能。')
        self.game._mount_practice_target = (mount, direction, skill)
        result = [mount, direction, skill, skill_text(mount, direction, skill), fu['practice'].get(str(skill), 0)]
        if mid == 2292:
            return packet(2281, ['number'] * 3 + ['string', 'number'], result)
        return packet(2275, ['number'] * 3 + ['string', 'number', 'number'], [*result, fu['grade']])

    def receive(self, mid, reader):
        if mid in WRITES and self.game.battle:
            raise ValueError('请先结束当前战斗。')
        mount = reader.integer()
        if mid == 2306:
            direction = mount
            reader.finish()
            return self.activate(WATER_BEAST, direction)
        if mid in (2291, 2293, 2295):
            reader.finish()
            if mid == 2291:
                return self.master_detail(mount)
            return self.panel(mount) if mid == 2293 else self.old_panel(mount)
        direction = reader.integer()
        if mid == 2294:
            reader.integer()
        if mid == 2307:
            for _ in range(reader.take(1)[0]):
                reader.integer()
            selected_skills = [reader.integer() for _ in range(reader.take(1)[0])]
            reader.finish()
            return self.choose(mount, direction, selected_skills)
        if mid == 2297:
            action = reader.take(1)[0]
            reader.finish()
            self.master()
            if action == 0:
                return self.claim(mount, direction)
            if action == 1:
                return self.reborn(mount, direction)
            if action in (2, 3):
                return self.restore(mount, direction, cancel=action == 3)
            raise ValueError('未知灵符操作。')
        if mid == 2298:
            old_skill, skill = reader.integer(), reader.integer()
            action = reader.take(1)[0]
            reader.finish()
            if action != 0:
                raise ValueError('该灵符技能操作暂未开放。')
            return self.learn(mount, direction, old_skill, skill)
        if mid in (2292, 2318, 2284, 2304):
            skill = reader.integer()
            reader.finish()
            if mid in (2292, 2318):
                return self.skill_info(mid, mount, direction, skill)
            with self.p.transaction(write=False) as db:
                fu = self.require(progress(db, self.p.cid), mount, direction)
            choices = list(fu['active'])
            if mid == 2284 and skill not in choices:
                choices.append(skill)
            if mid == 2304 and skill in choices:
                choices.remove(skill)
            return self.choose(mount, direction, choices)
        reader.finish()
        if mid in (2283, 2303):
            return self.activate(mount, direction, clear=mid == 2303)
        if mid == 2311:
            return self.reborn(mount, direction)
        if mid in (2288, 2310):
            return self.feed(mount, direction)
        if mid == 2290:
            return self.old_fu(mount, direction)
        if mid == 2315:
            with self.p.transaction(write=False) as db:
                self.owned(db, mount)
                fu = self.require(progress(db, self.p.cid), mount, direction)
            names = lambda skills: [skill_text(mount, direction, skill) for skill in skills]
            return packet(2272, ['number'] * 2 + [('array', 'string')] * 2,
                          [mount, direction, names(fu['active']),
                           names([k for k in fu['learned'] if k not in fu['active']])])
        return self.panel(mount, direction)
