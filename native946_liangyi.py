"""946 Liangyi panels, trials and reward progress."""

from datetime import date, timedelta
import json
from pathlib import Path

from native946_codec import experience_notice_lines, packet, screen_notice, text_notice
from native946_role_growth import gold, talents
from native946_role_systems import day, save, state
from native946_wilderness import ENEMY_SLOTS, WildBattle


NPC = (2001, 6711)
STAGE_NPC = (8085, 980071)
STAGE_CELL = (44, 21)
VICTORY_CELL = (52, 20)
YANG_EXIT = 980075
YANG_EXIT_CELL = (40, 24)
COMPANION_BASE = 902000
LOCAL = json.loads(Path(__file__).with_name('native946_liangyi_local.json').read_text('utf8'))
YANG_STEPS = (
    dict(phase='起', contact='玉清道人', model=4345, cell=STAGE_CELL,
         landing=VICTORY_CELL, recommendation=80),
    *LOCAL['yang_followups'],
)
YIN_NPC = (8086, 980081)
YIN_EXIT = 980085
YIN_EXIT_CELL = (67, 38)
YIN_STEPS = LOCAL['yin_steps']
YANG = dict(key='yang', title='两仪之阳', npc=STAGE_NPC, steps=YANG_STEPS,
            exit=YANG_EXIT, exit_cell=YANG_EXIT_CELL, exit_name='阴阳之幻', exit_hint='传送至两仪之阴')
YIN = dict(key='yin', title='两仪之阴', npc=YIN_NPC, steps=YIN_STEPS,
           exit=YIN_EXIT, exit_cell=YIN_EXIT_CELL, exit_name='幻境传送', exit_hint='离开两仪之阴')
REALMS = {1: YANG, 2: YIN}
SCENE_REALMS = {realm['npc'][0]: realm for realm in REALMS.values()}
YIN_COMPANION = 102
ACTION = 'liangyi'
REQUESTS = frozenset(range(3243, 3255))
WRITES = frozenset({3244, 3245, 3247})
CLASSIC_ENTRY_LEVEL = 80
DAILY_HIGH_REWARD_LIMIT = 8
COMPANION_LIMIT = 4
STARTING_HEROES = (1, 2, 3, 4, 5, 6)
INITIAL_STRATEGY = 1

# INFO_LIANGYI_HUANJING_CHALLENGE uses the scene level as the wire ID.
# The actual scene IDs 8085–8099 are distinct from this list.
SCENES = (
    '两仪之阳', '两仪之阴', '太一径', '四象宫', '八卦乾天境',
    '八卦坤地境', '八卦巽风境', '八卦坎水境', '八卦震雷境', '八卦离火境',
    '艮兑山泽境', '天市仙苑', '紫微府', '太微亭', '六道太极门',
)
EARLY_SCENE_DETAILS = {
    1: '从两仪之阳开始挑战。',
    2: '两仪之阴可解锁助战英雄幽冥鬼将。',
    3: '太一径可解锁助战英雄金角元神、情花仙子。',
    4: '四象宫由青龙、白虎、朱雀、玄武镇守。',
}
DOCUMENTED_STEP_TOTALS = {1: 4, 2: 4, 3: 4, 4: 4, 7: 4}


def reward_period():
    today = date.fromisoformat(day())
    monday = today - timedelta(days=today.weekday())
    return today.isoformat(), monday.isoformat()


def daily_high_count(record, today):
    daily = record.get('daily_high', {})
    return daily['count'] if daily.get('day') == today else 0


def cleared_steps(record, realm=YANG):
    legacy = int(bool(record.get('first_yang_cleared'))) if realm is YANG else 0
    return max(record.get(f"{realm['key']}_best", 0), legacy)


def next_step(record, realm=YANG):
    # Old Yang saves only recorded the first trial. Resume them at 承.
    return record.get(f"{realm['key']}_next", cleared_steps(record, realm))


def stage_title(step, realm=YANG):
    return f"{realm['title']}·{realm['steps'][step]['phase']}"


def save_clear(record, step, realm):
    key = realm['key']
    record[f'{key}_next'] = step + 1
    record[f'{key}_best'] = max(cleared_steps(record, realm), step + 1)


def mark_week(record, step, monday, realm):
    weeks = record.setdefault(f"{realm['key']}_weeks", {})
    key = str(step)
    if weeks.get(key) == monday:
        return False
    weeks[key] = monday
    return True


def record_yang_victory(record, step):
    today, monday = reward_period()
    save_clear(record, step, YANG)
    if step == 0:
        record['first_yang_cleared'] = True
        if record.get('first_yang_week') != monday:
            record['first_yang_week'] = monday
            record.setdefault('first_yang_bonus_due', []).append(monday)
            return 'weekly'
    elif mark_week(record, step, monday, YANG):
        return 'weekly'
    return record_daily_reward(record, today)


def record_yin_victory(record, step):
    today, monday = reward_period()
    save_clear(record, step, YIN)
    if mark_week(record, step, monday, YIN):
        return 'weekly'
    return record_daily_reward(record, today)


def record_daily_reward(record, today):
    used = daily_high_count(record, today)
    if used < DAILY_HIGH_REWARD_LIMIT:
        record['daily_high'] = {'day': today, 'count': used + 1}
        return 'daily'
    return None


def scene_contact(scene, nid):
    realm = SCENE_REALMS.get(scene)
    return realm is not None and (nid == realm['exit'] or
                                  0 <= nid - realm['npc'][1] < len(realm['steps']))


def unlocked_heroes(record):
    if cleared_steps(record, YIN) == len(YIN_STEPS):
        return (*STARTING_HEROES, YIN_COMPANION)
    return STARTING_HEROES


def scene_guide(game):
    realm = SCENE_REALMS.get(game.character['map_id'])
    if realm is None:
        return ()
    contacts = [(realm['npc'][1] + index, row['contact'], stage_title(index, realm), row['model'], row['cell'])
                for index, row in enumerate(realm['steps'])]
    contacts.append((realm['exit'], realm['exit_name'], realm['exit_hint'], 4320, realm['exit_cell']))
    return tuple(packet(1589, ['oci_npc'], [dict(id=nid, name=name, title=title,
                       type=model, class_type=1, x=x * 20, y=y * 20, dir=4, layer=1, member_click=1)])
                 for nid, name, title, model, (x, y) in contacts)


class Liangyi:
    def __init__(self, game):
        self.game = game
        self.progression = game.progression

    def menu(self, services):
        return services._menu(
            NPC[1], '两仪幻境接引人',
            [('进行试炼', {'kind': ACTION, 'request': 3253}),
             ('选择助战', {'kind': ACTION, 'request': 3252})],
            speaker=NPC[1],
        )

    def stage_menu(self, nid):
        from native946_npc_services import NpcServices

        scene = self.game.character['map_id']
        self.validate_npc((scene, nid))
        realm = SCENE_REALMS[scene]
        steps = realm['steps']
        with self.progression.transaction(write=False) as db:
            current = next_step(self.read_roster(db), realm)
        if nid == realm['exit']:
            text = '挑战完当前幻境的所有试炼后，可前往下一境。'
            choices = [('前往下一关', dict(kind=ACTION, op='next_realm')),
                       ('返回长安', dict(kind=ACTION, op='exit')),
                       ('取消', dict(kind='close_dialogue'))]
        else:
            index = nid - realm['npc'][1]
            text = f"此处为{stage_title(index, realm)}，推荐挑战等级{steps[index]['recommendation']}。"
            choices = [('我想调整助战', dict(kind=ACTION, op='hire')),
                       ('取消', dict(kind='close_dialogue')),
                       ('返回长安', dict(kind=ACTION, op='exit'))]
            if index == current:
                choices.insert(0, ('直接挑战', dict(kind=ACTION, op='fight')))
            elif current == len(steps):
                text += f"#r本轮四场已经完成，请到{realm['exit_name']}处离开。"
            else:
                text += f'#r本轮请前往{stage_title(current, realm)}继续。'
        return NpcServices(self.game)._menu(nid, text, choices, speaker=nid)

    def validate_npc(self, location):
        from native946_npc_services import NpcServices

        char = self.game.character
        if char['map_id'] != location[0]:
            raise ValueError('请前往对应的两仪幻境联系人。')
        if scene_contact(*location):
            if self.game.battle:
                raise ValueError('请先结束战斗。')
            realm = SCENE_REALMS[location[0]]
            nid = location[1]
            cell = realm['exit_cell'] if nid == realm['exit'] else realm['steps'][nid - realm['npc'][1]]['cell']
            x, y = cell
            if max(abs(char['x'] - x), abs(char['y'] - y)) > 12:
                raise ValueError('请走近当前试炼的联系人。')
        else:
            NpcServices(self.game).validate(location[1])

    def validate_solo(self):
        if self.game.party_service.team(self.progression.cid) is not None:
            raise ValueError('两仪幻境为单人玩法，请先退出队伍。')
        hero = self.progression.snapshot()
        if hero['level'] < CLASSIC_ENTRY_LEVEL:
            raise ValueError(f'{CLASSIC_ENTRY_LEVEL}级后可挑战两仪幻境。')
        if hero['hp'] <= 0:
            raise ValueError('请先恢复气血，再挑战两仪幻境。')

    def transfer(self, scene, arrival):
        return self.game.change_scene(dict(to=scene, arrival=arrival, id=-scene), (ACTION, scene))

    def execute_dialogue(self, nid, action):
        if nid == NPC[1] and action.get('request') in (3252, 3253):
            self.validate_npc(NPC)
            reply = self.hire_panel() if action['request'] == 3252 else self.challenge_panel()
            return self.game.close_npc_dialogue(), reply
        scene = self.game.character['map_id']
        if not scene_contact(scene, nid):
            raise ValueError('两仪幻境对话选项无效。')
        self.validate_npc((scene, nid))
        realm = SCENE_REALMS[scene]
        if action.get('op') == 'hire':
            return self.game.close_npc_dialogue(), self.hire_panel()
        if action.get('op') == 'fight':
            return self.game.defer_packets(lambda: self.start(nid))
        if action.get('op') == 'next_realm':
            if nid != realm['exit']:
                raise ValueError('请前往当前幻境的传送点。')
            with self.progression.transaction(write=False) as db:
                record = self.read_roster(db)
            if next_step(record, realm) < len(realm['steps']):
                raise ValueError(f"请先完成本轮{realm['title']}的四场试炼。")
            if realm is YANG:
                return self.enter(YIN)
            raise ValueError('两仪之阴已通关。太一径暂未开放，可从这里返回长安。')
        if action.get('op') == 'exit':
            from native946_map import load_map
            from native946_world import world

            entrance = world().npc(*NPC)
            arrival = load_map(NPC[0]).nearest_walkable(entrance['x'] // 20, entrance['y'] // 20)
            return self.transfer(NPC[0], arrival)
        raise ValueError('两仪幻境对话选项无效。')

    def start(self, nid):
        scene = self.game.character['map_id']
        self.validate_npc((scene, nid))
        realm = SCENE_REALMS[scene]
        self.validate_solo()
        game = self.game
        cid = self.progression.cid
        service = game.party_service
        if game.battle or cid in service.battles:
            raise ValueError('请先结束战斗。')
        with self.progression.transaction(write=False) as db:
            record = self.read_roster(db)
        step = next_step(record, realm)
        if ((realm is YIN and cleared_steps(record) < len(YANG_STEPS))
                or step >= len(realm['steps']) or nid != realm['npc'][1] + step):
            raise ValueError('本轮试炼进度已变化，请与当前场次的联系人重新对话。')
        saved = {key: getattr(game, key) for key in ('battle', 'dialog_open', 'dialog_npc', 'dialog_actions')}
        try:
            battle_class = YangBattle if realm is YANG else YinBattle
            battle = battle_class(game, record['roster'], step)
            messages = battle.entry(game)
        except BaseException:
            service.battles.pop(cid, None)
            game._wild_battle = None
            for key, value in saved.items():
                setattr(game, key, value)
            raise
        service.enqueue(game, *messages)
        return ()

    def read_roster(self, db):
        return state(db, self.progression.cid, ACTION, {'roster': []})

    def challenge_panel(self):
        with self.progression.transaction(write=False) as db:
            record = self.read_roster(db)
            attributes = self.progression.attribute_values()
        today, monday = reward_period()
        weekly_cleared = int(record.get('first_yang_week') == monday)
        weekly_cleared += sum(week == monday for week in record.get('yang_weeks', {}).values())
        yin_weekly = sum(week == monday for week in record.get('yin_weeks', {}).values())
        weekly_realm = 1
        if yin_weekly:
            weekly_realm, weekly_cleared = 2, yin_weekly
        unlocked_level = 2 if cleared_steps(record) == len(YANG_STEPS) else 1
        return packet(
            3241,
            ['number', 'number', 'number', ('array', 'number'), ('array', 'number'),
             'number', 'number', 'number', 'number', 'number'],
            [unlocked_level, attributes['Evaluate'], attributes['EquipScore'], record['roster'], [],
             daily_high_count(record, today), DAILY_HIGH_REWARD_LIMIT, weekly_realm, weekly_cleared, 0],
        )

    def scene_info(self, level):
        if not 1 <= level <= len(SCENES):
            raise ValueError('两仪幻境关卡编号无效。')
        description = EARLY_SCENE_DETAILS.get(level, '幻境尚被迷雾笼罩。')
        realm = REALMS.get(level)
        cleared = 0
        unlock = False
        if realm:
            with self.progression.transaction(write=False) as db:
                record = self.read_roster(db)
            cleared = cleared_steps(record, realm)
            unlock = realm is YANG or cleared_steps(record) == len(YANG_STEPS)
        if unlock:
            description += '#r#Y当前开放起、承、转、合四场试炼。#n'
        elif realm is YIN:
            description += '#r#Y通过两仪之阳后开放。#n'
        else:
            description += '#r#Y该关卡暂未开放。#n'
        # The classic official panel image gives the first scene's recommendations.
        evaluation, equip_score = (2000, 2500) if level == 1 else (0, 0)
        return packet(
            3239, ['string', 'string', *(['number'] * 5)],
            [SCENES[level - 1], description, evaluation, equip_score, level, cleared,
             DOCUMENTED_STEP_TOTALS.get(level, 0)],
        )

    def hire_panel(self, record=None):
        if record is None:
            with self.progression.transaction(write=False) as db:
                record = self.read_roster(db)
        # The UI consumes matching arrays. An empty ability table leaves the
        # unverified attribute scaling out of the companion details.
        def companion_fields(heroes):
            count = len(heroes)
            return [heroes, [INITIAL_STRATEGY] * count, [0] * count, ['{}'] * count]

        companion_types = [('array', 'number')] * 3 + [('array', 'string')]
        return packet(
            3240, ['number', *companion_types, *companion_types],
            [COMPANION_LIMIT, *companion_fields(record['roster']), *companion_fields(unlocked_heroes(record))],
        )

    def update_roster(self, mid, hero, strategy):
        if mid == 3247 and strategy != INITIAL_STRATEGY:
            raise ValueError('当前契合度只开放明哲保身。')
        with self.progression.transaction() as db:
            record = self.read_roster(db)
            if hero not in unlocked_heroes(record):
                raise ValueError('请先解锁该助战英雄。')
            roster = record['roster']
            if mid == 3247 and hero not in roster:
                if len(roster) >= COMPANION_LIMIT:
                    raise ValueError('最多选择4名助战英雄。')
                roster.append(hero)
                save(db, self.progression.cid, ACTION, record)
            elif mid == 3245 and hero in roster:
                roster.remove(hero)
                save(db, self.progression.cid, ACTION, record)
        return self.hire_panel(record)

    def receive(self, mid, reader):
        in_trial = self.game.character['map_id'] in SCENE_REALMS
        if in_trial and mid in (3243, 3245, 3247, 3252):
            if self.game.battle:
                raise ValueError('请先结束战斗。')
        else:
            self.validate_npc(NPC)
        first = reader.integer() if 3243 <= mid <= 3251 and mid != 3246 else None
        strategy = reader.integer() if mid in (3243, 3247) else None
        reader.finish()

        if mid == 3253:
            return self.challenge_panel()
        if mid == 3249:
            return self.scene_info(first)
        if mid == 3252:
            return self.hire_panel()
        if mid in (3245, 3247):
            return self.update_roster(mid, first, strategy)
        if mid == 3243:
            with self.progression.transaction(write=False) as db:
                record = self.read_roster(db)
            if first not in record['roster'] or strategy != INITIAL_STRATEGY:
                raise ValueError('该助战未出战或作战方针尚未解锁。')
            return self.hire_panel(record)
        if mid == 3254:
            return packet(3242, [('array', 'number'), 'string'], [[], '{}'])
        if mid == 3248:
            return packet(3238, ['number'] * 5 + ['string'], [0, 0, 0, 1, 1, '{}'])
        if mid == 3246:
            raise ValueError('暂无可领取的两仪幻境排行奖励。')
        if mid in (3250, 3251):
            raise ValueError('尚未解锁可使用的神魔技能。')
        realm = REALMS.get(first)
        if realm is None:
            raise ValueError('当前开放两仪之阳和两仪之阴。')
        return self.enter(realm)

    def enter(self, realm):
        from native946_world import world

        self.validate_solo()
        scene = realm['npc'][0]
        with self.progression.transaction() as db:
            record = self.read_roster(db)
            if realm is YIN and cleared_steps(record) < len(YANG_STEPS):
                raise ValueError('请先完成两仪之阳的四场试炼。')
            if next_step(record, realm) == len(realm['steps']):
                record[f"{realm['key']}_next"] = 0
                save(db, self.progression.cid, ACTION, record)
            return self.transfer(scene, world().scene(scene)['arrival'])


def enemy_templates(rows):
    for name, model, hp, attack, defense, initiative, *spell in rows:
        stats = dict(hpmax=hp, mpmax=100, attack=attack, defense=defense, initiative=initiative)
        if spell:
            skills, chance, interval, power = spell[0]
            stats.update(skills=dict.fromkeys(skills, 1), enemy_spell_percent=chance,
                         enemy_spell_interval=interval, local_spell_damage=power)
        yield dict(name=name, type=model, guardian_type=0, combat_stats=stats)


class TrialBattle(WildBattle):
    def __init__(self, game, roster, step, realm):
        self.step = step
        self.realm = realm
        self.trial = realm['steps'][step]
        self.legacy_first = realm is YANG and step == 0
        enemies = LOCAL['enemies'] if self.legacy_first else list(enemy_templates(self.trial['enemies']))
        super().__init__(game, [game], dict(
            scene_name=stage_title(step, realm), levels=[self.trial['recommendation']] * 2,
            fixed_roster=True, enemies=enemies, immediate_defeat=True,
        ))
        hero = self.state['fighters'][self.leader]
        stats = LOCAL['companion_stats']
        for slot, hero_id in enumerate(roster, 2):
            fid = COMPANION_BASE + slot
            self.state['fighters'][fid] = dict(
                **LOCAL['companions'][str(hero_id)], **stats, id=fid, owner=self.leader,
                kind='companion', camp=4, slot=slot, level=hero['level'],
                hp=stats['hpmax'], mp=stats['mpmax'], exit_on_defeat=True,
            )

    def actor_orders(self, fid):
        if self.state['fighters'].get(fid, {}).get('kind') == 'companion':
            target = next(iter(self.enemies()), None)
            return [dict(kind='attack', target=target['id'], skill=10, mana=0)] if target else []
        return super().actor_orders(fid)

    def remove_enemy(self, runtime, enemy):
        enemy['removed'] = True
        runtime.out.append(packet(2137, ['number'], [enemy['id']]))

    def reinforce(self, runtime, additions, notice):
        runtime.out.append(screen_notice(notice))
        occupied = {enemy['slot'] for enemy in self.enemies()}
        available = (slot for slot in range(1, ENEMY_SLOTS + 1) if slot not in occupied)
        fid = max(f['id'] for f in runtime.fighters.values() if f['kind'] == 'enemy')
        game = self.games[self.leader]
        level = self.trial['recommendation']
        for slot, template in zip(available, enemy_templates(additions)):
            for old in list(runtime.fighters.values()):
                if old['camp'] == 3 and old['slot'] == slot and not old.get('removed'):
                    self.remove_enemy(runtime, old)
            fid += 1
            stats = template['combat_stats']
            enemy = dict(stats, id=fid, name=template['name'], type=template['type'],
                         guardian_type=0, kind='enemy', camp=3, slot=slot, level=level,
                         hp=stats['hpmax'], mp=stats['mpmax'], exit_on_defeat=True,
                         removed=False, captured=False)
            runtime.fighters[fid] = enemy
            runtime.prepare(enemy)
            runtime.out.append(game.fighter(fid, enemy['type'], enemy['name'], 3, 2, slot, level, mid=2128))
            runtime.bars(enemy, initialize=True)

    def settle(self, db, victory):
        if self.state['settled']:
            return
        cid = self.leader
        game = self.games[cid]
        if not victory:
            self.settle_guardians_on_exit()
            return
        route = Liangyi(game)
        record = route.read_roster(db)
        if next_step(record, self.realm) != self.step:
            raise ValueError('两仪幻境的试炼进度已经变化。')
        base = LOCAL['victory'] if self.legacy_first else self.trial['victory']
        record_victory = record_yang_victory if self.realm is YANG else record_yin_victory
        unlocked_before = self.realm is YIN and YIN_COMPANION in unlocked_heroes(record)
        category = record_victory(record, self.step)
        reward = dict(base) if category else dict.fromkeys(base, 0)
        reward['category'] = category
        if self.legacy_first:
            weekly_bonus = LOCAL.get('weekly_first_bonus')
            if weekly_bonus and (due_weeks := record.pop('first_yang_bonus_due', [])):
                reward['weekly_awards'] = len(due_weeks)
                for key in ('experience', 'condensation_experience'):
                    reward[key] += weekly_bonus[key] * len(due_weeks)
        elif category == 'weekly':
            # Extend the same local weekly uplift approved for the first trial.
            reward['weekly_awards'] = 1
            reward['experience'] += base['experience']
            reward['condensation_experience'] += 2 * base['condensation_experience']
        initial_pet = next(iter(self.state['participants'][cid]), None)
        char = game.character
        awarded = game.characters.settle_battle(
            char['owner'], cid, ACTION + ':' + self.id, True,
            experience=reward['experience'], gold=0, advance_quest=False,
        )
        if awarded:
            talent = talents(db, cid)
            talent['zhenqi'] += reward['zhenqi']
            save(db, cid, 'talent', talent)
            condensation = gold(db, cid)
            gained = min(reward['condensation_experience'], max(0, 99999999 - condensation['exp']))
            condensation['exp'] += gained
            reward['condensation_experience'] = gained
            save(db, cid, 'goldbody', condensation)
            save(db, cid, ACTION, record)
            game.auto_level()
            for pet in self.state['participants'][cid].values():
                amount = reward['guardian_experience'] if pet['id'] == initial_pet else 0
                game.summons.settle(pet['id'], self.id, pet['hp'], pet['mp'], True,
                                    experience=amount, neidan_experience=0, stunt_experience=0)
            x, y = self.trial['landing']
            scene = self.realm['npc'][0]
            revision = game.characters.change_scene(char['owner'], cid, scene, scene, x, y,
                                                     char.get('position_revision', 0))
            char.update(x=x, y=y, position_revision=revision)
            self.state['rewards'] = {cid: reward}
            if self.realm is YIN and not unlocked_before and YIN_COMPANION in unlocked_heroes(record):
                self.state['yin_companion_unlocked'] = True
        self.state['settled'] = True

    def finish(self, victory):
        if victory and self.state['phase'] != 'finished':
            game = self.games[self.leader]
            landing = tuple(self.trial['landing'])
            game.last_path = {landing}
            game._arrival_guard = landing
        super().finish(victory)

    def finish_messages(self, cid, victory):
        if not victory:
            return (text_notice('已结束本场试炼，可恢复后再挑战。'),)
        reward = self.state.get('rewards', {}).get(cid)
        if reward is None:
            return ()
        realm = self.realm
        if self.step + 1 < len(realm['steps']):
            progress_notice = f'本场已完成，请前往{stage_title(self.step + 1, realm)}。'
        else:
            progress_notice = f"{realm['title']}四场试炼已完成，请前往{realm['exit_name']}。"
        progress = (text_notice(progress_notice),)
        if self.state.get('yin_companion_unlocked'):
            progress += (text_notice('已解锁助战英雄幽冥鬼将。'),)
        if not reward['category'] and not reward.get('weekly_awards'):
            return (text_notice('今日两仪幻境的高额奖励次数已用完。'), *progress)
        pet = next(iter(self.state['participants'][cid].values()), None)
        guardian = [(pet['name'], reward['guardian_experience'])] if pet else []
        lines = experience_notice_lines(reward['experience'], guardian, highlighted=True)
        weekly_awards = reward.get('weekly_awards', 0)
        if weekly_awards:
            lines.insert(0, f'{stage_title(self.step, realm)}已结算{weekly_awards}份周首胜奖励。')
        elif reward['category'] == 'weekly':
            lines.insert(0, f'已记录{stage_title(self.step, realm)}的本周首胜。')
        lines.extend((f"你获得了#G{reward['zhenqi']}#n真气。",
                      f"你获得了#G{reward['condensation_experience']}#n凝气经验。"))
        return (screen_notice('#r'.join(lines)), *progress)


class YangBattle(TrialBattle):
    def __init__(self, game, roster, step):
        super().__init__(game, roster, step, YANG)

    def after_round(self, runtime):
        additions = self.trial.get('reinforcements')
        if not additions or self.state.get('yang_reinforced') or not self.allies():
            return
        if any(enemy['name'] != self.trial.get('persistent_boss') for enemy in self.enemies()):
            return
        self.state['yang_reinforced'] = True
        self.reinforce(runtime, additions, self.trial['reinforcement_trigger'])


class YinBattle(TrialBattle):
    def __init__(self, game, roster, step):
        super().__init__(game, roster, step, YIN)

    def on_round_start(self, runtime):
        living = self.enemies()
        rules = self.trial['mechanic']
        if self.step == 1:
            soul = next((enemy for enemy in living if enemy['name'] == '墨吏邪魂'), None)
            if soul:
                runtime.out.append(screen_notice('邪魂愤怒了，全员受到损伤。'))
                targets = self.allies()
                if targets:
                    runtime.group(soul, targets, rules['effect_skill'])
                    for target in targets:
                        runtime.damage(soul, target, max(1, target['hpmax'] * rules['damage_percent'] // 100),
                                       'fire', active=False, fixed_power=True, allow_protection=False)
                    runtime.end()
        elif self.step == 2:
            healer = next((enemy for enemy in living if enemy['name'] == '爱别离'), None)
            if healer:
                self.heal_enemies(runtime, healer, rules['round_heal_percent'])

    def heal_enemies(self, runtime, healer, percent):
        for enemy in self.enemies():
            if enemy is not healer and enemy['hp'] < enemy['hpmax']:
                runtime.heal(healer, enemy, max(1, enemy['hpmax'] * percent // 100))

    def after_action(self, runtime):
        if not self.allies():
            return
        living = self.enemies()
        if self.step == 0 and len(living) == 1 and living[0]['name'] == '幽卒·贪':
            self.remove_enemy(runtime, living[0])
            runtime.out.append(screen_notice('幽卒·贪逃跑成功。'))
        elif self.step == 1 and not self.state.get('yin_reinforced'):
            if not any(enemy['name'] == '墨吏邪魂' for enemy in living):
                self.state['yin_reinforced'] = True
                self.reinforce(runtime, self.trial['reinforcements'], '暴怒的贪魂现身。')
        elif self.step == 2 and not self.state.get('yin_death_healed'):
            healer = next(enemy for enemy in runtime.fighters.values()
                          if enemy['kind'] == 'enemy' and enemy['name'] == '爱别离')
            if healer['hp'] <= 0:
                self.state['yin_death_healed'] = True
                if living:
                    runtime.out.append(screen_notice('爱别离消散，敌人气血大幅回升。'))
                    self.heal_enemies(runtime, healer, self.trial['mechanic']['death_heal_percent'])

    def after_round(self, runtime):
        self.after_action(runtime)
