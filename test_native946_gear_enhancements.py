"""946 equipment enhancements with isolated NPC, protocol and saved-state checks."""

from time import time
from unittest import TestCase
from unittest.mock import patch

from native946_codec import number,packet
from native946_equipment import COMPLETION,persist
from native946_fobao import held_sockets
from native946_gear_enhancements import LOCAL, active_index, side, state
from native946_inventory_features import give
from native946_refinement import save as save_refine,state as refine
from test_native946_refinement import ids
import test_native946_refinement as fixture


class GearEnhancementTests(TestCase):
    setUp=fixture.RefinementTests.setUp
    approach=fixture.RefinementTests.approach
    p=fixture.RefinementTests.p
    request=fixture.RefinementTests.request
    visit=fixture.RefinementTests.visit
    amount=fixture.RefinementTests.amount
    cash=fixture.RefinementTests.cash

    def supply(self,kind,count=1):
        with self.p.transaction() as db:
            give(db,self.p,kind,count)
            return db.execute('SELECT id FROM inventory WHERE character_id=? AND type=? ORDER BY id DESC LIMIT 1',
                              (self.p.cid,kind)).fetchone()[0]

    def gear(self,kind,properties=None):
        native=COMPLETION['jing'].get(str(kind))
        slot,rank=(native['part'],native['rank']) if native else (1,12)
        with self.p.transaction() as db:
            page,position=self.p.free_bag_slot()
            item=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,1)',
                            (self.p.cid,kind,page,position)).lastrowid
            persist(db,self.p.cid,item,dict(reference_id=kind,grade=rank,slot=slot,role='全部',
                need={},level=1,rebirth=0,durability=1000,kind='境装备' if native else ''),properties or {'攻击':2500})
        return item

    def choose_where(self,npc,**fields):
        index=next(i for i,a in enumerate(self.game.dialog_actions,1)
                   if all(a.get(k)==v for k,v in fields.items()))
        return self.request(1032,bytes([index]),npc)

    def realm(self,tab):
        self.visit(2436,7630)
        self.assertIn(packet(3718,['number'],[tab]),self.choose_where(7630,kind='gear_enhancement',tab=tab))

    def test_native_smelt_exact_cost_shared_limit_and_base_bonus(self):
        self.cash(500000)
        iid=self.gear(21336)
        self.supply(47224,6)
        self.realm(4)
        self.assertEqual(self.request(4764,iid),packet(4763,['number']*4,[iid,0,0,0]))
        self.assertIn(98,ids(self.request(4765,iid)))
        self.assertEqual(self.amount(47224),6)
        self.supply(47221,3)
        for attempt in range(3):
            self.assertIn(4763,ids(self.request(4765,iid)))
            self.assertIn(4763,ids(self.request(4765,iid)))
            self.assertEqual(self.p.snapshot()['gold'],500000-(attempt+1)*100000)
            request,_,saved=self.game._last_realm_action
            self.game._last_realm_action=(request,0,saved)
        self.assertEqual(self.p.snapshot()['gold'],200000)
        self.assertEqual(self.amount(47224),0)
        with self.p.transaction(write=False) as db:
            self.assertEqual(state(db,iid)['smelt_level'],1)
        base=self.p.snapshot()['attack']
        self.p.move_item(iid,self.p.snapshot()['equipment_page'],4)
        self.assertEqual(self.p.snapshot()['attack']-base,2550)
        with self.p.transaction() as db:
            from native946_role_systems import day,save
            save(db,self.p.cid,'gear_smelt',{'count_day':day(),'count':20})
        second=self.gear(21394)
        self.assertIn(98,ids(self.request(4765,second)))

    def test_soul_charge_once_result_choice_battle_and_fragment_recovery(self):
        self.cash(600000)
        iid=self.gear(21336)
        fragments=self.supply(48308,10)
        self.assertNotIn(888,ids(self.request(807,0,fragments)))
        self.assertEqual((self.amount(48308),self.amount(47692)),(0,1))
        self.realm(3)
        with patch('native946_gear_enhancements.choice',return_value=2011):
            self.assertIn(3965,ids(self.request(3964,iid)))
            self.assertIn(3965,ids(self.request(3964,iid)))
        self.assertEqual(self.p.snapshot()['gold'],100000)
        self.assertIn(3979,ids(self.request(3966,iid,b'\x02')))
        self.assertIn(98,ids(self.request(3966,iid,b'\x02')))
        self.p.move_item(iid,self.p.snapshot()['equipment_page'],4)
        self.assertEqual(self.p.snapshot()['cultivation']['RealmRegenHp'],1)
        self.assertIn('再生'.encode('gb18030'),self.p.item_description(iid))

    def test_point_mastery_and_two_piece_947_bonus(self):
        self.cash(1000000)
        necklace,belt=self.gear(21360),self.gear(21366)
        self.supply(47576,13)
        self.supply(47221,30)
        self.realm(1)
        with patch('native946_gear_enhancements.choice',return_value='动如雷霆'):
            for item in (necklace,belt):
                self.assertIn(3719,ids(self.request(3716,item)))
        page=self.p.snapshot()['equipment_page']
        self.p.move_item(necklace,page,2)
        value=self.p.snapshot()
        self.p.move_item(belt,page,6)
        after=self.p.snapshot()
        self.assertEqual(after['attack']-value['attack'],2900)
        self.assertEqual(after['cultivation'].get('AttValue',0)-value['cultivation'].get('AttValue',0),400)
        self.realm(2)
        with patch('native946_gear_enhancements.randbelow',return_value=0):
            self.assertIn(3719,ids(self.request(3717,necklace)))
        self.assertEqual(self.p.snapshot()['attack']-after['attack'],24)
        self.assertEqual(self.amount(47576),0)

    def test_topology_switch_and_forge_copy_preserve_target_properties(self):
        self.cash(1500000)
        iid=self.gear(21336)
        self.supply(45857)
        self.supply(47222)
        with self.p.transaction() as db:
            save_refine(db,self.p.cid,iid,dict(traits=[['DudsAttAll',20,1]],expires=0,
                                              pending={},lucky=0,attempts=2))
        self.assertIn(4405,ids(self.request(4408,iid)))
        self.assertIn(4405,ids(self.request(4407,iid,2)))
        with self.p.transaction() as db:
            save_refine(db,self.p.cid,iid,dict(traits=[['DudsAttAll',50,1]],expires=0,
                                              pending={},lucky=0,attempts=3))
            db.execute('UPDATE native_equipment SET properties=? WHERE item_id=?',('{"攻击": 3000}',iid))
        self.visit(2436,7630)
        self.choose_where(7630,op='plans')
        self.choose_where(7630,copy='forge',op='list')
        self.choose_where(7630,copy='forge',op='quote',item=iid)
        self.assertNotIn(888,ids(self.choose_where(7630,copy='forge',op='copy',item=iid)))
        self.assertEqual(self.amount(45857),0)
        self.assertIn(4405,ids(self.request(4407,iid,1)))
        with self.p.transaction(write=False) as db:
            self.assertEqual(active_index(db,self.p.cid,iid),1)
            self.assertEqual(refine(db,self.p.cid,iid)['traits'],[['DudsAttAll',50,1]])
            self.assertEqual(side(state(db,iid),2)['traits']['traits'],[['DudsAttAll',50,1]])
        self.assertEqual(self.p.snapshot()['equipment'][iid]['properties']['攻击'],2500)
        self.visit(2436,7630)
        self.choose_where(7630,op='plans')
        self.choose_where(7630,copy='base',op='list')
        self.choose_where(7630,copy='base',op='quote',item=iid)
        self.assertIn(98,ids(self.choose_where(7630,copy='base',op='copy',item=iid)))
        self.assertEqual(self.amount(47222),1)
        with self.p.transaction() as db:
            from native946_role_systems import save
            save(db,self.p.cid,'gear_workshop',dict(energy=0,updated=int(time())-6000))
        self.assertNotIn(888,ids(self.choose_where(7630,copy='base',op='copy',item=iid)))
        self.assertEqual(self.amount(47222),0)
        self.assertIn(4405,ids(self.request(4407,iid,2)))
        self.assertEqual(self.p.snapshot()['equipment'][iid]['properties']['攻击'],2500)

    def test_fobao_native_typed_holes_inlay_wear_and_wrong_type_rollback(self):
        self.cash(100000)
        iid=self.gear(5001)
        treasure=self.supply(40005)
        wrong=self.supply(40003)
        with self.p.transaction() as db:
            db.execute('UPDATE characters SET level=110 WHERE id=?',(self.p.cid,))
        self.visit(2021,2708)
        self.assertIn(209,ids(self.choose_where(2708,kind='fobao',op='open')))
        with patch('native946_fobao.choice',return_value=1),patch('native946_fobao.randbelow',return_value=0):
            self.assertIn(211,ids(self.request(265,iid)))
        self.assertEqual(self.p.snapshot()['gold'],100000-LOCAL['fobao_open_cash'])
        self.visit(2021,2708)
        self.assertIn(208,ids(self.choose_where(2708,kind='fobao',op='inlay')))
        self.assertIn(98,ids(self.request(264,iid,b'\x01'+number(wrong))))
        self.assertEqual(self.amount(40003),1)
        self.assertIn(211,ids(self.request(264,iid,b'\x01'+number(treasure))))
        self.assertEqual(self.p.snapshot()['gold'],100000-LOCAL['fobao_open_cash']-2000)
        self.assertIn(98,ids(self.request(264,iid,b'\x01'+number(treasure))))
        with self.p.transaction(write=False) as db:
            self.assertEqual(held_sockets(db,iid),[{'seal':1,'gem':40005}])
        self.assertEqual(self.p.snapshot()['equipment'][iid]['max_durability'],1300)
        page=self.p.snapshot()['equipment_page']
        old=self.p.snapshot()['cultivation'].get('ReSeal',0)
        self.p.move_item(iid,page,1)
        self.assertEqual(self.p.snapshot()['cultivation'].get('ReSeal',0)-old,50)

    def test_dust_polishing_stage_and_output_type(self):
        from native946_fobao import TREASURES

        self.cash(25000)
        dusty=self.supply(40339)
        with self.p.transaction() as db:
            page,position=self.p.free_bag_slot()
            db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?, ?,1)',
                       (self.p.cid,6108,page,position))
            db.execute('UPDATE characters SET level=120 WHERE id=?',(self.p.cid,))
            db.execute('UPDATE cultivation_state SET rebirth=2 WHERE character_id=?',(self.p.cid,))
        self.visit(2021,2708)
        self.choose_where(2708,op='polish')
        self.choose_where(2708,op='polish_quote',item=dusty)
        self.assertNotIn(888,ids(self.choose_where(2708,op='polish_apply',item=dusty)))
        self.assertEqual(self.p.snapshot()['gold'],5000)
        self.assertEqual(self.amount(40339),0)
        self.assertEqual(self.amount(6108),0)
        result=next(TREASURES[row['type']] for row in self.p.snapshot()['items'] if row['type'] in TREASURES)
        self.assertEqual((result['seal'],result['quality']),(5,'佳品'))
