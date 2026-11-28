"""13th-grade gift panel, equipment source priority and atomic claim."""
import unittest
from unittest.mock import patch

from native946_characters import ROLES
from native946_codec import number
from native946_crafting import META
from native946_equipment import CRAFTING_SAMPLES, CRAFTING_WITCH, LAOQIU, laoqiu_reward_profiles, persist
from native946_login import MessageReader
from native946_npc_services import LAOQIU_CLAIM, LAOQIU_NPC, LAOQIU_OPEN, LAOQIU_RECEIPT
from native946_progression import Progression
from native946_role_systems import state
from native946_trade import TRADE_ITEM_TYPES
from test_native946_npc_services import menu, mid
import test_native946_npcs as fixtures


class LaoqiuTests(unittest.TestCase):
    setUp = fixtures.NpcGameplayTests.setUp
    approach = fixtures.NpcGameplayTests.approach

    def open(self):
        self.approach(*LAOQIU_NPC)
        npc = LAOQIU_NPC[1]
        response = self.game.receive(1034, MessageReader(number(npc)))
        _, options, callback, _ = menu(response)
        self.assertEqual(callback, npc)
        choice = options.index('我来领取老邱的礼物') + 1
        return self.game.receive(1032, MessageReader(bytes([choice]) + number(npc)))

    def claim(self, direction, trailing=b''):
        return self.game.receive(LAOQIU_CLAIM, MessageReader(bytes([direction]) + trailing))

    def receipt(self):
        p = self.game.progression
        with p.transaction(write=False) as db:
            return state(db, p.cid, LAOQIU_RECEIPT)

    def test_all_roles_and_directions_match_native_wearers_and_sample_priority(self):
        self.assertEqual(len(ROLES), 30)
        for role in ROLES.values():
            for direction in LAOQIU['direction_codes'].values():
                with self.subTest(role=role['name'], direction=direction):
                    profiles = laoqiu_reward_profiles(role, direction)
                    self.assertEqual([p['slot'] for p in profiles], [1, 2, 3, 4, 5])
                    for p in profiles:
                        kind = p['native_type']
                        tags = META[str(kind)]['desc'].partition('【装备角色】')[2].split('#r', 1)[0]
                        self.assertTrue(role['name'] in tags or tags == '全部')
                        self.assertNotIn(kind, TRADE_ITEM_TYPES)
                        self.assertEqual((p['grade'], p['level']), (13, 90))
                        self.assertEqual(p['need'], {} if p['slot'] in (2, 5) else {direction: 335})
                        if role['race'] == 7 and p['slot'] in (1, 3, 4):
                            self.assertEqual(p['rule_version'], CRAFTING_WITCH['version'])
                    self.assertEqual([p['native_type'] for p in profiles if p['slot'] in (2, 5)], [5266, 7295])
        self.assertEqual(laoqiu_reward_profiles(ROLES['211'], '灵性')[3]['properties'],
                         {'攻击': 326, '加强震慑': 18.0})

    def test_claim_uses_exact_yao_stats_and_persists_one_receipt(self):
        p = self.game.progression
        with p.transaction() as db:
            db.execute('UPDATE characters SET role_id=204,race=2,sex=2 WHERE id=?', (p.cid,))
        self.game.character.update(role_id=204, race=2, sex=2)
        self.assertEqual([mid(x) for x in self.open()], [1183, LAOQIU_OPEN])
        gold = p.snapshot()['gold']
        reply = self.claim(3)
        self.assertEqual(sum(mid(x) == 786 for x in reply), 5)
        self.assertTrue(all(x[3] == 0 for x in reply if mid(x) == 786))
        receipt = self.receipt()
        self.assertEqual(receipt['direction'], '根骨')
        cold = Progression(self.path, 'npc_owner', p.cid).snapshot()
        items = {row['id']: row['type'] for row in cold['items']}
        expected = {row['native_type']: row['properties'] for row in CRAFTING_SAMPLES['profiles'].values()}
        self.assertEqual({items[i] for i in receipt['items']}, set(expected))
        self.assertEqual(cold['gold'], gold)
        for item in receipt['items']:
            self.assertEqual(cold['equipment'][item]['properties'], expected[items[item]])
        self.assertEqual(mid(self.claim(2)), 98)
        self.assertEqual([mid(x) for x in self.open()], [1183, 98])
        self.assertEqual(self.receipt(), receipt)

    def test_full_bag_and_mid_claim_failure_never_partially_grant(self):
        p = self.game.progression
        self.assertEqual(mid(self.claim(2)), 98)
        with p.transaction() as db:
            db.execute('DELETE FROM inventory WHERE character_id=?', (p.cid,))
            db.executemany('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,4000,8,?,1)',
                           ((p.cid, slot) for slot in range(1, 21)))
        self.assertEqual([mid(x) for x in self.open()], [1183, LAOQIU_OPEN])
        before = p.snapshot()['items']
        self.assertEqual(mid(self.claim(0)), 98)
        self.assertEqual(mid(self.claim(2, b'\x00')), 98)
        self.assertEqual(mid(self.claim(2)), 98)
        self.assertEqual(p.snapshot()['items'], before)
        self.assertEqual(self.receipt(), {})
        with p.transaction() as db:
            db.execute('DELETE FROM inventory WHERE character_id=? AND page=8 AND slot=20', (p.cid,))
        before = p.snapshot()['items']

        def fail_third(db, cid, item, profile, properties):
            if profile['slot'] == 3:
                raise ValueError('测试写入失败')
            persist(db, cid, item, profile, properties)

        with patch('native946_equipment.persist', side_effect=fail_third):
            self.assertEqual(mid(self.claim(2)), 98)
        self.assertEqual(p.snapshot()['items'], before)
        self.assertEqual(self.receipt(), {})
        self.assertEqual(sum(mid(x) == 786 for x in self.claim(2)), 5)
        self.assertEqual(len(self.receipt()['items']), 5)

    def test_distance_is_checked_again_when_confirming(self):
        self.assertEqual([mid(x) for x in self.open()], [1183, LAOQIU_OPEN])
        self.game.character['x'] += 20
        self.assertEqual(mid(self.claim(2)), 98)
        self.assertEqual(self.receipt(), {})


if __name__ == '__main__':
    unittest.main()
