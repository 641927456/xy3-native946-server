"""The 946 character page's achievement panel and verified rewards."""

import json
import re
from collections import Counter
from itertools import islice
from pathlib import Path
from secrets import randbelow
from time import monotonic

from native946_codec import packet, text_notice
from native946_role_systems import save, state, text
from native946_training import state as cultivation
from native946_star_rewards import ACHIEVEMENTS as STAR_ACHIEVEMENTS, earned as star_earned, grant_experience
from native946_school_daily import ACHIEVEMENT_ID as SCHOOL_ACHIEVEMENT, ACHIEVEMENT_REWARD, earned_on as school_earned


DATA = json.loads(Path(__file__).with_name('native946_achievements_data.json').read_text('utf8'))
LEVELS = {int(key): row for key, row in DATA['levels'].items()}
TRANSFORMS = {int(key): row for key, row in DATA['transform_levels'].items()}
TRANSFORM_CARDS = {int(key): row for key, row in DATA['transform_card_counts'].items()}
TRANSFORM_CARD_SOURCES = {int(key): row for key, row in DATA['transform_card_sources'].items()}
NEWBIE_ACHIEVEMENT = 1110101
REWARDS = {**LEVELS, **TRANSFORMS, **TRANSFORM_CARDS, NEWBIE_ACHIEVEMENT: DATA['newbie'],
           **TRANSFORM_CARD_SOURCES, **STAR_ACHIEVEMENTS, SCHOOL_ACHIEVEMENT: ACHIEVEMENT_REWARD}
LEVEL_CONDITION = re.compile(r'(?:成功)?升到(?:(\d)转|(飞升|封圣))?(\d+)级')
REQUEST_TYPES = {
    3484: ['number', 'number', 'number'], 3483: ['number'],
    3481: ['number'], 3482: ['number'], 1031: ['byte', 'number'],
}
WRITES = {3482, 1031}
SYSTEM = 'achievements'
CRAFT_PROGRESS = 'achievement_crafts'
HOLY_WEAPON_CRAFT = 3101401
DIVINE_REALM_CRAFT = 3102601
GUARDIAN_SKILL_CRAFT = 3200005
TOP_GUARDIAN_ARTIFACT_CRAFT = 3202603
CRAFT_REQUIREMENTS = {
    HOLY_WEAPON_CRAFT: 1,
    DIVINE_REALM_CRAFT: 1,
    GUARDIAN_SKILL_CRAFT: 500,
    TOP_GUARDIAN_ARTIFACT_CRAFT: 50,
}


def required_grade(row):
    match = LEVEL_CONDITION.fullmatch(row['mini_desc'])
    if not match:
        raise ValueError('殊勋等级条件未核实。')
    rebirth, stage, level = match.groups()
    if stage == '封圣':
        return 111000, int(level)
    if stage == '飞升':
        return 12000, int(level)
    return 1000 * int(rebirth or 0), int(level)


REQUIREMENTS = {aid: required_grade(row) for aid, row in LEVELS.items()}
TRANSFORM_REQUIREMENTS = {
    aid: int(row['mini_desc'].removeprefix('七十二变达到').removesuffix('级'))
    for aid, row in TRANSFORMS.items()
}
TRANSFORM_KINDS = ('飞禽变', '猛兽变', '水族变', '凡人变', '天仙变', '厉鬼变', '妖精变', '萌宠变')
TRANSFORM_CARD_REQUIREMENTS = {}
for _aid, _row in TRANSFORM_CARDS.items():
    _count, _kind = _row['mini_desc'].removeprefix('激活').removesuffix('卡').split('张')
    TRANSFORM_CARD_REQUIREMENTS[_aid] = TRANSFORM_KINDS.index(_kind) + 1, int(_count)


def character(db, target):
    row = db.execute('SELECT id,name,role_id,race,sex,level FROM characters WHERE id=?', (target,)).fetchone()
    if row is None:
        raise ValueError('该角色不在本机。')
    return row


def transform_level(db, cid):
    return db.execute('SELECT coalesce(max(level),0) FROM native_transform_levels WHERE character_id=?',
                      (cid,)).fetchone()[0]


def transform_earned(level):
    return {aid for aid, required in TRANSFORM_REQUIREMENTS.items() if level >= required}


def transform_card_counts(db, cid):
    from native946_inventory_features import DATA as inventory

    catalog = inventory['transform_cards']
    return Counter(catalog[str(card)]['kind'] for (card,) in db.execute(
        'SELECT card_type FROM native_transform_cards WHERE character_id=?', (cid,))
        if str(card) in catalog)


def task_card_sources(db, cid):
    # New multi-stage Sanjie tasks settle each stage. Only the last stage
    # grants Sanjie points and completes the quest. Old single-stage quests
    # grant points on every completion.
    counts = dict(db.execute(
        "SELECT q.kind,count(*) FROM native_npc_quest_members m "
        "JOIN native_npc_quests q ON q.id=m.task_id "
        "JOIN native_npc_quest_rewards r ON r.task_id=m.task_id AND r.character_id=m.character_id "
        "WHERE m.character_id=? AND m.state='completed' AND q.kind IN ('ghost','school','sanjie') "
        "AND (q.kind<>'sanjie' OR r.points>0) GROUP BY q.kind", (cid,)))
    return {aid for kind, aid, required in (
        ('ghost', 3000004, 5000), ('school', 3001004, 5000), ('sanjie', 3001403, 1000))
        if counts.get(kind, 0) >= required}


def record_craft(db, cid, aid):
    key = str(aid)
    progress = state(db, cid, CRAFT_PROGRESS)
    total = progress.get(key, 0)
    if total < CRAFT_REQUIREMENTS[aid]:
        progress[key] = total + 1
        save(db, cid, CRAFT_PROGRESS, progress)


def card_sources_earned(db, cid):
    from native946_constellations import historic_stars
    from native946_hero_extra_points import values as extra_points
    from native946_inventory import active_page
    from native946_role_city_war import knights
    from native946_lineups import levels as lineup_levels, meta as lineup_meta
    from native946_role_growth import talent_levels
    from native946_role_society import OFFICIAL_NAMES, buildings, official
    from native946_shangyu import EQUIPMENT_ITEMS

    page = active_page(db, cid)
    pendant = db.execute('SELECT i.type FROM inventory i JOIN native_equipment e '
                         'ON e.item_id=i.id AND e.character_id=i.character_id '
                         'WHERE i.character_id=? AND i.page=? AND i.slot=13 AND e.slot=13 AND e.grade=6',
                         (cid, page)).fetchone()
    pendant_meta = EQUIPMENT_ITEMS.get(str(pendant[0]), {}) if pendant else {}

    officer = official(db, cid)
    checks = {
        1240504: db.execute('SELECT 1 FROM summons WHERE character_id=? AND amity>=50000',
                            (cid,)).fetchone(),
        2500106: sum(extra_points(db, cid).values()) >= 150,
        2500403: sum(rank >= 10 for rank in talent_levels(db, cid).values()) >= 5,
        2501501: any(rank >= 4 and lineup_meta(kind)['Type'] == 2
                     for kind, rank in lineup_levels(db, cid).items()),
        2502805: any(row['kind'] == 1 and row['level'] >= 25 for row in buildings(db, cid)),
        2502706: sum(not knight.get('HomeOwner') for knight in knights(db, cid)) >= 30,
        2503506: officer['level'] >= OFFICIAL_NAMES.index('正五品'),
        2800004: sum(1 for _ in islice(historic_stars(db, cid), 500)) == 500,
        3001304: db.execute("SELECT 1 FROM native_chain_runs r "
                            "JOIN native_chain_rewards a ON a.run_id=r.id AND a.character_id=r.character_id "
                            "WHERE r.character_id=? AND r.state='completed' AND r.ring=300 "
                            "AND a.ring=300 LIMIT 1 OFFSET 99", (cid,)).fetchone(),
        3002404: db.execute("SELECT 1 FROM native_role_system_events "
                            "WHERE character_id=? AND source='treasure_dig' LIMIT 1 OFFSET 999",
                            (cid,)).fetchone(),
        3002604: officer.get('task_completed', 0) >= 1000,
        3002702: officer.get('task_best_streak', 0) >= 100,
        3107003: db.execute('SELECT 1 FROM inventory i JOIN native_fashion_strength f '
                            'ON f.item_id=i.id AND f.character_id=i.character_id '
                            'WHERE i.character_id=? AND i.page=? AND i.slot IN (20,21,22) '
                            'AND f.level=10 LIMIT 1 OFFSET 2', (cid, page)).fetchone(),
        3107405: pendant_meta.get('slot') == 13 and pendant_meta.get('grade') == 6,
        3700002: db.execute('SELECT 1 FROM native_contacts WHERE character_id=? '
                            'AND (group_id=1 OR group_id BETWEEN 3 AND 31) LIMIT 1 OFFSET 49',
                            (cid,)).fetchone(),
        3603002: db.execute('SELECT 1 FROM native_workshops WHERE character_id=? AND rank=9',
                            (cid,)).fetchone(),
    }
    crafts = state(db, cid, CRAFT_PROGRESS)
    earned_crafts = {aid for aid, required in CRAFT_REQUIREMENTS.items()
                     if crafts.get(str(aid), 0) >= required}
    return {aid for aid, reached in checks.items() if reached} | earned_crafts | task_card_sources(db, cid)


def completed(db, role):
    cid = role['id']
    s = cultivation(db, cid)
    stage = 100000 * s['sanctification'] + 10000 * s['ascension'] + 1000 * s['rebirth']
    earned = {aid for aid, (required_stage, level) in REQUIREMENTS.items()
              if stage >= required_stage and role['level'] >= level}
    if db.execute("SELECT 1 FROM native_campaign_runs WHERE character_id=? "
                  "AND chapter='newbie' AND state='completed'", (cid,)).fetchone():
        earned.add(NEWBIE_ACHIEVEMENT)
    if school_earned(db, cid):
        earned.add(SCHOOL_ACHIEVEMENT)
    counts = transform_card_counts(db, cid)
    earned.update(aid for aid, (kind, required) in TRANSFORM_CARD_REQUIREMENTS.items()
                  if counts[kind] >= required)
    return earned | star_earned(db, cid) | transform_earned(transform_level(db, cid)) | card_sources_earned(db, cid)


def claims(db, cid):
    return state(db, cid, SYSTEM, {'claimed': []})['claimed']


def completion_packets(db, cid, earned):
    pending = sorted(earned - set(claims(db, cid))) if earned else []
    if not pending:
        return ()
    return (*(packet(5, ['number'], [aid]) for aid in pending), packet(7, ['number'], [1]))


def transform_completion_packets(db, cid, previous_level, new_level):
    return completion_packets(db, cid, transform_earned(new_level) - transform_earned(previous_level))


def transform_card_completion_packets(db, cid, kind):
    count = transform_card_counts(db, cid)[kind]
    earned = {aid for aid, condition in TRANSFORM_CARD_REQUIREMENTS.items() if condition == (kind, count)}
    return completion_packets(db, cid, earned)


def open_panel(db, viewer, owner):
    from native946_mall_portraits import current

    role = character(db, owner)
    done = set(claims(db, owner))
    pending = completed(db, role) - done
    profile = dict(owner_id=owner, owner_name=role['name'],
                   owner_icon=current(db, owner, role['role_id']) or role['role_id'],
                   achieve_value=sum(REWARDS[aid]['achieve_value'] for aid in done | pending))
    reply = packet(3479, ['achieve_show_info', 'number', 'string', 'string'],
                   [profile, 0, text(dict.fromkeys(sorted(done), 1)), text(dict.fromkeys(sorted(pending), 1))])
    if viewer == owner:
        return reply, packet(7, ['number'], [int(bool(pending))])
    return reply


def skill_reward(role, data):
    key = str(role['race'] * 10 + role['sex'])
    for entry in data.split(','):
        identity, skills, amount = entry.split('@')
        if identity == key:
            return [int(skill) for skill in skills.split('&')], int(amount)
    raise ValueError('当前角色没有对应的殊勋法术奖励。')


def claim(game, db, aid, *, confirmed=False):
    cid = game.progression.cid
    claimed = claims(db, cid)
    if aid in claimed:
        return packet(6, ['number'], [aid]), text_notice('这项殊勋奖励已领取。')
    if aid not in REWARDS:
        raise ValueError('这项殊勋奖励尚未接入本机。')
    if game.battle is not None:
        raise ValueError('请结束战斗后领取殊勋奖励。')
    role = character(db, cid)
    earned = completed(db, role)
    if aid not in earned:
        if aid == NEWBIE_ACHIEVEMENT:
            raise ValueError('请完成新手剧情「初入三界」后再领取。')
        if aid in STAR_ACHIEVEMENTS:
            raise ValueError('尚未完成这项殊勋要求的星宿挑战。')
        if aid == SCHOOL_ACHIEVEMENT:
            raise ValueError('请先在同一日完成20次师门任务。')
        if aid in TRANSFORMS:
            raise ValueError(f'七十二变需达到{TRANSFORM_REQUIREMENTS[aid]}级。')
        if aid in TRANSFORM_CARDS:
            raise ValueError(TRANSFORM_CARDS[aid]['mini_desc'] + '后方可领取。')
        if aid in TRANSFORM_CARD_SOURCES:
            raise ValueError(TRANSFORM_CARD_SOURCES[aid]['mini_desc'].rstrip('。！') + '后方可领取。')
        raise ValueError('尚未达到这项殊勋的等级条件。')

    reward = REWARDS[aid]
    kind, data = reward['award_type'], reward['award_data']
    message = '已领取殊勋「' + reward['name'] + '」的奖励。'
    if aid in STAR_ACHIEVEMENTS:
        paid = grant_experience(game,db,reward)
        message = f"已领取殊勋「{reward['name']}」的奖励，本次发放{paid}人物经验。"
    elif kind == 2:
        skills, amount = skill_reward(role, data)
        ranks = dict(db.execute('SELECT skill_id,rank FROM learned_skills WHERE character_id=?', (cid,)))
        if not confirmed and any(skill not in ranks for skill in skills):
            session = 100_000_000 + randbelow(900_000_000)
            game._achievement_confirm = session, aid, monotonic() + 60
            return packet(1020, ['string', 'string', 'string', 'string', 'number'],
                          ['殊勋奖励', '奖励包含尚未学习的法术。确认后将获得对应的法术熟练度。',
                           '确认领取', '取消', session])
        from native946_school import practice_limit

        cap = practice_limit(cultivation(db, cid))
        for skill in skills:
            rank = ranks.get(skill, 0)
            updated = max(rank, min(cap, rank + amount))
            db.execute('INSERT INTO learned_skills VALUES(?,?,?) ON CONFLICT(character_id,skill_id) '
                       'DO UPDATE SET rank=excluded.rank', (cid, skill, updated))
    elif kind == 1:
        db.execute('UPDATE characters SET experience=experience+? WHERE id=?', (int(data), cid))
    elif kind in (6, 17):  # Inventory item and BODY_CARD.
        from native946_inventory_features import give

        identity, item, amount = data.split('@')
        if identity != '999':
            raise ValueError('当前角色没有对应的殊勋物品奖励。')
        give(db, game.progression, int(item), int(amount))
    elif kind == 12:
        from native946_role_growth import talents

        talent = talents(db, cid)
        talent['zhenqi'] += int(data)
        save(db, cid, 'talent', talent)
    else:
        raise ValueError('这项殊勋奖励尚未接入本机。')

    save(db, cid, SYSTEM, {'claimed': sorted([*claimed, aid])})
    ack = packet(6, ['number'], [aid])
    highlight = packet(7, ['number'], [int(bool(earned - set(claimed) - {aid}))])
    return (ack, highlight, text_notice(message),
            game.defer_packets(lambda: (*game.progression.sync(), game.progression.combat_skills_packet())))


def receive(game, mid, reader):
    if mid == 1031:
        answer = reader.take(1)[0]
        session = reader.integer()
        reader.finish()
        pending = getattr(game, '_achievement_confirm', None)
        if not pending or session != pending[0] or monotonic() >= pending[2]:
            raise ValueError('殊勋领奖确认已失效，请重新点击奖励。')
        if answer not in (1, 2, 3):
            raise ValueError('无效的确认选项。')
        game._achievement_confirm = None
        if answer != 1:
            return None
        with game.progression.transaction() as db:
            return claim(game, db, pending[1], confirmed=True)

    value = reader.integer()
    cid = game.progression.cid
    if mid == 3484:
        aid, need_time = reader.integer(), reader.integer()
        reader.finish()
        with game.progression.transaction(write=False) as db:
            character(db, value or cid)
        # Version 2 selects the new panel in the stock 946 callback.
        return packet(3480, ['number'] * 4, [2, value or cid, aid, need_time])
    reader.finish()
    if mid == 3483:
        with game.progression.transaction(write=False) as db:
            return open_panel(db, cid, value or cid)
    if mid == 3481:
        # Existing saves establish level eligibility but contain no gain date.
        return packet(3478, ['number', 'number', 'string'], [value, -1, ''])
    with game.progression.transaction() as db:
        return claim(game, db, value)
