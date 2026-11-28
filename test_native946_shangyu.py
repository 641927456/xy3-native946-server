"""Native 946 Ma Mengqi dialogue and atomic equipment and material claims."""
import json
import unittest

from native946_login import MessageReader
from native946_gameplay import NativeGameplay
from native946_shangyu import (CURRENCY, DETAIL, EQUIPMENT_DATA, EQUIPMENT_ITEMS,
                               EQUIPMENT_QUOTES, NPC, OPEN, PENDANTS, PRICES, RINGS, YUANPO)
import test_native946_daily_content as fixtures
from test_native946_npc_services import menu, mid


class ShangyuExchangeTests(unittest.TestCase):
    setUp = fixtures.DailyContentTests.setUp
    call = fixtures.DailyContentTests.call
    position = fixtures.DailyContentTests.position
    talk = fixtures.DailyContentTests.talk
    choose = fixtures.DailyContentTests.choose

    def open(self, choice):
        self.talk(*NPC)
        replies = self.choose(NPC[1], choice)
        self.assertEqual([mid(p) for p in replies], [1183, OPEN])
        reader = MessageReader(replies[1][3:])
        kinds = [reader.integer() for _ in range(reader.take(1)[0])]
        self.assertEqual(reader.integer(), choice)
        reader.finish()
        self.assertEqual(kinds, [] if choice == 1 else list(PRICES))

    def inventory(self):
        with self.a.progression.transaction(write=False) as db:
            return [tuple(row) for row in db.execute(
                'SELECT id,type,page,slot,amount FROM inventory WHERE character_id=? ORDER BY id',
                (self.a.progression.cid,))]

    def stash(self, kind, page, slot, amount):
        with self.a.progression.transaction() as db:
            return db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                              (self.a.progression.cid, kind, page, slot, amount)).lastrowid

    def expect_quote(self, kind, base, cost):
        replies = self.call(self.a, 1481, kind)
        self.assertEqual([mid(p) for p in replies], [DETAIL])
        reader = MessageReader(replies[0][3:])
        self.assertEqual(tuple(reader.integer() for _ in range(4)), (kind, base, cost, 0))
        self.assertEqual(reader.string(), b'')
        reader.finish()

    def rejection(self, request, text, *args):
        replies = self.call(self.a, request, *args)
        self.assertEqual([mid(p) for p in replies], [98])
        self.assertIn(text.encode('gb18030'), replies[0])

    def test_native_menu_and_all_confirmed_equipment_quotes(self):
        replies = self.talk(*NPC)
        chat, choices, callback, _ = menu(replies[0])
        self.assertEqual((callback, chat[0][1]), (NPC[1], NPC[1]))
        self.assertIn('殇玉之灵', chat[0][0])
        self.assertEqual(choices, ['我要兑换装备', '我要兑换物品', '我要转换装备',
                                  '我来维修戒指', '我来维修披风', '打听一下详情'])
        before = self.inventory()
        self.open(1)
        self.assertEqual(len(EQUIPMENT_QUOTES), 56)
        for race in PENDANTS:
            self.a.character['race'] = race
            for kind in (*YUANPO, *PENDANTS[race], *RINGS[race]):
                self.expect_quote(kind, *EQUIPMENT_QUOTES[kind])
        self.a.character['race'] = 7
        self.rejection(1480, '随身背包中留一件可用', 19764, 1)
        self.rejection(1481, '不在当前兑换货单', 17069)
        self.assertEqual(self.inventory(), before)

    def claim_gear(self, kind):
        self.open(1)
        self.expect_quote(kind, *EQUIPMENT_QUOTES[kind])
        replies = self.call(self.a, 1480, kind, 1)
        self.assertIn(1183, [mid(p) for p in replies])
        self.assertIn(791, [mid(p) for p in replies])
        self.assertIn('兑换获得'.encode('gb18030'), replies[-1])
        return next(row[0] for row in self.inventory() if row[1] == kind)

    def test_all_seventeen_equipment_tiers_grant_real_instances(self):
        for slot in range(7, 24):
            self.stash(CURRENCY, 8, slot, 9999)
        total = 17 * 9999
        p = self.a.progression
        for kind in (*YUANPO, *PENDANTS[7], *RINGS[7]):
            base, cost = EQUIPMENT_QUOTES[kind]
            before = next((row for row in self.inventory() if row[1] == base), None)
            iid = self.claim_gear(kind)
            total -= cost
            rows = self.inventory()
            item = next(row for row in rows if row[0] == iid)
            if base:
                self.assertEqual(item[2:], before[2:])
                self.assertEqual(iid, before[0])
                self.assertFalse(any(row[1] == base for row in rows))
            self.assertEqual(sum(row[4] for row in rows if row[1] == CURRENCY), total)
            entry = p.snapshot()['equipment'][iid]
            meta = EQUIPMENT_ITEMS[str(kind)]
            self.assertEqual((entry['slot'], entry['grade'], entry['properties']),
                             (meta['slot'], meta['grade'], meta['properties']))
            if meta['slot'] == 13 and meta['grade'] >= 6:
                level = {6:160, 7:170, 8:175}[meta['grade']]
                self.assertEqual((entry['durability'], entry['max_durability']), (3000, 3000))
                worn = p.snapshot()
                slot_item = {'id': iid, 'type': kind}
                with self.assertRaisesRegex(ValueError, '等级或转生'):
                    p.validate_equipment(dict(worn, level=level - 1), slot_item, 13, 1)
                p.validate_equipment(dict(worn, level=level), slot_item, 13, 1)
                with self.assertRaisesRegex(ValueError, '种族要求'):
                    p.validate_equipment(dict(worn, level=level, race=1), slot_item, 13, 1)
            self.rejection(1480, '重新打开兑换窗口', kind, 1)
            self.assertEqual(self.inventory(), rows)
        top = next(row[0] for row in self.inventory() if row[1] == 21406)
        desc = p.item_description(top)
        self.assertNotIn('待核'.encode('gb18030'), desc)
        self.assertIn('【耐久】3000/3000'.encode('gb18030'), desc)

    def test_level_six_pendant_card_requires_wearing_the_exchanged_item(self):
        from native946_codec import packet
        from native946_inventory import activate

        p = self.a.progression
        for slot in range(7, 13):
            self.stash(CURRENCY, 8, slot, 9999)
        for kind in PENDANTS[7][:6]:
            iid = self.claim_gear(kind)
        self.rejection(3482, '装备一块6级玉佩', 3107405)
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=159 WHERE id=?', (p.cid,))
        self.rejection(807, '等级或转生', 0, iid)
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=160 WHERE id=?', (p.cid,))
        self.call(self.a, 807, 0, iid)
        self.assertIn((iid, 21223, 1, 13, 1), self.inventory())
        activate(p, 3)
        self.rejection(3482, '装备一块6级玉佩', 3107405)
        activate(p, 1)
        reply = self.call(self.a, 3483, p.cid)
        self.assertIn(b'[3107405]=1', reply[0])
        ack = packet(6, ['number'], [3107405])
        for _ in range(2):
            self.assertIn(ack, self.call(self.a, 3482, 3107405))
        self.assertEqual(sum(row[4] for row in self.inventory() if row[1] == 47273), 1)

    def test_other_races_receive_their_own_items_at_the_same_grade_prices(self):
        for race, role in ((1, 101), (2, 201), (3, 301)):
            with self.subTest(race=race):
                character = self.characters.create('daily0', f'佩饰验证{race}', role)
                self.a = NativeGameplay(character, self.characters, lambda: ())
                self.stash(CURRENCY, 8, 7, 7000)
                pennant1, pennant2 = PENDANTS[race][:2]
                ring1, ring2 = RINGS[race][:2]
                for first, second in ((pennant1, pennant2), (ring1, ring2)):
                    self.assertEqual(self.claim_gear(first), self.claim_gear(second))
                self.assertEqual(sum(row[4] for row in self.inventory() if row[1] == CURRENCY), 2400)
                for iid, kind, *_ in self.inventory():
                    if kind in (pennant2, ring2):
                        meta = EQUIPMENT_ITEMS[str(kind)]
                        entry = self.a.progression.snapshot()['equipment'][iid]
                        self.assertEqual(entry['requirements']['native_race'], race)
                        self.assertEqual(entry['properties'], meta['properties'])

    def test_migration_unlocks_earlier_pendant_without_losing_saved_affixes(self):
        from native946_shangyu import migrate_saved_pendants

        p = self.a.progression
        iid = self.stash(21229, 8, 7, 1)
        old = {'level': 0, 'rebirth': 0, 'native_race': 7, 'kind': '玉佩',
               'accessory_percent': [], 'accessory_wear_pending': True}
        properties = {'增加气血': 47}
        with p.transaction() as db:
            db.execute('INSERT INTO native_equipment VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                       (iid, p.cid, 21229, 7, 13, '全部', json.dumps(old), json.dumps(properties),
                        0, 0, EQUIPMENT_DATA['version']))
            self.assertEqual(migrate_saved_pendants(db), 1)
            db.execute('UPDATE native_equipment SET durability=2998 WHERE item_id=?', (iid,))
            self.assertEqual(migrate_saved_pendants(db), 0)
        value = p.snapshot()['equipment'][iid]
        self.assertEqual((value['durability'], value['max_durability'], value['properties']),
                         (2998, 3000, properties))
        self.assertEqual(value['requirements']['level'], 170)
        self.assertNotIn('accessory_wear_pending', value['requirements'])

    def test_upgrade_inherits_attached_attributes_and_rebases_saved_presets(self):
        from native946_mall_carving import stored
        from native946_refinement import save, state
        from native946_gear_sockets import properties

        self.stash(CURRENCY, 8, 7, 5000)
        iid = self.claim_gear(19760)
        p = self.a.progression
        first = dict(EQUIPMENT_ITEMS['19760']['properties'], 攻击=79)
        second = dict(EQUIPMENT_ITEMS['19760']['properties'], 命中=52)
        refinement = dict(traits=[['AttValue', 5, 1]], expires=0, lucky=2, attempts=3, pending={})
        engraving = dict(ctype=0, content='继承测试')
        with p.transaction() as db:
            db.execute('UPDATE native_equipment SET properties=?,durability=590 WHERE item_id=?',
                       (json.dumps(first), iid))
            db.executemany('INSERT INTO native_equipment_attribute_sets VALUES(?,?,?,?)',
                           [(iid, p.cid, index, json.dumps(value))
                            for index, value in enumerate((first, second), 1)])
            db.execute('INSERT INTO native_equipment_active_attributes VALUES(?,?,1)', (iid, p.cid))
            db.execute('INSERT INTO native_gear_sockets VALUES(?,1,?,1,?,5,1)', (iid, 'jewelry', '气血'))
            db.execute('INSERT INTO cosmetic_item_carvings VALUES(?,?,?)',
                       (iid, p.cid, json.dumps(engraving, ensure_ascii=False)))
            save(db, p.cid, iid, refinement)
        self.assertEqual(self.claim_gear(19761), iid)
        entry = p.snapshot()['equipment'][iid]
        self.assertEqual(entry['properties'], dict(EQUIPMENT_ITEMS['19761']['properties'], 攻击=124))
        self.assertEqual((entry['durability'], entry['max_durability']), (740, 750))
        with p.transaction(write=False) as db:
            self.assertEqual(state(db, p.cid, iid), refinement)
            self.assertEqual(properties(db, iid), {'气血': 5})
            self.assertEqual(stored(db, p.cid, iid), engraving)
            self.assertEqual(json.loads(db.execute(
                'SELECT properties FROM native_equipment_attribute_sets WHERE item_id=? AND set_index=2',
                (iid,)).fetchone()[0]), dict(EQUIPMENT_ITEMS['19761']['properties'], 命中=82))

    def test_upgrade_rejects_equipped_locked_or_ambiguous_previous_items(self):
        self.stash(CURRENCY, 8, 7, 2000)
        equipped = self.stash(19760, 1, 12, 1)
        locked = self.stash(19760, 8, 8, 1)
        p = self.a.progression
        with p.transaction() as db:
            db.execute('INSERT INTO native_object_locks VALUES(?,?,?,?,?)', (p.cid, 'item', locked, 1, 0))
        before = self.inventory()
        self.open(1)
        self.expect_quote(19761, *EQUIPMENT_QUOTES[19761])
        self.rejection(1480, '每次只能领取一件', 19761, 2)
        self.rejection(1480, '随身背包中留一件可用', 19761, 1)
        self.assertEqual(self.inventory(), before)
        self.stash(19760, 8, 10, 1)
        self.stash(19760, 8, 11, 1)
        before = self.inventory()
        self.rejection(1480, '随身背包中留一件可用', 19761, 1)
        self.assertEqual(self.inventory(), before)
        self.assertIn(equipped, {row[0] for row in before})

    def test_four_materials_commit_and_a_replayed_claim_is_rejected(self):
        self.stash(CURRENCY, 8, 7, 9999)
        self.stash(CURRENCY, 8, 8, 9999)
        self.stash(CURRENCY, 8, 9, 9999)
        total = 29997
        for kind, price in PRICES.items():
            count = 2 if price == 10 else 1
            self.open(2)
            self.expect_quote(kind, 0, price)
            replies = self.call(self.a, 1480, kind, count)
            self.assertIn(1183, [mid(p) for p in replies])
            self.assertIn(786, [mid(p) for p in replies])
            self.assertIn('兑换获得'.encode('gb18030'), replies[-1])
            total -= price * count
            rows = self.inventory()
            self.assertEqual(sum(row[4] for row in rows if row[1] == CURRENCY), total)
            self.assertEqual(sum(row[4] for row in rows if row[1] == kind), count)
            self.rejection(1480, '重新打开兑换窗口', kind, count)
            self.assertEqual(self.inventory(), rows)

    def test_balance_excludes_locked_and_warehouse_currency(self):
        locked = self.stash(CURRENCY, 8, 7, 15)
        self.stash(CURRENCY, 150, 1, 70)
        self.stash(CURRENCY, 8, 8, 5)
        with self.a.progression.transaction() as db:
            db.execute('INSERT INTO native_object_locks VALUES(?,?,?,?,?)',
                       (self.a.progression.cid, 'item', locked, 1, 0))
        before = self.inventory()
        self.open(2)
        self.rejection(1480, '先重新选中', 45381, 1)
        self.expect_quote(45381, 0, 10)
        self.rejection(1480, '有效的兑换数量', 45381, 0)
        self.rejection(1480, '可用的殇玉之灵不足', 45381, 1)
        self.a.character['x'] -= 50
        self.rejection(1480, '请走近', 45381, 1)
        self.assertEqual(self.inventory(), before)

    def test_no_space_rolls_back_the_debit(self):
        with self.a.progression.transaction() as db:
            cid = self.a.progression.cid
            occupied = {row[0] for row in db.execute(
                'SELECT slot FROM inventory WHERE character_id=? AND page=8', (cid,))}
            free = [slot for slot in range(1, 25) if slot not in occupied]
            db.executemany('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,8,?,?)',
                           [(cid, CURRENCY, free[0], 11), *((cid, 4000, slot, 1) for slot in free[1:])])
        before = self.inventory()
        self.open(2)
        self.expect_quote(45381, 0, 10)
        self.rejection(1480, '物品存储空间不足', 45381, 1)
        self.assertEqual(self.inventory(), before)
