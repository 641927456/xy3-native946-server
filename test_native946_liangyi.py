"""946 NPC and panel contracts with an isolated character save."""

from datetime import datetime, timezone
import unittest
from unittest.mock import patch

from native946_codec import number
from native946_liangyi import (
    LOCAL, NPC, STAGE_CELL, STAGE_NPC, YANG_EXIT, YANG_STEPS, YIN_EXIT, YIN_EXIT_CELL, YIN_NPC,
    YIN_STEPS, YangBattle, record_yang_victory, record_yin_victory,
)
from native946_role_growth import gold, talents
from native946_login import MessageReader
from native946_role_systems import save, state
from native946_storage import StorageBusy
from test_native946_npc_services import menu, mid
import test_native946_npc_services as fixtures


def read_array(reader, read_value):
    return [read_value() for _ in range(reader.take(1)[0])]


def panel_counts(payload):
    reader = MessageReader(payload[3:])
    for _ in range(3):
        reader.integer()
    for _ in range(2):
        read_array(reader, reader.integer)
    counts = [reader.integer() for _ in range(5)]
    reader.finish()
    return counts


class LiangyiTests(unittest.TestCase):
    setUp = fixtures.NpcServiceTests.setUp
    approach = fixtures.NpcServiceTests.approach
    send = fixtures.NpcServiceTests.send
    choose = fixtures.NpcServiceTests.choose

    def test_npc_opens_both_native_panels_and_reads_current_scene(self):
        self.approach(*NPC)
        dialogue = self.send(1034, NPC[1])
        self.assertEqual(mid(dialogue), 1025)
        self.assertEqual(menu(dialogue)[1:], (['进行试炼', '选择助战'], NPC[1], 1))
        close, panel = self.choose(NPC[1], 1)
        self.assertEqual([mid(close), mid(panel)], [1183, 3241])
        self.assertFalse(self.game.dialog_open)
        reader = MessageReader(panel[3:])
        self.assertEqual(reader.integer(), 1)
        attributes = self.game.progression.attribute_values()
        self.assertEqual((reader.integer(), reader.integer()),
                         (attributes['Evaluate'], attributes['EquipScore']))
        self.assertEqual(read_array(reader, reader.integer), [])
        self.assertEqual(read_array(reader, reader.integer), [])
        self.assertEqual([reader.integer() for _ in range(5)], [0, 8, 1, 0, 0])
        reader.finish()

        detail = self.send(3249, 1)
        self.assertEqual(mid(detail), 3239)
        reader = MessageReader(detail[3:])
        self.assertEqual(reader.string().decode('gb18030'), '两仪之阳')
        self.assertIn('起、承、转、合四场', reader.string().decode('gb18030'))
        self.assertEqual([reader.integer() for _ in range(5)], [2000, 2500, 1, 0, 4])
        reader.finish()
        unopened = MessageReader(self.send(3249, 2)[3:])
        self.assertEqual(unopened.string().decode('gb18030'), '两仪之阴')
        self.assertIn('通过两仪之阳后开放', unopened.string().decode('gb18030'))
        self.assertEqual(mid(self.send(3249, 16)), 98)

        self.send(1034, NPC[1])
        close, panel = self.choose(NPC[1], 2)
        self.assertEqual([mid(close), mid(panel)], [1183, 3240])
        self.assertEqual(mid(self.send(3254)), 3242)
        self.assertEqual(mid(self.send(3248, 1)), 3238)

    def test_roster_retries_and_invalid_requests_preserve_the_save(self):
        self.approach(*NPC)
        reader = MessageReader(self.send(3252)[3:])
        self.assertEqual(reader.integer(), 4)
        read_fields = (reader.integer, reader.integer, reader.integer, reader.string)
        self.assertEqual([read_array(reader, field) for field in read_fields], [[], [], [], []])
        self.assertEqual([read_array(reader, field) for field in read_fields],
                         [[1, 2, 3, 4, 5, 6], [1] * 6, [0] * 6, [b'{}'] * 6])
        reader.finish()
        for hero in (2, 1, 3, 4, 1):
            self.assertEqual(mid(self.send(3247, hero, 1)), 3240)
        for hero, strategy in [(5, 1), (100, 1), (5, 2)]:
            self.assertEqual(mid(self.send(3247, hero, strategy)), 98)
        malformed = self.game.receive(3245, MessageReader(number(1) + number(2)))
        self.assertEqual(mid(malformed), 98)
        for _ in range(2):
            self.assertEqual(mid(self.send(3245, 3)), 3240)
        self.assertEqual(mid(self.send(3247, 5, 1)), 3240)
        self.approach(2001, 4002)
        self.assertEqual(mid(self.send(3245, 2)), 98)
        with self.game.progression.transaction(write=False) as db:
            self.assertEqual(state(db, self.game.progression.cid, 'liangyi')['roster'], [2, 1, 4, 5])

    @patch.dict(LOCAL, {'weekly_first_bonus': None})
    @patch('native946_liangyi.day', return_value='2026-11-29')
    def test_yang_four_trials_advance_and_preserve_their_waves(self, _day):
        self.approach(*NPC)
        self.assertEqual(mid(self.send(3244, 1)), 98)
        progress = self.game.progression
        cid = progress.cid
        with progress.transaction() as db:
            db.execute('UPDATE characters SET level=80 WHERE id=?', (cid,))
            db.execute('UPDATE progression SET cor=140,mag=80,strength=110,speed=80 WHERE character_id=?', (cid,))
        hero = progress.snapshot()
        progress.set_vitals(hero['hpmax'], hero['mpmax'])
        self.assertEqual(mid(self.send(3244, 2)), 98)
        self.assertEqual(mid(self.send(3246)), 98)
        self.assertEqual(mid(self.send(3251, 4278)), 98)
        self.assertIn(1183, [mid(reply) for reply in self.send(3244, 1)])
        self.assertEqual((self.game.character['map_id'], self.game.character['x'],
                          self.game.character['y']), (STAGE_NPC[0], 59, 20))
        self.assertEqual(mid(self.send(3244, 1)), 98)
        game = self.game
        game.change_scene(dict(to=STAGE_NPC[0], arrival=STAGE_CELL, id=-8085), ('test', 8085))
        dialogue = self.send(1034, STAGE_NPC[1])
        self.assertEqual(menu(dialogue)[1], ['直接挑战', '我想调整助战', '取消', '返回长安'])
        close, panel = self.choose(STAGE_NPC[1], 2)
        self.assertEqual([mid(close), mid(panel)], [1183, 3240])
        self.assertEqual(mid(self.send(3247, 2, 1)), 3240)

        self.send(1034, STAGE_NPC[1])
        self.choose(STAGE_NPC[1], 1)
        self.assertIsNotNone(self.game._wild_battle)
        self.send(2178, 2)
        with progress.transaction(write=False) as db:
            self.assertFalse(state(db, cid, 'liangyi').get('first_yang_cleared'))
            self.assertEqual(talents(db, cid)['zhenqi'], 0)

        first_npc = STAGE_NPC[1]
        self.assertNotIn('直接挑战', menu(self.send(1034, first_npc + 1))[1])
        self.assertEqual(mid(self.send(1034, YANG_EXIT)), 1025)
        self.assertIn('先完成'.encode('gb18030'), self.choose(YANG_EXIT, 1))
        self.assertEqual(mid(self.send(3245, 2)), 3240)
        openings = [
            ['丹元童子', '玉清道人', '巽风侍童'],
            ['火之精', '惠岸行者', '火之精'],
            ['光之幻', '光之幻', '太一幻灵', '影之幻', '影之幻'],
            ['上清道影', '太清道影', '玉清道影'],
        ]
        for step, row in enumerate(YANG_STEPS):
            with self.subTest(trial=row['phase']):
                if step == 1:
                    for companion in (1, 2, 3, 4):
                        self.assertEqual(mid(self.send(3247, companion, 1)), 3240)
                nid = first_npc + step
                game.change_scene(dict(to=STAGE_NPC[0], arrival=row['cell'], id=-8085), ('test', 8085))
                self.assertEqual(menu(self.send(1034, nid))[1][0], '直接挑战')
                self.choose(nid, 1)
                battle = game._wild_battle
                self.assertEqual([f['name'] for f in battle.enemies()], openings[step])
                self.assertEqual('素裘狐' in [f['name'] for f in battle.allies()], step != 0)
                seen = set(openings[step])
                for _ in range(35):
                    if game._wild_battle is None:
                        break
                    seen.update(f['name'] for f in battle.enemies())
                    if battle.state['phase'] == 'input':
                        target = next((f for f in battle.enemies() if f['name'] != row.get('persistent_boss')),
                                      battle.enemies()[0])
                        self.send(2177, 3, target['id'])
                        seen.update(f['name'] for f in battle.enemies())
                    self.send(2184)
                self.assertTrue(battle.state['victory'])
                self.assertIsNone(game._wild_battle)
                self.assertEqual(seen, set(openings[step]) | {unit[0] for unit in row.get('reinforcements', [])})
                self.assertEqual((game.character['x'], game.character['y']), tuple(row['landing']))
                self.assertNotIn('直接挑战', menu(self.send(1034, nid))[1])
                self.send(2184)
                if step == 0:
                    self.choose(nid, 3)
                    self.assertEqual(game.character['map_id'], NPC[0])
                    self.send(3244, 1)
                    game.change_scene(dict(to=STAGE_NPC[0], arrival=STAGE_CELL, id=-8085), ('test', 8085))
                    self.assertNotIn('直接挑战', menu(self.send(1034, nid))[1])

        with progress.transaction(write=False) as db:
            self.assertEqual(talents(db, cid)['zhenqi'], 800)
            self.assertEqual(gold(db, cid)['exp'], 6600)
            record = state(db, cid, 'liangyi')
            self.assertEqual((record['yang_next'], record['yang_best']), (4, 4))
            self.assertEqual(record['first_yang_week'], '2026-11-23')
            self.assertEqual(record['first_yang_bonus_due'], ['2026-11-23'])
            self.assertNotIn('daily_high', record)
            rewards = db.execute("SELECT experience,gold FROM battle_results "
                                 "WHERE battle_id LIKE 'liangyi:%' ORDER BY experience")
            self.assertEqual([tuple(row) for row in rewards],
                             [(506400, 0), (1181600, 0), (1266000, 0), (1856800, 0)])
        self.send(1034, YANG_EXIT)
        self.assertIn(1597, [mid(reply) for reply in self.choose(YANG_EXIT, 1)])
        self.assertEqual((game.character['map_id'], game.character['x'], game.character['y']),
                         (YIN_NPC[0], 46, 13))
        game.change_scene(dict(to=YIN_NPC[0], arrival=YIN_EXIT_CELL, id=-8086), ('test', 8086))
        self.send(1034, YIN_EXIT)
        self.assertIn('先完成'.encode('gb18030'), self.choose(YIN_EXIT, 1))
        self.choose(YIN_EXIT, 2)
        self.assertEqual(self.game.character['map_id'], NPC[0])
        self.assertEqual(panel_counts(self.send(3253)), [0, 8, 1, 4, 0])
        detail = MessageReader(self.send(3249, 1)[3:])
        detail.string()
        detail.string()
        self.assertEqual([detail.integer() for _ in range(5)], [2000, 2500, 1, 4, 4])
        detail.finish()
        self.send(3244, 1)
        game.change_scene(dict(to=STAGE_NPC[0], arrival=STAGE_CELL, id=-8085), ('test', 8085))
        self.assertIn('直接挑战', menu(self.send(1034, first_npc))[1])
        with progress.transaction(write=False) as db:
            restarted = state(db, cid, 'liangyi')
            self.assertEqual((restarted['yang_next'], restarted['yang_best']), (0, 4))

    @patch('native946_liangyi.day', return_value='2026-11-29')
    def test_yin_weekly_victories_share_daily_limit_and_reset_on_monday(self, current_day):
        record = {'daily_high': {'day': '2026-11-29', 'count': 7}}
        self.assertEqual([record_yin_victory(record, step) for step in range(4)], ['weekly'] * 4)
        self.assertEqual(record['daily_high']['count'], 7)
        self.assertEqual(record_yang_victory(record, 1), 'weekly')
        self.assertEqual(record_yin_victory(record, 0), 'daily')
        self.assertIsNone(record_yang_victory(record, 1))
        self.assertIsNone(record_yin_victory(record, 1))
        self.assertEqual(record['daily_high']['count'], 8)

        current_day.return_value = '2026-11-30'
        self.assertEqual(record_yin_victory(record, 0), 'weekly')
        self.assertEqual(record['yin_weeks']['0'], '2026-11-30')
        self.assertEqual(record_yin_victory(record, 0), 'daily')
        self.assertEqual(record['daily_high'], {'day': '2026-11-30', 'count': 1})

    @patch('native946_liangyi.day', return_value='2026-11-29')
    def test_reward_after_eighth_daily_clear_is_zero_and_legacy_save_resumes(self, _day):
        progress = self.game.progression
        cid = progress.cid
        with progress.transaction() as db:
            db.execute('UPDATE characters SET level=80 WHERE id=?', (cid,))
            save(db, cid, 'liangyi', {
                'roster': [], 'first_yang_cleared': True, 'first_yang_week': '2026-11-23',
                'yang_weeks': {'1': '2026-11-23'},
                'daily_high': {'day': '2026-11-29', 'count': 8},
            })
        self.approach(*NPC)
        self.send(3244, 1)
        second = YANG_STEPS[1]
        self.game.change_scene(dict(to=STAGE_NPC[0], arrival=second['cell'], id=-8085), ('test', 8085))
        nid = STAGE_NPC[1] + 1
        self.assertNotIn('直接挑战', menu(self.send(1034, STAGE_NPC[1]))[1])
        self.assertIn('直接挑战', menu(self.send(1034, nid))[1])
        self.choose(nid, 1)
        battle = self.game._wild_battle
        with battle.atomic() as db:
            battle.settle(db, True)
            battle.settle(db, True)
        battle.finish(True)
        self.assertEqual([battle.state['rewards'][cid][field] for field in LOCAL['victory']], [0] * 4)
        with progress.transaction(write=False) as db:
            record = state(db, cid, 'liangyi')
            self.assertEqual(record['yang_next'], 2)
            self.assertEqual(record['daily_high']['count'], 8)
            self.assertEqual(talents(db, cid)['zhenqi'], 0)
            self.assertEqual(gold(db, cid)['exp'], 0)
            self.assertEqual(db.execute('SELECT experience FROM battle_results WHERE battle_id=?',
                                        ('liangyi:' + battle.id,)).fetchone()[0], 0)

    def test_daily_limit_and_monday_reset_keep_both_progress_counters(self):
        self.approach(*NPC)
        progress = self.game.progression
        record = {'roster': [], 'first_yang_cleared': True}
        with patch('native946_role_systems.datetime') as clock:
            clock.now.side_effect = lambda tz: now.astimezone(tz)
            # Sunday 23:59:59 and one second later in the server's UTC+8 zone.
            now = datetime(2026, 11, 29, 15, 59, 59, tzinfo=timezone.utc)
            self.assertEqual(record_yang_victory(record, 0), 'weekly')
            self.assertNotIn('daily_high', record)
            for _ in range(8):
                self.assertEqual(record_yang_victory(record, 0), 'daily')
            self.assertIsNone(record_yang_victory(record, 0))
            with progress.transaction() as db:
                save(db, progress.cid, 'liangyi', record)
            self.assertEqual(panel_counts(self.send(3253)), [8, 8, 1, 1, 0])
            now = datetime(2026, 11, 29, 16, tzinfo=timezone.utc)
            self.assertEqual(panel_counts(self.send(3253)), [0, 8, 1, 0, 0])
            self.assertEqual(record_yang_victory(record, 0), 'weekly')
            with progress.transaction() as db:
                save(db, progress.cid, 'liangyi', record)
            self.assertEqual(panel_counts(self.send(3253)), [0, 8, 1, 1, 0])
            now = datetime(2026, 11, 30, 16, tzinfo=timezone.utc)
            self.assertEqual(record_yang_victory(record, 0), 'daily')
            self.assertEqual(record['daily_high'], {'day': '2026-12-01', 'count': 1})
        self.assertEqual(record['first_yang_bonus_due'], ['2026-11-23', '2026-11-30'])

    @patch('native946_liangyi.day', return_value='2026-11-29')
    def test_pending_bonus_survives_reset_and_settlement_retry(self, local_day):
        game = self.game
        progress = game.progression
        cid = progress.cid
        with progress.transaction() as db:
            db.execute('UPDATE characters SET level=80 WHERE id=?', (cid,))
        game.change_scene(dict(to=STAGE_NPC[0], arrival=STAGE_CELL, id=-8085), ('test', 8085))
        guardian_id = game.summons.claim_starter()
        game.summons.status(guardian_id, 1)

        first = YangBattle(game, [], 0)
        with patch.dict(LOCAL, {'weekly_first_bonus': None}), first.atomic() as db:
            first.settle(db, True)
        first.finish(True)
        self.assertEqual(first.state['rewards'][cid]['experience'], 506400)

        local_day.return_value = '2026-11-30'
        with progress.transaction() as db:
            record = state(db, cid, 'liangyi')
            save(db, cid, 'liangyi', dict(record, yang_next=0))
        second = YangBattle(game, [], 0)
        with self.assertRaises(StorageBusy), patch.object(game.characters, 'change_scene',
                                                           side_effect=StorageBusy('fixture')):
            with second.atomic() as db:
                second.settle(db, True)
        with progress.transaction(write=False) as db:
            self.assertEqual(gold(db, cid)['exp'], 480)
            record = state(db, cid, 'liangyi')
            self.assertEqual((record['first_yang_week'], record['first_yang_bonus_due']),
                             ('2026-11-23', ['2026-11-23']))
            self.assertFalse(db.execute('SELECT 1 FROM battle_results WHERE battle_id=?',
                                        ('liangyi:' + second.id,)).fetchone())
        self.assertFalse(second.state['settled'])

        with second.atomic() as db:
            second.settle(db, True)
            second.settle(db, True)
        second.finish(True)
        reward = second.state['rewards'][cid]
        self.assertEqual(reward['weekly_awards'], 2)
        self.assertEqual(reward['experience'], 1519200)
        self.assertEqual(reward['condensation_experience'], 2400)

        with progress.transaction() as db:
            record = state(db, cid, 'liangyi')
            save(db, cid, 'liangyi', dict(record, yang_next=0))
        third = YangBattle(game, [], 0)
        with third.atomic() as db:
            third.settle(db, True)
        third.finish(True)
        self.assertNotIn('weekly_awards', third.state['rewards'][cid])
        with progress.transaction(write=False) as db:
            record = state(db, cid, 'liangyi')
            self.assertEqual(record['first_yang_week'], '2026-11-30')
            self.assertNotIn('first_yang_bonus_due', record)
            self.assertEqual(record['daily_high'], {'day': '2026-11-30', 'count': 1})
            self.assertEqual((gold(db, cid)['exp'], talents(db, cid)['zhenqi']), (3360, 600))
            ledger = db.execute("SELECT experience FROM battle_results WHERE battle_id LIKE 'liangyi:%'")
            self.assertEqual(sorted(row[0] for row in ledger), [506400, 506400, 1519200])
