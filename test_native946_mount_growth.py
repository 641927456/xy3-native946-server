"""Mount progression through native 946 requests and disposable saves."""

import unittest
from random import Random
from unittest.mock import patch

from native946_codec import packet
from native946_inventory_features import give
from native946_login import MessageReader
from native946_mount_growth import FEED, NPC, PURPLE, SNOW, progress, rune, store_rune
import test_native946_npc_services as npc_fixtures
from test_native946_npc_services import menu, mid


class MountGrowthTests(unittest.TestCase):
    setUp = npc_fixtures.NpcServiceTests.setUp
    send = npc_fixtures.NpcServiceTests.send
    approach = npc_fixtures.NpcServiceTests.approach
    choose = npc_fixtures.NpcServiceTests.choose

    def owns(self, mount):
        with self.game.progression.transaction() as db:
            db.execute('INSERT INTO cosmetic_features VALUES(?,?,0,0)',
                       (self.game.progression.cid, f'mount:{mount}'))

    def level(self, grade, rebirth=0):
        p = self.game.progression
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=? WHERE id=?', (grade, p.cid))
            db.execute('UPDATE cultivation_state SET rebirth=? WHERE character_id=?', (rebirth, p.cid))

    def gear(self, kind, count=1):
        p = self.game.progression
        with p.transaction() as db:
            if kind == FEED:
                from native946_shops import Shops
                Shops(self.game).grant(db, kind, count)
            else:
                give(db, p, kind, count)
            return db.execute('SELECT id FROM inventory WHERE character_id=? AND type=?',
                              (p.cid, kind)).fetchone()[0]

    def read(self, mount, direction):
        p = self.game.progression
        with p.transaction(write=False) as db:
            return rune(progress(db, p.cid), mount, direction)

    def seed(self, mount, direction, **fields):
        p = self.game.progression
        with p.transaction() as db:
            record = progress(db, p.cid)
            fu = rune(record, mount, direction)
            fu.update(fields)
            store_rune(db, p.cid, record, mount, direction, fu)

    def claim_horse_talisman(self):
        self.owns(11)
        self.level(70)
        self.approach(*NPC)
        options = menu(self.send(1034, NPC[1]))[1]
        self.assertEqual(options, ['领取汗血宝马的力量符', '打开灵符管理', '离开'])
        result = self.choose(NPC[1], 1)
        self.assertIn(2261, [mid(reply) for reply in result])
        self.assertEqual(self.read(11, 1)['grade'], 0)
        self.assertEqual(mid(self.send(2300, 11)[-1]), 2267)

    def test_claim_beads_and_feed_are_persistent_and_charge_once(self):
        self.claim_horse_talisman()
        self.assertEqual(mid(self.send(2294, 11, 1, 0)), 2261)
        self.assertEqual(mid(self.send(2290, 11, 1)), 2258)
        p = self.game.progression
        snow = self.gear(SNOW, 2)
        purple = self.gear(PURPLE)
        feed = self.gear(FEED, 4)
        self.assertIn(2261, [mid(reply) for reply in self.send(807, 0, snow)])
        self.assertGreater(self.read(11, 1)['grade'], 0)
        self.send(807, 0, purple)
        self.assertEqual(sum(self.read(11, 1)['practice'].values()), 100)
        self.seed(11, 1, spirit=92)
        self.assertIn(2259, [mid(reply) for reply in self.send(2310, 11, 1)])
        self.assertEqual(self.read(11, 1)['spirit'], 100)
        self.assertEqual(mid(self.send(2310, 11, 1)), 98)
        with p.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT amount FROM inventory WHERE id=?', (snow,)).fetchone()[0], 1)
            self.assertIsNone(db.execute('SELECT 1 FROM inventory WHERE id=?', (purple,)).fetchone())
            self.assertEqual(db.execute('SELECT amount FROM inventory WHERE id=?', (feed,)).fetchone()[0], 2)

    def test_rebirth_unlocks_three_directions_and_preserves_each_training_record(self):
        self.owns(18)
        self.level(130, rebirth=2)
        self.assertEqual(mid(self.send(2294, 18, 2, 0)), 98)
        self.seed(18, 1, grade=100, practice={'1301': 49999})
        self.assertEqual(mid(self.send(2311, 18, 1)), 98)
        self.seed(18, 1, practice={'1301': 50000})
        self.assertIn(2261, [mid(reply) for reply in self.send(2311, 18, 1)])
        self.assertEqual((self.read(18, 1)['rei'], self.read(18, 1)['grade']), (1, 0))
        self.assertEqual(mid(self.send(2294, 18, 2, 0)), 2261)
        self.assertEqual(mid(self.send(2294, 18, 3, 0)), 98)
        self.assertEqual(mid(self.send(2311, 18, 1)), 98)
        self.seed(18, 1, grade=120, practice={'1301': 150000})
        self.send(2311, 18, 1)
        self.assertEqual(mid(self.send(2294, 18, 3, 0)), 2261)
        self.assertEqual(self.read(18, 2)['rei'], 0)
        self.send(2300, 18)
        self.send(2306, 3)
        self.assertEqual(self.game.character['appearance']['hcolor1'], 1)
        guardian = self.game.summons.claim_starter()
        bind = self.send(2308, 18, 3, 1, guardian)
        self.assertIn(712, [mid(reply) for reply in bind])
        choice = packet(4753, ['number', ('array', 'number')], [guardian, [4081, 4082]])
        self.assertIn(722, [mid(reply) for reply in self.game.receive(4753, MessageReader(choice[3:]))])
        pet = self.game.summons.get(guardian)
        self.assertEqual(set(pet['mount_stunts']), {4081, 4082})
        from native946_guardian_magic import prepared
        self.assertEqual(prepared(pet, 4081)['target_side'], 'ally')
        self.assertEqual(prepared(pet, 4082)['target_side'], 'enemy')

    def test_controlled_guardian_opens_only_the_active_rune_and_wins_experience(self):
        from native946_map import load_map
        from native946_mount_growth import battle_progress
        from native946_wilderness import WildBattle

        self.claim_horse_talisman()
        sid = self.game.summons.claim_starter()
        self.assertIn(2270, [mid(reply) for reply in self.send(2308, 11, 1, 1, sid)])
        p = self.game.progression
        with p.transaction() as db:
            self.assertIsNone(battle_progress(db, p.cid, 2001, self.game.summons.get(sid)))
        self.game.summons.status(sid, 1)
        point = load_map(2008).nearest_walkable(80, 75)
        self.game.change_scene(dict(to=2008, arrival=point, id=-2008), ('test', 2008))
        enemy = {'name': '海盗', 'type': 2624, 'guardian_type': 2624,
                 'combat_stats': dict(hpmax=1, attack=1, defense=0, initiative=0)}
        battle = WildBattle(self.game, [self.game], dict(scene_name='傲来国', levels=[1, 1],
                                                        fixed_roster=True, enemies=[enemy]))
        target = battle.enemies()[0]['id']
        self.send(2177, 3, target)
        self.send(2181, 3, target)
        self.assertTrue(battle.state['victory'])
        self.send(2184)
        report = battle.state['rewards'][p.cid]['mount']
        self.assertTrue(report['opened'])
        self.assertEqual((report['experience'], report['practice']), (350, 3))
        self.assertEqual(self.read(11, 1)['spirit'], 99)
        self.assertGreater(self.game.summons.get(sid)['AttValue'], 0)

    def test_craft_realm_extra_slot_and_gear_guard_against_duplicate_costs(self):
        from native946_mount_mastery import STONE
        from native946_mall_uses import features
        p = self.game.progression
        self.level(160, 2)
        with p.transaction() as db:
            db.execute('UPDATE cultivation_state SET ascension=1 WHERE character_id=?', (p.cid,))
            db.execute('UPDATE characters SET gold=1000000 WHERE id=?', (p.cid,))
        iron = self.gear(46878, 99)
        self.assertEqual(mid(self.send(807, 0, iron)), 98)
        self.owns(18)
        self.assertIn(2260, [mid(reply) for reply in self.send(807, 0, iron)])
        self.seed(28, 4, rei=2, grade=140)
        stone = self.gear(STONE, 8)
        self.assertIn(2680, [mid(reply) for reply in self.send(2682, 28, 4)])
        self.assertEqual(self.send(2683, 28, 4)[0], 98)
        self.gear(47963)
        self.gear(46878, 50)
        self.assertIn(2261, [mid(reply) for reply in self.send(4525, 28, 4, 4)])
        self.assertEqual(mid(self.send(4525, 28, 4, 4)), 98)
        gear = self.gear(45757)
        self.assertIn(2264, [mid(reply) for reply in self.send(807, 0, gear)])
        self.assertIn(2271, [mid(reply) for reply in self.send(2309, 1, 1, 45757)])
        self.assertEqual(self.read(18, 1)['gear'], 45757)
        with p.transaction(write=False) as db:
            self.assertIn('mount:28', features(db, p.cid))
            self.assertEqual(db.execute('SELECT amount FROM inventory WHERE id=?', (stone,)).fetchone()[0], 7)
            self.assertEqual(db.execute('SELECT gold FROM characters WHERE id=?', (p.cid,)).fetchone()[0], 950000)

    def test_mount_skill_passives_and_active_casts_use_battle_effects(self):
        from native946_mount_combat import after_attack, cast, leave_tomb, open_battle, taunt_target
        from native946_role_battle import Runtime

        def runtime_with(skill):
            pet = dict(id=100001, type=201, kind='pet', camp=4, hp=1200, hpmax=1600,
                       mp=500, mpmax=800, attack=230, defense=30, initiative=20,
                       mount_stunts={skill: {'level': 100, 'race': 1}})
            enemy = dict(id=200001, kind='enemy', camp=3, hp=3000, hpmax=3000,
                         mp=500, mpmax=700, attack=240, defense=30, initiative=25)
            return Runtime({pet['id']: pet, enemy['id']: enemy}, {}, 1, Random(1), {}), pet, enemy

        for skill in (4065, 4066, 4067, 4068, 4069, 4071, 4073, 4075, 4077,
                      4070, 4079, 4080, 4081, 4082, 4084):
            with self.subTest(skill=skill):
                battle, pet, enemy = runtime_with(skill)
                with patch.object(battle.rng, 'randrange', return_value=0):
                    if skill <= 4069:
                        after_attack(battle, pet, enemy)
                    elif skill == 4075:
                        pet['hp'] = 0
                        self.assertTrue(leave_tomb(battle, pet))
                        self.assertFalse(leave_tomb(battle, pet))
                    elif skill in (4071, 4073, 4077):
                        open_battle(battle, enemy)
                    else:
                        target = pet if skill in (4079, 4080, 4081) else enemy
                        self.assertTrue(cast(battle, pet, target['id'], skill))
                        if skill == 4070:
                            self.assertEqual(taunt_target(battle, enemy), pet)
                if skill != 4075:
                    from test_native946_guardian_passives import cast_ids
                    self.assertIn(skill, [skill_id for _, _, skill_id in cast_ids(battle.out)])
