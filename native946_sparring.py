"""Mutual-consent sparring through the 946 world attack cursor."""

from native946_codec import number
from native946_login import MessageReader
from native946_role_systems import state
from native946_storage import transaction
from native946_wilderness import WildBattle, enter_shared_battle, notice, numbers
from native946_world import INSTANCE_SCENES

REQUEST = 2176
ALLY_CAMP = 4
ENEMY_CAMP = 3
ADD_FIGHTER_HEADER = numbers(2128)[:3]


def start(service, game, target_id):
    cid = game.character['id']
    other = service.online(target_id)
    if other is None:
        return ()
    if cid == target_id:
        raise ValueError('不能与自己切磋。')
    if service.online(cid) is not game or game.battle or other.battle:
        raise ValueError('双方都须在场景中且未进入战斗。')
    origin, target = game.character, other.character
    if (origin['map_id'] in INSTANCE_SCENES or origin['map_id'] != target['map_id']
            or max(abs(origin[key]-target[key]) for key in ('x','y')) > 96):
        raise ValueError('请选择当前场景中可见的玩家。')

    from native946_player_market import stall_open

    if stall_open(game) or stall_open(other) or any(
            player in getattr(service,'trades',{}) for player in (cid,target_id)):
        raise ValueError('请先结束摆摊或交易。')
    with transaction(service.database, write=False) as db:
        for player in (cid,target_id):
            if service.team(player,db):
                raise ValueError('目前支持单人切磋，请先退出队伍。')
            if state(db,player,'system_settings',{}).get('pk') != 1:
                raise ValueError('双方都须打开切磋开关。')
    return enter_shared_battle((game,other), lambda: SparringBattle(game,other))


class SparringBattle(WildBattle):
    def __init__(self, challenger, opponent):
        super().__init__(challenger,(challenger,opponent),dict(fixed_roster=True,enemies=()),sparring=True)
        # Vitals are battle-local. The world reloads the existing saved values,
        # including if a connection goes away before either client can acknowledge.
        self.state.update(settled=True,sparring=True)

    def hostile_fighters(self, actor):
        return [f for f in self.state['fighters'].values() if f['camp'] != actor['camp']]

    def allies(self):
        return [f for f in self.state['fighters'].values() if f['hp'] > 0 and not f.get('removed')]

    def input_end_fighters(self, cid):
        camp = self.state['fighters'][cid]['camp']
        return [f for f in self.allies() if f['camp'] == camp]

    def client_camp(self, viewer, fighter):
        return ALLY_CAMP if self.state['fighters'][viewer]['camp'] == fighter['camp'] else ENEMY_CAMP

    def broadcast(self, *replies):
        for cid, game in self.games.items():
            self.service.enqueue(game, *(self.translate_fighter_entry(cid,payload) for payload in replies))

    def translate_fighter_entry(self, cid, payload):
        if payload[:3] != ADD_FIGHTER_HEADER:
            return payload
        reader = MessageReader(payload[3:])
        fid = reader.integer()
        reader.integer()
        reader.integer()
        reader.string()
        start = 3 + reader.offset
        reader.integer()
        return payload[:start] + number(self.client_camp(cid,self.state['fighters'][fid])) + payload[3+reader.offset:]

    def round_outcome(self, training_complete, after_round):
        live_camps = {f['camp'] for f in self.allies() if f['kind'] in ('hero','pet')}
        self.state['winning_camp'] = next(iter(live_camps)) if len(live_camps) == 1 else None
        return ALLY_CAMP in live_camps and ENEMY_CAMP not in live_camps, ALLY_CAMP not in live_camps

    def persist(self):
        # Unlike a field encounter, sparring never writes battle vitals to the world.
        pass

    def receive(self, game, mid, reader):
        if mid in (2178,2182):
            incoming = MessageReader(reader.data[reader.offset:])
            if incoming.integer() == 2:
                incoming.finish()
                if self.state['phase'] == 'input':
                    cid = game.character['id']
                    if mid == 2182:self._actor(cid,pet=True)
                    self.withdraw(cid)
                return ()
        if mid == 2185 and self.state['phase'] == 'input':
            incoming = MessageReader(reader.data[reader.offset:])
            operation = incoming.integer()
            if operation == 9:
                from native946_role_battle import LIULI_LAMP, profile

                skill = incoming.integer()
                if skill != LIULI_LAMP and (profile(skill) or {}).get('source') == 'artifact':
                    incoming.integer()
                    incoming.finish()
                    raise ValueError('切磋暂不支持消耗灵气的法宝。')
        return super().receive(game,mid,reader)

    def withdraw(self, cid):
        if self.state['phase'] == 'finished':
            return
        if not (self.state['victory'] or self.state.get('defeat')):
            other = next(owner for owner in self.games if owner != cid)
            self.state['winning_camp'] = self.state['fighters'][other]['camp']
        self.finish(False)

    def finish(self, victory):
        if self.state['phase'] == 'finished':
            return
        self.close_battle(0)
        winning_camp = self.state.get('winning_camp')
        for cid, game in self.games.items():
            won = winning_camp == self.state['fighters'][cid]['camp']
            result = '切磋结束，双方平局。' if winning_camp is None else '切磋胜利。' if won else '切磋结束。'
            self.service.refresh_battle_scene(game)
            self.service.enqueue(game,notice(result))
            game.last_event = dict(action='sparring_finished',battle_id=self.id,victory=won)
