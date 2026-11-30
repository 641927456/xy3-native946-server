"""946 降魔神技培养。技能进度归坐骑，携带组合归守护。"""

from datetime import datetime, timedelta, timezone

from native946_codec import packet, text_notice
from native946_innate_training import STAGE_NAMES, effective_training, skill_level_cap, skill_promotion
from native946_innate_training import stage_flags, training_stage
from native946_mall_uses import consume, features
from native946_mount_growth import MountGrowth, SPECIAL, WATER_BEAST, available, control_rows, progress
from native946_neidan import threshold


WIRE_VERSION = 3
MOUNT = WATER_BEAST
DIRECTION = 1
SKILLS = {direction: tuple((row['id'], row['name'], row['race'], row['desc']) for row in rows)
          for direction, rows in SPECIAL.items()}
SELECTABLE = {direction: frozenset(skill for skill, *_ in rows) for direction, rows in SKILLS.items()}
REBORN = 768
CHANGE = 4753
MEDICINE = 45792  # 大圣膏
MEDICINE_EXPERIENCE = 500_000
MEDICINE_DAILY_LIMIT = 25  # 946 道具说明的基础额度。
GAME_TIMEZONE = timezone(timedelta(hours=8))
WRITES = {2287, 2305, REBORN, 2308, CHANGE}
REQUESTS = WRITES | {2316}


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS native_mount_guardians (
        character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        summon_id INTEGER NOT NULL REFERENCES summons(id) ON DELETE CASCADE,
        mount INTEGER NOT NULL, direction INTEGER NOT NULL,
        first_skill INTEGER NOT NULL DEFAULT 0, second_skill INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(summon_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS native_mount_stunts (
        character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        mount INTEGER NOT NULL, direction INTEGER NOT NULL, skill INTEGER NOT NULL,
        stage INTEGER NOT NULL, level INTEGER NOT NULL, experience INTEGER NOT NULL,
        PRIMARY KEY(character_id,mount,direction,skill))""")
    db.execute("""CREATE TABLE IF NOT EXISTS native_mount_stunt_medicine (
        character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
        day TEXT NOT NULL, used INTEGER NOT NULL, PRIMARY KEY(character_id,day))""")


def load_controls(db, cid):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='native_mount_guardians'").fetchone():
        return {}
    from native946_guardian_chamber import AVAILABLE

    inventory = features(db, cid)
    record = progress(db, cid)
    rows = db.execute(
        'SELECT g.summon_id,g.mount,g.direction,g.first_skill,g.second_skill FROM native_mount_guardians AS g '
        'WHERE g.character_id=? AND g.summon_id IN '
        '(SELECT id FROM summons WHERE character_id=? AND ' + AVAILABLE + ')',
        (cid, cid))
    return {row['summon_id']: dict(row) for row in rows
            if f"mount:{row['mount']}" in inventory and row['direction'] in available(record, row['mount'])}


def load_training(db, cid, direction=DIRECTION):
    saved = {}
    for row in db.execute('SELECT skill,stage,level,experience FROM native_mount_stunts '
                          'WHERE character_id=? AND mount=? AND direction=?', (cid, MOUNT, direction)):
        saved[row['skill']] = dict(level=row['level'], experience=row['experience'], **stage_flags(row['stage']))
    return {skill: saved.get(skill, dict(level=1, experience=0, **stage_flags(0))) for skill, *_ in SKILLS[direction]}


def store_training(db, cid, skill, record, direction=DIRECTION):
    db.execute('INSERT INTO native_mount_stunts VALUES(?,?,?,?,?,?,?) '
               'ON CONFLICT(character_id,mount,direction,skill) DO UPDATE SET '
               'stage=excluded.stage,level=excluded.level,experience=excluded.experience',
               (cid, MOUNT, direction, skill, training_stage(record), record['level'], record['experience']))


def add_experience(record, pet, amount):
    if training_stage(record) > training_stage(pet):
        return 0
    level, experience = record['level'], record['experience']
    cap = skill_level_cap(pet, record)
    costs = [threshold(grade, record['rebirth']) for grade in range(level, cap)]
    accepted = min(amount, max(0, sum(costs) - experience))
    if accepted:
        experience += accepted
        for cost in costs:
            if experience < cost:
                break
            experience -= cost
            level += 1
        record.update(level=level, experience=experience)
    return accepted


def panel(db, cid, pet):
    control = load_controls(db, cid).get(pet['id'])
    if not control or control['mount'] != MOUNT:
        return [], 0
    direction = control['direction']
    selected = {control['first_skill'], control['second_skill']}
    saved = load_training(db, cid, direction)
    rows = []
    for position, (skill, name, race, description) in enumerate(SKILLS[direction], 1):
        record = saved[skill]
        shown = effective_training(pet, record)
        stage = training_stage(shown)
        cap = skill_level_cap(pet, record)
        can_train = training_stage(record) == stage and shown['level'] < cap
        next_exp = threshold(shown['level'], shown['rebirth']) if can_train else -1
        desc = f'{description}#r当前上限：{STAGE_NAMES[stage]}{cap}级'
        if stage == 4:
            # newzq_stunt_info in 946 carries Rei and Fly, but has no Feng field.
            desc = '技能阶段：封圣#r' + desc
        rows.append(dict(active=int(skill in selected), stunt_id=skill, position=position,
                         grade=shown['level'], rei=shown['rebirth'], fly=shown['ascension'],
                         stuntexp=shown['experience'] if can_train else 0, stuntexp_next=next_exp,
                         name=name, desc=desc, race=race))
    return rows, direction


class MountStunts:
    def __init__(self, game):
        self.game = game
        self.p = game.progression
        self.s = game.summons

    def bound(self, sid):
        with self.p.transaction(write=False) as db:
            self.s._owned(db, sid)
            binding = load_controls(db, self.p.cid).get(sid)
            return packet(712, ['number', 'byte'], [sid, int(bool(binding and binding['mount'] == MOUNT))])

    def control_list(self, mid, mount=0, direction=0):
        rows = control_rows(self.game)
        if mid in (2270, 2273):
            return packet(mid, ['number', 'number', ('array', 'zq_ctrl_summon')], [mount, direction, rows])
        pets = self.s.snapshot()
        return packet(2274, [('array', 'zq_ctrl_summon'), ('array', 'number'), 'number', ('array', 'byte')],
                      [rows, [s['id'] for s in pets if s['fight']], 0, [s['show'] for s in pets]])

    def require_mount(self, db, mount, direction):
        growth = MountGrowth(self.game)
        growth.owned(db, mount)
        return growth.require(progress(db, self.p.cid), mount, direction)

    def refresh_skills(self, sid, notice, *, experience_spent=False):
        return self.game.defer_packets(lambda: (
            *(self.s.info_packets(sid) if experience_spent else ()),
            self.bound(sid), self.s.stunt_packet(sid), text_notice(notice)), fallback=text_notice(notice))

    def set_control(self, mount, direction, enabled, sid):
        if enabled not in (0, 1):
            raise ValueError('管制操作无效。')
        with self.p.transaction() as db:
            fu = self.require_mount(db, mount, direction)
            self.s._owned(db, sid)
            schema(db)
            if enabled:
                controls = load_controls(db, self.p.cid)
                assigned = sum(other != sid and (row['mount'], row['direction']) == (mount, direction)
                               for other, row in controls.items())
                if assigned >= 2 + int(fu.get('extra_slot', False)):
                    raise ValueError('此灵符的管制位置已满。')
                # A different owner, including after a trade, starts with a new selection.
                db.execute('INSERT INTO native_mount_guardians(character_id,summon_id,mount,direction) VALUES(?,?,?,?) '
                           'ON CONFLICT(summon_id) DO UPDATE SET character_id=excluded.character_id,'
                           'mount=excluded.mount,direction=excluded.direction,first_skill=0,second_skill=0 '
                           'WHERE (native_mount_guardians.character_id,native_mount_guardians.mount,'
                           'native_mount_guardians.direction)!=(excluded.character_id,excluded.mount,excluded.direction)',
                           (self.p.cid, sid, mount, direction))
            else:
                db.execute('DELETE FROM native_mount_guardians WHERE summon_id=? AND character_id=? '
                           'AND mount=? AND direction=?', (sid, self.p.cid, mount, direction))
        return self.game.defer_packets(lambda: (self.control_list(2270, mount, direction),
                                                self.bound(sid), self.s.stunt_packet(sid), *self.s.info_packets(sid)))

    def change(self, sid, skills):
        with self.p.transaction() as db:
            self.s._owned(db, sid)
            binding = load_controls(db, self.p.cid).get(sid)
            if not binding or binding['mount'] != MOUNT:
                raise ValueError('请先用避水金睛兽管制这只守护。')
            valid = SELECTABLE[binding['direction']]
            if len(skills) != 2 or len(set(skills)) != 2 or not valid.issuperset(skills):
                raise ValueError('请选择该方向的两种不同降魔神技。')
            db.execute('UPDATE native_mount_guardians SET first_skill=?,second_skill=? '
                       'WHERE character_id=? AND summon_id=?', (*sorted(skills), self.p.cid, sid))
        return self.refresh_skills(sid, '已经更新此守护携带的降魔神技。')

    def promote(self, sid, skill):
        with self.p.transaction() as db:
            pet = self.s._owned(db, sid)
            binding = load_controls(db, self.p.cid).get(sid)
            if not binding or binding['mount'] != MOUNT:
                raise ValueError('请先用避水金睛兽管制这只守护。')
            direction = binding['direction']
            training = load_training(db, self.p.cid, direction).get(skill)
            if training is None:
                raise ValueError('此技能不属于当前坐骑方向。')
            stage = training_stage(training)
            if stage == len(STAGE_NAMES) - 1:
                raise ValueError('此降魔神技已完成封圣。')
            if stage >= training_stage(pet):
                raise ValueError('请先提升守护阶段，降魔神技阶段不能超过守护。')
            cap = skill_level_cap(pet, training)
            # One native request handles all four transitions. Requiring the outgoing
            # stage cap prevents a repeated fly request from spending the seal fee.
            if training['level'] < cap:
                raise ValueError(f'降魔神技须达到{STAGE_NAMES[stage]}{cap}级才能升阶。')
            changes, cost = skill_promotion(pet, training, (772, 772, 771, 770)[stage])
            training.update(changes)
            store_training(db, self.p.cid, skill, training, direction)
            db.execute('UPDATE summons SET experience=experience-? WHERE id=?', (cost, sid))
        return self.refresh_skills(sid, f'降魔神技已升至{STAGE_NAMES[stage + 1]}。', experience_spent=True)

    def use_medicine(self, target, item_id):
        from native946_mall_bags import pages
        if self.game.battle is not None:
            raise ValueError('请先完成当前战斗。')
        cid = self.p.cid
        day = datetime.now(GAME_TIMEZONE).date().isoformat()
        with self.p.transaction() as db:
            item = db.execute('SELECT * FROM inventory WHERE id=? AND character_id=? AND type=?',
                              (item_id, cid, MEDICINE)).fetchone()
            if item is None or item['page'] not in pages(db, cid):
                raise ValueError('大圣膏不在已开启的背包中。')
            controls = load_controls(db, cid)
            if target in (0, cid):
                fighting = db.execute('SELECT id FROM summons WHERE character_id=? AND fight=1', (cid,)).fetchone()
                target = fighting['id'] if fighting else 0
            pet = self.s._owned(db, target) if target else None
            control = controls.get(target)
            if not control or control['mount'] != MOUNT or not pet['fight']:
                raise ValueError('请让避水金睛兽管制的守护出战后使用大圣膏。')
            direction = control['direction']
            if not control['first_skill'] or not control['second_skill']:
                raise ValueError('请先为该守护选择两个降魔神技。')
            used = db.execute('SELECT used FROM native_mount_stunt_medicine WHERE character_id=? AND day=?',
                              (cid, day)).fetchone()
            if used and used['used'] >= MEDICINE_DAILY_LIMIT:
                raise ValueError('今日已达到大圣膏的使用上限。')
            saved = load_training(db, cid, direction)
            selected = (control['first_skill'], control['second_skill'])
            # 先培养携带的技能。组内按原生面板的技能顺序承接剩余经验。
            order = (*selected, *(skill for skill in saved if skill not in selected))
            remaining = MEDICINE_EXPERIENCE
            for skill in order:
                if not remaining:
                    break
                record = saved[skill]
                credited = add_experience(record, pet, remaining)
                if credited:
                    remaining -= credited
                    store_training(db, cid, skill, record, direction)
            if remaining == MEDICINE_EXPERIENCE:
                raise ValueError('当前守护的降魔神技均已达到可培养上限。')
            consume(db, item)
            db.execute('INSERT INTO native_mount_stunt_medicine VALUES (?,?,1) '
                       'ON CONFLICT(character_id,day) DO UPDATE SET used=used+1', (cid, day))
        return self.game.defer_packets(lambda: (
            *self.p.item_packets(), self.s.stunt_packet(target),
            text_notice(f'增加了{MEDICINE_EXPERIENCE - remaining}点降魔神技经验。')))

    def receive(self, mid, reader):
        if mid in WRITES and self.game.battle is not None:
            raise ValueError('请先完成当前战斗。')
        if mid == REBORN:
            sid, skill = reader.integer(), reader.integer()
            reader.finish()
            return self.promote(sid, skill)
        if mid == CHANGE:
            sid, count = reader.integer(), reader.take(1)[0]
            if count != 2:
                raise ValueError('请选择两个降魔神技。')
            skills = [reader.integer() for _ in range(count)]
            reader.finish()
            return self.change(sid, skills)
        if mid == 2308:
            arguments = [reader.integer() for _ in range(4)]
            reader.finish()
            return self.set_control(*arguments)
        mount, direction = reader.integer(), reader.integer()
        reader.finish()
        if mid in (2287, 2305):
            from native946_mount_growth import selected
            sid = direction
            with self.p.transaction(write=False) as db:
                record = progress(db, self.p.cid)
                binding = load_controls(db, self.p.cid).get(sid) if mid == 2305 else None
            direction = binding['direction'] if binding and binding['mount'] == mount else selected(record, mount)
            if not direction:
                raise ValueError('请先装备要用来管制守护的灵符。')
            return self.set_control(mount, direction, int(mid == 2287), sid)
        with self.p.transaction(write=False) as db:
            self.require_mount(db, mount, direction)
        return self.control_list(2273, mount, direction)
