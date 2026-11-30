import unittest

from native946_guardian_magic import combat_skills, prepared, skills_packet
from native946_guardian_reactions import RULES as PASSIVES
from native946_guardian_stunts import RULES
from native946_login import MessageReader
from native946_neidan_legacy import ACTIVE as ACTIVE_PILLS
from native946_role_battle import Runtime, nums
from test_native946_innate_effects import AlwaysProc, fighter
from test_native946_skillbooks import BasicBookTests as BookFixture


def messages(replies):
    return replies if isinstance(replies, tuple) else (replies,)


def read_skills(reader):
    skills = []
    for _ in range(reader.take(1)[0]):
        reader.string()
        reader.string()
        skills.append(reader.integer())
    return skills


def cast_targets(rows, skill):
    groups = []
    for row in rows:
        if row[:3] != nums(2157):
            continue
        reader = MessageReader(row[3:])
        reader.integer()
        reader.integer()
        targets = [reader.integer() for _ in range(reader.take(1)[0])]
        if reader.integer() == skill:
            groups.append(targets)
        reader.finish()
    return groups


class GuardianCommandTests(unittest.TestCase):
    setUp = BookFixture.setUp
    send = BookFixture.send

    def test_owned_guangmu_skill_reaches_both_lists_and_native_cast(self):
        sid = self.s.acquire(3403, 'command:guangmu')
        with self.p.transaction() as db:
            db.execute('UPDATE summons SET fight=0 WHERE character_id=?',(self.p.cid,))
            db.execute('UPDATE summons SET fight=1,level=100 WHERE id=?',(sid,))
        self.assertEqual(combat_skills(self.s.get(sid)), [])
        self.send(763,sid,4970)
        entry = self.g.begin_battle()
        pet = self.g.battle['pet']
        self.assertEqual(pet['id'],sid)
        self.assertIn(skills_packet(pet),entry)
        reader = MessageReader(next(row for row in entry if row[:3]==nums(2149)
                                    and MessageReader(row[3:]).integer()==sid)[3:])
        self.assertEqual(reader.integer(),sid)
        self.assertEqual(read_skills(reader),[4970])
        reader.finish()
        auto = MessageReader(self.send(2757)[3:])
        auto.integer()
        read_skills(auto)
        self.assertEqual(read_skills(auto),[4970])
        auto.integer()
        auto.finish()
        self.send(2178,1)
        mana=pet['mp']
        self.assertEqual(cast_targets(messages(self.send(2183,9,4970,0)),4970),[[900002]])
        self.assertEqual(self.g.battle['pet']['mp'],mana-100)

    def test_fire_souls_and_fire_spell_damage_use_native_ids(self):
        caster=fighter(1,4,(4970,4971))
        caster.update(mp=3000,mpmax=3000)
        targets=[fighter(n,3) for n in range(10,17)]
        for target in targets:
            target.update(kind='enemy',hp=100000,hpmax=100000)
        targets[1]['mp']=0
        runtime=Runtime({1:caster,**{f['id']:f for f in targets}},{},1,AlwaysProc(),{})
        runtime.guardian_cast(self.g,caster,10,4970)
        self.assertEqual(cast_targets(runtime.out,4970),[[10,11,12,13,14]])
        self.assertIn(nums(2130,1,418,0),runtime.out)
        self.assertEqual(caster['role_stacks']['4971'],1)
        self.assertLess(targets[0]['mp'],1000)
        self.assertLess(targets[1]['hp'],targets[0]['hp'])
        runtime.guardian_cast(self.g,caster,10,4970)
        self.assertEqual(caster['role_stacks']['4971'],1)
        runtime.round=2
        runtime.guardian_cast(self.g,caster,10,4970)
        self.assertEqual(caster['role_stacks']['4971'],2)
        runtime.round=3
        runtime.out.clear()
        runtime.guardian_cast(self.g,caster,10,4970)
        self.assertEqual(cast_targets(runtime.out,4970),[list(range(10,17))])
        self.assertIn(nums(2138,1,418),runtime.out)
        self.assertEqual(caster['role_stacks'].get('4971',0),0)
        self.assertEqual(caster['mp'],2600)

    def test_water_souls_clear_haste_and_block_reapplication(self):
        caster, target = fighter(1,4,(4968,4969)), fighter(2,3)
        runtime=Runtime({1:caster,2:target},{},1,AlwaysProc(),{})
        for round_number in (1,2,3):
            runtime.round=round_number
            runtime.buff(target,'initiative',100,4,123)
            runtime.guardian_cast(self.g,caster,2,4968)
            self.assertEqual(target['initiative'],100)
        self.assertIn(nums(2130,1,417,0),runtime.out)
        self.assertIn(nums(2138,1,417),runtime.out)
        self.assertIn(nums(2130,2,416,0),runtime.out)
        self.assertEqual(target['ReSeal'],-150)
        runtime.buff(target,'initiative',100,4,123)
        self.assertEqual(target['initiative'],100)
        runtime.round=5
        runtime.begin_round()
        runtime.buff(target,'initiative',100,4,123)
        self.assertEqual(target['initiative'],200)

    def test_staged_skills_are_all_sent_with_their_own_cast_ids(self):
        for skill, rule in RULES.items():
            with self.subTest(skill=skill):
                caster=fighter(1,4,(skill,))
                caster.update(mp=30000,mpmax=30000,hp=40000,hpmax=40000)
                allies=[fighter(n,4) for n in (2,3)]
                allies[0]['hp']=0 if rule.get('revive') else 1
                enemies=[fighter(n,3) for n in range(4,13)]
                runtime=Runtime({unit['id']:unit for unit in [caster,*allies,*enemies]},
                                {},1,AlwaysProc(),{})
                expected=prepared(caster,skill)
                target=2 if rule.get('side')=='ally' else 4
                self.assertEqual([row['skill_id'] for row in combat_skills(caster)],[skill])
                runtime.guardian_cast(self.g,caster,target,skill)
                self.assertEqual(caster['mp'],30000-expected['mana'])
                self.assertTrue(cast_targets(runtime.out,skill))

    def test_medicine_reversal_is_an_active_debuff(self):
        from native946_role_battle import medicine_delta
        caster,target=fighter(1,4,(322,)),fighter(2,3)
        runtime=Runtime({1:caster,2:target},{},1,AlwaysProc(),{})
        runtime.attack(caster,target)
        self.assertNotIn('medicine_reversal',target['controls'])
        runtime.guardian_cast(self.g,caster,2,322)
        self.assertEqual(cast_targets(runtime.out,322),[[2]])
        self.assertIn(nums(2130,2,5802,0),runtime.out)
        self.assertEqual(medicine_delta(target,'hp','hpmax',200,1),-100)

    def test_mana_transfer_uses_the_animated_ally_and_only_available_mana(self):
        for no_mana, expected in ((0, 20), (1, 0)):
            with self.subTest(no_mana=no_mana):
                caster, ally = fighter(1, 4, (321,)), fighter(2, 4)
                caster.update(mp=120, mpmax=1000)
                ally.update(mp=0, mpmax=1000, controls={'no_mana': no_mana})
                runtime = Runtime({1: caster, 2: ally}, {}, 1, AlwaysProc(), {})
                runtime.guardian_cast(self.g, caster, 0, 321)
                self.assertEqual(cast_targets(runtime.out, 321), [[2]])
                self.assertEqual((caster['mp'], ally['mp']), (20 - expected, expected))

    def test_misdirected_book_fire_spell_emits_only_miss_for_protected_target(self):
        caster, source, enemy = fighter(1, 4), fighter(2, 3), fighter(3, 3)
        caster['learned_books'] = [dict(skill=338, level=20)]
        runtime = Runtime({1: caster, 2: source, 3: enemy}, {}, 1, AlwaysProc(), {})
        runtime.apply_misdirection(source, caster)
        runtime.guardian_cast(self.g, caster, 3, 338)
        self.assertEqual(cast_targets(runtime.out, 338), [[2, 3]])
        self.assertIn(nums(2144, 2), runtime.out)
        self.assertNotIn(nums(2162, 2, 1), runtime.out)
        self.assertIn(nums(2162, 3, 1), runtime.out)
        self.assertEqual(source['hp'], 10000)
        self.assertLess(enemy['hp'], 10000)

    def test_shared_revive_keeps_the_explicit_dead_ally_target(self):
        from test_native946_wilderness_party import WildernessPartyTests

        fixture=WildernessPartyTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        battle=fixture.battle(pet=True)
        a,b=(game.character['id'] for game in fixture.games)
        pet=battle.current_pet(a)
        pet.update(innate_skills=[dict(stunt_id=4899)],mp=1000,mpmax=1000,initiative=100000)
        fighters=battle.state['fighters']
        fighters[a]['hp']=fighters[b]['hp']=0
        for enemy in battle.enemies():enemy['attack']=1
        fixture.call(fixture.b,2182,1)
        replies=(*fixture.call(fixture.a,2183,9,4899,b),*fixture.svc.drain(fixture.a))
        self.assertEqual(cast_targets(replies,4899),[[b]])
        self.assertEqual(fighters[a]['hp'],0)
        self.assertGreater(fighters[b]['hp'],0)
        self.assertEqual(pet['mp'],850)

    def test_legacy_active_pill_costs_energy_gate_and_origin_ids(self):
        for skill in sorted(ACTIVE_PILLS):
            with self.subTest(skill=skill):
                caster,target=fighter(1,4),fighter(2,3)
                pill=dict(kind=skill,level=70,rebirth=1,energy=1)
                caster['neidan']=[pill]
                r=Runtime({1:caster,2:target},{},1,AlwaysProc(),{})
                effect=prepared(caster,skill)
                cost=effect['source']
                stat=effect['destination']
                start=caster[cost]
                target_before=target[stat]
                self.assertEqual([row['skill_id'] for row in combat_skills(caster)],[skill])
                r.guardian_cast(self.g,caster,2,skill)
                self.assertEqual(cast_targets(r.out,skill),[[2]])
                self.assertEqual(caster[cost],start-effect['cost'])
                self.assertLess(target[stat],target_before)
                pill['energy']=0
                self.assertEqual(combat_skills(caster),[])
                with self.assertRaisesRegex(ValueError,'元气'):
                    prepared(caster,skill)

    def test_passive_rules_do_not_pollute_the_picker_and_run_the_lifecycle(self):
        for skill in sorted(PASSIVES):
            with self.subTest(skill=skill):
                caster=fighter(1,4,(skill,4153,4233))
                caster.update(mp=30000,mpmax=30000,hp=40000,hpmax=40000,role_special_entry=True,owner=2)
                units={1:caster,2:dict(fighter(2,4),kind='hero',hp=1000),
                       3:dict(fighter(3,4),hp=0),4:fighter(4,3),5:fighter(5,3)}
                self.assertEqual({row['skill_id'] for row in combat_skills(caster)},{4153,4233})
                runtime=Runtime(units,{},1,AlwaysProc(),{})
                runtime.begin_round()
                runtime.guardian_cast(self.g,caster,4,4233)
                if units[4]['hp']>0:
                    runtime.attack(caster,units[4])
                    runtime.attack(units[4],caster)
                    runtime.group(units[4],[caster],44)
                    runtime.damage(units[4],caster,100,'fire')
                    runtime.control(units[4],caster,'seal',base=900)
                    runtime.end()
                runtime.end_round()


if __name__=='__main__':
    unittest.main()
