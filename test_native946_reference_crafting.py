"""Real production, cold saves, ownership, equip effects and atomic replay."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from random import Random
from pathlib import Path
import json,unittest
from unittest.mock import patch

from native946_crafting import Crafting,MAKE,REFRESH,MAKE_FTR,REFRESH_FTR
from native946_equipment import DATA,roll
from native946_gameplay import NativeGameplay
from native946_progression import Progression
from native946_storage import StorageBusy
import test_native946_crafting as craft_fixtures
from test_native946_npc_services import mid


class ReferenceProductionTests(unittest.TestCase):
    setUp=craft_fixtures.CraftingTests.setUp;prepare=craft_fixtures.CraftingTests.prepare;send=craft_fixtures.CraftingTests.send
    open=craft_fixtures.CraftingTests.open;snapshot=craft_fixtures.CraftingTests.snapshot
    send_array=craft_fixtures.CraftingTests.send_array

    def rows(self,table):
        with self.game.progression.transaction(write=False) as db:return [dict(r) for r in db.execute('SELECT * FROM '+table)]

    def produce(self):
        recipe,ids=self.prepare();response=self.send(MAKE,*ids,0)
        self.assertIn(791,[mid(p) for p in response]);return recipe,ids,self.game.last_event['item_id']

    def test_upgrade_consumes_exact_inputs_and_saves_generated_instance(self):
        recipe,ids,iid=self.produce();state=self.snapshot()
        self.assertEqual(state['wallet']['gold'],93000)
        self.assertNotIn(ids[0],{r['id'] for r in state['items']})
        self.assertEqual({r['id']:r['amount'] for r in state['items'] if r['id'] in ids[1:]},{ids[1]:4,ids[2]:4})
        gear=self.game.progression.snapshot()['equipment'][iid]
        self.assertEqual((gear['grade'],gear['role'],gear['slot']),(11,'易水寒',4))
        self.assertTrue(760<=gear['properties']['攻击']<=1140)
        self.assertEqual(len(self.rows('native_craft_orders')),1)

    def test_level_13_screenshot_gear_through_native_upgrade_recast_and_wear(self):
        from native946_equipment import bonuses
        from native946_login import MessageReader

        cases = [
            (1, 18681, 18691, 6111, 4, {'攻击':340, '加强震慑':8.0}),
            (3, 5045, 5046, 6111, 1, {'最大气血':80, '加强震慑':4.0, '抗混乱':18, '抗雷法':85}),
            (4, 7294, 7295, 6112, 5, {'速度':130, '敏捷':9, '抗封印':8, '抗雷法':30}),
            (5, 5289, 5290, 6111, 3, {'最大气血':160, '防御':240, '加强震慑':4.0, '抗混乱':18, '抗雷法':50}),
            (6, 5265, 5266, 6112, 2, {'最大气血':400, '最大法力':400, '根骨':8, '抗封印':9, '抗雷法':60}),
        ]
        p = self.game.progression
        self.game.character.update(role_id=204, race=2, sex=2)
        with p.transaction() as db:
            db.execute('UPDATE characters SET role_id=204,race=2,sex=2,level=89,gold=200000 WHERE id=?', (p.cid,))
            db.execute('UPDATE progression SET cor=335 WHERE character_id=?', (p.cid,))
            db.execute('DELETE FROM inventory WHERE character_id=?', (p.cid,))
        self.send(3597)
        worn = []
        for workshop, source_type, result_type, medicine, part, properties in cases:
            with self.subTest(kind=result_type):
                with p.transaction() as db:
                    db.execute('INSERT INTO native_workshops(character_id,workshop_id,rank) VALUES(?,?,5)',
                               (p.cid, workshop))
                    source, jade, drug = [db.execute(
                        'INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,8,?,?)',
                        (p.cid, kind, slot, amount)).lastrowid
                        for slot, (kind, amount) in enumerate(((source_type,1),(6109,2),(medicine,2)), 1)]
                self.assertIn(220, [mid(reply) for reply in self.open(workshop)])
                upgrade = self.send_array(MAKE_FTR, source, [jade], drug)
                self.assertIn(791, [mid(reply) for reply in upgrade])
                item_id = self.game.last_event['item_id']
                with p.transaction() as db:
                    db.execute('UPDATE inventory SET type=6108 WHERE id=?', (jade,))
                recast = self.send_array(REFRESH_FTR, item_id, [jade], drug)
                self.assertIn(791, [mid(reply) for reply in recast])
                item_id = self.game.last_event['item_id']
                snap = p.snapshot()
                self.assertEqual(next(item['type'] for item in snap['items'] if item['id'] == item_id), result_type)
                gear = snap['equipment'][item_id]
                self.assertEqual((gear['grade'], gear['durability'], gear['max_durability']), (13, 450, 450))
                self.assertEqual(gear['properties'], properties)
                self.assertEqual(gear['requirements'].get('根骨'), 335 if part in (1,3,4) else None)
                reply = self.send(808, item_id, 0)
                self.assertEqual(mid(reply), 791)
                reader = MessageReader(reply[3:])
                self.assertEqual(reader.integer(), item_id)
                tooltip = reader.string().decode('gb18030')
                for line in ('【等级】13','【等级要求】90','【耐久】450/450',
                             *(f"{name}+{value}{'%' if name == '加强震慑' else ''}" for name, value in properties.items())):
                    self.assertIn(line, tooltip)
                with self.assertRaisesRegex(ValueError, '等级或转生'):
                    p.move_item(item_id, 1, part)
                p.move_item(item_id, 8, 5 + part)
                worn.append((item_id, part))

        with p.transaction() as db:
            db.execute('UPDATE characters SET level=90 WHERE id=?', (p.cid,))
        fresh = Progression(self.path, 'npc_owner', p.cid)
        for item_id, part in worn:
            fresh.move_item(item_id, 1, part)
        snap = fresh.snapshot()
        core, direct, resist = bonuses(snap['items'], snap['equipment'])
        self.assertEqual(core, dict(cor=8,mag=0,strength=0,speed=9))
        self.assertEqual(direct, dict(hpmax=640,mpmax=400,attack=340,defense=240,initiative=130))
        self.assertEqual(resist, dict(RoleLineupShock=160, ReDisorder=360, ReSeal=170, ReThunder=225))

    def test_all_f1_level_13_profiles_are_reachable_from_both_workshop_operations(self):
        from native946_crafting import META, WORKSHOPS, recipe_types
        from native946_equipment import CRAFTING_F1, CRAFTING_SAMPLES, ALIASES, CORE, DIRECT, FLAT_SECONDARY, PERCENT

        def source_role(meta):
            return meta['desc'].partition('【装备角色】')[2].split('#r', 1)[0].replace('、', ',')

        p = self.game.progression
        self.prepare(rank=5)
        self.game.character.update(role_id=204, race=2, sex=2)
        with p.transaction() as db:
            db.execute('DELETE FROM inventory WHERE character_id=?', (p.cid,))
            db.executemany('INSERT OR REPLACE INTO native_workshops(character_id,workshop_id,rank) VALUES(?,?,5)',
                           [(p.cid, workshop) for workshop in range(1, 8)])
            source, jade, drug = [db.execute(
                'INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,8,?,1)',
                (p.cid, kind, slot)).lastrowid for slot, kind in enumerate((5033,6109,6110), 1)]
        medicines = dict(力量=6110, 根骨=6111, 敏捷=6112, 灵性=6113, 均衡=6114)
        craft = Crafting(self.game)
        count = fixed_count = 0
        for index, entry in CRAFTING_F1['recipes'].items():
            recipe = WORKSHOPS['recipes'][int(index)]
            sample = CRAFTING_SAMPLES['profiles'].get(index)
            craft.open(recipe['zuofang_id'], from_npc=True)
            for role, group in entry['roles'].items():
                previous = next(int(kind) for kind, meta in META.items()
                                if meta['icon'] == recipe['material_shape_1'] and source_role(meta) == role)
                variant = next(kind for kind in reversed(recipe_types(recipe)) if source_role(META[str(kind)]) == role)
                for direction, expected in group['directions'].items():
                    with self.subTest(recipe=entry['name'], role=role, direction=direction):
                        count += 1
                        fixed = sample and sample['role'] == role and sample['medicine'] == medicines[direction]
                        fixed_count += bool(fixed)
                        for request, source_type, material_type in ((MAKE, previous, 6109), (REFRESH, variant, 6108)):
                            with p.transaction() as db:
                                db.executemany('UPDATE inventory SET type=? WHERE id=?',
                                               [(source_type,source),(material_type,jade),(medicines[direction],drug)])
                            profile = craft.quote(request, source, [jade], drug, 0, production=True)['profile']
                            self.assertEqual((profile['native_help'], profile['level'], profile['need']),
                                             (expected['native_help'], 90, {'balanced':270} if direction=='均衡' else {direction:335}))
                            self.assertEqual(profile['role'], role)
                            if fixed:
                                self.assertEqual(profile, dict(sample, rule_version=CRAFTING_SAMPLES['version']))
                            else:
                                self.assertEqual(profile['rows'], expected['rows'])
                                self.assertEqual(profile['native_type'], group['native_type'] if request == MAKE else variant)
                        for seed in range(8):
                            for name, value in roll(expected, Random(seed)).items():
                                self.assertIn(ALIASES.get(name,name), CORE | DIRECT | PERCENT | FLAT_SECONDARY)
                                self.assertTrue(any(choice['name']==name
                                    and choice['low']/choice.get('divisor',1)<=value<=choice['high']/choice.get('divisor',1)
                                    for row in expected['rows'] for choice in row))
        self.assertEqual((count, fixed_count), (180, 3))

    def test_all_witch_directions_use_the_native_role_and_item_in_both_operations(self):
        from native946_crafting import META, WORKSHOPS, recipe_types
        from native946_equipment import CRAFTING_WITCH, ALIASES, CORE, DIRECT, FLAT_SECONDARY, PERCENT

        cases = [(61, 20187, 20206), (66, 20683, 20702), (110, 20237, 20256), (115, 20733, 20752),
                 (120, 20417, 20418), (124, 20317, 20318), (143, 20457, 20458), (147, 20357, 20358),
                 (268, 25985, 26004), (275, 25935, 25954)]
        p = self.game.progression
        self.prepare(rank=5)
        with p.transaction() as db:
            db.execute('DELETE FROM inventory WHERE character_id=?', (p.cid,))
            db.executemany('INSERT OR REPLACE INTO native_workshops(character_id,workshop_id,rank) VALUES(?,?,5)',
                           [(p.cid, workshop) for workshop in (1, 2, 3, 5)])
            source, jade, drug = [db.execute(
                'INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,8,?,1)',
                (p.cid, kind, slot)).lastrowid for slot, kind in enumerate((20187,6109,6110), 1)]
        craft = Crafting(self.game)
        medicines = dict(力量=6110, 根骨=6111, 敏捷=6112, 灵性=6113, 均衡=6114)
        for index, previous, result in cases:
            recipe = WORKSHOPS['recipes'][index]
            spec = CRAFTING_WITCH['recipes'][str(index)]
            variant = next(kind for kind in recipe_types(recipe) if kind != result and spec['role'] ==
                           META[str(kind)]['desc'].partition('【装备角色】')[2].split('#r', 1)[0].replace('、', ','))
            craft.open(recipe['zuofang_id'], from_npc=True)
            for direction, medicine in medicines.items():
                with self.subTest(recipe=recipe['result_name'], direction=direction):
                    for request, source_type, material, output in ((MAKE, previous, 6109, result),
                                                                    (REFRESH, variant, 6108, variant)):
                        with p.transaction() as db:
                            db.executemany('UPDATE inventory SET type=? WHERE id=?',
                                           [(source_type,source),(material,jade),(medicine,drug)])
                        profile = craft.quote(request, source, [jade], drug, 0, production=True)['profile']
                        self.assertEqual((profile['native_type'], profile['role'], profile['level'], profile['native_race']),
                                         (output, spec['role'], 90, 7))
                        self.assertEqual(profile['need'], {'balanced':270} if direction=='均衡' else {direction:335})
                        self.assertEqual(profile['rule_version'], CRAFTING_WITCH['version'])
                    for row in profile['rows']:
                        for choice in row:
                            name = choice['name']
                            self.assertIn(ALIASES.get(name, name), CORE | DIRECT | PERCENT | FLAT_SECONDARY)
                            self.assertLessEqual(choice['low'], choice['high'])

    def test_witch_workshop_persists_combat_stats_and_wear_requirements(self):
        from native946_equipment import CRAFTING_WITCH, bonuses
        from native946_login import MessageReader

        class MinimumRoll:
            def choice(self, values): return values[0]
            def randint(self, low, high): return low

        p = self.game.progression
        self.game.character.update(role_id=701, race=7, sex=2)
        with p.transaction() as db:
            db.execute('UPDATE characters SET role_id=701,race=7,sex=2,level=89,gold=200000 WHERE id=?', (p.cid,))
            db.execute('UPDATE progression SET mag=335,cor=269 WHERE character_id=?', (p.cid,))
            db.execute('INSERT INTO native_workshops(character_id,workshop_id,rank) VALUES(?,2,5)', (p.cid,))
            db.execute('DELETE FROM inventory WHERE character_id=?', (p.cid,))
            source, jade, drug = [db.execute(
                'INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,8,?,2)',
                (p.cid, kind, slot)).lastrowid for slot, kind in enumerate((20237,6109,6113), 1)]
            db.execute('UPDATE inventory SET amount=1 WHERE id=?', (source,))
        self.send(3597)
        self.assertIn(220, [mid(reply) for reply in self.open(2)])
        with patch('native946_crafting.Random', return_value=MinimumRoll()):
            self.assertIn(791, [mid(reply) for reply in self.send_array(MAKE_FTR, source, [jade], drug)])
        item = self.game.last_event['item_id']
        fresh = Progression(self.path, 'npc_owner', p.cid)
        saved = fresh.snapshot()['equipment'][item]
        self.assertEqual(saved['rule_version'], CRAFTING_WITCH['version'])
        self.assertEqual(saved['properties'], {'攻击':272, '加强消融':26})
        response = self.send(808, item, 0)
        self.assertEqual(mid(response), 791)
        reader = MessageReader(response[3:])
        self.assertEqual(reader.integer(), item)
        tooltip = reader.string().decode('gb18030')
        for line in ('【需要灵性】335', '【等级要求】90级', '【加强消融】26'):
            self.assertIn(line, tooltip)
        self.assertNotIn('【加强消融】26%', tooltip)
        with self.assertRaisesRegex(ValueError, '等级或转生'):
            fresh.move_item(item, 1, 4)
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=90 WHERE id=?', (p.cid,))
        fresh.move_item(item, 1, 4)
        snapshot = fresh.snapshot()
        _, direct, secondary = bonuses(snapshot['items'], snapshot['equipment'])
        self.assertEqual((direct['attack'], secondary['AddXiaorongRate']), (272, 260))
        fresh.move_item(item, 8, 1)
        with p.transaction() as db:
            db.executemany('UPDATE inventory SET type=? WHERE id=?', [(6108,jade),(6114,drug)])
        with patch('native946_crafting.Random', return_value=MinimumRoll()):
            self.assertIn(791, [mid(reply) for reply in self.send_array(REFRESH_FTR, item, [jade], drug)])
        item = self.game.last_event['item_id']
        with self.assertRaisesRegex(ValueError, '两项基础能力'):
            fresh.move_item(item, 1, 4)
        with p.transaction() as db:
            db.execute('UPDATE progression SET cor=270 WHERE character_id=?', (p.cid,))
        fresh.move_item(item, 1, 4)

    def test_f1_workshop_result_wear_conditions_and_attribute_units(self):
        from native946_equipment import CRAFTING_F1, bonuses
        from native946_login import MessageReader

        class MinimumRoll:
            def choice(self, values): return values[0]
            def randint(self, low, high): return low

        p = self.game.progression
        self.game.character.update(role_id=111, race=1, sex=1)
        with p.transaction() as db:
            db.execute('UPDATE characters SET role_id=111,race=1,sex=1,level=89,gold=100000 WHERE id=?', (p.cid,))
            db.execute('UPDATE progression SET strength=335,cor=269,mag=1,speed=1 WHERE character_id=?', (p.cid,))
            db.execute('INSERT INTO native_workshops(character_id,workshop_id,rank) VALUES(?,1,5)', (p.cid,))
            db.execute('DELETE FROM inventory WHERE character_id=?', (p.cid,))
            source, jade, medicine = [db.execute(
                'INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,8,?,?)',
                (p.cid, kind, slot, amount)).lastrowid
                for slot, (kind, amount) in enumerate(((5598,1),(6109,2),(6110,2)), 1)]
        self.send(3597)
        self.open()
        with patch('native946_crafting.Random', return_value=MinimumRoll()):
            result = self.send_array(MAKE_FTR, source, [jade], medicine)
        self.assertIn(791, [mid(reply) for reply in result])
        iid = self.game.last_event['item_id']
        saved = p.snapshot()['equipment'][iid]
        self.assertEqual(saved['rule_version'], CRAFTING_F1['version'])
        self.assertEqual(saved['properties'], {'攻击':840,'连击几率':14.4})
        reply = self.send(808, iid, 0)
        self.assertEqual(mid(reply), 791)
        reader = MessageReader(reply[3:])
        self.assertEqual(reader.integer(), iid)
        tooltip = reader.string().decode('gb18030')
        for line in ('【等级要求】90级','【需要力量】335','【攻击】840','【连击几率】14.4%'):
            self.assertIn(line, tooltip)
        with self.assertRaisesRegex(ValueError, '等级或转生'):
            p.move_item(iid, 1, 4)
        with p.transaction() as db:
            db.execute('UPDATE characters SET level=90 WHERE id=?', (p.cid,))
        p.move_item(iid, 1, 4)
        snap = p.snapshot()
        _, direct, secondary = bonuses(snap['items'], snap['equipment'])
        self.assertEqual(direct['attack'], 840)
        self.assertEqual((secondary['DoubleRate'],secondary['EquipComboChance']), (144,144))
        p.move_item(iid, 8, 1)
        with p.transaction() as db:
            db.executemany('UPDATE inventory SET type=? WHERE id=?', [(6108,jade),(6114,medicine)])
        result = self.send_array(REFRESH_FTR, iid, [jade], medicine)
        self.assertIn(791, [mid(reply) for reply in result])
        iid = self.game.last_event['item_id']
        with self.assertRaisesRegex(ValueError, '两项基础能力'):
            p.move_item(iid, 1, 4)
        with p.transaction() as db:
            db.execute('UPDATE progression SET cor=270 WHERE character_id=?', (p.cid,))
        p.move_item(iid, 1, 4)

    def test_native_result_window_contains_old_and_new_descriptions_in_wire_order(self):
        recipe,ids=self.prepare();response=self.send(MAKE,*ids,0);iid=self.game.last_event['item_id']
        from native946_login import MessageReader
        result=next(p for p in response if mid(p)==5471);reader=MessageReader(result[3:])
        self.assertEqual(reader.integer(),iid);self.assertEqual((reader.integer(),reader.integer()),(0,0))
        old,new=reader.string().decode('gb18030'),reader.string().decode('gb18030');reader.finish()
        self.assertIn(recipe['material_base_name'],old);self.assertIn(recipe['result_name'],new);self.assertIn('【攻击】',new)

    def test_same_request_replays_after_cold_load_without_recharging(self):
        recipe,ids,iid=self.produce();before=self.snapshot();properties=self.rows('native_equipment')
        self.game.progression=Progression(self.path,'npc_owner',self.game.progression.cid)
        reply=self.send(MAKE,*ids,0)
        self.assertIn(98,[mid(p) for p in reply]);self.assertEqual(self.snapshot(),before)
        self.assertEqual(self.rows('native_equipment'),properties)

    def test_changed_payload_cannot_reuse_the_consumed_equipment(self):
        recipe,ids,iid=self.produce();before=self.snapshot()
        self.assertEqual(mid(self.send(MAKE,ids[0],ids[2],ids[1],0)),98)
        self.assertEqual(self.snapshot(),before)

    def test_recast_carries_settled_refinement_to_replacement(self):
        from native946_refinement import save, state
        recipe,ids,iid=self.produce()
        p=self.game.progression
        settled=dict(traits=[['DudsAttAll',10,1]],expires=0,lucky=0,attempts=2,pending={})
        with p.transaction() as db:
            db.execute('UPDATE inventory SET type=? WHERE id=?',(recipe['recast_items'][0][0],ids[1]))
            save(db,p.cid,iid,dict(settled,pending={'gear':'ordinary','traits':[]}))
        with self.assertRaises(ValueError):
            Crafting(self.game).produce(REFRESH,iid,ids[1],ids[2],0)
        with p.transaction() as db:save(db,p.cid,iid,settled)
        Crafting(self.game).produce(REFRESH,iid,ids[1],ids[2],0)
        replacement=self.game.last_event['item_id']
        with p.transaction(write=False) as db:
            self.assertEqual(state(db,p.cid,replacement),settled)
            self.assertFalse(state(db,p.cid,iid)['traits'])

    def test_locked_source_or_material_cannot_be_consumed_by_production(self):
        _,ids=self.prepare();p=self.game.progression
        for iid in ids:
            with p.transaction() as db:db.execute('INSERT INTO native_object_locks VALUES(?,\'item\',?,1,0)',(p.cid,iid))
            before=self.snapshot();self.assertEqual(mid(self.send(MAKE,*ids,0)),98);self.assertEqual(self.snapshot(),before)
            with p.transaction() as db:db.execute('DELETE FROM native_object_locks WHERE object_id=?',(iid,))

    def test_recast_changes_identity_and_charges_reference_cash_once(self):
        recipe,ids,iid=self.produce();p=self.game.progression
        with p.transaction() as db:db.execute('UPDATE inventory SET type=? WHERE id=?',(recipe['recast_items'][0][0],ids[1]))
        response=Crafting(self.game).produce(REFRESH,iid,ids[1],ids[2],0)
        self.assertIn(791,[mid(r) for r in response]);newid=self.game.last_event['item_id']
        self.assertNotEqual(newid,iid);self.assertEqual(p.snapshot()['gold'],90000)
        self.assertEqual([r['item_id'] for r in self.rows('native_equipment')],[newid])
        before=self.snapshot();Crafting(self.game).produce(REFRESH,iid,ids[1],ids[2],0)
        self.assertEqual(self.snapshot(),before)

    def test_failure_after_consumption_rolls_back_every_item_cash_and_receipt(self):
        recipe,ids=self.prepare();before=self.snapshot()
        with patch('native946_equipment.persist',side_effect=RuntimeError('fixture generation failure')):
            with self.assertRaises(RuntimeError):self.send(MAKE,*ids,0)
        self.assertEqual(self.snapshot(),before)
        self.assertEqual(self.rows('native_craft_orders'),[]);self.assertEqual(self.rows('native_equipment'),[])

    def test_reply_busy_after_commit_does_not_reroll_or_double_charge(self):
        recipe,ids=self.prepare()
        with patch.object(self.game.progression,'item_description',side_effect=StorageBusy('fixture rendering busy')):
            response=self.send(MAKE,*ids,0)
        kinds=[mid(p) for p in response]
        self.assertIn(5471,kinds);self.assertIn(786,kinds);self.assertIn(695,kinds)
        before=self.snapshot();gear=self.rows('native_equipment');self.send(MAKE,*ids,0)
        self.assertEqual(self.snapshot(),before);self.assertEqual(self.rows('native_equipment'),gear)
        self.assertEqual(before['wallet']['gold'],93000)

    def test_replayed_result_survives_busy_optional_panels_without_losing_new_item(self):
        _,ids,iid=self.produce();p=self.game.progression;before=self.snapshot()
        with patch.object(p,'attribute_packets',side_effect=StorageBusy('fixture optional panel busy')):
            response=self.send(MAKE,*ids,0)
        self.assertIn(5471,[mid(r) for r in response]);self.assertEqual(self.snapshot(),before)
        self.assertEqual(len(self.rows('native_craft_orders')),1)

    def test_insufficient_gold_and_unmapped_medicine_leave_all_inputs_intact(self):
        recipe,ids=self.prepare();p=self.game.progression
        with p.transaction() as db:db.execute('UPDATE characters SET gold=6999 WHERE id=?',(p.cid,))
        before=self.snapshot();self.assertEqual(mid(self.send(MAKE,*ids,0)),98);self.assertEqual(self.snapshot(),before)
        with p.transaction() as db:
            db.execute('UPDATE characters SET gold=100000 WHERE id=?',(p.cid,));db.execute('UPDATE inventory SET type=6114 WHERE id=?',(ids[2],))
        before=self.snapshot();self.assertEqual(mid(self.send(MAKE,*ids,0)),98);self.assertEqual(self.snapshot(),before)

    def test_produced_weapon_is_usable_and_removal_restores_base_damage(self):
        recipe,ids,iid=self.produce();p=self.game.progression
        with p.transaction() as db:db.execute('UPDATE characters SET role_id=111,race=1,sex=1 WHERE id=?',(p.cid,))
        before=p.snapshot()['attack'];amount=p.snapshot()['equipment'][iid]['properties']['攻击']
        p.move_item(iid,1,4);self.assertEqual(p.snapshot()['attack'],before+amount)
        from native946_login import MessageReader
        reader=MessageReader(p.item_description(iid)[3:]);self.assertEqual(reader.integer(),iid)
        self.assertIn('【攻击】'+str(amount),reader.string().decode('gb18030'))
        p.move_item(iid,8,1);self.assertEqual(p.snapshot()['attack'],before)

    def test_wrong_role_and_slot_cannot_equip_new_weapon(self):
        recipe,ids,iid=self.produce();before=self.snapshot()
        for slot in (1,4):
            with self.assertRaises(ValueError):self.game.progression.move_item(iid,1,slot)
        self.assertEqual(self.snapshot(),before)

    def test_parallel_replays_create_exactly_one_order_and_output(self):
        recipe,ids=self.prepare();other=NativeGameplay(dict(self.game.character),self.characters,lambda:())
        other.workshop_query_until=self.game.workshop_query_until
        other.workshop_production_session=deepcopy(self.game.workshop_production_session)
        from native946_codec import number
        from native946_login import MessageReader
        def call(game):return game.receive(MAKE,MessageReader(b''.join(number(n) for n in (*ids,0))))
        with ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(call,[self.game,other]))
        self.assertEqual(self.snapshot()['wallet']['gold'],93000)
        self.assertEqual(len(self.rows('native_craft_orders')),1);self.assertEqual(len(self.rows('native_equipment')),1)

    def test_all_profiles_stay_inside_reference_ranges_and_use_real_native_types(self):
        native=json.loads((Path(__file__).parent/'analysis/native-formulas-online-20261126/equip-data.json').read_text('utf8'))['Equip']
        for profiles in DATA['crafting']['profiles'].values():
            for value in profiles.values():
              for profile in value if isinstance(value,list) else [value]:
                limits={}
                for choices in profile['rows']:
                    for c in choices:limits.setdefault(c['name'],[]).append((c['low']/c.get('divisor',1),c['high']/c.get('divisor',1)))
                for seed in range(5):
                    for name,value in roll(profile,Random(seed)).items():
                        self.assertTrue(any(low<=value<=high for low,high in limits[name]))
                self.assertEqual(native[str(profile['native_type'])]['Index'],profile['slot'])


if __name__=='__main__':unittest.main()
