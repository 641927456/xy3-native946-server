"""Daily content through normal 946 dialogue, combat and inventory messages."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from local_accounts import LocalAccounts
from native946_characters import Characters
from native946_gameplay import NativeGameplay

from native946_codec import SCHEMAS, number
from native946_login import MessageReader
from native946_npc_quests import Quests
from native946_ordinary_treasure import GIVER, ITEM, destination
from native946_star_challenge import RULE as STAR, StarChallenge, spawn
from native946_world import world
from native946_map import load_map
from test_native946_npc_services import menu, mid


class DailyContentTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        database = Path(temp.name) / 'daily.sqlite3'
        accounts = LocalAccounts(database)
        self.accounts = accounts
        self.characters = Characters(database)
        self.games = []
        for index in range(2):
            owner = f'daily{index}'
            accounts.register(dict(username=owner, password='fixture-only'))
            character = self.characters.create(owner, f'日常测试{index}', 702)
            self.games.append(NativeGameplay(character, self.characters, lambda: ()))
        self.a, self.b = self.games
        self.svc = self.a.party_service

    def call(self, game, mid, *values):
        reply = game.receive(mid, MessageReader(b''.join(number(value) for value in values)))
        return reply if isinstance(reply, tuple) else (reply,) if reply else ()

    def buff(self, game):
        p = game.progression
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=180 WHERE id=?', (p.cid,))
            db.execute('UPDATE progression SET cor=1000,strength=1000 WHERE character_id=?', (p.cid,))
        game.character['level'] = 180
        state = p.snapshot()
        p.set_vitals(state['hpmax'], state['mpmax'])

    def fight(self, battle):
        from native946_combat_control import blocked

        # 神器试炼怪物有控制法术：被控的单位改交防御指令，否则双方会互锁。
        # 给足回合数再判定超时。
        for _ in range(40):
            if battle.state['phase'] == 'finished':
                return
            if battle.state['phase'] == 'input':
                for cid, g in battle.games.items():
                    if battle.state['phase'] != 'input':break
                    actor = battle.pending_actor(cid)
                    if actor is None:continue
                    if blocked(battle.state['fighters'][actor], battle.state['round']):
                        self.call(g, 2178 if actor == cid else 2182, 1)
                        continue
                    enemies = battle.enemies()
                    if enemies:
                        self.call(g, 2177 if actor == cid else 2181, 3, enemies[0]['id'])
                    else:
                        self.call(g, 2178 if actor == cid else 2182, 1)
            if battle.state['phase'] == 'drawing':
                for g in battle.games.values():
                    self.call(g, 2184)
        self.fail('Battle did not finish')

    def fight_sanjie(self, battle):
        from native946_combat_control import blocked

        # Shorten the disposable fight without bypassing input or settlement.
        for _ in range(64):
            if battle.state['phase'] == 'finished':
                self.assertTrue(battle.state['victory'],f'Battle {battle.task["npc"]} was lost at round {battle.state["round"]}')
                return
            if battle.state['phase'] == 'input':
                for enemy in battle.enemies():
                    enemy.update(hp=1,hpmax=1,attack=1,initiative=-10)
                for cid,game in battle.games.items():
                    if battle.state['phase']!='input':break
                    actor=battle.pending_actor(cid)
                    if actor is None:continue
                    if blocked(battle.state['fighters'][actor],battle.state['round']):
                        self.call(game,2178 if actor==cid else 2182,1)
                    else:
                        enemies=battle.enemies()
                        round_no=battle.state['round']
                        targets=[enemy for enemy in enemies if enemy.get('sanjie_immune_until',0)<round_no
                                 and enemy.get('sanjie_immune_while_minions',len(enemies))>len(enemies)-1]
                        if targets:
                            target=next((enemy for enemy in targets if not enemy.get('sanjie_last')),targets[0])
                            self.call(game,2177 if actor==cid else 2181,3,target['id'])
                        else:
                            self.call(game,2178 if actor==cid else 2182,1)
            if battle.state['phase']=='drawing':
                for game in battle.games.values():self.call(game,2184)
        self.fail(f'Three Realms battle {battle.task["npc"]} did not finish: {battle.state["phase"]}')

    def team(self):
        lead = self.a.character['id']
        self.call(self.a, 2042, lead)
        self.call(self.a, 2039, self.b.character['id'])
        self.call(self.b, 2038, lead)
        self.assertEqual(len(self.svc.team(lead)['members']), 2)

    def position(self, game, scene, x, y):
        character = game.character
        revision = self.characters.change_scene(character['owner'], character['id'], character['map_id'],
                                                scene, x, y, character.get('position_revision', 0))
        character.update(map_id=scene, x=x, y=y, position_revision=revision)
        game.grid = load_map(scene)
        game._world_visible = set()
        game._world_bucket = None

    def open_npc(self, scene, nid):
        reply = self.talk(scene,nid)
        # 战斗结束的「接下来…」对话可能先入队，取最后一个才是本次菜单。
        packets = [p for p in reply if mid(p) == 1025]
        return menu(packets[-1])[1]

    def talk(self, scene, nid):
        npc = world().npc(scene, nid)
        if npc is not None:
            x, y = npc['x'] // 20, npc['y'] // 20
        else:
            from native946_field_trials import _relic_spawn, _visitor_spawn
            spawn = _relic_spawn(self.a) or _visitor_spawn(self.a)
            if spawn is None or spawn['id'] != nid:
                raise AssertionError('NPC 不存在：%s/%s' % (scene, nid))
            x, y = spawn['x'], spawn['y']
        self.position(self.a, scene, *load_map(scene).nearest_walkable(x, y))
        return self.call(self.a, 1034, nid)

    def choose(self, nid, choice):
        response = self.a.receive(1032, MessageReader(bytes([choice]) + number(nid)))
        return response if isinstance(response, tuple) else (response,) if response else ()

    def set_points(self, balance):
        with self.a.progression.transaction() as db:
            db.execute('INSERT OR REPLACE INTO native_npc_quest_wallet VALUES(?,?)',
                       (self.a.character['id'], balance))

    def points(self):
        with self.a.progression.transaction(write=False) as db:
            return db.execute('SELECT sanjie FROM native_npc_quest_wallet WHERE character_id=?',
                              (self.a.character['id'],)).fetchone()[0]

    def native_exchange(self, nid):
        advanced = nid == 5500
        expected_mid = 1694 if advanced else 1683
        replies = self.talk(2001,nid)
        self.assertEqual([mid(p) for p in replies], [1025])
        replies = self.choose(nid, 1)
        self.assertEqual(mid(replies[0]),1183)
        self.assertNotIn(1025,[mid(p) for p in replies])
        rows = self.exchange_rows(next(p for p in replies if mid(p)==expected_mid), nid)[1]
        return replies, rows

    def exchange_rows(self, reply, nid):
        reader = MessageReader(reply[3:])
        self.assertEqual(reader.integer(), nid)
        advanced = mid(reply) == 1694
        header = () if advanced else tuple(reader.integer() for _ in range(5))
        schema = SCHEMAS['advitemexc_item' if advanced else 'commexcseller_item']
        read = {'number':reader.integer, 'string':reader.string}
        rows = [{name:read[kind]() for name,kind in schema} for _ in range(reader.take(1)[0])]
        reader.finish()
        return header, {row['type']:row for row in rows}

    def give_saved_sanjie_equipment(self, kind, *, with_suit=True):
        from native946_daily_content import SANJIE_EQUIPMENT
        from native946_equipment import persist

        profile = dict(SANJIE_EQUIPMENT['goods'][str(kind)]['equipment'])
        if not with_suit:
            profile.pop('sanjie_suit')
        p = self.a.progression
        with p.transaction() as db:
            page, slot = p.free_bag_slot(p._snapshot(db))
            iid = db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,1)',
                             (p.cid,kind,page,slot)).lastrowid
            persist(db,p.cid,iid,profile,profile['properties'])
            db.execute('UPDATE native_equipment SET rule_version=? WHERE item_id=?',
                       (SANJIE_EQUIPMENT['version'],iid))
        p._cached_snapshot = None
        return next(row for row in p.snapshot()['items'] if row['id'] == iid)

    def test_sanjie_lu_yi_dialogue_routes_and_empty_catalogs_hold_player_assets(self):
        self.set_points(300)
        dialogue, = self.talk(2001, 4101)
        reader = MessageReader(dialogue[3:])
        self.assertEqual(reader.take(1)[0], 1)
        self.assertIn('#Y星辰精华#n', reader.string().decode('gb18030'))
        self.assertEqual(reader.integer(), 4101)
        self.assertEqual(menu(dialogue)[1], ['我要兑换一些装备。', '我要兑换一些炼化用品。',
                                            '我有些装备用不着了，卖给你。', '随便看看，你忙吧。'])
        self.assertIn(98, [mid(p) for p in self.call(self.a, 1705, 4101, 6029, 1, -1, -1)])

        replies = self.choose(4101, 1)
        header, goods = self.exchange_rows(next(p for p in replies if mid(p) == 1683), 4101)
        self.assertEqual(header, (1, -1, 3, 11, 0))
        self.assertEqual(len(goods), 149)
        self.assertEqual(len({(row['x'], row['y']) for row in goods.values()}), len(goods))
        self.assertEqual(mid(replies[-1]), 1685)
        reply = next(p for p in self.call(self.a, 1707, 4101, 1, 2, 1, -1) if mid(p) == 1683)
        header, filtered = self.exchange_rows(reply, 4101)
        self.assertEqual(header[:3], (1, 2, 3))
        self.assertIn(20534, filtered)
        self.assertNotIn(6029, filtered)
        self.assertIn(1682, [mid(p) for p in self.call(self.a, 1706, 4101, 20534)])
        self.assertIn(98, [mid(p) for p in self.call(self.a, 1705, 4101, 6029, 1, -1, -1)])

        p = self.a.progression
        before = p.snapshot()['items']
        self.talk(2001, 4101)
        refinement = self.choose(4101, 2)
        header, essences = self.exchange_rows(next(p for p in refinement if mid(p) == 1683), 4101)
        self.assertEqual(header, (3, -1, 3, 1, 0))
        self.assertEqual(set(essences), {*range(31002, 31023), 31044})
        self.assertTrue(all(row['token'] == 250 for row in essences.values()))
        self.talk(2001, 4101)
        recycling = self.choose(4101, 3)
        reader = MessageReader(next(p for p in recycling if mid(p) == 1323)[3:])
        self.assertEqual([reader.integer() for _ in range(3)], [4101, 300, 3300])
        self.assertEqual(reader.take(1), b'\0')
        reader.finish()
        self.assertIn(98, [mid(p) for p in self.call(self.a, 1494, 4101, before[0]['id'])])
        self.talk(2001, 4101)
        self.assertEqual([mid(p) for p in self.choose(4101, 4)], [1183])
        self.assertEqual((self.points(), p.snapshot()['items']), (300, before))

    def test_sanjie_essence_price_attributes_atomic_purchase_and_bound_item(self):
        from native946_daily_content import ESSENCE_GOODS
        from native946_trade import ITEM_TYPES

        self.set_points(500)
        p = self.a.progression
        kind = 31017
        self.assertNotIn(kind, ITEM_TYPES)
        tip = ESSENCE_GOODS[str(kind)]['tooltip']
        self.assertIn('固定属性：加强雷法伤害20', tip)
        self.talk(2001, 4101)
        self.choose(4101, 1)
        self.assertIn(98, [mid(reply) for reply in self.call(self.a, 1705, 4101, kind, 1, -1, -1)])
        self.talk(2001, 4101)
        replies = self.choose(4101, 2)
        _, offers = self.exchange_rows(next(reply for reply in replies if mid(reply) == 1683), 4101)
        self.assertEqual((offers[kind]['token'], offers[kind]['x'], offers[kind]['y']), (250, 4, 3))
        preview, = self.call(self.a, 808, offers[kind]['id'], 0)
        reader = MessageReader(preview[3:])
        self.assertEqual(reader.integer(), offers[kind]['id'])
        self.assertEqual(reader.string().decode('gb18030'), tip)
        self.assertIn(98, [mid(reply) for reply in self.call(self.a, 1705, 4101, 11784, 1, -1, -1)])
        with patch.dict(ESSENCE_GOODS[str(kind)], {'tooltip': ''}):
            self.assertIn(98, [mid(reply) for reply in self.call(self.a, 1705, 4101, kind, 1, -1, -1)])
        self.assertEqual(self.points(), 500)
        with patch('native946_inventory_features.give', side_effect=ValueError('物品存储空间不足，请先整理。')):
            self.assertIn(98, [mid(reply) for reply in self.call(self.a, 1705, 4101, kind, 1, -1, -1)])
        self.assertEqual(self.points(), 500)
        result = self.call(self.a, 1705, 4101, kind, 1, -1, -1)
        item, = [item for item in self.inventory_packets(result).values() if item['type'] == kind]
        self.assertEqual((self.points(), item['amount'], item['can_trade']), (250, 1, 0))
        self.assertIn(98, [mid(reply) for reply in self.call(self.a, 1705, 4101, kind, 1, -1, -1)])
        self.assertIn(tip.encode('gb18030'), p.item_description(item['id']))
        self.assertIn(219, [mid(reply) for reply in self.call(self.a, 807, 0, item['id'])])
        self.assertEqual(self.points(), 250)
        self.assertIn(item['id'], {row['id'] for row in p.snapshot()['items']})

    def test_advanced_sanjie_exchange_requires_choosing_the_dialogue_option(self):
        self.set_points(2000)
        dialogue, = self.talk(2001, 5500)
        self.assertEqual(mid(dialogue), 1025)
        reader = MessageReader(dialogue[3:])
        self.assertEqual(reader.take(1)[0], 1)
        self.assertEqual(reader.string().decode('gb18030'),
                         '你可以用各种三界令在我这里兑换一些提升修为的物品，勤于三界事务，日后定会收获颇丰的。')
        self.assertEqual(reader.integer(), 5500)
        self.assertEqual(reader.take(1)[0], 2)
        self.assertEqual([reader.string().decode('gb18030') for _ in range(2)],
                         ['我想通过三界令兑换物品', '退出对话'])
        self.assertEqual((reader.integer(), reader.integer()), (5500, 1))
        reader.finish()
        self.assertIn(98, [mid(reply) for reply in self.call(self.a, 1714, 5500, 45212, 1, 1)])
        self.assertEqual([mid(reply) for reply in self.choose(5500, 2)], [1183])
        self.assertIsNone(self.a.npc_service_session)
        self.assertEqual(self.choose(5500, 1), ())

        self.native_exchange(5500)
        self.assertEqual(self.choose(5500, 1), ())
        self.a.npc_service_session.pop('catalog_revision')
        self.assertIn(98, [mid(reply) for reply in self.call(self.a, 1714, 5500, 45212, 1, 1)])
        self.assertEqual(self.points(), 2000)

    @staticmethod
    def inventory_packets(packets):
        result = {}
        for reply in packets:
            if mid(reply) not in (786,789):
                continue
            reader = MessageReader(reply[3:])
            readers = {'number':reader.integer,'string':reader.string,'byte':lambda:reader.take(1)[0]}
            row = {name:readers[kind]() for name,kind in SCHEMAS['item_info']}
            reader.finish()
            result[row['id']] = row
        return result

    def accept_sanjie(self, choice):
        self.team()
        owner='daily2'
        self.accounts.register(dict(username=owner,password='fixture-only'))
        character=self.characters.create(owner,'日常测试2',713)
        third=NativeGameplay(character,self.characters,lambda: ())
        self.games.append(third)
        self.call(self.a,2039,third.character['id'])
        self.call(third,2038,self.a.character['id'])
        self.assertEqual(len(self.svc.team(self.a.character['id'])['members']),3)
        for game in self.games:self.buff(game)
        self.assertEqual(self.open_npc(2001,4102), [
            '好吧，我愿意接受大唐的任务', '了解如何做任务', '查询队员完成三界令任务情况',
            '我要雇佣侠客帮我完成任务', '算了，让我再考虑一下',
        ])
        c=self.a.character
        for game in self.games[1:]:self.position(game,2001,c['x'],c['y'])
        choices=menu(next(p for p in self.choose(4102,1) if mid(p)==1025))[1]
        self.assertEqual(len(choices),8)
        self.choose(4102,choice)

    def test_sanjie_colleague_roster_and_shared_team_continuation(self):
        from native946_npc_quests import SANJIE_FIGHT_RULES, sanjie_reference

        self.accept_sanjie(1)
        for stage,npc in enumerate((4103,4108,4111,2150,2156),1):
            leader=Quests(self.a).active('sanjie')
            for game in self.games[1:]:
                follower=Quests(game).active('sanjie')
                self.assertEqual((follower['id'],follower['ring'],follower['npc']),
                                 (leader['id'],stage,npc))
                self.position(game,leader['scene'],leader['x'],leader['y'])
            self.assertEqual(self.open_npc(leader['scene'],npc),
                             ['任务： [御前比武]','<我找你有其他事>','离开'])
            self.choose(npc,1)
            battle=self.a._wild_battle
            self.assertTrue(all(game._wild_battle is battle for game in self.games))
            self.assertEqual([(e['name'],e['type']) for e in battle.enemies()],
                             [(unit['name'],sanjie_reference(unit['name'],unit['shape'])[0])
                              for unit in SANJIE_FIGHT_RULES[str(npc)]['roster']])
            self.fight_sanjie(battle)
            self.assertEqual(self.points(),4 if stage==5 else 0)
            self.svc.drain(self.a)
            self.assertEqual([mid(p) for p in self.choose(npc,1)], [1183])
        self.assertTrue(all(Quests(game).active('sanjie') is None for game in self.games))

    def test_sanjie_kit_is_owned_per_member_and_rolls_back_failed_entry(self):
        from native946_npc_quests import QuestBattle

        self.accept_sanjie(3)
        task=Quests(self.a).active('sanjie')
        for game in self.games[1:]:self.position(game,task['scene'],task['x'],task['y'])
        def quantities():
            return [sum(i['amount'] for i in game.progression.snapshot()['items']
                        if i['type']==6901 and i['page']==8) for game in self.games]
        self.assertEqual(quantities(),[4,4,4])
        self.assertEqual(self.open_npc(task['scene'],4121)[0],'使用驱邪水（任务： [长安驱邪]）')
        with patch.object(QuestBattle,'entry',side_effect=ValueError('测试开战失败')):
            self.assertIn(98,[mid(p) for p in self.choose(4121,1)])
        self.assertEqual(quantities(),[4,4,4])
        self.assertTrue(all(game.battle is None for game in self.games))
        self.open_npc(task['scene'],4121)
        self.choose(4121,1)
        battle=self.a._wild_battle
        self.assertTrue(all(game._wild_battle is battle for game in self.games))
        self.assertEqual([(enemy['name'],enemy['type']) for enemy in battle.enemies()[1:]],
                         [('小鬼甲',2108)]*3)
        self.assertEqual(quantities(),[3,3,3])

    def test_changan_round_grants_rende_once_and_delivers_pending_tokens(self):
        from native946_daily_content import RENDE_TOKEN_TYPE, TOKEN_PAGE
        from native946_npc_quests import RENDE_REWARD_REF

        self.accept_sanjie(3)
        capped=self.games[2]
        with capped.progression.transaction() as db:
            db.execute('UPDATE characters SET level=60 WHERE id=?',(capped.character['id'],))
        capped.character['level']=60
        capped.progression._cached_snapshot=None
        qp = self.b.progression
        with qp.transaction() as db:
            db.executemany('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                           [(qp.cid, RENDE_TOKEN_TYPE, TOKEN_PAGE, slot, 9999 if slot < 24 else 9990)
                            for slot in range(1,25)])

        def balance(game):
            return sum(i['amount'] for i in game.progression.snapshot()['items']
                       if i['type']==RENDE_TOKEN_TYPE and i['page']==TOKEN_PAGE)

        full = balance(self.b)
        for stage, npc in enumerate((4121,4122,4123,4124), 1):
            task = Quests(self.a).active('sanjie')
            self.assertEqual((task['ring'], task['npc']), (stage, npc))
            for game in self.games[1:]:self.position(game,task['scene'],task['x'],task['y'])
            self.open_npc(task['scene'], npc)
            self.choose(npc,1)
            battle = self.a._wild_battle
            self.fight_sanjie(battle)
            self.assertEqual((balance(self.a), balance(self.b)),
                             (15,full+9) if stage==4 else (0,full))

        with qp.transaction() as db:
            points=dict(db.execute('SELECT character_id,points FROM native_npc_quest_rewards WHERE task_id=?',
                                   (task['id'],)))
            self.assertEqual(points,{self.a.character['id']:5,self.b.character['id']:5,capped.character['id']:4})
            pending = db.execute('SELECT amount FROM native_npc_pending_items '
                                 'WHERE character_id=? AND reference_type=?',
                                 (qp.cid,RENDE_REWARD_REF)).fetchone()
            self.assertEqual(pending[0], 6)
            self.assertIn('仁德令×6', Quests(self.b).pending_text(db))
            battle.state['settled'] = False
            battle.settle(db, True)
            db.execute('DELETE FROM inventory WHERE character_id=? AND type=? AND page=? AND slot=24',
                       (qp.cid,RENDE_TOKEN_TYPE,TOKEN_PAGE))

        self.a, self.b = self.b, self.a
        self.open_npc(2001,4102)
        options = menu(next(p for p in self.choose(4102,2) if mid(p)==1025))[1]
        claim = options.index('领取暂存任务奖励') + 1
        packets = self.inventory_packets(self.choose(4102,claim))
        self.assertTrue(any(row['type']==RENDE_TOKEN_TYPE and row['amount']==6 for row in packets.values()))
        with qp.transaction(write=False) as db:
            self.assertNotIn('仁德令', Quests(self.a).pending_text(db))
        self.a, self.b = self.b, self.a
        self.assertEqual(balance(self.a), 15)
        self.svc.drain(self.a)
        self.native_exchange(5500)
        self.assertIn(98, [mid(p) for p in self.call(self.a,1714,5500,45476,1,2)])
        self.call(self.a,1714,5500,45476,1,1)
        self.assertEqual(balance(self.a), 5)
        self.assertEqual(sum(i['amount'] for i in self.a.progression.snapshot()['items'] if i['type']==45476), 1)

    def test_wulin_round_grants_hongyi_once_and_can_exchange_the_earned_tokens(self):
        from native946_daily_content import HONGYI_TOKEN_TYPE, TOKEN_PAGE
        from native946_npc_quests import HONGYI_REWARD_REF

        self.accept_sanjie(6)
        follower = self.b.progression
        with follower.transaction() as db:
            db.executemany('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                           [(follower.cid, HONGYI_TOKEN_TYPE, TOKEN_PAGE, slot, 9999 if slot < 24 else 9979)
                            for slot in range(1,25)])

        def balance(game):
            return sum(i['amount'] for i in game.progression.snapshot()['items']
                       if i['type']==HONGYI_TOKEN_TYPE and i['page']==TOKEN_PAGE)

        full = balance(self.b)
        for stage, npc in enumerate((4125,4126,4127,4128,4129),1):
            task = Quests(self.a).active('sanjie')
            self.assertEqual((task['branch'],task['ring'],task['npc']), (15,stage,npc))
            for game in self.games[1:]:self.position(game,task['scene'],task['x'],task['y'])
            self.assertEqual(self.open_npc(task['scene'],npc)[0], '任务： [武林盟主]')
            self.choose(npc,1)
            battle = self.a._wild_battle
            self.assertIs(battle,self.b._wild_battle)
            self.fight_sanjie(battle)
            self.assertEqual((balance(self.a),balance(self.b)), (60,full+20) if stage==5 else (0,full))
            self.svc.drain(self.a)
            self.choose(npc,1)

        self.assertTrue(all(Quests(game).active('sanjie') is None for game in self.games))
        self.assertEqual(self.points(), 6)
        with follower.transaction() as db:
            battle.state['settled'] = False
            battle.settle(db, True)
            self.assertEqual(Quests(self.b).pending_text(db).split('、').count('鸿义令×40'), 1)
            db.execute('DELETE FROM inventory WHERE character_id=? AND type=? AND page=? AND slot=24',
                       (follower.cid,HONGYI_TOKEN_TYPE,TOKEN_PAGE))
        self.assertEqual(balance(self.a),60)
        with follower.transaction(write=False) as db:
            receipt = db.execute('SELECT drops,rule_version FROM native_npc_quest_rewards '
                                 'WHERE task_id=? AND character_id=?',(task['id'],follower.cid)).fetchone()
            self.assertEqual(json.loads(receipt['drops'])[str(HONGYI_REWARD_REF)],60)
            self.assertEqual(receipt['rule_version'],'sanjie-wulin-hongyi-local-v1')

        self.a,self.b = self.b,self.a
        self.svc.drain(self.a)
        self.open_npc(2001,4102)
        options = menu(next(p for p in self.choose(4102,2) if mid(p)==1025))[1]
        packets = self.inventory_packets(self.choose(4102,options.index('领取暂存任务奖励')+1))
        self.assertTrue(any(row['type']==HONGYI_TOKEN_TYPE and row['page']==TOKEN_PAGE and row['amount']==40
                            for row in packets.values()))
        self.a,self.b = self.b,self.a

        self.svc.drain(self.a)
        replies, offers = self.native_exchange(5500)
        self.assertEqual((offers[45226]['ptype'],offers[45226]['pcount']),(HONGYI_TOKEN_TYPE,60))
        self.assertIn(60,[row['amount'] for row in self.inventory_packets(replies).values()
                          if row['type']==HONGYI_TOKEN_TYPE and row['page']==TOKEN_PAGE])
        self.assertIn(98,[mid(p) for p in self.call(self.a,1714,5500,45226,1,2)])
        self.assertIn(786,[mid(p) for p in self.call(self.a,1714,5500,45226,1,1)])
        self.assertIn(98,[mid(p) for p in self.call(self.a,1714,5500,45226,1,1)])
        self.assertEqual(balance(self.a),0)
        self.assertEqual(sum(i['amount'] for i in self.a.progression.snapshot()['items'] if i['type']==45226),1)

    def test_sanjie_remaining_four_tiers_complete_and_award_all_three_players(self):
        for choice,npcs,points in (
            (2,(4113,4117,4118,4119,4120),4),
            (4,(4133,4134,4135,4136,4137),5),
            (5,(4146,4150,4155,4159),6),
            (7,(6025,6026,6022,6023,6024),7),
        ):
            with self.subTest(choice=choice):
                fixture=DailyContentTests()
                fixture.setUp()
                self.addCleanup(fixture.doCleanups)
                fixture.accept_sanjie(choice)
                for stage,npc in enumerate(npcs,1):
                    task=Quests(fixture.a).active('sanjie')
                    self.assertEqual((task['ring'],task['npc']),(stage,npc))
                    for game in fixture.games[1:]:fixture.position(game,task['scene'],task['x'],task['y'])
                    fixture.open_npc(task['scene'],npc)
                    fixture.choose(npc,1)
                    battle=fixture.a._wild_battle
                    self.assertTrue(all(game._wild_battle is battle for game in fixture.games))
                    # Production seeds from a random battle ID; use a repeatable draw for the reward fixture.
                    battle.rng.seed(npc)
                    fixture.fight_sanjie(battle)
                with fixture.a.progression.transaction(write=False) as db:
                    for game in fixture.games:
                        actual=db.execute('SELECT sanjie FROM native_npc_quest_wallet WHERE character_id=?',
                                          (game.character['id'],)).fetchone()
                        self.assertEqual(actual[0],points)
                self.assertTrue(all(Quests(game).active('sanjie') is None for game in fixture.games))

    def test_sanjie_exchange_uses_configured_offers_and_debits_once(self):
        from native946_daily_content import EXCHANGE, TOKEN_PAGE, TOKEN_TYPE, TOKEN_VIEW_ID

        self.set_points(2000)
        choices = self.open_npc(2001, 4102)
        choices = menu(next(p for p in self.choose(4102, choices.index('了解如何做任务') + 1) if mid(p)==1025))[1]
        self.assertIn(2966, [mid(p) for p in self.choose(4102, choices.index('前往吕毅兑换三界令') + 1)])
        self.assertEqual(self.open_npc(2006,4220)[-1],'离开')
        replies, offers = self.native_exchange(4101)
        self.assertTrue(set(offers)<=set(EXCHANGE['npcs']['2001:4101']))
        self.assertEqual([offers[11784][field] for field in ('token','needitem','needsumm','summ_rei','summ_grade')],
                         [420,-1,-1,-1,-1])
        balance=MessageReader(next(p for p in replies if mid(p)==1685)[3:])
        self.assertEqual([balance.integer() for _ in range(4)], [4101,3,2000,3300])
        balance.finish()
        self.assertIn(786,[mid(p) for p in self.call(self.a,1705,4101,11784,1,-1,-1)])
        self.assertIn(98,[mid(p) for p in self.call(self.a,1705,4101,11784,1,-1,-1)])
        self.assertEqual(self.points(),1580)
        self.assertTrue(any(i['type']==11784 for i in self.a.progression.snapshot()['items']))

        replies, offers = self.native_exchange(5500)
        self.assertEqual(list(offers), [6279,45212,45213,45476,45301,6694,6693,6628,6629,6630,6631,6654,45226,8774,
                                        *range(40053,40065), *range(3201,3214),3218,3220,3221,3223,
                                        *range(40193,40199), *range(40285,40291)])
        self.assertEqual([offers[45212][field] for field in ('pcount','ptype','cate')],[500,TOKEN_TYPE,1])
        token=self.inventory_packets(replies)[TOKEN_VIEW_ID]
        self.assertEqual((token['type'],token['page'],token['amount'],token['can_trade']),
                         (TOKEN_TYPE,TOKEN_PAGE,1580,0))
        self.assertIn(98,[mid(p) for p in self.call(self.a,1714,5500,45212,2,2)])
        self.assertIn(98,[mid(p) for p in self.call(self.a,1714,5500,6029,1,1)])
        self.assertIn(98,[mid(p) for p in self.call(self.a,1714,5500,45212,1,4)])
        self.assertIn(98,[mid(p) for p in self.call(self.a,1714,5500,45212,1,100)])
        self.assertEqual(self.points(),1580)
        replies=self.call(self.a,1714,5500,45212,1,2)
        self.assertEqual(self.inventory_packets(replies)[TOKEN_VIEW_ID]['amount'],580)
        self.assertIn(98,[mid(p) for p in self.call(self.a,1714,5500,45212,1,2)])
        self.assertEqual(self.points(),580)
        items=self.a.progression.snapshot()['items']
        self.assertEqual(sum(i['amount'] for i in items if i['type']==45212),2)
        self.assertFalse(any(i['type']==TOKEN_TYPE for i in items))

        self.set_points(500)
        self.native_exchange(5500)
        self.assertIn(780,[mid(p) for p in self.call(self.a,1714,5500,45212,1,1)])
        self.assertEqual(self.points(),0)

    def test_native_exchange_equipment_uses_the_current_role_and_persists_stats(self):
        from native946_characters import ROLES
        from native946_daily_content import LUYI, exchange_goods

        weapons = set(range(19559, 19583))
        for role_id, role in ROLES.items():
            kinds = exchange_goods(2001, 5500, dict(role, role_id=int(role_id)))
            self.assertEqual(len(kinds), 55)
            self.assertFalse(weapons.intersection(kinds))

        role_id = next(int(kind) for kind, row in ROLES.items() if row['name'] == '朱邪铁勒')
        actor = self.characters.create('daily0', '上品测试', role_id)
        self.a = NativeGameplay(actor, self.characters, lambda: ())
        self.buff(self.a)
        p = self.a.progression
        self.set_points(6000)
        _, offers = self.native_exchange(4101)
        self.assertTrue(set(range(19541, 19550)) <= offers.keys())
        self.assertEqual(len(offers), 149)
        self.assertNotIn(20534, offers)
        self.assertEqual(offers[19541]['token'], 3600)
        self.assertIn(98, [mid(p) for p in self.call(self.a, 1705, 4101, 19541, 2, -1, -1)])
        self.assertEqual(self.points(), 6000)
        self.assertIn(786, [mid(p) for p in self.call(self.a, 1705, 4101, 11998, 1, -1, -1)])
        _, offers = self.native_exchange(5500)
        self.assertFalse(weapons.intersection(offers))
        self.assertIn(98, [mid(p) for p in self.call(self.a, 1714, 5500, 19567, 1, 1)])
        self.assertEqual(self.points(), 4740)
        state = p.snapshot()
        item = next(item for item in state['items'] if item['type'] == 11998)
        iid = item['id']
        instance = state['equipment'][iid]
        self.assertEqual((instance['grade'], instance['slot'], instance['rule_version']),
                         (11, 3, LUYI['version']))
        self.assertEqual(instance['properties'], {'抗风法':142})
        self.assertEqual(instance['requirements']['level'], 110)
        self.call(self.a, 803, item['page'], item['slot'], state['equipment_page'], 3)
        equipped = next(row for row in p.snapshot()['items'] if row['id'] == iid)
        self.assertEqual((equipped['page'], equipped['slot']), (state['equipment_page'], 3))

    def test_advanced_exchange_spends_owned_task_tokens_atomically(self):
        from native946_daily_content import TOKEN_PAGE

        p = self.a.progression
        self.set_points(10000)
        with p.transaction() as db:
            def seed(page, slot, amount):
                return db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,8774,?,?,?)',
                                  (p.cid,page,slot,amount)).lastrowid
            first = seed(TOKEN_PAGE, 1, 20)
            second = seed(TOKEN_PAGE, 2, 30)
            locked = seed(TOKEN_PAGE, 3, 20)
            db.execute("INSERT INTO native_object_locks VALUES(?,'item',?,1,0)", (p.cid,locked))
            foreign_page = seed(2, 20, 9)
        replies, offers = self.native_exchange(5500)
        self.assertEqual((offers[45476]['ptype'], offers[45476]['pcount']), (8774,10))
        tokens = self.inventory_packets(replies)
        self.assertEqual((tokens[first]['type'], tokens[first]['page'], tokens[first]['amount']), (8774, TOKEN_PAGE, 20))
        with patch('native946_inventory_features.give', side_effect=ValueError('背包已满')):
            self.assertIn(98,[mid(p) for p in self.call(self.a, 1714, 5500, 45476, 1, 4)])
        self.assertIn(98, [mid(p) for p in self.call(self.a, 1714, 5500, 45476, 1, 6)])
        self.assertIn(786, [mid(p) for p in self.call(self.a, 1714, 5500, 45476, 1, 4)])
        self.assertIn(98, [mid(p) for p in self.call(self.a, 1714, 5500, 45476, 1, 4)])
        self.assertEqual(self.points(), 10000)
        items = p.snapshot()['items']
        balances = {i['id']:i['amount'] for i in items if i['type']==8774}
        self.assertEqual(balances, {second:10, locked:20})
        with p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT amount FROM inventory WHERE id=?', (foreign_page,)).fetchone()[0], 9)
        self.assertEqual(sum(i['amount'] for i in items if i['type']==45476), 4)

    def test_lvfeng_hongyi_exchange_shows_task_balance_and_preserves_award_details(self):
        from native946_daily_content import TOKEN_PAGE

        p = self.a.progression
        with p.transaction() as db:
            token = db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,8775,?,1,1000)',
                               (p.cid,TOKEN_PAGE)).lastrowid
        replies, offers = self.native_exchange(5500)
        self.assertEqual(self.inventory_packets(replies)[token]['amount'],1000)
        self.assertEqual((offers[8774]['ptype'],offers[8774]['pcount']), (8775,1))
        self.assertIn(786, [mid(p) for p in self.call(self.a,1714,5500,8774,1,5)])
        self.assertTrue(any(i['type']==8774 and i['page']==TOKEN_PAGE and i['amount']==5
                            for i in p.snapshot()['items']))

        _, offers = self.native_exchange(5500)
        offer = offers[40287]
        self.assertEqual((offer['ptype'],offer['pcount']), (8775,800))
        tooltip = '速度+2 致命几率+1.5% 抗瞬杀程度+1.0%'.encode('gb18030')
        preview, = self.call(self.a,808,offer['id'],0)
        self.assertIn(tooltip, preview)
        with patch('native946_inventory_features.give', side_effect=ValueError('背包已满')):
            self.assertIn(98, [mid(r) for r in self.call(self.a,1714,5500,40287,1,1)])
        self.assertEqual(next(i['amount'] for i in p.snapshot()['items'] if i['id']==token),995)
        self.assertIn(786, [mid(r) for r in self.call(self.a,1714,5500,40287,1,1)])
        self.assertIn(98, [mid(r) for r in self.call(self.a,1714,5500,40287,1,1)])
        items = {i['type']:i for i in p.snapshot()['items']}
        self.assertEqual(items[8775]['amount'],195)
        self.assertIn(tooltip, p.item_description(items[40287]['id']))

    def test_unverified_exchange_is_closed_and_owned_super_map_still_digs(self):
        from native946_inventory_features import give
        from native946_ordinary_treasure import ADVANCED, SUPER

        scene,nid = ADVANCED['giver']
        p = self.a.progression
        with p.transaction() as db:
            give(db,p,ADVANCED['item'],SUPER['advanced_cost'])
            give(db,p,SUPER['item'])
        self.assertEqual([mid(p) for p in self.talk(scene,nid)],[1183,100])
        self.assertEqual(self.choose(nid,2),())
        state = p.snapshot()
        self.assertEqual(sum(i['amount'] for i in state['items'] if i['type']==ADVANCED['item']),SUPER['advanced_cost'])
        iid = next(i['id'] for i in state['items'] if i['type']==SUPER['item'])
        self.position(self.a,*destination(iid))
        result = self.call(self.a,807,p.cid,iid)
        after = p.snapshot()
        self.assertFalse(any(i['id']==iid for i in after['items']))
        self.assertEqual(after['gold'],state['gold']+SUPER['cash'])
        self.assertTrue(any(i['type'] in SUPER['drops'] for i in after['items']))
        self.assertIn(786,[mid(packet) for packet in result])

    def test_local_mount_route_grants_native_mount_once(self):
        from native946_local_guides import CONTACTS, MOUNT_QID, RULE
        from native946_mall_uses import features

        self.buff(self.a)
        p = self.a.progression
        reply = self.call(self.a, 1985)
        journal = MessageReader(next(packet for packet in reply if mid(packet) == 1973)[3:])
        self.assertIn(f'[{MOUNT_QID}]={{["n"]="汗血宝马",', journal.string().decode('gb18030'))
        journal.finish()
        tracker = next(packet for packet in reply if mid(packet) == 1978)
        self.assertIn('#G【坐骑】#Y汗血宝马'.encode('gb18030'), tracker)
        for scene,nid,line in CONTACTS:
            options = self.open_npc(scene,nid)
            self.choose(nid,options.index(line+'（本服）')+1)
        with p.transaction(write=False) as db:
            self.assertIn('mount:'+str(RULE['mount_index']),features(db,p.cid))
        trace,_ = p.task_records(p.snapshot())
        self.assertNotIn(MOUNT_QID,{row['id'] for row in trace})
        scene,nid,_ = CONTACTS[0]
        self.assertNotIn(CONTACTS[0][2]+'（本服）',self.open_npc(scene,nid))

    def test_stale_exchange_menu_cannot_spend_points(self):
        self.set_points(2000)
        self.talk(2006,4220)
        self.a.dialog_actions = [dict(kind='sanjie_exchange',item=11685)]
        self.a.menu('旧兑换对话',['旧商品'],4220)
        self.assertIn(98,[mid(p) for p in self.choose(4220,1)])
        self.assertEqual(self.points(), 2000)
        self.assertNotIn(11685, [i['type'] for i in self.a.progression.snapshot()['items']])

    def test_sanjie_offer_tooltips_use_the_catalog_and_the_purchased_gear_can_be_worn(self):
        self.a = NativeGameplay(self.characters.create('daily0', '兑换预览', 113), self.characters, lambda: ())
        self.set_points(6000)
        p = self.a.progression
        owned = p.snapshot()['items'][0]['id']
        owned_tip = self.call(self.a, 808, owned, 0)
        self.assertEqual([mid(reply) for reply in owned_tip], [791])
        _, offers = self.native_exchange(4101)
        self.assertEqual(self.call(self.a, 808, owned, 0), owned_tip)
        self.assertTrue(all(row['id'] < 0 for row in offers.values()))
        self.assertEqual(len({row['id'] for row in offers.values()}), len(offers))

        for kind, prop, value in ((11784, '抗风法', '126'), (11786, '抗致命', '22.5%'), (11787, '抗封印', '9')):
            offer_id = offers[kind]['id']
            for request in (806, 808):
                reply, = self.call(self.a, request, offer_id, 0)
                self.assertEqual(mid(reply), 791)
                reader = MessageReader(reply[3:])
                self.assertEqual(reader.integer(), offer_id)
                desc = reader.string().decode('gb18030')
                self.assertIn('#G套装:#n#r#c808080[', desc)
                self.assertIn(f'#Y{prop}+{value}#r', desc)
                self.assertIn('#W【敏捷需求】139', desc)
                self.assertIn('#W【等级需求】110', desc)
                self.assertIn('#R不能装备：', desc)
                self.assertNotIn('【装备角色】', desc)
                self.assertLess(desc.index('【等级需求】'), desc.index('【敏捷需求】'))
                self.assertLess(desc.index(f'#Y{prop}'), desc.index('#R不能装备：'))
                record, score, lingqi, index = (reader.integer() for _ in range(4))
                self.assertEqual((record, lingqi, index), (0, -1, -1))
                self.assertGreater(score, 0)
                self.assertEqual(reader.take(1)[0], int(request == 808))
                comparison = reader.string().decode('gb18030')
                if request == 808:
                    self.assertIn('#R等级不足', comparison)
                    self.assertIn('【敏捷需求】139', comparison)
                    self.assertIn(f'#Y{prop}#G+{value}', comparison)
                else:
                    self.assertFalse(comparison)
                self.assertEqual((reader.integer(), reader.take(1), reader.integer()), (0, b'\0', -1))
            self.assertEqual(self.points(), 6000)

        _, advanced = self.native_exchange(5500)
        self.assertEqual(self.call(self.a, 808, offers[11784]['id'], 0), ())
        active_offer = next(iter(advanced.values()))
        reply, = self.call(self.a, 808, active_offer['id'], 0)
        self.assertEqual(mid(reply), 791)
        self.assertEqual(MessageReader(reply[3:]).integer(), active_offer['id'])
        self.assertEqual(self.points(), 6000)

        self.native_exchange(4101)
        self.assertIn(786, [mid(reply) for reply in self.call(self.a, 1705, 4101, 11786, 1, -1, -1)])
        state = p.snapshot()
        item = next(row for row in state['items'] if row['type'] == 11786)
        move = (item['page'], item['slot'], state['equipment_page'], 8)
        self.assertIn(98, [mid(reply) for reply in self.call(self.a, 803, *move)])
        self.buff(self.a)
        with p.transaction() as db:
            db.execute('UPDATE progression SET speed=150 WHERE character_id=?', (p.cid,))
        self.assertNotIn(98, [mid(reply) for reply in self.call(self.a, 807, 0, item['id'])])
        worn = next(row for row in p.snapshot()['items'] if row['id'] == item['id'])
        self.assertEqual((worn['page'], worn['slot']), (state['equipment_page'], 8))
        self.assertEqual(self.points(), 5160)

    def test_sanjie_preview_projects_replacing_current_weapon_without_writing(self):
        self.buff(self.a)
        self.set_points(1000)
        p = self.a.progression
        self.native_exchange(4101)
        self.assertIn(786, [mid(p) for p in self.call(self.a, 1705, 4101, 20534, 1, -1, -1)])
        old = next(row for row in p.snapshot()['items'] if row['type'] == 20534)
        self.assertNotIn(98, [mid(p) for p in self.call(self.a, 807, 0, old['id'])])
        _, offers = self.native_exchange(4101)
        before = p.snapshot()
        reply, = self.call(self.a, 808, offers[20541]['id'], 0)
        reader = MessageReader(reply[3:])
        reader.integer()
        desc = reader.string().decode('gb18030')
        self.assertIn('#Y攻击+700 #Y加强消融+42', desc)
        self.assertIn('#cFF6600【染色】#r#cFF6600　一帆风顺', desc)
        for _ in range(4):
            reader.integer()
        self.assertEqual(reader.take(1), b'\1')
        delta = reader.string().decode('gb18030')
        for entry in ('#Y攻击#G+350', '#Y狂暴几率#R-8.0%', '#Y加强消融#G+42'):
            self.assertIn(entry, delta)
        self.assertEqual(before['items'], p.snapshot()['items'])
        self.assertIn(786, [mid(p) for p in self.call(self.a, 1705, 4101, 20541, 1, -1, -1)])
        item = next(row for row in p.snapshot()['items'] if row['type'] == 20541)
        self.assertNotIn(98, [mid(p) for p in self.call(self.a, 807, 0, item['id'])])
        self.assertEqual(p.snapshot()['attack'] - before['attack'], 350)

    def test_sanjie_current_ordinary_suit_preview_and_settlement_agree(self):
        self.set_points(2000)
        self.buff(self.a)
        p = self.a.progression
        with p.transaction() as db:
            db.execute('UPDATE progression SET speed=150 WHERE character_id=?', (p.cid,))
        for count, kind in enumerate((11784, 11786), 1):
            _, offers = self.native_exchange(4101)
            self.assertIn(786, [mid(reply) for reply in self.call(self.a, 1705, 4101, kind, 1, -1, -1)])
            state = p.snapshot()
            row = next(item for item in state['items'] if item['type']==kind)
            self.assertNotIn(98, [mid(reply) for reply in self.call(self.a, 807, 0, row['id'])])
            color = '#c00FFFF' if count == 2 else '#c808080'
            effect = (color+'[2]抗毒伤害+135').encode('gb18030')
            self.assertIn(effect, self.call(self.a, 808, row['id'], 0)[0])
            _, offers = self.native_exchange(4101)
            self.assertIn(effect, self.call(self.a, 808, offers[kind]['id'], 0)[0])
            self.assertEqual(p.snapshot()['cultivation'].get('EquipRePoisonDamage', 0), 135 if count == 2 else 0)
        self.assertEqual(self.points(), 740)

    def test_sanjie_peach_uses_the_ordinary_spell_limit_and_keeps_unusable_items(self):
        from native946_inventory_features import give

        self.a = NativeGameplay(self.characters.create('daily0', '蟠桃验收', 113), self.characters, lambda: ())
        p = self.a.progression
        with p.transaction() as db:
            give(db, p, 6029, 3)
        peaches = next(row for row in p.snapshot()['items'] if row['type'] == 6029)
        self.assertEqual(peaches['amount'], 3)
        with p.transaction() as db:
            db.execute('DELETE FROM learned_skills WHERE character_id=?', (p.cid,))
            db.execute('INSERT INTO learned_skills VALUES(?,21,100)', (p.cid,))
        self.call(self.a, 807, 0, peaches['id'])
        self.assertEqual(p.snapshot()['skills'][21], 166)
        with p.transaction() as db:
            db.execute('UPDATE learned_skills SET rank=9990 WHERE character_id=? AND skill_id=21', (p.cid,))
        self.call(self.a, 807, 0, peaches['id'])
        state = p.snapshot()
        self.assertEqual(state['skills'][21], 10000)
        self.assertEqual(next(row for row in state['items'] if row['id']==peaches['id'])['amount'], 1)
        self.call(self.a, 807, 0, peaches['id'])
        self.assertEqual(next(row for row in p.snapshot()['items'] if row['id']==peaches['id'])['amount'], 1)

    def test_sanjie_exchange_rolls_back_for_full_equipment_bag(self):
        actor=self.characters.create('daily0','装备测试',113)
        self.a=NativeGameplay(actor,self.characters,lambda:())
        self.set_points(2000)
        _, offers=self.native_exchange(4101)
        item=11784
        self.assertEqual(offers[item]['token'],420)
        self.assertNotIn(11740,offers)
        self.assertNotIn(11630,offers)
        with patch.object(self.a.progression,'free_bag_slot',side_effect=ValueError('背包已满')):
            self.assertIn(98,[mid(p) for p in self.call(self.a,1705,4101,item,1,-1,-1)])
        self.assertEqual(self.points(),2000)
        self.assertIn(786,[mid(p) for p in self.call(self.a,1705,4101,item,1,-1,-1)])
        self.assertEqual(self.points(),1580)
        with self.a.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT grade FROM native_equipment e JOIN inventory i ON i.id=e.item_id '
                                        'WHERE e.character_id=? AND i.type=?',(self.a.progression.cid,item)).fetchone()[0],10)

    def test_saved_sanjie_suit_counts_active_worn_slots_and_keeps_thresholds(self):
        self.a = NativeGameplay(self.characters.create('daily0','套装测试',113), self.characters, lambda: ())
        self.buff(self.a)
        p = self.a.progression
        equipment = ((11055, 1), (11056, 10), (11057, 3), (11058, 2), (11059, 5), (11062, 4))
        baseline = p.snapshot()
        for count, (kind, slot) in enumerate(equipment, 1):
            item = self.give_saved_sanjie_equipment(kind)
            state = p.snapshot()
            gear = state['equipment'][item['id']]
            self.assertEqual((gear['slot'], gear['requirements']['sanjie_suit']), (slot, 300))
            if count == 1:
                self.assertEqual(gear['properties'], {'命中':84, '致命几率':4})
                tooltip = MessageReader(p.item_description(item['id'])[3:])
                self.assertEqual(tooltip.integer(), item['id'])
                self.assertIn('#c808080[6]致命几率+25.0%', tooltip.string().decode('gb18030'))
            self.call(self.a, 803, item['page'], item['slot'], state['equipment_page'], slot)
            worn = p.snapshot()
            self.assertEqual(worn['cor'] - baseline['cor'], 20 if count >= 2 else 0)
            if count == 6:
                self.assertEqual(worn['cultivation']['FatalRate'] - baseline['cultivation'].get('FatalRate',0), 400)
                self.assertEqual(worn['attack'] - baseline['attack'], 450)
        with p.transaction() as db:
            db.execute('UPDATE native_equipment SET durability=0 WHERE item_id=?', (item['id'],))
        p._cached_snapshot = None
        self.assertEqual(p.snapshot()['cultivation']['FatalRate'] - baseline['cultivation'].get('FatalRate',0), 70)
        self.assertEqual(p.snapshot()['attack'] - baseline['attack'], 150)

    def test_saved_sanjie_recovered_strength_suits_match_tooltip_and_combat(self):
        from random import Random
        from native946_book_combat import physical_value, roll
        from native946_gameplay import ENEMY_ID
        from native946_inventory import activate
        from native946_role_battle import solo_fighters

        cases = (
            (113, 303, (11147, 11148, 11149, 11152), 170, 450, 150, 0),
            (211, 205, (11183, 11184, 11185, 11186), 180, 500, 100, 32),
        )
        for role, suit, kinds, helmet_defense, weapon_attack, suit_defense, suit_hit in cases:
            with self.subTest(suit=suit):
                self.a = NativeGameplay(self.characters.create('daily0', f'套装核对{suit}', role), self.characters, lambda: ())
                self.buff(self.a)
                p = self.a.progression
                baseline = p.snapshot()
                lines = [(2, '攻击+350')]
                if suit_hit:
                    lines.append((3, f'命中+{suit_hit}'))
                lines.extend(((3, f'防御+{suit_defense}'), (4, '狂暴几率+20.0%')))

                def tiers(item_id, pieces):
                    reply, = self.call(self.a, 808, item_id, 0)
                    self.assertEqual(mid(reply), 791)
                    wire = MessageReader(reply[3:])
                    self.assertEqual(wire.integer(), item_id)
                    text = wire.string().decode('gb18030')
                    props = [row.removesuffix('#n') for row in text.split('#r')
                             if row.startswith(('#c00FFFF[', '#c808080['))]
                    self.assertEqual(props, [f'{"#c00FFFF" if pieces >= count else "#c808080"}[{count}]{stat}'
                                             for count, stat in lines])

                for count, (kind, slot) in enumerate(zip(kinds, (1, 3, 5, 4)), 1):
                    item = self.give_saved_sanjie_equipment(kind, with_suit=count != 2)
                    state = p.snapshot()
                    instance = state['equipment'][item['id']]
                    self.assertEqual(instance['requirements']['sanjie_suit'], suit)
                    tiers(item['id'], count - 1)
                    page = state['equipment_page']
                    self.assertNotIn(98, [mid(reply) for reply in self.call(self.a, 803, item['page'], item['slot'], page, slot)])
                    tiers(item['id'], count)

                    worn = p.snapshot()
                    self.assertEqual(worn['attack'] - baseline['attack'], (350 if count >= 2 else 0)
                                     + (weapon_attack if count == 4 else 0))
                    self.assertEqual(worn['defense'] - baseline['defense'], helmet_defense
                                     + (480 if count >= 2 else 0) + (suit_defense if count >= 3 else 0))
                    self.assertEqual(worn['cultivation']['AttValue'] - baseline['cultivation'].get('AttValue', 0),
                                     108 + (suit_hit if count >= 3 else 0))
                    self.assertEqual(worn['cultivation']['CruelRate'] - baseline['cultivation'].get('CruelRate', 0),
                                     (50, 150, 150, 450)[count - 1])

                self.a.begin_battle()
                fighters = solo_fighters(self.a)
                hero, enemy = fighters[p.cid], fighters[ENEMY_ID]
                self.assertEqual(physical_value(hero, 'cruel'), 45)
                self.assertEqual(physical_value(hero, 'hit'), 108 + suit_hit)
                rng = Random(1)
                with patch.object(rng, 'randint', side_effect=(1, 45, 1, 46)):
                    crit = roll(hero, enemy, rng)
                    normal = roll(hero, enemy, rng)
                self.assertNotEqual(crit['effect'], 0)
                self.assertEqual(normal, dict(damage=worn['attack'], miss=False, effect=0))
                self.a.battle = None
                activate(p, 3)
                tiers(item['id'], 0)
                self.assertEqual(p.snapshot()['attack'], baseline['attack'])
                activate(p, page)
                tiers(item['id'], 4)
                with p.transaction() as db:
                    db.execute('UPDATE native_equipment SET durability=0 WHERE item_id=?', (item['id'],))
                p._cached_snapshot = None
                tiers(item['id'], 3)
                self.assertEqual(p.snapshot()['cultivation']['CruelRate'], 150)
                self.assertNotIn(98, [mid(reply) for reply in self.call(self.a, 803, page, 5, 8, -1)])
                tiers(item['id'], 2)
                self.assertEqual(p.snapshot()['defense'] - baseline['defense'], helmet_defense + 480)

    def test_sanjie_proc_sets_use_worn_thresholds(self):
        from native946_daily_content import SANJIE_EQUIPMENT
        from native946_equipment import bonuses, description

        expected = {
            101: (2, 'SubThunderRate', 300), 115: (2, 'SubFireRate', 300),
            202: (2, 'SubThunderRate', 300), 224: (2, 'SubFireRate', 300),
            210: (2, 'SubFireRate', 383), 211: (2, 'SubWindRate', 383),
            215: (3, 'SubFireRate', 480),
        }
        for suit, (count, attribute, amount) in expected.items():
            with self.subTest(suit=suit):
                slots = {}
                for kind in SANJIE_EQUIPMENT['types']:
                    profile = SANJIE_EQUIPMENT['goods'][str(kind)]['equipment']
                    if profile.get('sanjie_suit') == suit:
                        slots.setdefault(profile['slot'], profile)
                instances = {
                    slot: dict(profile, requirements=profile, properties={})
                    for slot, profile in list(slots.items())[:count]
                }
                items = [{'id':slot,'page':1} for slot in instances]
                self.assertEqual(bonuses(items,instances)[2][attribute],amount)
                self.assertNotIn(attribute,bonuses(items[:-1],instances)[2])
                self.assertNotIn('（待核）',description(next(iter(instances.values()))))

        self.a = NativeGameplay(self.characters.create('daily0','附法测试',711),self.characters,lambda:())
        self.buff(self.a)
        p = self.a.progression
        for count, (kind, slot) in enumerate(((19793,1),(19795,10)),1):
            item = self.give_saved_sanjie_equipment(kind)
            state = p.snapshot()
            self.call(self.a,803,item['page'],item['slot'],state['equipment_page'],slot)
            self.assertEqual(p.snapshot()['cultivation'].get('SubThunderRate',0),300 if count==2 else 0)

    def test_sanjie_dragon_spirit_adds_water_limit_only_when_six_pieces_are_worn(self):
        self.a = NativeGameplay(self.characters.create('daily0', '龙族之灵测试', 314), self.characters, lambda: ())
        self.buff(self.a)
        p = self.a.progression
        pieces = (11762, 11764, 18449, 11771, 11763, 11772)
        label = '加强水上限+51点'
        inactive = ('#c808080[6]' + label).encode('gb18030')
        for count, kind in enumerate(pieces, 1):
            item = self.give_saved_sanjie_equipment(kind)
            snapshot = p.snapshot()
            self.assertIn(inactive, self.call(self.a, 808, item['id'], 0)[0])
            self.assertEqual(snapshot['cultivation'].get('EquipWaterHpLimit', 0), 0)
            slot = snapshot['equipment'][item['id']]['slot']
            self.call(self.a, 803, item['page'], item['slot'], snapshot['equipment_page'], slot)
            expected = 51 if count == 6 else 0
            self.assertEqual(p.snapshot()['cultivation'].get('EquipWaterHpLimit', 0), expected)
        tip, = self.call(self.a, 808, item['id'], 0)
        self.assertIn(('#c00FFFF[6]' + label).encode('gb18030'), tip)
        self.assertNotIn(inactive, tip)
        self.assertNotIn('（待核）'.encode('gb18030'), tip)
        with p.transaction() as db:
            db.execute('UPDATE native_equipment SET durability=0 WHERE item_id=?', (item['id'],))
        p._cached_snapshot = None
        self.assertEqual(p.snapshot()['cultivation'].get('EquipWaterHpLimit', 0), 0)

    def test_lotus_eight_rings_advance_and_charge_at_each_acceptance(self):
        p=self.a.progression
        self.buff(self.a)
        with p.transaction() as db:
            db.execute('INSERT INTO cultivation_state(character_id,rebirth) VALUES(?,2) '
                       'ON CONFLICT(character_id) DO UPDATE SET rebirth=2',(p.cid,))
        self.set_points(9)
        accept_label = '我要接莲花洞差事（上交10个三界令）'
        choices = self.open_npc(2221, 4544)
        denied = self.choose(4544, choices.index(accept_label) + 1)
        self.assertTrue(any(mid(reply) == 98 and '领取差事需要10枚三界令'.encode('gb18030') in reply
                            for reply in denied))
        self.assertIsNone(Quests(self.a).active('lotus'))
        self.assertEqual(self.points(), 9)

        self.set_points(80)
        expected=(4551,4561,4561,4581,4559,4552,4576,4564)
        for ring,nid in enumerate(expected,1):
            choices = self.open_npc(2221, 4544)
            accepted = self.choose(4544, choices.index(accept_label) + 1)
            self.assertIn(1183, [mid(reply) for reply in accepted])
            task=Quests(self.a).active('lotus')
            self.assertEqual((task['ring'],task['npc']),(ring,nid))
            choice=self.open_npc(task['scene'],nid)[0]
            self.assertEqual(choice,'把话带到（完成本环）' if ring<=4 else '挑战任务目标')
            self.choose(nid,1)
            if ring>4:
                battle=self.a._wild_battle
                for enemy in battle.enemies():enemy.update(hp=1,hpmax=1,initiative=-10)
                self.fight(battle)
            self.assertIsNone(Quests(self.a).active('lotus'))
            self.assertEqual(self.points(),80-ring*10+(12 if ring==8 else 0))

    def test_lotus_paid_help_requires_funds_and_keeps_the_original_task(self):
        p=self.a.progression
        self.buff(self.a)
        self.set_points(10)
        with p.transaction() as db:
            db.execute('INSERT INTO cultivation_state(character_id,rebirth) VALUES(?,2) '
                       'ON CONFLICT(character_id) DO UPDATE SET rebirth=2',(p.cid,))
            db.execute('UPDATE characters SET gold=4999 WHERE id=?',(p.cid,))
        self.open_npc(2221,4544)
        self.choose(4544,1)
        task=Quests(self.a).active('lotus')
        self.assertEqual(self.open_npc(2221,4544)[1],'寻求帮助')
        self.assertIn(98,[mid(reply) for reply in self.choose(4544,2)])
        self.assertEqual(p.snapshot()['gold'],4999)
        self.assertIsNone(Quests(self.a).active('lotus_help'))
        with p.transaction() as db:
            db.execute('UPDATE characters SET gold=5000 WHERE id=?',(p.cid,))
        self.open_npc(2221,4544)
        self.assertIn(1183,[mid(reply) for reply in self.choose(4544,2)])
        self.assertEqual(p.snapshot()['gold'],0)
        choices=self.open_npc(2018,3093)
        self.assertIn('前往领取天劫',choices)
        self.assertIn('寻求帮助',choices)
        reply=next(packet for packet in self.choose(3093,choices.index('寻求帮助')+1) if mid(packet)==1025)
        self.assertEqual(menu(reply)[1][0],'挑战任务目标')
        self.choose(3093,1)
        battle=self.a._wild_battle
        for enemy in battle.enemies():enemy.update(hp=1,hpmax=1,initiative=-10)
        self.fight(battle)
        self.assertIsNone(Quests(self.a).active('lotus_help'))
        self.assertEqual(Quests(self.a).active('lotus')['id'],task['id'])

    def test_sanjie_scene_override_restores_original_npc(self):
        from test_native946_npcs import read_npc

        self.accept_sanjie(7)
        task=Quests(self.a).active('sanjie')
        self.position(self.a,task['scene'],task['x'],task['y'])
        def find(replies):
            return [npc for p in replies if mid(p)==1589 and
                    (npc:=read_npc(p))['id']==6025][-1]
        shown=find(self.a.sync_world_npcs(force=True))
        self.assertEqual((shown['name'],shown['type']),('洞渊蛟',2030))
        self.assertEqual(Quests(self.a).sanjie_scene_appearance(),())
        Quests(self.a).cancel(task['id'])
        restored=find(Quests(self.a).sanjie_scene_appearance())
        self.assertEqual((restored['name'],restored['type']),('修罗木阵',4300))

    def test_gm_refresh_is_per_character_and_retries_serialization(self):
        from native946_gm_bridge import notify, poll

        for game in self.games:notify(self.characters.database,game.progression.cid)
        with patch.object(self.a,'sync_progression',side_effect=ValueError('fixture')):
            self.assertEqual(poll(self.a,10),())
        self.assertIn(98,[mid(p) for p in poll(self.b,10)])
        self.assertIn(98,[mid(p) for p in poll(self.a,11)])
        for game in self.games:self.assertEqual(poll(game,12),())

    def prepare_trial_team(self,point):
        LocalAccounts(self.characters.database).register(dict(username='daily2',password='fixture-only'))
        actor=self.characters.create('daily2','日常测试2',702)
        c=NativeGameplay(actor,self.characters,lambda:())
        self.games.append(c)
        for game in self.games:self.position(game,2001,*point)
        self.team()
        self.call(self.a,2039,actor['id'])
        self.call(c,2038,self.a.character['id'])
        for game in self.games:
            self.buff(game)
            with game.progression.transaction() as db:
                db.execute('INSERT INTO cultivation_state(character_id,rebirth) VALUES(?,1) '
                           'ON CONFLICT(character_id) DO UPDATE SET rebirth=1',(game.progression.cid,))

    def test_relic_requires_three_eligible_members_and_settles_shared_battle(self):
        from time import time
        from native946_double_time import load, save
        from native946_field_trials import _progress, relic_npc_id

        self.open_npc(2001,6859)
        self.choose(6859,1)
        self.assertIn(98,[mid(p) for p in self.choose(6859,1)])
        self.assertEqual(_progress(self.a)['runs'],{})
        self.prepare_trial_team((627,31))
        self.open_npc(2001,6859)
        self.choose(6859,1)
        replies=self.choose(6859,1)
        self.assertEqual(self.a.character['map_id'],2384,
                         [p.decode('gb18030','replace') for p in replies if mid(p)==98])
        self.assertEqual((self.a.character['x'],self.a.character['y']),(69,139))
        trace,listing=self.a.progression.task_records()
        self.assertTrue(any(row['id']==970001 for row in trace),trace)
        self.assertIn(970001,listing['其他'])
        runs=[_progress(game)['runs']['relic'] for game in self.games]
        self.assertEqual(len({run['id'] for run in runs}),1)
        self.assertTrue(all(game.character['map_id']==2384 for game in self.games))
        with self.a.progression.transaction() as db:
            now=int(time())
            double=load(db,self.a.progression.cid,now)
            double['expires']=now+3600
            save(db,self.a.progression.cid,double)
        guard=relic_npc_id(1)
        self.open_npc(2384,guard)
        self.assertIn('本周尚未击杀',self.open_npc(2384,guard)[1])
        self.choose(guard,1)
        battle=self.a._wild_battle
        self.assertEqual(len(battle.games),3)
        self.assertEqual([enemy['name'] for enemy in battle.enemies()],
                         ['巡山小妖★','小钻风★','小钻风★','小钻风★','巡山小妖★'])
        self.assertEqual([enemy['type'] for enemy in battle.enemies()],
                         [4353,4587,4587,4587,4353])
        from native946_field_trials import (HERO_NAME_COLORS, NAME_COLOR_CALIBRATION,
                                             PET_NAME_COLOR, RELIC_STAGES, RELIC_STARS)
        # 昵称里不能再拼颜色标记：客户端名牌不解析富文本，标记会被原样画出来。
        self.assertEqual(battle.display_name(battle.enemies()[0]),'巡山小妖★')
        for color,enemy in zip(NAME_COLOR_CALIBRATION,battle.enemies()):
            self.assertEqual(battle.name_color(enemy),color)
        self.assertTrue(callable(getattr(battle,'enemy_action',None)))
        self.assertEqual(len(RELIC_STAGES),10)
        self.assertEqual([len(stage['enemies']) for stage in RELIC_STAGES],
                         [5,5,7,4,5,7,7,8,8,8])
        self.assertEqual([name for name,_ in RELIC_STAGES[1]['enemies']],
                         ['酒未央','宏罗','易水寒','珠沙华','画魂'])
        self.assertEqual(RELIC_STARS,{'简单':1,'普通':2,'困难':3,'挑战':3})
        hero=battle.state['fighters'][self.a.progression.cid]
        pet=next((f for f in battle.state['fighters'].values() if f['kind']=='pet'),None)
        if pet:
            self.assertEqual(battle.display_name(pet),pet['name'])
            self.assertEqual(battle.name_color(pet),PET_NAME_COLOR)
        original=self.a.progression.snapshot
        for rebirth,color in enumerate(HERO_NAME_COLORS):
            self.a.progression.snapshot=lambda r=rebirth: dict(original(),rebirth=r)
            try:self.assertEqual(battle.name_color(hero),color)
            finally:self.a.progression.snapshot=original
        from random import Random
        class FakeRng:
            def __init__(self,values):self.values=iter(values)
            def randrange(self,stop):return next(self.values)%stop
        class FakeRuntime:
            def __init__(self,values):self.rng=FakeRng(values);self.out=[]
            def cast(self,actor,sid,target):self.out.append(('cast',sid))
            def attack(self,actor,target):self.out.append(('attack',))
        actor={'hp':10,'removed':False}
        targets=[{'id':1}]
        for values,expected in [((0,44,0),('cast',53)),((0,45,34,0),('cast',6104)),((0,45,35),('attack',))]:
            fake=FakeRuntime(values)
            self.assertTrue(battle.enemy_action(fake,actor,targets))
            self.assertEqual(fake.out[-1],expected)
        for enemy in battle.enemies():enemy.update(hp=1,hpmax=1,initiative=-10)
        self.fight(battle)
        for game in self.games:
            value=_progress(game)
            self.assertEqual(value['relic_stars'],1)
            self.assertEqual(value['relic_high'],19)
            self.assertEqual(value['runs']['relic']['stage'],2)
            self.assertIn('1:简单',value['relic_week_kills'])
        trace,listing=self.a.progression.task_records()
        self.assertTrue(any(row['id']==970002 for row in trace),trace)
        self.assertIn(970002,listing['其他'])
        awards=battle.state['rewards']
        xp=[awards[g.progression.cid]['experience'] for g in self.games]
        self.assertEqual(xp[0],2*xp[1])
        guard=relic_npc_id(2)
        self.open_npc(2384,guard)
        self.choose(guard,1)
        battle=self.a._wild_battle
        for enemy in battle.enemies():enemy.update(hp=1,hpmax=1,initiative=-10)
        self.fight(battle)
        for game in self.games:
            value=_progress(game)
            self.assertEqual(value['relic_stars'],2)
            self.assertEqual(value['relic_high'],18)
            self.assertEqual(value['runs']['relic']['stage'],3)
            self.assertIn('2:简单',value['relic_week_kills'])
        for game in self.games:
            self.position(game,2001,627,31)
            self.svc.drain(game)
        self.assertEqual(self.open_npc(2001,6859)[2],'查看队员完成次数')
        reply=next(p for p in self.choose(6859,3) if mid(p)==1025)
        for game in self.games:self.assertIn(game.character['name'].encode('gb18030'),reply)

    def test_visitor_fourteen_stage_chain_task_menu_and_final_claim(self):
        """真服长链：点任务项触发，对话/战斗交替，最后苍穹月领奖再回长安。"""
        from unittest.mock import patch
        from native946_field_trials import (VISITOR_STAGES, _progress, _visitor_spawn,
                                             append_task_records, VISITOR_TASK_ID)

        # 本用例只验证流程推进；随机阵法由独立用例覆盖，此处固定无阵避免
        # 隐身/躲闪等阵法效果影响一击必杀的测试打法。
        patcher = patch('native946_field_trials.visitor_random_lineup', return_value=(0, 0))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.prepare_trial_team((573, 67))
        self.assertEqual(len(VISITOR_STAGES), 14)
        self.assertEqual(
            [s['kind'] for s in VISITOR_STAGES],
            ['dialog', 'dialog', 'battle', 'dialog', 'battle', 'dialog', 'battle',
             'dialog', 'battle', 'dialog', 'dialog', 'battle', 'dialog', 'battle'])
        self.assertEqual(
            [s['npc_name'] for s in VISITOR_STAGES],
            ['流浪汉', '小和尚', '壮汉', '老和尚', '老太监', '宫女', '流氓头子',
             '村民', '村长', '小孩', '李白', '孩子母亲', '唐玄宗', '遗落的战士'])
        # 长安苍穹月选难度后传送潼关
        self.open_npc(2001, 7510)
        reply = self.choose(7510, 1)
        choices = menu(next(p for p in reply if mid(p) == 1025))[1]
        self.assertEqual(choices, ['简单', '困难', '挑战'])
        self.choose(7510, 1)
        for game in self.games:
            self.assertEqual(game.character['map_id'], 2433)
            self.assertEqual(_progress(game)['runs']['visitor']['difficulty'], '简单')
        trace = []; listing = {'其他': {}}
        append_task_records(self.a.progression, self.a.progression.snapshot(), trace, listing)
        rows = [r for r in trace if r['id'] == VISITOR_TASK_ID]
        self.assertEqual(len(rows), 1)
        self.assertIn('流浪汉', rows[0]['txt'])
        self.assertEqual((rows[0]['scene'], rows[0]['x'], rows[0]['y']), (2433, 278, 66))

        for index, stage in enumerate(VISITOR_STAGES):
            npc_id, x, y = stage['npc'], *stage['cell']
            if npc_id >= 8_780_000:
                spawn = _visitor_spawn(self.a)
                self.assertIsNotNone(spawn)
                npc_id, x, y = spawn['id'], spawn['x'], spawn['y']
            for game in self.games:
                self.position(game, 2433, x, y)
            labels = self.open_npc(2433, npc_id)
            self.assertEqual(labels[0], '任务:[百年后的来客（简单）]')
            self.assertEqual(labels[1:], ['<我找你有其他事>', '离开'])
            self.assertEqual(self.a.dialog_actions[0]['op'],
                             'visitor_dialog' if stage['kind'] == 'dialog' else 'visitor_fight')
            self.choose(npc_id, 1)
            if stage['kind'] == 'battle':
                for game in self.games:  # 连续战斗前回满，避免前场残血导致战败
                    snapshot = game.progression.snapshot()
                    game.progression.set_vitals(snapshot['hpmax'], snapshot['mpmax'])
                battle = self.a._wild_battle
                self.assertEqual(len(battle.enemies()), len(stage['enemies']))
                self.assertEqual(battle.enemies()[0]['name'], stage['enemies'][0][0])
                for enemy in battle.enemies():
                    # 阵法会加隐身/躲闪/反震，流程用例只验证推进，清掉这些副作用。
                    enemy.update(hp=1, hpmax=1, initiative=-10, attack=0, mp=0,
                                 dod_value=0, fanji_rate=0, cruel_rate=0, fatal_rate=0,
                                 invisible_until=0, role_lineup_index=0)
                self.fight(battle)
            for game in self.games:
                self.assertEqual(_progress(game)['runs']['visitor']['stage'], index + 1)

        # 十四段完成：点化身苍穹月弹任务对话框，点第一项领超高奖；再点弹返回长安窗。
        for game in self.games:
            self.position(game, 2433, 285, 77)
        labels = self.open_npc(2433, 7518)
        self.assertEqual(labels, ['任务:[百年后的来客（简单）]',
                                  '<我找你有其他事>', '离开'])
        self.choose(7518, 1)
        for game in self.games:
            self.assertEqual(_progress(game)['runs']['visitor']['stage'], 15)
        labels = self.open_npc(2433, 7518)
        self.assertEqual(labels, ['返回长安', '离开'])
        self.choose(7518, 1)
        self.assertEqual(self.a.character['map_id'], 2001)

    def test_visitor_screenshot_rosters_and_npc_shapes(self):
        """按实机截图核对阵容数量、造型与静态 NPC 造型。"""
        from native946_field_trials import VISITOR_STAGES, _visitor_spawn

        self.prepare_trial_team((573, 67))
        by_name = {stage['npc_name']: stage for stage in VISITOR_STAGES}
        # 壮汉：前三后五 8 人，1 号位游手好闲壮汉(2010)，其余高丽侍卫(2083)跟班喽啰
        self.assertEqual(
            [(n, s) for n, s in by_name['壮汉']['enemies']],
            [('壮汉', 2010)] + [('跟班喽啰', 2083)] * 7)
        self.assertEqual(by_name['壮汉']['formation'], '前三后五')
        # 流氓头子：1 号位浪子＝奎木狼(4799)，4 赤琉金(4011)＋3 青冥妖(4008)，天机阵
        self.assertEqual(
            [(n, s) for n, s in by_name['流氓头子']['enemies']],
            [('浪子', 4799)] + [('浪子侍卫', 4011)] * 4 + [('浪子侍卫', 4008)] * 3)
        self.assertEqual(by_name['流氓头子']['formation'], '天机阵')
        # 村长：饥肠辘辘的凶兽站 1 号位
        self.assertEqual(
            [(n, s) for n, s in by_name['村长']['enemies']],
            [('饥肠辘辘的凶兽', 2036), ('财狼', 4340), ('白虎', 2090),
             ('财狼', 4340), ('白虎', 2090), ('财狼', 4340),
             ('白虎', 2090), ('财狼', 4340), ('白虎', 2090)])
        # 孩子母亲：1 号位禁卫军(2078)「愤怒的将军」
        self.assertEqual(
            [(n, s) for n, s in by_name['孩子母亲']['enemies']][0],
            ('愤怒的将军', 2078))
        # 遗落的战士：1 号位妖魔化身(2096)，其余不变，开阳阵
        self.assertEqual(
            [(n, s) for n, s in by_name['遗落的战士']['enemies']],
            [('妖魔化身', 2096), ('落草跟班', 2082), ('落草跟班', 2082),
             ('落草心腹', 2301), ('落草的军官', 2078), ('落草心腹', 2301),
             ('落草跟班', 2082), ('落草心腹', 2301), ('落草跟班', 2082),
             ('落草跟班', 2082)])
        self.assertEqual(by_name['遗落的战士']['formation'], '开阳阵')
        self.assertEqual([by_name[n]['npc'] for n in
                          ('村民', '村长', '小孩', '李白', '孩子母亲', '唐玄宗')],
                         [7534, 7535, 7536, 7523, 7530, 7524])
        self.assertEqual(by_name['宫女']['shape'], 2540)
        self.assertEqual(by_name['遗落的战士']['cell'], (301, 83))

    def test_visitor_random_enemy_lineup_and_main_slot(self):
        """百年后的来客：怪物随机套用角色阵法表阵法，属性生效且主怪恒在 1 号位。"""
        from unittest.mock import patch
        from native946_role_systems import DATA
        from native946_field_trials import (VISITOR, VISITOR_STAGES, FieldTrialBattle,
                                             visitor_random_lineup)

        config = DATA['new_lineup']['LineupConfig']
        # 辅助函数只从角色阵法表里取非「无阵」编号，等级在 1..10。
        with patch('native946_field_trials.Random') as fake:
            fake.return_value.choice.side_effect = lambda seq: seq[0]
            fake.return_value.randint.return_value = 7
            self.assertEqual(visitor_random_lineup(), (1, 7))
        for _ in range(40):
            index, level = visitor_random_lineup()
            self.assertIn(str(index), config)
            self.assertNotEqual(index, 0)
            self.assertTrue(1 <= level <= 10)

        self.prepare_trial_team((573, 67))
        stage = next(i for i, s in enumerate(VISITOR_STAGES) if s['kind'] == 'battle')
        with patch('native946_field_trials.visitor_random_lineup', return_value=(6, 10)):
            battle = FieldTrialBattle(self.a, self.games, VISITOR, '简单', stage)
        # 敌方阵法写入 zone，入场布局固定 0（不随阵法挪动主怪站位）。
        self.assertEqual(battle.zone['lineup'], 6)
        self.assertEqual(battle.zone['lineup_level'], 10)
        self.assertEqual(battle.zone['enemy_layout'], 0)
        formation = battle.state['formation']
        self.assertEqual(formation['enemy'], 6)
        self.assertEqual(formation['enemy_level'], 10)
        self.assertTrue(formation['enemy_rows'])  # 4603 包带敌方阵法站位
        # 属性真实生效：每个敌人拿到阵法索引/等级并叠加了 seat_effects。
        for enemy in battle.enemies():
            self.assertEqual(enemy['role_lineup_index'], 6)
            self.assertEqual(enemy['role_lineup_level'], 10)
        main = battle.enemies()[0]
        self.assertEqual(main['slot'], 1)
        self.assertEqual(main['name'], VISITOR_STAGES[stage]['enemies'][0][0])
        # 挑战档 1 号位敏 1000 不被随机阵法的速度加成覆盖。
        with patch('native946_field_trials.visitor_random_lineup', return_value=(6, 10)):
            challenge = FieldTrialBattle(self.a, self.games, VISITOR, '挑战', stage)
        self.assertEqual(challenge.enemies()[0]['initiative'], 1000)
        self.assertEqual(challenge.state['formation']['enemy'], 6)

    def test_visitor_difficulty_stat_and_reward_rules(self):
        """真服难度：困难属性2倍/奖励1.5倍，挑战属性4倍/奖励3倍/前3位敏1000。"""
        from unittest.mock import patch
        from native946_field_trials import (VISITOR_STAT_MULTIPLIER, VISITOR_REWARD_MULTIPLIER,
                                             VISITOR_RESIST_LEVEL, FieldTrialBattle, VISITOR,
                                             VISITOR_STAGES, battle_reward, Random)

        self.assertEqual(VISITOR_STAT_MULTIPLIER['困难'], 2.0)
        self.assertEqual(VISITOR_STAT_MULTIPLIER['挑战'], 4.0)
        self.assertEqual(VISITOR_REWARD_MULTIPLIER['困难'], 1.5)
        self.assertEqual(VISITOR_REWARD_MULTIPLIER['挑战'], 3.0)
        self.assertEqual(VISITOR_RESIST_LEVEL['挑战'], 2)
        self.prepare_trial_team((573, 67))
        stage = next(i for i, s in enumerate(VISITOR_STAGES) if s['kind'] == 'battle')
        # 难度倍率只比较基础属性，阵法由独立用例覆盖；此处固定无阵作对照。
        with patch('native946_field_trials.visitor_random_lineup', return_value=(0, 0)):
            easy = FieldTrialBattle(self.a, self.games, VISITOR, '简单', stage)
            hard = FieldTrialBattle(self.a, self.games, VISITOR, '困难', stage)
            challenge = FieldTrialBattle(self.a, self.games, VISITOR, '挑战', stage)
        self.assertEqual(hard.enemies()[0]['hpmax'], easy.enemies()[0]['hpmax'] * 2)
        self.assertEqual(challenge.enemies()[0]['hpmax'], easy.enemies()[0]['hpmax'] * 4)
        self.assertEqual(challenge.enemies()[0]['initiative'], 1000)
        self.assertEqual(len(challenge.enemies()), len(VISITOR_STAGES[stage]['enemies']))
        reward = lambda difficulty: battle_reward(
            VISITOR, difficulty, 100, high=False, rng=Random('fixed'))
        self.assertEqual(reward('困难')['experience'], int(reward('简单')['experience'] * 1.5))
        self.assertEqual(reward('挑战')['experience'], reward('简单')['experience'] * 3)

    def test_visitor_avatar_returns_to_changan_from_task_scenes(self):
        """回归：任务地图里的化身苍穹月（含潼关 7518）能送玩家回长安。"""
        from native946_field_trials import VISITOR_AVATARS

        self.prepare_trial_team((573, 67))
        self.open_npc(2001, 7510)
        self.choose(7510, 1)
        self.choose(7510, 1)
        self.assertEqual(self.a.character['map_id'], 2433)
        for scene, nid in sorted(VISITOR_AVATARS):
            labels = self.open_npc(scene, nid)
            self.assertIn('返回长安', labels)
            self.choose(nid, labels.index('返回长安') + 1)
            self.assertEqual(self.a.character['map_id'], 2001)
            self.assertLessEqual(abs(self.a.character['x'] - 573), 6)

    def test_visitor_difficulty_selected_at_changan_not_in_dungeon(self):
        """回归：难度在长安苍穹月选一次，进入副本后流浪汉处不再弹难度窗。"""
        from native946_field_trials import _progress, _visitor_spawn, VISITOR_STAGES

        self.prepare_trial_team((573, 67))
        # 困难档需封圣，给全队补上参与条件
        for game in self.games:
            with game.progression.transaction() as db:
                db.execute('UPDATE cultivation_state SET sanctification=1 WHERE character_id=?',
                           (game.progression.cid,))
        self.open_npc(2001, 7510)
        reply = self.choose(7510, 1)
        choices = menu(next(p for p in reply if mid(p) == 1025))[1]
        self.assertEqual(choices, ['简单', '困难', '挑战'])
        self.choose(7510, 2)  # 困难
        for game in self.games:
            self.assertEqual(_progress(game)['runs']['visitor']['difficulty'], '困难')
        # 阶段0 流浪汉只给任务对话框，没有难度窗；第一项就是任务项
        self.assertEqual(self.open_npc(2433, 7522),
                         ['任务:[百年后的来客（困难）]', '<我找你有其他事>', '离开'])
        self.choose(7522, 1)
        for game in self.games:
            self.position(game, 2433, 239, 52)
        self.open_npc(2433, 7519)
        self.choose(7519, 1)
        # 阶段2 壮汉战斗用的难度是 run 里存的困难
        for game in self.games:
            self.position(game, 2433, 249, 61)
        self.open_npc(2433, 7521)
        self.choose(7521, 1)
        self.assertEqual(self.a._wild_battle.difficulty, '困难')

    def test_visitor_battle_roster_matches_stage_enemies(self):
        """回归：三档难度的战斗阵容都按截图全员上场，不越界也不删减。"""
        from native946_field_trials import FieldTrialBattle, VISITOR, VISITOR_STAGES

        self.prepare_trial_team((573, 67))
        for stage, data in enumerate(VISITOR_STAGES):
            if data['kind'] != 'battle':
                continue
            for difficulty in ('简单', '困难', '挑战'):
                battle = FieldTrialBattle(self.a, self.games, VISITOR, difficulty, stage)
                self.assertEqual(len(battle.enemies()), len(data['enemies']))
                self.assertEqual(battle.enemies()[0]['name'], data['enemies'][0][0])

    def test_star_round_snapshot_and_global_single_settlement(self):
        now = 1_800_000_000
        target = spawn(now // 3600)
        self.team()
        for game in self.games:
            self.buff(game)
            self.position(game, target['scene'], target['x'], target['y'])
        with patch('native946_star_challenge.time', return_value=now):
            self.assertIn(1589, [mid(p) for p in StarChallenge(self.a).scene_packets(force=True)])
            self.assertIn(1025, [mid(p) for p in self.call(self.a, 1034, target['npc'])])
            reply = self.choose(target['npc'], 1)
            self.assertIn(2171, [mid(p) for p in reply])
            battle = self.svc.battles[self.a.character['id']]
            self.assertEqual(len(battle.enemies()), len(STAR['roster']))
            self.assertTrue(all(isinstance(skill, int) for enemy in battle.enemies() for skill in enemy['skills']))
            before = [g.progression.snapshot()['gold'] for g in self.games]
            self.fight(battle)
            self.assertIsNone(StarChallenge(self.a).available())
            self.assertIn(98, [mid(p) for p in self.call(self.a, 1034, target['npc'])])
        for game, old in zip(self.games, before):
            self.assertEqual(game.progression.snapshot()['gold'], old + STAR['cash'])
        with self.a.progression.transaction() as db:
            battle.settle(db, True)
            self.assertEqual(db.execute('SELECT count(*) FROM native_encounter_rewards WHERE battle_id=?',
                                        (target['key'],)).fetchone()[0], 2)
        with patch('native946_star_challenge.time', return_value=now + 901):
            self.assertIsNone(StarChallenge(self.a).available())
        with patch('native946_star_challenge.time', return_value=now + 3600):
            self.assertNotEqual(StarChallenge(self.a).available()['npc'], target['npc'])

    def test_50_level_treasure_giver_and_owned_map_is_consumed_only_at_target(self):
        scene, nid = GIVER
        choices = self.open_npc(scene, nid)
        self.assertIn(98, [mid(p) for p in self.choose(nid, choices.index('领取挖宝任务') + 1)])
        self.buff(self.a)
        choices = self.open_npc(scene, nid)
        self.assertIn(1978, [mid(p) for p in self.choose(nid, choices.index('领取挖宝任务') + 1)])
        quest = Quests(self.a).active('treasure')
        self.assertEqual(quest['expires'] - quest['created'], 1800)
        self.position(self.a, quest['scene'], quest['x'], quest['y'])
        self.call(self.a, 1034, quest['npc'])
        self.assertIn(2171, [mid(p) for p in self.choose(quest['npc'], 1)])
        self.fight(self.svc.battles[self.a.character['id']])
        state = self.a.progression.snapshot()
        item = next(i for i in state['items'] if i['type'] == ITEM)
        iid = item['id']
        description = MessageReader(self.a.progression.item_description(iid)[3:])
        description.integer()
        self.assertIn('宝藏地点', description.string().decode('gb18030'))
        self.open_npc(scene, nid)
        self.call(self.a, 807, self.a.character['id'], iid)
        self.assertIn(iid, [i['id'] for i in self.a.progression.snapshot()['items']])
        self.position(self.a, *destination(iid))
        gold = self.a.progression.snapshot()['gold']
        self.assertIn(780, [mid(p) for p in self.call(self.a, 807, self.a.character['id'], iid)])
        self.call(self.a, 807, self.a.character['id'], iid)
        self.assertEqual(self.a.progression.snapshot()['gold'], gold + 500)
        self.assertNotIn(iid, [i['id'] for i in self.a.progression.snapshot()['items']])
