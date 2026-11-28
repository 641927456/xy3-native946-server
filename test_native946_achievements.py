"""Verify the character-page protocol and atomic reward claims."""

import unittest
from hashlib import sha256
from pathlib import Path
import sys
from time import time
from unittest.mock import patch

from native946_achievements import (DATA, LEVELS, NEWBIE_ACHIEVEMENT, REWARDS, REQUEST_TYPES,
                                    TRANSFORMS, TRANSFORM_CARDS, TRANSFORM_CARD_SOURCES,
                                    TRANSFORM_REQUIREMENTS)
from native946_codec import SCHEMAS, packet
from native946_game_login import message_id
from native946_login import MessageReader
from native946_role_systems import save, state
from native946_school_daily import ACHIEVEMENT_ID as SCHOOL_ACHIEVEMENT
import test_native946_tasks


class NativeAchievementSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parent
        sys.path[:0] = [str(cls.root / 'analysis' / name)
                       for name in ('town-portals-20261125', 'cosmetics-20261126')]

    def test_archive_matches_reward_scope_and_response_field_order(self):
        from client_archive import Archive
        from literal_schema import replay

        script = Archive(self.root / 'client-946/bin_script.wdf')
        name, schema = replay(script.read('common/protocol/tbl/achieve_show_info.tbl'))
        self.assertEqual(SCHEMAS[name], [list(row) for row in schema.items()])
        configs = Archive(self.root / 'client-946/resource/configs.wdf')
        raw = configs.read('info/info_achieve_new.lua')
        self.assertEqual(DATA['source_chunk_sha256'], sha256(raw).hexdigest())
        rows = {aid: dict(row.items()) for aid, row in replay(raw)[0].items()}
        levels = {aid for aid, row in rows.items() if row['pos'] // 100 == 401}
        self.assertEqual(set(LEVELS), set(levels))
        self.assertEqual(DATA['newbie']['mini_desc'], '成功完成新手剧情')
        stars = {aid for aid,row in rows.items() if 2300101 <= aid <= 2301901 and row['pos']==80200}
        self.assertEqual(len(stars),19)
        transforms = {aid for aid, row in rows.items()
                      if row['pos'] == 40500 and row['mini_desc'].startswith('七十二变达到')}
        self.assertEqual(len(transforms), 9)
        self.assertEqual(set(TRANSFORMS), transforms)
        collections = {aid for aid, row in rows.items()
                       if row['pos'] == 40500 and row['mini_desc'].startswith('激活')}
        self.assertEqual(len(collections), 48)
        self.assertEqual(set(TRANSFORM_CARDS), collections)
        self.assertEqual(set(REWARDS), levels | {NEWBIE_ACHIEVEMENT, SCHOOL_ACHIEVEMENT}
                         | stars | transforms | collections | set(TRANSFORM_CARD_SOURCES))
        for aid, row in REWARDS.items():
            decoded = {key: value for key,value in row.items() if key not in ('title','naturals')}
            self.assertEqual(decoded, {key: rows[aid][key] for key in decoded})
        cards = {card_id: dict(row.items()) for card_id, row in
                 replay(configs.read('info/info_new72trans_card_info.lua'))[0].items()}
        from native946_transform import EXCHANGE_CARDS, EXCHANGE_RULES

        exchange_sources = {}
        for aid, row in rows.items():
            if aid in REWARDS or row['award_type'] != 17:
                continue
            owner, item, amount = row['award_data'].split('@')
            card = cards.get(int(item))
            if owner == '999' and amount == '1' and card and row['name'] in card['tips']:
                exchange_sources[item] = aid
        self.assertEqual(EXCHANGE_RULES['card_achievements'], exchange_sources)
        self.assertEqual(len(EXCHANGE_CARDS), 48)
        self.assertTrue(all(card['shape'] and card['kind'] for card in EXCHANGE_CARDS.values()))
        for row in TRANSFORM_CARD_SOURCES.values():
            owner, item, amount = row['award_data'].split('@')
            self.assertEqual((row['award_type'], owner, amount), (17, '999', '1'))
            self.assertIn(row['name'], cards[int(item)]['tips'])

    def test_stock_click_and_replies_reach_new_panel(self):
        from client_archive import Archive
        from native946_battle_ui import PrototypeReader
        from validate_lua import LuaRuntime, closure, function

        archive = Archive(self.root / 'client-946/bin_script.wdf')

        def callback(tag, *indices):
            offset, size = archive.rows[tag]
            with archive.path.open('rb') as file:
                file.seek(offset)
                raw = file.read(size)
            node = PrototypeReader(bytes(value ^ (raw[0] ^ 27) for value in raw)).prototype()
            for index in indices:
                node = node['children'][index]
            return node

        lua = LuaRuntime(encoding='gb18030', unpack_returned_tuples=True)
        calls = []
        modules = {
            'dlg_achievement_panel': lua.table(achieve_time_cache=lua.table()),
            'dlg_achievement_new_panel': lua.table(show=lambda *args: calls.append(('show', *args))),
            'dlg_mentorship_sub1': lua.table(),
            'info': lua.table(INFO_WEIBO_ACHIEVEMENT=lua.table()),
        }
        env = lua.table(HERO_D=lua.table(get=lambda _, name: 17),
                        gi_controlkey_status=lua.table(shift=0),
                        safe_dostring=lua.eval('function(s) return assert(loadstring(s))() end'))
        env['import'] = modules.__getitem__
        env.for_caller = lua.table(s_achieve_pre_look=lambda *args: calls.append((3484, *args)),
                                  s_achieve_new_look=lambda *args: calls.append((3483, *args)),
                                  s_achieve_new_get_reward=lambda *args: calls.append((3482, *args)))
        function(lua, callback(0x84C061E4, 1, 19), env)()
        self.assertEqual(calls.pop(), (3484, 17, 0, 2))
        function(lua, callback(0xB295BF90, 378), env)(2, 17, 0, 2)
        self.assertEqual(calls.pop(), (3483, 17))
        function(lua, callback(0xB295BF90, 377), env)(
            lua.table(owner_id=17), 0, '{}', '{[1110301]=1}')
        name, parent, owner, attention, done, pending = calls.pop()
        self.assertEqual((name, parent, owner.owner_id, attention), ('show', None, 17, 0))
        self.assertEqual(list(done.items()), [])
        self.assertEqual(list(pending.items()), [(1110301, 1)])

        aid, unawarded_state, awarded_state = 2449802, 1, 2
        function(lua, callback(0xB295BF90, 377), env)(
            lua.table(owner_id=17), 0, '{}', '{[2449801]=1,[2449802]=1}')
        _, _, owner, _, _, pending = calls.pop()
        panel = lua.table(owner_id=owner.owner_id, is_valid=lambda _: True,
                          done_map=lua.table(), unaward_map=lua.table(),
                          refresh_tree_node_red_point=lambda _: None)
        panel.unaward_map[aid] = bool(pending[aid])
        modules['dlg_achievement_new_panel'].panel = panel
        row = lua.table(id=aid, state=unawarded_state)
        on_click = closure(lua, callback(0x95CCCE90, 6, 12, 0), env, [panel, row, unawarded_state])
        on_click()
        self.assertEqual(calls.pop(), (3482, aid))
        panel.get_award = closure(lua, callback(0x95CCCE90, 6, 18), env, [4, awarded_state])
        function(lua, callback(0xB295BF90, 172), env)(aid)
        self.assertTrue(panel.done_map[aid])
        self.assertFalse(panel.unaward_map[aid])


class AchievementTests(unittest.TestCase):
    def setUp(self):
        fixture = test_native946_tasks.TaskJournalTests('test_native_query_event_returns_only_server_owned_story_state')
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.p, self.login = fixture.p, fixture.login

    def send(self, mid, *values):
        return self.login.receive(packet(mid, REQUEST_TYPES.get(mid, ['number'] * len(values)), values))

    def level(self, level, *, rebirth=0, ascension=0, sanctification=0):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET level=? WHERE id=?', (level, self.p.cid))
            db.execute('UPDATE cultivation_state SET rebirth=?,ascension=?,sanctification=? WHERE character_id=?',
                       (rebirth, ascension, sanctification, self.p.cid))

    def panel(self):
        reply, highlight = self.send(3483, self.p.cid)
        r = self.reader(reply, 3479)
        name = r.string().decode('gb18030')
        fans, icon, evaluate, score, owner, rank, attention = (r.integer() for _ in range(7))
        self.assertEqual((name, owner, icon), ('剧情测试', self.p.cid, 702))
        self.assertEqual((fans, evaluate, rank, attention), (0, 0, 0, 0))
        done, pending = (r.string().decode('gb18030') for _ in range(2))
        r.finish()
        return score, done, pending, self.reader(highlight, 7).integer()

    def reader(self, reply, mid):
        prefix = message_id(mid)
        self.assertTrue(reply.startswith(prefix), (mid, reply[:8]))
        return MessageReader(reply[len(prefix):])

    def confirm_token(self, dialog):
        r = self.reader(dialog, 1020)
        for _ in range(4):
            self.assertTrue(r.string())
        token = r.integer()
        r.finish()
        return token

    def test_open_negotiates_version_and_reads_eligible_rewards(self):
        self.assertEqual(self.send(3484, self.p.cid, 0, 2),
                         packet(3480, ['number'] * 4, [2, self.p.cid, 0, 2]))
        self.assertEqual(self.panel(), (0, '{}', '{}', 0))
        self.level(30)
        self.assertEqual(self.panel(), (1, '{}', '{[1110301]=1}', 1))
        self.assertEqual(self.send(3481, 1110301),
                         packet(3478, ['number', 'number', 'string'], [1110301, -1, '']))

    def test_first_skill_grant_requires_confirmation_and_cannot_repeat(self):
        self.level(30)
        with self.p.transaction() as db:
            db.execute('DELETE FROM learned_skills WHERE character_id=? AND skill_id=6107', (self.p.cid,))
        before = self.p.snapshot()['skills']
        token = self.confirm_token(self.send(3482, 1110301))
        self.assertEqual(self.p.snapshot()['skills'], before)
        self.reader(self.send(1031, 1, token + 1), 98)
        self.assertIsNone(self.send(1031, 2, token))
        self.assertEqual(self.panel(), (1, '{}', '{[1110301]=1}', 1))
        token = self.confirm_token(self.send(3482, 1110301))
        # A fresh request cannot carry an arbitrary achievement ID in its answer.
        claim = self.send(1031, 1, token)
        self.assertEqual(claim[0], packet(6, ['number'], [1110301]))
        after = self.p.snapshot()['skills']
        self.assertEqual(after[6100], before[6100] + 200)
        self.assertEqual(after[6107], 200)
        self.assertEqual(self.panel(), (1, '{[1110301]=1}', '{}', 0))
        self.reader(self.send(1031, 1, token), 98)
        self.assertEqual(self.send(3482, 1110301)[0], claim[0])
        self.assertEqual(self.p.snapshot()['skills'], after)
        from native946_progression import Progression

        reopened = Progression(self.p.database, self.p.owner, self.p.cid)
        with reopened.transaction(write=False) as db:
            self.assertEqual(state(db, self.p.cid, 'achievements')['claimed'], [1110301])

    def test_claim_enforces_level_stage_and_uses_table_amounts(self):
        self.level(140)
        for aid in (1110308, 1110314, 1110101):
            self.reader(self.send(3482, aid), 98)
        self.level(140, rebirth=2, ascension=1)
        old = self.p.snapshot()
        self.reader(self.send(3482, 1110314)[0], 6)
        self.assertEqual(self.p.snapshot()['experience'] - old['experience'], 500000)
        self.reader(self.send(3482, 1110313)[0], 6)
        self.assertEqual(sum(i['amount'] for i in self.p.snapshot()['items'] if i['type'] == 6030), 5)

    def test_seventy_and_hundred_level_spell_rewards(self):
        for aid, level, skills, amount in (
            (1110302, 70, (6102, 6109), 600),
            (1110303, 100, (6103, 6110), 500),
        ):
            self.level(level - 1)
            self.reader(self.send(3482, aid), 98)
            self.level(level)
            self.assertIn(f'[{aid}]=1', self.panel()[2])
            token = self.confirm_token(self.send(3482, aid))
            self.reader(self.send(1031, 1, token)[0], 6)
            self.assertEqual([self.p.snapshot()['skills'][skill] for skill in skills], [amount, amount])
            self.assertIn(f'[{aid}]=1', self.panel()[1])
            self.assertNotIn(f'[{aid}]=1', self.panel()[2])

    def test_saved_transform_level_unlocks_only_reached_milestones(self):
        with self.p.transaction() as db:
            db.executemany('INSERT INTO native_transform_levels VALUES(?,?,?,0)',
                           [(self.p.cid, 1, 21), (self.p.cid, 2, 10)])
        self.assertEqual(self.panel(), (4, '{}', '{[2449801]=1,[2449802]=1}', 1))
        self.reader(self.send(3482, 2449803), 98)
        for aid, card_type in ((2449801, 47246), (2449802, 47263)):
            ack = packet(6, ['number'], [aid])
            self.assertEqual(self.send(3482, aid)[0], ack)
            self.assertEqual(self.send(3482, aid)[0], ack)
            self.assertEqual(sum(item['amount'] for item in self.p.snapshot()['items']
                                 if item['type'] == card_type), 1)
        self.assertEqual(self.panel(), (4, '{[2449801]=1,[2449802]=1}', '{}', 0))

    def test_transform_study_announces_new_character_milestones_once(self):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET gold=1000000 WHERE id=?', (self.p.cid,))
            db.execute('INSERT INTO native_transform_levels VALUES(?,?,?,0)', (self.p.cid, 3, 6))
        replies = self.send(3470, 3, 2)
        for aid in (2449801, 2449802):
            self.assertIn(packet(5, ['number'], [aid]), replies)
        self.assertIn(packet(7, ['number'], [1]), replies)
        self.assertEqual(self.panel(), (4, '{}', '{[2449801]=1,[2449802]=1}', 1))
        self.assertNotIn(packet(5, ['number'], [2449801]), self.send(3470, 1, 2))
        self.assertEqual(self.panel(), (4, '{}', '{[2449801]=1,[2449802]=1}', 1))

    def test_all_nine_transform_cards_can_be_claimed_at_the_native_levels(self):
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET gold=3000000 WHERE id=?', (self.p.cid,))
            db.execute('INSERT INTO native_transform_levels VALUES(?,?,?,0)', (self.p.cid, 1, 0))
        expected = {}
        for aid, required in TRANSFORM_REQUIREMENTS.items():
            with self.subTest(achievement=aid, level=required):
                with self.p.transaction() as db:
                    db.execute('UPDATE native_transform_levels SET level=? WHERE character_id=? AND kind=1',
                               (required - 1, self.p.cid))
                self.reader(self.send(3482, aid), 98)
                self.assertIn(packet(5, ['number'], [aid]), self.send(3470, 1, 1))
                self.assertIn(f'[{aid}]=1', self.panel()[2])
                self.assertEqual(self.send(3482, aid)[0], packet(6, ['number'], [aid]))
                self.reader(self.send(3482, aid)[0], 6)
                _, card_type, amount = map(int, TRANSFORMS[aid]['award_data'].split('@'))
                expected[card_type] = amount
        items = self.p.snapshot()['items']
        self.assertEqual({card: sum(i['amount'] for i in items if i['type'] == card) for card in expected},
                         expected)
        self.assertEqual(self.panel()[::2], (18, '{}'))
        self.reader(self.send(3470, 1, 1), 98)

    def test_transform_collection_counts_learned_cards_once_and_grants_items(self):
        from native946_inventory_features import DATA as inventory, give

        flying = [int(card) for card, row in inventory['transform_cards'].items()
                  if row['kind'] == 1 and card != '47246']
        with self.p.transaction() as db:
            give(db, self.p, 47246, 2)
        butterfly, duplicate = (i['id'] for i in self.p.snapshot()['items'] if i['type'] == 47246)
        self.reader(self.send(3482, 2500501), 98)
        self.assertIn(packet(5, ['number'], [2500501]), self.send(807, self.p.cid, butterfly))
        self.reader(self.send(807, self.p.cid, duplicate), 98)
        self.reader(self.send(3482, 2500601), 98)
        self.assertIn('[2500501]=1', self.panel()[2])
        self.reader(self.send(3482, 2500501)[0], 6)
        with self.p.transaction() as db:
            db.executemany('INSERT INTO native_transform_cards VALUES(?,?)',
                           ((self.p.cid, card) for card in flying[:13]))
            give(db, self.p, flying[13])
            give(db, self.p, 47100)
            expired = db.execute('SELECT id FROM inventory WHERE character_id=? AND type=47100',
                                 (self.p.cid,)).fetchone()[0]
            db.execute('INSERT INTO cosmetic_expiry VALUES(?,?)', (expired, 1))
        last = next(i['id'] for i in self.p.snapshot()['items'] if i['type'] == flying[13])
        self.assertIn(packet(5, ['number'], [2500504]), self.send(807, self.p.cid, last))
        for aid in (2500502, 2500503, 2500504):
            self.reader(self.send(3482, aid)[0], 6)
        self.reader(self.send(3482, 2500505), 98)
        items = self.p.snapshot()['items']
        for card_type, expected in ((6029, 2), (47100, 6), (47246, 1)):
            self.assertEqual(sum(i['amount'] for i in items if i['type'] == card_type and i['id'] != expired),
                             expected)
        with self.p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT amount FROM inventory WHERE id=?', (expired,)).fetchone()[0], 1)

    def test_transform_collection_uses_the_original_experience_reward(self):
        from native946_inventory_features import DATA as inventory

        demon = [int(card) for card, row in inventory['transform_cards'].items() if row['kind'] == 7]
        with self.p.transaction() as db:
            db.executemany('INSERT INTO native_transform_cards VALUES(?,?)',
                           ((self.p.cid, card) for card in demon[:20]))
        self.assertIn('[2501105]=1', self.panel()[2])
        before = self.p.snapshot()['experience']
        self.reader(self.send(3482, 2501105)[0], 6)
        self.reader(self.send(3482, 2501106), 98)
        self.assertEqual(self.p.snapshot()['experience'] - before, 200000)

    def test_card_source_milestones_use_native_progress_and_pay_once(self):
        cid = self.p.cid
        summon = self.login.gameplay.summons.claim_starter()
        aids = (1240504, 2500106, 2500403, 2501501, 2502805, 2503506, 3603002)
        with self.p.transaction() as db:
            db.execute('UPDATE summons SET amity=49999 WHERE id=?', (summon,))
            db.execute('INSERT INTO native_hero_extra_attributes VALUES(?,149,0,0,0)', (cid,))
            save(db, cid, 'school', {'school': 17})
            save(db, cid, 'talent', {'levels': {'1': 10, '2': 10, '3': 10, '5': 10, '6': 9}})
            save(db, cid, 'lineup', {'levels': {'1': 4, '9': 3}})
            save(db, cid, 'official', {'kind': 1000, 'level': 10})
            db.execute('INSERT INTO native_coc_buildings(character_id,kind,position,level) VALUES(?,1,1,24)', (cid,))
            db.execute('INSERT INTO native_workshops(character_id,workshop_id,rank) VALUES(?,1,8)', (cid,))
        for aid in aids:
            self.reader(self.send(3482, aid), 98)
        self.assertEqual(self.panel(), (0, '{}', '{}', 0))
        with self.p.transaction() as db:
            db.execute('UPDATE summons SET amity=50000 WHERE id=?', (summon,))
            db.execute('UPDATE native_hero_extra_attributes SET strength=1 WHERE character_id=?', (cid,))
            save(db, cid, 'talent', {'levels': {str(i): 10 for i in (1, 2, 3, 5, 6)}})
            save(db, cid, 'lineup', {'levels': {'1': 4, '9': 4}})
            save(db, cid, 'official', {'kind': 1000, 'level': 11})
            db.execute('UPDATE native_coc_buildings SET level=25 WHERE character_id=? AND kind=1', (cid,))
            db.execute('UPDATE native_workshops SET rank=9 WHERE character_id=? AND workshop_id=1', (cid,))
        pending = self.panel()[2]
        for aid in aids:
            self.assertIn(f'[{aid}]=1', pending)
            self.assertEqual(self.send(3482, aid)[0], packet(6, ['number'], [aid]))
            self.reader(self.send(3482, aid)[0], 6)
        items = self.p.snapshot()['items']
        for card in (47287, 47366, 47331, 47319, 47305, 47352, 47337):
            self.assertEqual(sum(i['amount'] for i in items if i['type'] == card), 1)

    def test_task_card_sources_count_finished_runs_across_days(self):
        cid = self.p.cid
        aids = (3000004, 3001004, 3001403)
        with self.p.transaction() as db:
            fixtures = [('ghost', 0, 1, 0)] * 4999 + [('school', 0, 1, 0)] * 4999
            fixtures += [('sanjie', 10, 5, 4)] * 999 + [('sanjie', 10, 1, 0)]
            threshold_fixtures = [('ghost', 0, 1, 0), ('school', 0, 1, 0), ('sanjie', 10, 5, 4)]
            rows = list(enumerate(fixtures + threshold_fixtures, 1))
            db.executemany(
                'INSERT INTO native_npc_quests(id,token,kind,branch,leader_id,created,expires,'
                'scene,x,y,npc,name,shape,dynamic) VALUES(?,?,?,?,?,?,0,2001,0,0,0,?,0,0)',
                ((i, f'card-source:{i}', kind, branch, cid, i * 86400, kind)
                 for i, (kind, branch, _, _) in rows))
            db.executemany('INSERT INTO native_npc_quest_members VALUES(?,?,?,?)',
                           ((i, cid, ring, 'completed' if i <= len(fixtures) else 'active')
                            for i, (_, _, ring, _) in rows))
            db.executemany('INSERT INTO native_npc_quest_rewards VALUES(?,?,?,0,0,0,?,?,?)',
                           ((i, cid, f'battle:{i}', points, '{}', 'fixture')
                            for i, (_, _, _, points) in rows if i <= len(fixtures)))
        for aid in aids:
            self.reader(self.send(3482, aid), 98)
        with self.p.transaction() as db:
            for i, (_, _, _, points) in rows[-len(aids):]:
                db.execute('UPDATE native_npc_quest_members SET state=? WHERE task_id=? AND character_id=?',
                           ('completed', i, cid))
                db.execute('INSERT INTO native_npc_quest_rewards VALUES(?,?,?,0,0,0,?,?,?)',
                           (i, cid, f'battle:{i}', points, '{}', 'fixture'))
        for aid in aids:
            self.assertIn(f'[{aid}]=1', self.panel()[2])
            self.reader(self.send(3482, aid)[0], 6)
        self.assertEqual({i['type'] for i in self.p.snapshot()['items']} & {47260, 47272, 47358},
                         {47260, 47272, 47358})

    def test_existing_gameplay_card_sources_use_only_character_completion_evidence(self):
        from native946_afei_expansion import EVENTS
        from native946_fashion_refinement import ITEMS, role_name
        from native946_role_city_war import put, recruit
        from native946_role_systems import wire

        cid = self.p.cid
        game = self.login.gameplay
        aids = {2502706: 47294, 2800004: 47317, 3001304: 47265, 3002404: 47372,
                3002604: 47293, 3002702: 47286, 3107003: 47318, 3700002: 47445}
        ordinary = next(i for i, event in enumerate(EVENTS) if 'star_slot' not in event)
        natural = next(i for i, event in enumerate(EVENTS) if event.get('star_slot') == 2)
        with self.p.transaction() as db:
            others = [db.execute(
                'INSERT INTO characters(owner,name,role_id,race,sex,map_id,x,y,created_at) '
                'SELECT owner,?,role_id,race,sex,map_id,x,y,created_at FROM characters WHERE id=?',
                (f'殊勋好友{i}', cid)).lastrowid for i in range(51)]
            db.executemany('INSERT INTO native_contacts(character_id,target_id,group_id) VALUES(?,?,?)',
                           ((cid, other, 1 if i < 49 else (2, 32)[i - 49]) for i, other in enumerate(others)))
            for _ in range(29):
                recruit(db, cid, 1)
            hired = recruit(db, cid, 1)
            put(db, cid, dict(hired, HomeOwner=others[0], HireEnd=2_000_000_000))
            db.executemany('INSERT INTO native_encounter_rewards VALUES(?,?,?)',
                           [(f'star:2027:{i}', cid, '{"victory":true}') for i in range(499)]
                           + [(f'afei-event:{ordinary}:2001:1', cid, '{"victory":true}'),
                              ('star-sigil:1', cid, '{"victory":true}'),
                              ('star:2027:0', others[0], '{"victory":true}')])
            db.executemany("INSERT INTO native_chain_runs(id,character_id,seed,week,state,ring,level,task,"
                           "expires,created,changed,rule_version) VALUES(?,?,'seed','2026-01-01',?,300,160,"
                           "'{}',0,0,0,'fixture')",
                           [(i, cid, 'completed' if i <= 100 else 'cancelled') for i in range(1, 102)])
            db.executemany("INSERT INTO native_chain_rewards VALUES(?,300,?,?,'{}',0)",
                           [(i, cid, f'chain:{i}:300') for i in (*range(1, 100), 101)])
            db.executemany("INSERT INTO native_role_system_events VALUES(?,'treasure_dig',?,0)",
                           ((cid, str(10000 + i)) for i in range(999)))
            db.execute("INSERT INTO native_role_system_events VALUES(?,'treasure_dig','1',0)", (others[0],))
            save(db, cid, 'official', dict(kind=1000, task_completed=999, task_streak=99,
                                          task_best_streak=99, task_completed_day='2026-11-28',
                                          task={'kills': 2, 'need': 3, 'post': 0}))
            fashions = [db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,1)',
                                   (cid, int(next(kind for kind, item in ITEMS.items()
                                                 if item['slot'] == part and item['role'] == role_name(game.character))),
                                    page, slot)).lastrowid
                        for part, page, slot in (('头冠', 1, 20), ('服装', 1, 21), ('肩饰', 3, 22))]
            db.executemany('INSERT INTO native_fashion_strength VALUES(?,?,10)',
                           [(iid, cid) for iid in fashions])
            from native946_inventory_features import give
            from native946_ordinary_treasure import ITEM
            give(db, self.p, ITEM)
            treasure = db.execute('SELECT id FROM inventory WHERE character_id=? AND type=?', (cid, ITEM)).fetchone()[0]
        for aid in aids:
            self.reader(self.send(3482, aid), 98)
        self.reader(self.login.receive(wire(670, 'local_patrol')), 98)
        from native946_ordinary_treasure import destination
        scene, x, y = destination(treasure)
        game.character.update(map_id=scene, x=x + 999, y=y)
        self.send(807, cid, treasure)
        with self.p.transaction() as db:
            self.assertFalse(db.execute("SELECT 1 FROM native_role_system_events WHERE source='treasure_dig' "
                                        "AND character_id=? AND event_id=?", (cid, str(treasure))).fetchone())
            recruit(db, cid, 1)
            db.execute("INSERT INTO native_encounter_rewards VALUES(?,?,'{}')",
                       (f'afei-event:{natural}:2001:1', cid))
            db.execute("INSERT INTO native_chain_rewards VALUES(100,300,?,'chain:100:300','{}',0)", (cid,))
            db.execute('UPDATE inventory SET page=1 WHERE id=?', (fashions[-1],))
            db.execute('UPDATE native_contacts SET group_id=3 WHERE character_id=? AND target_id=?', (cid, others[49]))
            officer = state(db, cid, 'official')
            officer['task']['kills'] = 3
            save(db, cid, 'official', officer)
        game.character.update(map_id=scene, x=x, y=y)
        with patch('native946_role_society.day', return_value='2026-11-29'):
            self.login.receive(wire(670, 'local_patrol'))
        self.send(807, cid, treasure)
        self.send(807, cid, treasure)
        pending = self.panel()[2]
        for aid in aids:
            self.assertIn(f'[{aid}]=1', pending)
            expected_ack = packet(6, ['number'], [aid])
            self.assertEqual(self.send(3482, aid)[0], expected_ack)
            self.assertEqual(self.send(3482, aid)[0], expected_ack)
        items = self.p.snapshot()['items']
        for card in aids.values():
            self.assertEqual(sum(i['amount'] for i in items if i['type'] == card), 1)
        with self.p.transaction(write=False) as db:
            self.assertEqual(state(db, cid, 'official')['task_completed'], 1000)
            self.assertEqual(state(db, cid, 'official')['task_best_streak'], 100)
            self.assertEqual(db.execute("SELECT count(*) FROM native_role_system_events "
                                        "WHERE character_id=? AND source='treasure_dig'", (cid,)).fetchone()[0], 1000)

    def test_officer_streak_counts_local_days_and_preserves_earned_best(self):
        from native946_role_society import record_patrol_completion

        officer = {}
        for stamp in ('2026-01-30', '2026-01-31', '2026-02-01', '2026-02-01', '2026-02-04'):
            record_patrol_completion(officer, stamp)
        self.assertEqual(officer, {'task_completed': 5, 'task_completed_day': '2026-02-04',
                                   'task_streak': 1, 'task_best_streak': 3})

    def test_transform_replacement_and_expiry_refresh_the_native_appearance(self):
        from native946_inventory_features import give, tick

        cid = self.p.cid
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET gold=3000 WHERE id=?', (cid,))
            db.execute('INSERT INTO native_transform_levels VALUES(?,?,?,0)', (cid, 1, 8))
            db.executemany('INSERT INTO native_transform_cards VALUES(?,?)', [(cid, 47246), (cid, 47247)])
            give(db, self.p, 47396)
            locked = db.execute('SELECT id FROM inventory WHERE character_id=? AND type=47396', (cid,)).fetchone()[0]
            db.execute("INSERT INTO native_object_locks VALUES(?, 'item', ?, 1, 0)", (cid, locked))
        self.reader(self.send(3467, 1, 2), 98)
        pool = self.reader(self.send(3467, 1, 1), 3462)
        self.assertEqual((pool.integer(), pool.integer()), (1, 1))
        self.assertIn(b'[47246]=2', pool.string())
        self.assertIn(packet(3461, ['number', 'string'], [1, '{[1]=47246}']),
                      self.send(3468, 1, 1, 47246))
        self.reader(self.send(3468, 1, 1, 47247), 98)
        with self.p.transaction() as db:
            give(db, self.p, 47396)
        self.assertIn(packet(3461, ['number', 'string'], [1, '{[1]=47247}']),
                      self.send(3468, 1, 1, 47247))
        self.send(3468, 1, 1, 47247)
        self.assertEqual([i['id'] for i in self.p.snapshot()['items'] if i['type'] == 47396], [locked])

        game = self.login.gameplay
        now = int(time())
        with patch('native946_transform.time', return_value=now):
            packets = self.send(3464, 1, 1)
        self.assertIn(packet(1621, ['number'] * 3, [cid, 1, 2004]), packets)
        fighter = self.reader(game.fighter(cid, 702, '剧情测试', 1, 1), 2147)
        self.assertEqual([fighter.integer() for _ in range(3)], [cid, 1, 2004])
        with self.p.transaction(write=False) as db:
            self.assertEqual(tuple(db.execute('SELECT shape,expires FROM native_transform_state '
                                              'WHERE character_id=?', (cid,)).fetchone()), (2004, now + 3600))
        with patch('native946_inventory_features.time', return_value=now + 3600):
            self.assertIn(packet(1621, ['number'] * 3, [cid, 1, 702]), tick(game))

    def open_transform_npc(self):
        from native946_transform import EXCHANGE_NPC
        from native946_world import world

        scene, nid = EXCHANGE_NPC
        npc = world().npc(scene, nid)
        self.login.gameplay.character.update(map_id=scene, x=npc['x'] // 20, y=npc['y'] // 20)
        return self.send(1034, nid)

    def transform_exchange_detail(self, card):
        from native946_achievements import TRANSFORM_KINDS
        from native946_transform import EXCHANGE_CARDS

        menu = self.select_transform_option(self.open_transform_npc(), '本机变身卡兑换')
        row = EXCHANGE_CARDS[card]
        menu = self.select_transform_option(menu, TRANSFORM_KINDS[row['kind'] - 1])
        return self.select_transform_option(menu, row['card_name'] + '（')

    def select_transform_option(self, reply, label):
        from test_native946_npc_services import menu

        if not isinstance(reply, bytes):
            reply = next(p for p in reply if p.startswith(message_id(1025)))
        _, options, nid, _ = menu(reply)
        index = next(i for i, option in enumerate(options, 1) if option.startswith(label))
        return self.login.receive(packet(1032, ['byte', 'number'], [index, nid]))

    def test_all_local_transform_cards_redeem_and_use_native_collection_once(self):
        from native946_transform import EXCHANGE_CARDS, EXCHANGE_NPC, EXCHANGE_STATE, exchange_price

        cid = self.p.cid
        total = sum(exchange_price(card) for card in EXCHANGE_CARDS)
        starting_cash = total + 8000
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET gold=? WHERE id=?', (starting_cash, cid))
            db.execute('INSERT INTO native_transform_levels VALUES(?,1,7,0)', (cid,))
        first = next(iter(EXCHANGE_CARDS))
        detail = self.transform_exchange_detail(first)
        failure = self.select_transform_option(detail, '确认兑换')
        self.reader(failure, 98)
        self.assertIn('8级'.encode('gb18030'), failure)
        self.assertEqual(self.p.snapshot()['gold'], starting_cash)
        self.send(3470, 1, 1)
        for card, row in EXCHANGE_CARDS.items():
            with self.subTest(card=card):
                detail = self.transform_exchange_detail(card)
                self.assertIn(f'{exchange_price(card):,}'.encode(), detail)
                reply = self.select_transform_option(detail, '确认兑换')
                self.assertIn(packet(1183, ['string'], ['dlg_npc_chat']), reply)
                self.send_replayed_transform_confirmation(EXCHANGE_NPC[1])
                items = [i for i in self.p.snapshot()['items'] if i['type'] == card]
                self.assertEqual(sum(i['amount'] for i in items), 1)
                self.send(807, 0, items[0]['id'])
                with self.p.transaction(write=False) as db:
                    self.assertTrue(db.execute('SELECT 1 FROM native_transform_cards WHERE character_id=? AND card_type=?',
                                               (cid, card)).fetchone())
        self.assertEqual(self.p.snapshot()['gold'], 0)
        with self.p.transaction(write=False) as db:
            self.assertEqual(set(state(db, cid, EXCHANGE_STATE)['redeemed']), set(EXCHANGE_CARDS))
            self.assertFalse(state(db, cid, 'achievements'))
        first_in_unlocked_category = next(card for card,row in EXCHANGE_CARDS.items() if row['kind'] == 1)
        kind = EXCHANGE_CARDS[first_in_unlocked_category]['kind']
        self.send(3468, kind, 1, first_in_unlocked_category)
        self.assertIn('变化所需现金不足'.encode('gb18030'), self.send(3464, kind, 1))
        charge = EXCHANGE_CARDS[first_in_unlocked_category]['trans_money']
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET gold=? WHERE id=?', (charge, cid))
        self.send(3464, kind, 1)
        with self.p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT shape FROM native_transform_state WHERE character_id=?', (cid,)).fetchone()[0],
                             EXCHANGE_CARDS[first_in_unlocked_category]['shape'])

    def send_replayed_transform_confirmation(self, nid):
        reply = self.login.receive(packet(1032, ['byte', 'number'], [1, nid]))
        if reply is not None:
            self.reader(reply, 98)

    def test_local_transform_checkout_rolls_back_and_rechecks_current_dialog(self):
        from native946_mall_bags import pages
        from native946_transform import EXCHANGE_CARDS, EXCHANGE_STATE, exchange_price
        from test_native946_npc_services import menu

        cid = self.p.cid
        card = next(iter(EXCHANGE_CARDS))
        price = exchange_price(card)
        with self.p.transaction() as db:
            db.execute('INSERT INTO native_transform_levels VALUES(?,8,8,0)', (cid,))
            db.execute('UPDATE characters SET gold=? WHERE id=?', (price - 1, cid))
            for page in pages(db, cid):
                for slot in range(1, 25):
                    db.execute('INSERT OR IGNORE INTO inventory(character_id,type,page,slot,amount) '
                               'VALUES(?,4000,?,?,1)', (cid, page, slot))
        detail = self.transform_exchange_detail(card)
        self.assertIn('可用现金不足'.encode('gb18030'), self.select_transform_option(detail, '确认兑换'))
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET gold=? WHERE id=?', (price, cid))
        self.assertIn('物品存储空间不足'.encode('gb18030'), self.select_transform_option(detail, '确认兑换'))
        self.assertEqual(self.p.snapshot()['gold'], price)
        with self.p.transaction() as db:
            self.assertFalse(state(db, cid, EXCHANGE_STATE))
            db.execute('DELETE FROM inventory WHERE id=(SELECT max(id) FROM inventory WHERE character_id=?)', (cid,))
        game = self.login.gameplay
        game.character['x'] += 32
        self.assertIn('请走近'.encode('gb18030'), self.select_transform_option(detail, '确认兑换'))
        self.assertEqual(self.p.snapshot()['gold'], price)
        detail = self.transform_exchange_detail(card)
        self.select_transform_option(detail, '确认兑换')
        with self.p.transaction() as db:
            db.execute('DELETE FROM inventory WHERE type=? AND character_id=?', (card, cid))
        detail = self.transform_exchange_detail(card)
        self.assertIn('已兑换'.encode('gb18030'), detail)
        self.assertNotIn('确认兑换', menu(detail)[1])
        self.assertEqual(self.p.snapshot()['gold'], 0)

    def test_classic_makeup_remover_purchase_and_single_bottle_replacements(self):
        from native946_mall_bags import pages
        from native946_transform import EXCHANGE_NPC, EXCHANGE_RULES, MAKEUP_REMOVER

        cid = self.p.cid
        price = EXCHANGE_RULES['makeup_remover_cash']
        cards = (47246, 47247, 47248)
        with self.p.transaction() as db:
            db.execute('INSERT INTO native_transform_levels VALUES(?,1,16,0)', (cid,))
            db.executemany('INSERT INTO native_transform_cards VALUES(?,?)', ((cid, card) for card in cards))
            db.execute('UPDATE characters SET gold=? WHERE id=?', (price - 1, cid))
            db.executemany('INSERT OR IGNORE INTO inventory(character_id,type,page,slot,amount) VALUES(?,4000,?,?,1)',
                           ((cid, page, slot) for page in pages(db, cid) for slot in range(1, 25)))

        def bottles():
            return sum(item['amount'] for item in self.p.snapshot()['items'] if item['type'] == MAKEUP_REMOVER)

        def apply(slot, card):
            reply = self.send(3468, 1, slot, card)
            self.assertTrue(any(p.startswith(message_id(3461)) for p in reply))

        apply(1, cards[0])
        self.reader(self.send(3468, 1, 1, cards[1]), 98)
        self.assertEqual(bottles(), 0)

        detail = self.select_transform_option(self.open_transform_npc(), '兑换卸妆水')
        self.assertIn(f'{price:,}'.encode(), detail)
        reply = self.select_transform_option(detail, '确认兑换一瓶')
        self.assertIn('可用现金不足'.encode('gb18030'), reply)
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET gold=? WHERE id=?', (price * 2, cid))
        reply = self.select_transform_option(detail, '确认兑换一瓶')
        self.assertIn('物品存储空间不足'.encode('gb18030'), reply)
        self.assertEqual((bottles(), self.p.snapshot()['gold']), (0, price * 2))
        with self.p.transaction() as db:
            db.execute('DELETE FROM inventory WHERE id IN (SELECT id FROM inventory WHERE character_id=? '
                       'ORDER BY id DESC LIMIT 2)', (cid,))
        for expected in (1, 2):
            detail = self.select_transform_option(self.open_transform_npc(), '兑换卸妆水')
            reply = self.select_transform_option(detail, '确认兑换一瓶')
            self.assertIn(packet(1183, ['string'], ['dlg_npc_chat']), reply)
            self.send_replayed_transform_confirmation(EXCHANGE_NPC[1])
            self.assertEqual((bottles(), self.p.snapshot()['gold']), (expected, price * (2 - expected)))

        apply(1, cards[0])
        apply(2, cards[1])
        self.reader(self.send(3468, 1, 1, cards[1]), 98)
        self.assertEqual(bottles(), 2)
        apply(1, cards[2])
        self.assertEqual(bottles(), 1)
        apply(1, cards[2])
        self.assertEqual(bottles(), 1)
        apply(1, cards[0])
        self.assertEqual(bottles(), 0)
        self.reader(self.send(3468, 1, 1, cards[2]), 98)
        with self.p.transaction(write=False) as db:
            slots = dict(db.execute('SELECT slot,card_type FROM native_transform_slots WHERE character_id=? AND kind=1', (cid,)))
            self.assertEqual(slots, {1: cards[0], 2: cards[1]})

    def test_full_bag_preserves_pending_item_reward(self):
        self.level(120, rebirth=1)
        from native946_mall_bags import pages

        with self.p.transaction() as db:
            db.execute('INSERT INTO native_transform_levels VALUES(?,?,?,0)', (self.p.cid, 1, 8))
            for page in pages(db, self.p.cid):
                for slot in range(1, 25):
                    db.execute('INSERT OR IGNORE INTO inventory(character_id,type,page,slot,amount) VALUES(?,4000,?,?,1)',
                               (self.p.cid, page, slot))
        for aid in (1110308, 2449801):
            self.reader(self.send(3482, aid), 98)
            self.assertIn(f'[{aid}]=1', self.panel()[2])
        with self.p.transaction() as db:
            db.execute('DELETE FROM inventory WHERE id IN (SELECT id FROM inventory '
                       'WHERE character_id=? ORDER BY id DESC LIMIT 2)', (self.p.cid,))
        self.reader(self.send(3482, 1110308)[0], 6)
        self.reader(self.send(3482, 2449801)[0], 6)
        self.assertEqual(sum(i['amount'] for i in self.p.snapshot()['items'] if i['type'] == 6030), 5)
        self.assertEqual(sum(i['amount'] for i in self.p.snapshot()['items'] if i['type'] == 47246), 1)
