"""Workshop previews, native guide actions, deductions and suit activation."""

from unittest import TestCase

from native946_codec import number, string_field
from native946_daily_content import LUYI
from native946_equipment import profile_requirements
from native946_gameplay import NativeGameplay
from native946_inventory_features import give
from native946_login import MessageReader
from native946_ordinary_gems import NPC as GEM_NPC
from native946_sanjie_workshop import COMBINE, ITEMS, VERSION
import test_native946_daily_content as daily


def text(raw):
    return raw.decode('gb18030', errors='ignore')


class SanjieWorkshopTests(TestCase):
    setUp = daily.DailyContentTests.setUp
    call = daily.DailyContentTests.call
    choose = daily.DailyContentTests.choose
    open_npc = daily.DailyContentTests.open_npc
    talk = daily.DailyContentTests.talk
    position = daily.DailyContentTests.position
    native_exchange = daily.DailyContentTests.native_exchange
    exchange_rows = daily.DailyContentTests.exchange_rows
    buff = daily.DailyContentTests.buff
    set_points = daily.DailyContentTests.set_points

    def immortal(self):
        self.a = NativeGameplay(self.characters.create('daily0', '仙族作坊核验', 314), self.characters, lambda: ())
        self.buff(self.a)
        p = self.a.progression
        with p.transaction() as db:
            db.execute('UPDATE characters SET gold=500000 WHERE id=?', (p.cid,))
            db.execute('UPDATE progression SET speed=1000 WHERE character_id=?', (p.cid,))
        return p

    def items(self):
        return {row['type']:row for row in self.a.progression.snapshot()['items']}

    def choose_label(self, reply, nid, label):
        options = daily.menu(next(p for p in reply if daily.mid(p) == 1025))[1]
        return self.choose(nid, options.index(label) + 1)

    def workshop(self, label):
        reply = self.choose_label(self.talk(2001, 1035), 1035, '仙族三界套装升级（本机）')
        return self.choose_label(reply, 1035, label)

    def supply(self, part, label):
        reply = self.workshop('领用制作指引（本机）')
        reply = self.choose_label(reply, 1035, part)
        return self.choose_label(reply, 1035, label)

    def combine(self, pairs):
        items = self.items()
        reply = self.a.receive(COMBINE, MessageReader(bytes([len(pairs)]) + b''.join(
            number(items[kind]['id']) + number(amount) for kind, amount in pairs)))
        return reply if isinstance(reply, tuple) else (reply,)

    def open_guide(self, kind):
        return self.call(self.a, 807, 0, self.items()[kind]['id'])

    def purchase(self, kind):
        self.native_exchange(4101)
        self.assertIn(786, [daily.mid(p) for p in self.call(self.a, 1705, 4101, kind, 1, -1, -1)])

    def quote(self, kind):
        reply = self.workshop('查看所持装备的升级预览')
        options = daily.menu(next(p for p in reply if daily.mid(p) == 1025))[1]
        name = (LUYI['items'].get(str(kind)) or ITEMS[str(kind)])['name']
        choice, = (index for index, option in enumerate(options, 1) if name + '（' in option)
        return text(next(p for p in self.choose(1035, choice) if daily.mid(p) == 227))

    def wear(self, kind, slot):
        p = self.a.progression
        item = self.items()[kind]
        replies = self.call(self.a, 803, item['page'], item['slot'], p.snapshot()['equipment_page'], slot)
        self.assertNotIn(98, [daily.mid(reply) for reply in replies])

    def test_normal_purchase_through_material_supply_preview_and_two_upgrades(self):
        p = self.immortal()
        self.set_points(5500)
        _, shelf = self.native_exchange(4101)
        self.assertFalse({12144, 12346}.intersection(shelf))
        self.purchase(11942)
        self.purchase(11943)
        self.supply('腰带', '领用普通升上品腰带指引')
        self.supply('腰带', '领用寒冰木制作指引×10')
        with p.transaction() as db:
            give(db, p, 1509, 2)
            give(db, p, 1519, 1)
        self.assertEqual([daily.mid(pkt) for pkt in self.open_guide(6436)], [192])
        self.assertEqual([daily.mid(pkt) for pkt in self.combine([(6436, 1), (1519, 1)])], [98])
        self.assertEqual(self.items()[6436]['amount'], 10)
        before = p.snapshot()['gold']
        self.assertIn(786, [daily.mid(pkt) for pkt in self.combine([(6436, 1), (1509, 1)])])
        self.assertEqual(p.snapshot()['gold'], before - 1000)
        self.assertEqual(self.items()[6427 + 4]['amount'], 1)
        self.assertEqual([daily.mid(pkt) for pkt in self.combine([(6436, 1), (1509, 1)])], [98])
        self.assertEqual(p.snapshot()['gold'], before - 1000)
        with p.transaction() as db:
            give(db, p, 6431, 59)
        self.supply('护心镜', '领用普通升上品护心镜指引')
        self.supply('腰带', '领用上品升精致腰带指引')

        expected = ('#W【等级需求】110', '#W【敏捷需求】139', '#Y防御+178 #Y敏捷+7', '#c808080[2]根骨+29', '【本机规则】')
        quote = self.quote(11942)
        self.assertTrue(all(term in quote for term in expected))
        self.assertIn('【品相】上品', quote)
        self.assertIn('寒冰木×23', quote)
        self.assertEqual([daily.mid(pkt) for pkt in self.open_guide(6585)], [200])
        before = p.snapshot()['gold']
        self.assertEqual([daily.mid(pkt) for pkt in self.combine([(6585, 1), (11942, 1), (6431, 22)])], [98])
        self.assertEqual(p.snapshot()['gold'], before)
        self.assertIn(11942, self.items())
        self.assertIn(786, [daily.mid(pkt) for pkt in self.combine([(6585, 1), (11942, 1), (6431, 23)])])
        self.assertNotIn(11942, self.items())
        upper = self.items()[12144]['id']
        delivered = text(p.item_description(upper))
        self.assertTrue(all(term in delivered for term in (*expected, '【品相】上品')))
        saved = p.snapshot()['equipment'][upper]
        self.assertEqual((saved['grade'], saved['requirements']['sanjie_suit'], saved['rule_version']), (12, 947051, VERSION))

        self.open_guide(6582)
        self.combine([(6582, 1), (11943, 1), (6431, 23)])
        self.assertEqual(p.snapshot()['gold'], before - 2*6050)
        root = p.snapshot()['cor']
        self.wear(12145, 7)
        self.wear(12144, 6)
        self.assertEqual(p.snapshot()['cor'], root + 29)
        self.assertIn('#c00FFFF[2]根骨+29', text(p.item_description(upper)))

        self.call(self.a, 803, p.snapshot()['equipment_page'], 6, 8, -1)
        quote = self.quote(12144)
        self.assertIn('【品相】精致', quote)
        self.assertIn('寒冰木×14', quote)
        self.open_guide(6586)
        self.combine([(6586, 1), (12144, 1), (6431, 14)])
        self.assertEqual(p.snapshot()['gold'], before - 3*6050)
        fine = self.items()[12346]['id']
        self.assertEqual(p.snapshot()['equipment'][fine]['requirements']['sanjie_suit'], 947055)
        self.wear(12346, 6)
        self.assertEqual(p.snapshot()['cor'], root)
        self.assertIn('#c808080[2]根骨+29', text(p.item_description(fine)))

    def test_rough_weapon_upgrade_keeps_the_role_and_ordinary_wear_requirements(self):
        p = self.immortal()
        self.set_points(5000)
        self.purchase(18447)
        with p.transaction() as db:
            give(db, p, 6575, 1)
            give(db, p, 6430, 37)
        self.open_guide(6575)
        self.combine([(18447, 1), (6575, 1), (6430, 37)])
        item = self.items()[18455]
        actual = p.snapshot()['equipment'][item['id']]
        base = LUYI['goods']['18451']['equipment']
        self.assertEqual(actual['properties'], base['properties'])
        self.assertEqual(actual['requirements'], profile_requirements(dict(base, sanjie_suit=947051)))
        self.assertEqual(actual['role'], '夜蛟')
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=109 WHERE id=?', (p.cid,))
        self.assertIn(98, [daily.mid(pkt) for pkt in self.call(self.a, 803, item['page'], item['slot'], 1, 4)])

    def test_ordinary_gem_merge_rejects_mixed_duplicate_and_stale_requests(self):
        p = self.immortal()
        npc = GEM_NPC[1]

        def supply(name):
            reply = self.choose_label(self.talk(*GEM_NPC), npc, '领用一级微瑕宝石（本机）')
            reply = self.choose_label(reply, npc, name)
            self.assertIn(786, [daily.mid(pkt) for pkt in self.choose_label(reply,npc,f'领用{name}×2')])

        def open_session():
            response = self.choose_label(self.talk(*GEM_NPC), npc, '合成微瑕宝石')
            pkt = next(pkt for pkt in response if daily.mid(pkt)==1238)
            r = MessageReader(pkt[3:])
            nonce = r.integer()
            r.finish()
            return nonce

        def submit(session, left, right):
            raw = bytes([2]) + string_field(str(left)) + string_field(str(right)) + number(session)
            response = self.a.receive(1033, MessageReader(raw))
            return response if isinstance(response,tuple) else (response,) if response else ()

        supply('微瑕红宝石')
        supply('微瑕绿宝石')
        red = [r['id'] for r in p.snapshot()['items'] if r['type']==1500]
        green = [r['id'] for r in p.snapshot()['items'] if r['type']==1505]
        self.assertIn(98, [daily.mid(pkt) for pkt in submit(open_session(),red[0],green[0])])
        self.assertIn(98, [daily.mid(pkt) for pkt in submit(open_session(),red[0],red[0])])
        self.assertEqual(len([r for r in p.snapshot()['items'] if r['type']==1500]),2)
        session = open_session()
        self.assertIn(786, [daily.mid(pkt) for pkt in submit(session,*red)])
        submit(session,*red)
        self.assertEqual(len([r for r in p.snapshot()['items'] if r['type']==1501]),1)
        self.assertEqual(len([r for r in p.snapshot()['items'] if r['type']==1505]),2)
        with p.transaction() as db:
            give(db,p,1524,2)
        max_grade = [r['id'] for r in p.snapshot()['items'] if r['type']==1524]
        self.assertIn(98, [daily.mid(pkt) for pkt in submit(open_session(),*max_grade)])
        self.assertEqual(len([r for r in p.snapshot()['items'] if r['type']==1524]),2)
