"""Native post-sanctification skill training and persistent wash receipts."""

import ast
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from native946_game_login import message_id
from native946_role_battle import profile, mana_cost, snapshot as battle_effects
from native946_role_systems import save
from native946_skill6 import ARGUMENTS, MANUAL, REQUESTS, saved, school_skills, skill_row
import test_native946_campaign as fixtures


class Skill6Tests(unittest.TestCase):
    setUp = fixtures.CampaignTests.setUp
    send = fixtures.CampaignTests.send
    skill = 6036

    def seed(self, *, sanctified=1, qi=1000):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET level=165 WHERE id=?', (self.p.cid,))
            db.execute('UPDATE cultivation_state SET rebirth=2,ascension=1,sanctification=? WHERE character_id=?',
                       (sanctified, self.p.cid))
            save(db, self.p.cid, 'school', dict(school=18))
            save(db, self.p.cid, 'talent', dict(zhenqi=qi))

    def action(self, mid, *args):
        return self.send(mid, ['number']*len(args), args)

    def contains(self, reply, mid):
        packets = (reply,) if isinstance(reply, bytes) else reply
        result = next((p for p in packets if isinstance(p, bytes) and p.startswith(message_id(mid))), None)
        self.assertIsNotNone(result, mid)
        return result

    def state(self):
        with self.p.transaction(write=False) as db:
            return saved(db, self.p.cid)

    def test_training_exchange_wash_keep_and_replay(self):
        self.seed()
        self.contains(self.action(1874), 1867)
        self.contains(self.action(1876, self.skill), 1868)
        self.assertTrue(self.action(1875, 6000).startswith(message_id(98)))
        for _ in range(4):
            self.contains(self.action(1875, self.skill), 1868)
        row = self.state()['skills'][str(self.skill)]
        self.assertEqual((row['level'], row['exp']), (3, 100))
        self.contains(self.action(1879), 1870)
        self.action(1878, self.skill, MANUAL, 1)
        self.assertEqual(self.state()['skills'][str(self.skill)]['exp'], 0)
        self.contains(self.action(1881, self.skill), 1871)
        with patch('native946_skill6.randbelow', return_value=15):
            self.contains(self.action(1880, self.skill, MANUAL), 1872)
        self.assertTrue(self.action(1880, self.skill, MANUAL).startswith(message_id(98)))
        self.assertEqual(self.state()['skills'][str(self.skill)]['wash'], {})
        self.contains(self.action(1881, self.skill), 1872)
        self.contains(self.action(1877, self.skill, 0), 1869)
        self.assertTrue(self.action(1877, self.skill, 0).startswith(message_id(98)))
        with self.p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM inventory WHERE character_id=? AND type=?',
                                        (self.p.cid, MANUAL)).fetchone()[0], 0)
            actor = battle_effects(db, self.p.cid)
        self.assertEqual(actor['role_feng'][self.skill], dict(mana=25, power=65))
        self.assertLess(mana_cost(actor, profile(self.skill)), mana_cost({}, profile(self.skill)))
        self.assertEqual(skill_row(self.skill, row, actor)['cost'],
                         '法力：' + str(mana_cost(actor, profile(self.skill))))

    def test_legacy_native_feng_spells_and_extra_learning_follow_the_native_jing_gate(self):
        from native946_codec import SCHEMAS
        from native946_login import MessageReader

        self.seed()
        self.action(1874)
        self.assertEqual({school: skill for school, skill in
                          [(15,6124), (16,6133), (17,6112), (18,6105), (719,1710)]
                          if skill in school_skills(school)},
                         {15:6124,16:6133,17:6112,18:6105,719:1710})
        for stage in (1, 2):
            with self.p.transaction() as db:
                save(db, self.p.cid, 'jing', {'level':stage, 'exp':0})
            reply = next(p for p in self.p.skill_packets() if p.startswith(message_id(686)))
            reader = MessageReader(reply[3:])
            for _ in range(reader.take(1)[0]):
                for _, field in SCHEMAS['feng_skill_info']:
                    (reader.string if field == 'string' else reader.integer)()
            self.assertEqual(reader.take(1)[0], 0)
            self.assertEqual(reader.integer(), int(stage == 2))
            self.assertEqual(reader.integer(), 0)
            self.assertIn(6105, [reader.integer() for _ in range(reader.take(1)[0])])
            reader.finish()
            if stage == 1:
                self.assertTrue(self.action(2817, 6105).startswith(message_id(98)))
                self.assertNotIn('6105', self.state()['skills'])
        self.contains(self.action(2817, 6105), 686)
        self.assertIn(6105, self.p.snapshot()['skills'])

    def test_stage_and_resource_gates_leave_state_unchanged(self):
        self.seed(sanctified=0)
        self.assertTrue(self.action(1874).startswith(message_id(98)))
        self.assertEqual(self.state()['skills'], {})
        self.seed(qi=0)
        self.action(1874)
        before = self.state()
        for req in ((1875, self.skill), (1878, self.skill, MANUAL, 1), (1880, self.skill, MANUAL)):
            self.assertTrue(self.action(*req).startswith(message_id(98)))
        self.assertEqual(self.state(), before)

    def test_native_passive_catalog_matches_race_training_and_second_slot(self):
        from native946_codec import SCHEMAS
        from native946_login import MessageReader

        self.seed()
        for race,school,active,first in ((1,2,6002,6051),(2,9,6010,6056),(3,5,6016,6061)):
            with self.subTest(race=race):
                with self.p.transaction() as db:
                    db.execute('UPDATE characters SET race=? WHERE id=?',(race,self.p.cid))
                    save(db,self.p.cid,'school',dict(school=school))
                    save(db,self.p.cid,'jing',dict(level=5,exp=0))
                    self.assertIn(active,school_skills(school))
                    row=saved(db,self.p.cid)
                    row['skills'][str(active)]=dict(level=5,exp=0,wash={})
                    save(db,self.p.cid,'skill6',row)
                reply=next(p for p in self.p.skill_packets() if p.startswith(message_id(686)))
                reader=MessageReader(reply[3:])
                def records(schema):
                    return [{name:(reader.string().decode('gb18030') if kind=='string' else reader.integer())
                             for name,kind in SCHEMAS[schema]} for _ in range(reader.take(1)[0])]
                records('feng_skill_info')
                rows=records('passive_skill_info')
                self.assertEqual([r['skill_id'] for r in rows],list(range(first,first+5)))
                self.assertEqual([r['skill_status'] for r in rows],[1,1,1,0,0])
                self.assertIn('当前灵络属性',rows[0]['desc'])
                self.assertIn('7级',rows[-1]['desc'])
                if race==2:
                    self.assertIn('#R50000#n',rows[1]['desc'])
                reader.integer()
                self.assertEqual(reader.integer(),1)
                for _ in range(reader.take(1)[0]):
                    reader.integer()
                reader.finish()
                before=self.p.snapshot()
                response = self.action(1881, first)
                self.assertTrue(response.startswith(message_id(1871)))
                quote = MessageReader(response[3:])
                info = {name: quote.string() if kind == 'string' else quote.integer()
                        for name, kind in SCHEMAS['feng_skill_info']}
                self.assertEqual((info['skill_id'], info['skill_level'], info['skill_exp']), (first, 0, 0))
                self.assertEqual([quote.integer() for _ in range(quote.take(1)[0])], [45674, 45675])
                tip = quote.string().decode('gb18030')
                for phrase in ('每次使用一本', '洗髓心经同范围择优', '保留原效果需5000两'):
                    self.assertIn(phrase, tip)
                    self.assertIn(phrase, info['desc'].decode('gb18030'))
                quote.finish()
                for request in ((1880,first,MANUAL),(1880,first,45674),(1880,first,45675),
                                (1881,first+4),(1877,first,0)):
                    self.assertTrue(self.action(*request).startswith(message_id(98)))
                self.assertEqual(self.p.snapshot(),before)

    def test_passive_equip_toggles_native_slots_and_persists_without_consumables(self):
        from native946_codec import packet
        from native946_role_systems import give
        from native946_skill6 import current_passives

        self.seed()
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET race=3,gold=10000 WHERE id=?', (self.p.cid,))
            save(db, self.p.cid, 'school', dict(school=5))
            save(db, self.p.cid, 'jing', dict(level=4, exp=0))
            save(db, self.p.cid, 'skill6', dict(skills={'6016': dict(level=5, exp=0, wash={})}))
            give(db, self.p, MANUAL, 1)
            give(db, self.p, 45674, 1)
            give(db, self.p, 45675, 1)

        def toggle(skill, flag):
            return self.send(1882, ['number', 'byte'], [skill, flag])

        def check_toggle(skill, flag):
            response = self.contains(toggle(skill, flag), 1873)
            self.assertEqual(response, packet(1873, ['number', 'byte'], [skill, flag]))

        def inventory():
            with self.p.transaction(write=False) as db:
                return [tuple(row) for row in db.execute(
                    'SELECT * FROM inventory WHERE character_id=? ORDER BY id', (self.p.cid,))]

        before = inventory()
        check_toggle(6061, 2)
        self.assertEqual(self.p.snapshot()['role_lingluo'], {'seal_resist': 20})
        selected = self.state()
        check_toggle(6061, 2)
        for skill, flag in ((6062, 2), (6064, 2), (6051, 2), (6061, 0)):
            self.assertTrue(toggle(skill, flag).startswith(message_id(98)))
        self.assertEqual(self.state(), selected)
        check_toggle(6061, 1)
        check_toggle(6062, 2)
        with self.p.transaction() as db:
            save(db, self.p.cid, 'jing', dict(level=5, exp=0))
        check_toggle(6061, 2)
        self.assertTrue(toggle(6063, 2).startswith(message_id(98)))
        self.assertEqual(self.p.snapshot()['role_lingluo'], {'seal_resist': 20, 'disorder_resist': 20})
        self.assertEqual(self.state()['passive_selections']['skills'], [6062, 6061])
        self.assertEqual([row['skill_status'] for row in current_passives(self.p.snapshot(), self.state())],
                         [2, 2, 1, 0, 0])
        self.assertEqual(inventory(), before)

    def test_lingluo_books_roll_real_values_and_keep_original_once(self):
        from native946_login import MessageReader

        def stock():
            items = self.p.snapshot()['items']
            return tuple(sum(item['amount'] for item in items if item['type'] == kind) for kind in (45674, 45675))

        self.seed()
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET race=2,gold=4999 WHERE id=?', (self.p.cid,))
            save(db, self.p.cid, 'school', dict(school=9))
            save(db, self.p.cid, 'skill6', dict(skills={'6010': dict(level=4, exp=600, wash={})}))
        catalog = MessageReader(self.contains(self.action(1879), 1870)[3:])
        self.assertEqual([catalog.integer() for _ in range(catalog.take(1)[0])], [MANUAL, 45674, 45675])
        self.assertEqual([catalog.integer() for _ in range(catalog.take(1)[0])], [100, 100, 200])
        self.action(1878, 6010, 45674, 2)
        self.action(1878, 6010, 45675, 2)
        self.assertEqual(stock(), (2, 2))
        self.assertEqual(self.state()['skills']['6010']['exp'], 0)

        for request in ((1880, 6058, 45674), (1880, 6057, MANUAL), (1877, 6057, 0)):
            self.assertTrue(self.action(*request).startswith(message_id(98)))
        self.contains(self.send(1882, ['number', 'byte'], [6057, 2]), 1873)
        self.assertEqual(self.p.snapshot()['role_lingluo']['retaliate_chance'], 750)

        with patch('native946_skill6.randbelow', side_effect=[100, 200]) as roll:
            regular = self.contains(self.action(1880, 6057, 45674), 1872)
        self.assertEqual(roll.call_count, 2)
        self.assertEqual(stock(), (1, 2))
        self.assertEqual(self.p.snapshot()['role_lingluo'], dict(retaliate_chance=850, retaliate_damage=1950))
        self.assertEqual(self.contains(self.action(1881, 6057), 1872), regular)
        with patch('native946_skill6.randbelow', side_effect=[0, 2250, 5250, 200]) as roll:
            premium = self.contains(self.action(1880, 6057, 45675), 1872)
        self.assertEqual(roll.call_count, 4)
        self.assertEqual(self.p.snapshot()['role_lingluo'], dict(retaliate_chance=3000, retaliate_damage=7000))
        self.assertEqual(self.contains(self.action(1881, 6057), 1872), premium)
        self.assertEqual(stock(), (1, 1))
        self.assertTrue(self.action(1877, 6057, 1).startswith(message_id(98)))
        self.assertTrue(self.action(1877, 6057, 0).startswith(message_id(98)))
        self.assertEqual(self.p.snapshot()['role_lingluo']['retaliate_chance'], 3000)
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET gold=10000 WHERE id=?', (self.p.cid,))
        self.contains(self.action(1877, 6057, 0), 1869)
        self.assertEqual(self.p.snapshot()['gold'], 5000)
        self.assertTrue(self.action(1877, 6057, 0).startswith(message_id(98)))
        self.assertEqual(self.p.snapshot()['gold'], 5000)
        self.assertEqual(self.p.snapshot()['role_lingluo'], dict(retaliate_chance=850, retaliate_damage=1950))
        self.assertTrue(self.action(1881, 6057).startswith(message_id(1871)))
        self.assertEqual(stock(), (1, 1))

    def test_washed_lingluo_triggers_from_native_battle_orders_and_persists_vitals(self):
        from random import Random

        from native946_codec import packet
        from native946_gameplay import ENEMY_ID
        from native946_role_battle import nums, solo_fighters
        from native946_role_systems import give

        self.seed()
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET race=2 WHERE id=?', (self.p.cid,))
            save(db, self.p.cid, 'school', dict(school=9))
            save(db, self.p.cid, 'jing', dict(level=5, exp=0))
            save(db, self.p.cid, 'skill6', dict(skills={'6010': dict(level=5, exp=0, wash={})}))
            give(db, self.p, 45674, 1)
            give(db, self.p, 45675, 1)
        for skill, book in ((6056, 45674), (6057, 45675)):
            self.contains(self.send(1882, ['number', 'byte'], [skill, 2]), 1873)
            with patch('native946_skill6.randbelow', side_effect=lambda stop: stop - 1):
                self.contains(self.action(1880, skill, book), 1872)

        hero_id = self.p.cid
        counter = packet(2157, ['number', 'number', ('array', 'number'), 'number'],
                         [hero_id, ENEMY_ID, [ENEMY_ID], 6057])
        death, revive = nums(2142, hero_id, 2), nums(2145, hero_id)
        for seed, retaliates, revives in ((1, True, False), (2, True, True),
                                          (3, False, False), (6, False, True)):
            with self.subTest(retaliates=retaliates, revives=revives):
                self.p.set_vitals(1, 1)
                self.contains(self.g.begin_battle(), 2171)
                fighters = solo_fighters(self.g)
                hero = fighters[hero_id]
                fighters[ENEMY_ID].update(hp=100000, hpmax=130000, attack=10000, initiative=9999)
                with patch('native946_book_combat.local_rng', return_value=Random(seed)):
                    replies = self.action(2178, 1)
                self.assertIn(death, replies)
                self.assertEqual(replies.count(counter), int(retaliates))
                self.assertEqual(replies.count(revive), int(revives))
                if retaliates:
                    self.assertIn(nums(2164, ENEMY_ID, -50000, 1, 0), replies)
                    self.assertLess(replies.index(death), replies.index(counter))
                if revives:
                    self.assertLess(replies.index(counter if retaliates else death), replies.index(revive))
                hp = hero['hpmax'] * 60 // 100 if revives else 0
                mp = 1 + hero['mpmax'] * 60 // 100 if revives else 1
                self.assertEqual((self.g.battle['hp'], self.g.battle['mp'], self.g.battle['enemy_hp']),
                                 (hp, mp, 50000 if retaliates else 100000))
                snapshot = self.p.snapshot()
                self.assertEqual((snapshot['hp'], snapshot['mp']), (hp, mp))
                next_packets = self.action(2184)
                if revives:
                    self.assertEqual(self.g.battle['round'], 2)
                    self.contains(next_packets, 2151)
                    self.g.finish_battle(False)
                else:
                    self.assertIsNone(self.g.battle)
                    self.contains(next_packets, 2146)

    def test_lingluo_vitals_and_attack_follow_the_equipped_wash_state(self):
        from native946_role_systems import give

        self.seed()
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET race=1 WHERE id=?', (self.p.cid,))
            save(db, self.p.cid, 'school', dict(school=2))
            save(db, self.p.cid, 'skill6', dict(skills={'6002': dict(level=7, exp=0, wash={})}))
            give(db, self.p, 45674, 1)
        before = self.p.snapshot()
        self.contains(self.send(1882, ['number', 'byte'], [6055, 2]), 1873)
        fresh = self.p.snapshot()
        self.assertEqual((fresh['hpmax'], fresh['attack']), (before['hpmax'] + 750, max(1, before['attack'] - 80)))
        with patch('native946_skill6.randbelow', side_effect=[60, 2250]):
            self.contains(self.action(1880, 6055, 45674), 1872)
        washed = self.p.snapshot()
        self.assertEqual((washed['hpmax'], washed['attack']), (before['hpmax'] + 3000, before['attack'] - 20))
        with self.p.transaction() as db:
            db.execute('UPDATE progression SET hp=? WHERE character_id=?', (washed['hpmax'], self.p.cid))
        self.contains(self.send(1882, ['number', 'byte'], [6055, 1]), 1873)
        self.assertEqual(self.p.snapshot()['hp'], before['hpmax'])
        with self.p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT hp FROM progression WHERE character_id=?', (self.p.cid,)).fetchone()[0],
                             before['hpmax'])

    def test_protocol_schemas_match_original_pto(self):
        import sys
        root = Path(__file__).parent
        sys.path.insert(0,str(root/'analysis/town-portals-20261125'))
        from client_archive import Archive
        from literal_schema import replay
        from build_world import plain

        registry = json.loads((root/'analysis/rare-guardian-sources-20261126/native-message-names.json').read_text('utf8'))
        archive = Archive(root/'client-946/bin_script.wdf')

        def fields(mid):
            rows = plain(replay(archive.read(registry[str(mid-2)]))[0])['arg_list']
            result = []
            for row in rows:
                if len(row)==2:
                    result.append(row[1])
                elif row[2]==0:
                    result.append(('array',row[1]))
                else:
                    result.append(('fixed_array',row[1],row[2]))
            return result

        source = root/'native946_skill6.py'
        checked = 0
        for node in ast.walk(ast.parse(source.read_text('utf8'))):
            if (isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=='packet'
                    and isinstance(node.args[0],ast.Constant)):
                mid = node.args[0].value
                self.assertEqual(ast.literal_eval(node.args[1]),fields(mid),mid)
                checked += 1
        self.assertEqual(checked,9)
        self.assertEqual(REQUESTS,set(ARGUMENTS))
        for mid,count in ARGUMENTS.items():
            expected = fields(mid)
            self.assertEqual(count,len(expected),mid)
            self.assertTrue(all(kind=='number' for kind in expected[:-1]),mid)
            self.assertIn(expected[-1] if expected else 'number',('number','byte'),mid)

    def test_native_fixture_keeps_original_database_and_connection(self):
        from native946_cultivation_acceptance import run

        original = self.login.gameplay
        before = original.progression.snapshot()
        run(self.login, dict(action='cultivation_fixture_start'))
        self.addCleanup(lambda: run(self.login, dict(action='cultivation_fixture_restore'))
                        if getattr(self.login, '_cultivation_fixture', None) else None)
        sandbox = self.login.gameplay
        self.assertNotEqual(sandbox.characters.database, original.characters.database)
        self.assertEqual(sandbox.source_port, original.source_port)
        run(self.login, dict(action='cultivation_fixture_next'))
        self.assertEqual(sandbox.progression.snapshot()['level'], 98)
        run(self.login, dict(action='cultivation_fixture_restore'))
        self.assertIs(self.login.gameplay, original)
        self.assertEqual(original.progression.snapshot(), before)
