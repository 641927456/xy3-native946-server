"""Exercise 946 flag requests through normal gameplay with isolated saves."""

import json
import unittest
from unittest.mock import patch

from native946_codec import number
from native946_flight_flags import (
    ADVANCED, DEPLETED, INITIAL_USES, MAP_FLIGHT, MAP_POINTS, MERGE, NAME_POINTS,
    OPEN_MERGE, QUICK_SUPPLY, REFILL_MATERIAL, REMARK, RESET_POINT, SELECT_POINT, WORN,
)
from native946_login import MessageReader, string_field
from native946_map import load_map
from native946_progression import Progression
from native946_rookie_guide import ACHIEVEMENTS, attained
from native946_storage import StorageBusy
from native946_trade import Trade
import test_native946_wilderness_party as fixtures


mid = fixtures.mid


class FlightFlagTests(unittest.TestCase):
    setUp = fixtures.WildernessPartyTests.setUp
    call = fixtures.WildernessPartyTests.call
    team = fixtures.WildernessPartyTests.team

    def grant(self, game, kind, amount=1):
        p = game.progression
        with p.transaction() as db:
            page, slot = p.free_bag_slot()
            iid = db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                             (p.cid, kind, page, slot, amount)).lastrowid
        self.assertIn(786, map(mid, p.item_packets(item_ids={iid})))
        return iid

    def place(self, game, scene, x=80, y=80):
        grid = load_map(scene)
        x, y = grid.nearest_walkable(x, y)
        c = game.character
        revision = game.characters.change_scene(c['owner'], c['id'], c['map_id'], scene, x, y, c['position_revision'])
        c.update(map_id=scene, x=x, y=y, position_revision=revision)
        game.grid = grid
        return scene, x, y

    def owned(self, game, iid):
        with game.progression.transaction(write=False) as db:
            row = db.execute('SELECT i.type,i.amount,f.remaining,f.points,f.remark FROM inventory i '
                             'LEFT JOIN native_flight_flags f ON f.item_id=i.id '
                             'WHERE i.character_id=? AND i.id=?', (game.progression.cid, iid)).fetchone()
            return dict(row) if row else None

    def menu(self, game, index):
        reply = game.receive(1032, MessageReader(bytes([index]) + number(game.character['id'])))
        return reply if isinstance(reply, tuple) else (reply,) if reply else ()

    def panel(self, replies):
        reader = MessageReader(next(p for p in replies if mid(p) == 1601)[3:])
        summary = tuple(reader.integer() for _ in range(4))
        lists = [[reader.string().decode('gb18030') for _ in range(reader.take(1)[0])] for _ in range(2)]
        reader.finish()
        return summary, lists

    def by_map(self, game, iid, scene, x, y, *, payload_x=None):
        members = b''.join(number(n) for n in (y, x, iid, scene))
        return self.call(game, MAP_FLIGHT, scene, tail=b'\x01'+members+number(x if payload_x is None else payload_x)+number(y))

    def test_basic_flag_records_replaces_and_can_fly_once_on_minimap(self):
        iid = self.grant(self.a, 6007)
        self.place(self.a, 2001)
        self.assertIn(1025, map(mid, self.call(self.a, 807, self.a.progression.cid, iid)))
        self.assertIn(1602, map(mid, self.menu(self.a, 1)))
        destination = self.place(self.a, 2007)
        self.call(self.a, 807, 0, iid)
        self.menu(self.a, 2)
        self.assertEqual(json.loads(self.owned(self.a, iid)['points']), [[*destination, '']])
        self.place(self.a, 2001)
        self.assertIn(98, map(mid, self.by_map(self.a, iid, *destination, payload_x=destination[1] + 1)))
        self.assertIn(98, map(mid, self.by_map(self.b, iid, *destination)))
        markers = self.call(self.a, MAP_POINTS, destination[0])
        self.assertIn(str(iid).encode(), markers[0])
        self.assertIn(780, map(mid, self.by_map(self.a, iid, *destination)))
        self.assertEqual(self.by_map(self.a, iid, *destination), ())
        self.assertIsNone(self.owned(self.a, iid))
        self.assertTrue(attained(ACHIEVEMENTS[1120101], self.a.progression.snapshot()))

    def test_advanced_buttons_use_native_layout_and_persist_through_reopen(self):
        iid = self.grant(self.a, ADVANCED)
        first = self.place(self.a, 2001)
        initial, labels = self.panel(self.call(self.a, 807, 0, iid))
        self.assertEqual(initial, (iid, INITIAL_USES, 1000, 1))
        self.assertEqual(labels, [['记录当前位置'], ['']])
        self.call(self.a, SELECT_POINT, iid, 1)
        self.assertEqual(self.call(self.a, SELECT_POINT, iid, 1), ())
        second = self.place(self.a, 2007)
        self.call(self.a, SELECT_POINT, iid, 2)
        self.call(self.a, NAME_POINTS, iid, tail=b'\x03'+string_field('东门')+string_field('城外')+string_field(''))
        self.call(self.a, REMARK, iid, tail=string_field('任务'))
        self.assertEqual(self.owned(self.a, iid)['remaining'], INITIAL_USES)
        self.assertEqual(json.loads(self.owned(self.a, iid)['points']), [[*first, '东门'], [*second, '城外']])
        self.place(self.a, 2001, 100, 100)
        self.call(self.a, RESET_POINT, iid, 1)
        self.assertEqual(json.loads(self.owned(self.a, iid)['points'])[0][3], '东门')
        original = self.a.progression
        self.a.progression = Progression(original.database, original.owner, original.cid)
        sync = self.a.progression.item_packets()
        self.assertTrue({781, 4997} <= set(map(mid, sync)))
        self.assertEqual(self.panel(self.call(self.a, 807, 0, iid))[1][0], ['东门', '城外', '记录当前位置'])
        self.assertIn(781, map(mid, self.call(self.a, SELECT_POINT, iid, 2)))
        self.assertEqual(self.owned(self.a, iid)['remaining'], INITIAL_USES - 1)
        self.assertEqual(self.owned(self.a, iid)['type'], WORN)

    def test_manual_refill_uses_each_selected_unit_and_keeps_points(self):
        iid = self.grant(self.a, ADVANCED)
        point = self.place(self.a, 2001)
        self.call(self.a, SELECT_POINT, iid, 1)
        for i in range(INITIAL_USES):
            self.place(self.a, 2007)
            self.call(self.a, SELECT_POINT, iid, 1)
        self.assertEqual(self.owned(self.a, iid)['type'], DEPLETED)
        blank = self.grant(self.a, ADVANCED)
        material = self.grant(self.a, REFILL_MATERIAL, 2)
        self.assertIn(778, map(mid, self.call(self.a, OPEN_MERGE, iid)))
        self.assertIn(1601, map(mid, self.call(self.a, MERGE, iid, tail=b'\x01'+number(blank))))
        self.assertIsNone(self.owned(self.a, blank))
        self.assertEqual(self.owned(self.a, iid)['remaining'], INITIAL_USES)
        choose = lambda count: self.call(self.a, MERGE, iid, tail=bytes([count]) + number(material) * count)
        self.assertIn(98, map(mid, choose(3)))
        self.assertEqual(self.owned(self.a, material)['amount'], 2)
        self.assertIn(1601, map(mid, choose(2)))
        self.assertEqual(self.owned(self.a, iid)['remaining'], INITIAL_USES + 50)
        self.assertIsNone(self.owned(self.a, material))
        self.assertEqual(json.loads(self.owned(self.a, iid)['points']), [[*point, '']])

    def test_refill_caps_at_200_and_unused_units_stay_in_the_original_stacks(self):
        iid = self.grant(self.a, ADVANCED)
        material = self.grant(self.a, REFILL_MATERIAL, 9)
        extra = self.grant(self.a, REFILL_MATERIAL, 2)
        chosen = b'\x09' + number(material) * 8 + number(extra)
        self.assertIn(1601, map(mid, self.call(self.a, MERGE, iid, tail=chosen)))
        self.assertEqual(self.owned(self.a, iid)['remaining'], 200)
        self.assertEqual(self.owned(self.a, material)['amount'], 1)
        self.assertEqual(self.owned(self.a, extra)['amount'], 2)
        self.assertIn(98, map(mid, self.call(self.a, MERGE, iid, tail=b'\x01' + number(extra))))
        self.assertEqual(self.owned(self.a, extra)['amount'], 2)
        blank = self.grant(self.a, ADVANCED)
        self.assertIn(98, map(mid, self.call(self.a, MERGE, iid, tail=b'\x02' + number(blank) + number(extra))))
        self.assertIsNotNone(self.owned(self.a, blank))
        self.assertEqual(self.owned(self.a, extra)['amount'], 2)

    def test_quick_supply_deducts_cash_and_preserves_items_and_coordinates(self):
        iid = self.grant(self.a, ADVANCED)
        material = self.grant(self.a, REFILL_MATERIAL, 2)
        point = self.place(self.a, 2001)
        self.call(self.a, SELECT_POINT, iid, 1)
        p = self.a.progression
        with p.transaction() as db:
            db.execute('UPDATE characters SET gold=4999 WHERE id=?', (p.cid,))
        self.assertIn(98, map(mid, self.call(self.a, QUICK_SUPPLY, iid)))
        self.assertEqual(p.snapshot()['gold'], 4999)
        self.assertEqual(self.owned(self.a, iid)['remaining'], INITIAL_USES)
        with p.transaction() as db:
            db.execute('UPDATE characters SET gold=5000 WHERE id=?', (p.cid,))
        self.assertTrue({695, 781} <= set(map(mid, self.call(self.a, QUICK_SUPPLY, iid))))
        self.assertEqual(p.snapshot()['gold'], 0)
        self.assertEqual(self.owned(self.a, iid)['remaining'], INITIAL_USES + 25)
        self.assertEqual(self.owned(self.a, material)['amount'], 2)
        self.assertEqual(json.loads(self.owned(self.a, iid)['points']), [[*point, '']])

    def test_party_position_and_durability_roll_back_together(self):
        iid = self.grant(self.a, ADVANCED)
        follower_iid = self.grant(self.b, ADVANCED)
        destination = self.place(self.a, 2007)
        self.call(self.a, SELECT_POINT, iid, 1)
        self.place(self.b, *destination)
        self.call(self.b, SELECT_POINT, follower_iid, 1)
        source = self.place(self.a, 2001)
        self.place(self.b, *source)
        self.team()
        self.assertIn(98, map(mid, self.call(self.b, SELECT_POINT, follower_iid, 1)))
        move = self.characters.change_scene

        def fail_follower(owner, *args):
            if owner == self.b.character['owner']:
                raise StorageBusy('隔离测试：队员保存暂忙')
            return move(owner, *args)

        with patch.object(self.characters, 'change_scene', side_effect=fail_follower):
            self.assertIn(98, map(mid, self.call(self.a, SELECT_POINT, iid, 1)))
        self.assertEqual(self.a.character['map_id'], source[0])
        self.assertEqual(self.b.character['map_id'], source[0])
        self.assertEqual(self.owned(self.a, iid)['remaining'], INITIAL_USES)
        self.assertIn(781, map(mid, self.call(self.a, SELECT_POINT, iid, 1)))
        self.assertEqual(self.a.character['map_id'], destination[0])
        self.assertEqual(self.b.character['map_id'], destination[0])
        self.assertEqual(self.owned(self.a, iid)['remaining'], INITIAL_USES-1)
        self.assertEqual(self.owned(self.b, follower_iid)['remaining'], INITIAL_USES)

    def test_giving_a_recorded_normal_flag_keeps_its_instance_and_destination(self):
        iid = self.grant(self.a, 6009)
        first = self.place(self.a, 2001)
        self.call(self.a, 807, 0, iid)
        self.menu(self.a, 1)
        offers = {self.a.progression.cid: (0, [{'id': iid, 'type': 6009, 'amount': 1}]),
                  self.b.progression.cid: (0, [])}
        Trade(self.svc, self.a).settle(self.b, offers)
        self.assertIsNone(self.owned(self.a, iid))
        self.assertEqual(json.loads(self.owned(self.b, iid)['points']), [[*first, '']])


if __name__ == '__main__':
    unittest.main()
