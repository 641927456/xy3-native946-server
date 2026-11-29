"""946 Liangyi panels and the first Yang encounter."""

from datetime import date, timedelta
import json
from pathlib import Path

from native946_codec import experience_notice_lines, packet, screen_notice, text_notice
from native946_role_growth import gold, talents
from native946_role_systems import day, save, state
from native946_wilderness import WildBattle


NPC = (2001, 6711)
STAGE_NPC = (8085, 980071)
STAGE_CELL = (44, 21)
VICTORY_CELL = (52, 20)
COMPANION_BASE = 902000
LOCAL = json.loads(Path(__file__).with_name('native946_liangyi_local.json').read_text('utf8'))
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


def record_first_yang_victory(record):
    today, monday = reward_period()
    record['first_yang_cleared'] = True
    if record.get('first_yang_week') != monday:
        record['first_yang_week'] = monday
        record.setdefault('first_yang_bonus_due', []).append(monday)
        return True
    used = daily_high_count(record, today)
    if used < DAILY_HIGH_REWARD_LIMIT:
        record['daily_high'] = {'day': today, 'count': used + 1}
    return False


def scene_guide(game):
    if game.character['map_id'] != STAGE_NPC[0]:
        return ()
    x, y = STAGE_CELL
    guide = dict(id=STAGE_NPC[1], name='玉清道人', title='两仪之阳·起',
                 type=4345, class_type=1, x=x * 20, y=y * 20, dir=4, layer=1, member_click=1)
    return (packet(1589, ['oci_npc'], [guide]),)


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

    def stage_menu(self):
        from native946_npc_services import NpcServices

        self.validate_npc(STAGE_NPC)
        return NpcServices(self.game)._menu(
            STAGE_NPC[1], '此处为两仪之阳·起，推荐挑战等级80。', [
                ('直接挑战', dict(kind=ACTION, op='fight')),
                ('我想调整助战', dict(kind=ACTION, op='hire')),
                ('取消', dict(kind='close_dialogue')),
                ('返回长安', dict(kind=ACTION, op='exit')),
            ], speaker=STAGE_NPC[1],
        )

    def validate_npc(self, location):
        from native946_npc_services import NpcServices

        char = self.game.character
        if char['map_id'] != location[0]:
            raise ValueError('请前往对应的两仪幻境联系人。')
        if location == STAGE_NPC:
            if self.game.battle:
                raise ValueError('请先结束战斗。')
            if max(abs(char['x'] - STAGE_CELL[0]), abs(char['y'] - STAGE_CELL[1])) > 12:
                raise ValueError('请走近玉清道人。')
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
        if nid != STAGE_NPC[1]:
            raise ValueError('两仪幻境对话选项无效。')
        self.validate_npc(STAGE_NPC)
        if action.get('op') == 'hire':
            return self.game.close_npc_dialogue(), self.hire_panel()
        if action.get('op') == 'fight':
            return self.game.defer_packets(self.start)
        if action.get('op') == 'exit':
            from native946_map import load_map
            from native946_world import world

            entrance = world().npc(*NPC)
            arrival = load_map(NPC[0]).nearest_walkable(entrance['x'] // 20, entrance['y'] // 20)
            return self.transfer(NPC[0], arrival)
        raise ValueError('两仪幻境对话选项无效。')

    def start(self):
        self.validate_npc(STAGE_NPC)
        self.validate_solo()
        game = self.game
        cid = self.progression.cid
        service = game.party_service
        if game.battle or cid in service.battles:
            raise ValueError('请先结束战斗。')
        with self.progression.transaction(write=False) as db:
            roster = self.read_roster(db)['roster']
        saved = {key: getattr(game, key) for key in ('battle', 'dialog_open', 'dialog_npc', 'dialog_actions')}
        try:
            battle = FirstYangBattle(game, roster)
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
        return packet(
            3241,
            ['number', 'number', 'number', ('array', 'number'), ('array', 'number'),
             'number', 'number', 'number', 'number', 'number'],
            [1, attributes['Evaluate'], attributes['EquipScore'], record['roster'], [],
             daily_high_count(record, today), DAILY_HIGH_REWARD_LIMIT, 1, weekly_cleared, 0],
        )

    def scene_info(self, level):
        if not 1 <= level <= len(SCENES):
            raise ValueError('两仪幻境关卡编号无效。')
        description = EARLY_SCENE_DETAILS.get(level, '幻境尚被迷雾笼罩。')
        if level == 1:
            description += '#r#Y当前开放第一场「两仪之阳·起」。#n'
        else:
            description += '#r#Y该关卡暂未开放。#n'
        # The classic official panel image gives the first scene's recommendations.
        evaluation, equip_score = (2000, 2500) if level == 1 else (0, 0)
        cleared = 0
        if level == 1:
            with self.progression.transaction(write=False) as db:
                cleared = int(bool(self.read_roster(db).get('first_yang_cleared')))
        return packet(
            3239, ['string', 'string', *(['number'] * 5)],
            [SCENES[level - 1], description, evaluation, equip_score, level, cleared,
             DOCUMENTED_STEP_TOTALS.get(level, 0)],
        )

    def hire_panel(self, roster=None):
        if roster is None:
            with self.progression.transaction(write=False) as db:
                roster = self.read_roster(db)['roster']
        # The UI consumes matching arrays. An empty ability table leaves the
        # unverified attribute scaling out of the companion details.
        def companion_fields(heroes):
            count = len(heroes)
            return [heroes, [INITIAL_STRATEGY] * count, [0] * count, ['{}'] * count]

        companion_types = [('array', 'number')] * 3 + [('array', 'string')]
        return packet(
            3240, ['number', *companion_types, *companion_types],
            [COMPANION_LIMIT, *companion_fields(roster), *companion_fields(STARTING_HEROES)],
        )

    def update_roster(self, mid, hero, strategy):
        if hero not in STARTING_HEROES:
            raise ValueError('请先解锁该助战英雄。')
        if mid == 3247 and strategy != INITIAL_STRATEGY:
            raise ValueError('当前契合度只开放明哲保身。')
        with self.progression.transaction() as db:
            record = self.read_roster(db)
            roster = record['roster']
            if mid == 3247 and hero not in roster:
                if len(roster) >= COMPANION_LIMIT:
                    raise ValueError('最多选择4名助战英雄。')
                roster.append(hero)
                save(db, self.progression.cid, ACTION, record)
            elif mid == 3245 and hero in roster:
                roster.remove(hero)
                save(db, self.progression.cid, ACTION, record)
        return self.hire_panel(roster)

    def receive(self, mid, reader):
        location = STAGE_NPC if (self.game.character['map_id'] == STAGE_NPC[0]
                                 and mid in (3243, 3245, 3247, 3252)) else NPC
        self.validate_npc(location)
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
                roster = self.read_roster(db)['roster']
            if first not in roster or strategy != INITIAL_STRATEGY:
                raise ValueError('该助战未出战或作战方针尚未解锁。')
            return self.hire_panel(roster)
        if mid == 3254:
            return packet(3242, [('array', 'number'), 'string'], [[], '{}'])
        if mid == 3248:
            return packet(3238, ['number'] * 5 + ['string'], [0, 0, 0, 1, 1, '{}'])
        if mid == 3246:
            raise ValueError('暂无可领取的两仪幻境排行奖励。')
        if mid in (3250, 3251):
            raise ValueError('尚未解锁可使用的神魔技能。')
        if first != 1:
            raise ValueError('当前开放两仪之阳的第一场试炼。')
        self.validate_solo()
        from native946_world import world

        scene = STAGE_NPC[0]
        return self.transfer(scene, world().scene(scene)['arrival'])


class FirstYangBattle(WildBattle):
    def __init__(self, game, roster):
        super().__init__(game, [game], dict(
            scene_name=SCENES[0], levels=[CLASSIC_ENTRY_LEVEL] * 2,
            fixed_roster=True, enemies=LOCAL['enemies'], immediate_defeat=True,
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
        reward = dict(LOCAL['victory'])
        reward['weekly_first'] = record_first_yang_victory(record)
        weekly_bonus = LOCAL.get('weekly_first_bonus')
        if weekly_bonus and (due_weeks := record.pop('first_yang_bonus_due', [])):
            reward['weekly_awards'] = len(due_weeks)
            reward['experience'] += weekly_bonus['experience'] * len(due_weeks)
            reward['condensation_experience'] += weekly_bonus['condensation_experience'] * len(due_weeks)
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
            x, y = VICTORY_CELL
            scene = STAGE_NPC[0]
            revision = game.characters.change_scene(char['owner'], cid, scene, scene, x, y,
                                                     char.get('position_revision', 0))
            char.update(x=x, y=y, position_revision=revision)
            self.state['rewards'] = {cid: reward}
        self.state['settled'] = True

    def finish(self, victory):
        if victory and self.state['phase'] != 'finished':
            game = self.games[self.leader]
            game.last_path = {VICTORY_CELL}
            game._arrival_guard = VICTORY_CELL
        super().finish(victory)

    def finish_messages(self, cid, victory):
        if not victory:
            return (text_notice('已结束本场试炼，可恢复后再挑战。'),)
        reward = self.state.get('rewards', {}).get(cid)
        if reward is None:
            return ()
        pet = next(iter(self.state['participants'][cid].values()), None)
        guardian = [(pet['name'], reward['guardian_experience'])] if pet else []
        lines = experience_notice_lines(reward['experience'], guardian, highlighted=True)
        weekly_awards = reward.get('weekly_awards', 0)
        if weekly_awards:
            lines.insert(0, f'两仪之阳·起已结算{weekly_awards}份周首胜奖励。')
        elif reward.get('weekly_first'):
            lines.insert(0, '已记录两仪之阳·起的本周首胜。')
        lines.extend((f"你获得了#G{reward['zhenqi']}#n真气。",
                      f"你获得了#G{reward['condensation_experience']}#n凝气经验。"))
        return (screen_notice('#r'.join(lines)),)
