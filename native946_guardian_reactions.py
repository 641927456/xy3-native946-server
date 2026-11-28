"""Passive guardian effects at the shared 946 combat lifecycle hooks."""
from native946_guardian_stunts import DATA, ELEMENT, apply_status


RULES = {int(key): value for key, value in DATA['passives'].items()}
ELEMENT_FAMILIES = ('fire', 'water', 'wind', 'thunder')
ABSORPTION = {4714:'shock', 4715:'thunder', 4716:'fire', 4717:'poison', 4718:'water', 4719:'wind', 4727:'physical'}


def known(actor):
    return {row['stunt_id'] for row in actor.get('innate_skills',())}


def full_level_rule(kind):
    from native946_guardian_rules import DATA as GUARDIAN_RULES

    return GUARDIAN_RULES['skills'][str(kind)]['verified_constraints']['ascended_180']


def ascended_180_rule(entry):
    from native946_innate_effects import ascended_180

    if ascended_180(entry):
        return full_level_rule(entry['stunt_id'])
    return None


def stats(pet):
    ids=known(pet)
    for skill in ids.intersection(RULES):
        for field, amount in RULES[skill].get('stats',{}).items():
            pet[field] = pet.get(field,0) + amount
    if 4798 in ids:
        pet['attack'] += pet.get('strength',0)*RULES[4798]['strength_attack_multiplier']
    if 4799 in ids:
        pet['EquipElementDamage'] = pet.get('EquipElementDamage',0) + pet.get('mag',0)*RULES[4799]['spirit_spell_multiplier']


def chance(runtime, skill, field='chance'):
    return runtime.rng.randrange(1000) < RULES[skill][field]


def lowest(units):
    return min(units,key=lambda unit:(unit['hp'],unit['id']),default=None)


def restore_max_hp(runtime, pet, skill, amount):
    if amount <= 0:return
    before=sum(buff['amount'] for buff in pet['role_buffs'] if buff['key']=='hpmax' and buff['source']==skill)
    change=amount-before
    runtime.buff(pet,'hpmax',amount,source=skill,permanent=True,locked=True)
    pet['hp_limit']=min(pet['hpmax'],pet.get('hp_limit',pet['hpmax']-change)+change)
    pet['hp']=min(pet['hp_limit'],pet['hp']+max(0,change))
    runtime.bars(pet)


def owner(runtime, pet):
    hero=runtime.fighters.get(pet.get('owner'))
    return hero if hero and hero['kind']=='hero' and hero['camp']==pet['camp'] and not hero.get('removed') else None


def companion_spell(runtime, pet, target, percent):
    from native946_guardian_stunts import RULES as STAGED
    from native946_innate_effects import ACTIVE, elemental
    skill=next((entry['stunt_id'] for entry in pet.get('innate_skills',())
                if (ACTIVE.get(entry['stunt_id'],{}).get('element') in ELEMENT_FAMILIES
                    or STAGED.get(entry['stunt_id'],{}).get('spell','').split('_')[0] in ELEMENT_FAMILIES)),None)
    if skill is None:return
    family=ACTIVE[skill]['element'] if skill in ACTIVE else STAGED[skill]['spell']
    runtime.group(pet,[target],skill)
    elemental(runtime,pet,[target],skill,family,damage_per_mille=percent*10,active=False)
    runtime.end()


def entering(runtime, pet):
    from native946_role_battle import nums
    ids=known(pet)
    initial=pet.get('role_initial_speed',pet.get('initiative',0))
    if 4768 in ids:
        limit=min(RULES[4768]['entry_reduction_cap'],pet.get('strength',0))
        pet['role_lotus_entry_reduction']=limit
        runtime.buff(pet,'role_all_reduction',limit,source=4768,permanent=True,locked=True)
    for skill in (4771,4772):
        if skill in ids:
            rule=RULES[skill]
            runtime.buff(pet,'role_physical_stack',rule['physical_per_mille'],rule['rounds'],skill)
            if 'penetration_per_mille' in rule:
                runtime.buff(pet,'role_physical_penetration',rule['penetration_per_mille'],rule['rounds'],skill)
    if 4808 in ids:
        entry = next(row for row in pet['innate_skills'] if row['stunt_id'] == 4808)
        ascended = ascended_180_rule(entry)
        rule = ascended or RULES[4808]
        attack = pet.get('unmodified_attack', pet['role_initial_attack']) if ascended else pet['role_initial_attack']
        cap = attack * rule['attack_cap_percent'] // 100
        enemies = (unit for unit in runtime.living() if unit['camp'] != pet['camp']) if ascended else runtime.enemies(pet)
        hp_field = 'unmodified_hpmax' if ascended else 'hpmax'
        amount = sum(min(cap, unit.get(hp_field, unit['hpmax']) * rule['enemy_pet_hp_percent'] // 100)
                     for unit in enemies if unit['kind'] == 'pet')
        restore_max_hp(runtime,pet,4808,amount)
        runtime.buff(pet,'role_combo_chance',rule['combo_per_mille'],rule['rounds'],4808)
    if 4901 in ids:
        pet['role_fire_armor_base_hp']=pet['hpmax']
        pet['role_fire_armor_stacks']=1
        restore_max_hp(runtime,pet,4901,pet['hpmax']*RULES[4901]['hp_per_stack_percent']//100)
    if not pet.get('role_special_entry'):return
    if pet['hp']<=0:return
    hero=owner(runtime,pet)
    for skill in (4585,4584):
        if hero and skill in ids and chance(runtime,skill):
            runtime.group(pet,[hero],skill)
            runtime.buff(hero,'role_guardian_control_immunity',1,RULES[skill]['rounds'],skill,locked=True)
            runtime.end()
            break
    if 4617 in ids:
        runtime.buff(pet,'role_guardian_control_immunity',1,RULES[4617]['rounds'],4617,locked=True)
        runtime.buff(pet,'role_guardian_slow_immunity',1,RULES[4617]['rounds'],4617,locked=True)
    enemies=runtime.enemies(pet)
    if 4616 in ids and enemies:
        rule=RULES[4616]
        targets=enemies[:rule['targets']]
        runtime.group(pet,targets,4616)
        for target in targets:
            amount=target['initiative']*rule['slow_per_mille']//1000+pet['mpmax']//500
            if runtime.pvp(pet,target):amount=min(amount,initial*rule['pvp_cap_per_mille']//1000)
            runtime.buff(target,'initiative',-amount,rule['rounds'],4616)
        runtime.end()
    target=lowest(runtime.enemies(pet))
    if 4642 in ids:
        rule=RULES[4642]
        power=pet['attack']*rule['attack_percent']//100+pet.get('strength',0)//2
        runtime.buff(pet,'attack',power,rule['rounds'],4642)
        if target and chance(runtime,4642):
            runtime.buff(pet,'role_combo_chance',1000,1,4642)
            runtime.attack(pet,target,active=False)
            runtime.remove_buffs(pet,lambda buff:buff['source']==4642 and buff['key']=='role_combo_chance')
    for skill in (4643,4803):
        if target and target['hp']>0 and pet['hp']>0 and skill in ids and chance(runtime,skill):
            companion_spell(runtime,pet,target,RULES[skill]['damage_percent'])
    if 4654 in ids and chance(runtime,4654):
        from native946_guardian_stunts import RULES as STAGED, recovery
        rule=STAGED[4153]
        targets=sorted(runtime.allies(pet),key=lambda unit:(unit['hp'],unit['id']))[:rule['targets']]
        if targets:
            runtime.group(pet,targets,4153)
            for target in targets:runtime.heal(pet,target,recovery(pet,target,rule))
            runtime.end()
    if 4802 in ids:
        rule=RULES[4802]
        targets=runtime.allies(pet,dead=True)[:rule['targets']]
        if targets:
            runtime.group(pet,targets,4802)
            for target in targets:
                if runtime.revive(pet,target,min(rule['hp_cap'],target['hpmax']*rule['recovery_percent']//100)):
                    target['role_shields']['element']=max(1,target['role_shields'].get('element',0))
                    runtime.out.append(nums(2130,target['id'],191,0))
            runtime.end()


def round_begin(runtime, pet):
    ids=known(pet)
    if 4143 in ids and chance(runtime,4143):
        rule=RULES[4143]
        targets=runtime.allies(pet)[:rule['targets']]
        runtime.group(pet,targets,4143)
        for target in targets:
            runtime.buff(target,'role_sacrifice_reduction',rule['reduction_per_mille'],1,4143)
        runtime.end()
    if 4563 in ids and runtime.round==1:
        rule=RULES[4563]
        targets=[unit for unit in runtime.enemies(pet) if unit['kind']=='hero' and runtime.pvp(pet,unit)]
        while targets and len(targets)>rule['targets']:
            targets.pop(runtime.rng.randrange(len(targets)))
        for target in targets:
            target['role_wrath']=max(0,target['role_wrath']-rule['wrath'])
            runtime.bars(target)
    if 4612 in ids and chance(runtime,4612):
        runtime.group(pet,[pet],4133)
        pet['role_fire_bull_until']=runtime.round+2
        runtime.end()


def before_damage(runtime, attacker, target, amount, family):
    from native946_role_battle import nums
    ids=known(target)
    if 4211 in ids and family=='physical' and target['hp']*4 < target['hpmax']*3:
        if target.get('role_physical_immunity_round')!=runtime.round and chance(runtime,4211):
            target['role_physical_immunity_round']=runtime.round
            runtime.out.append(nums(2144,target['id']))
            return 0
    if 4750 in ids and any(kind in ids and element==family for kind,element in ABSORPTION.items()):
        rule=RULES[4750]
        scale=min(500,rule['reduction_per_mille']+target.get('speed',0)//rule['speed_divisor'])
        amount=amount*(1000-scale)//1000
    if 4766 in ids and runtime.group_damage(attacker):
        amount=amount*(100-RULES[4766]['group_reduction_percent'])//100
    if target.get('role_sacrifice_reduction') and (family=='sacrifice' or runtime._presentation_skill in (319,)):
        amount=amount*(1000-target['role_sacrifice_reduction'])//1000
    if target['kind']=='hero':
        for pet in runtime.allies(target):
            if pet.get('owner')==target['id'] and 4902 in known(pet):
                amount=amount*(1000-RULES[4902]['owner_reduction_per_mille'])//1000
                break
    return amount


def received_spell(runtime, source, pet, *, human):
    ids=known(pet)
    skills=(325,329) if human else (326,327,328)
    for skill in skills:
        if skill in ids and chance(runtime,skill):
            runtime.defer_guardian_reaction(retaliate_debuff,pet,source,skill)


def retaliate_debuff(runtime, source, target, skill):
    if target['hp']<=0 or source['hp']<=0:return
    rule=RULES[skill]
    rounds=rule['rounds']
    runtime.group(source,[target],skill)
    if down:=rule.get('speed_down'):
        runtime.buff(target,'initiative',-down,rounds,skill)
    if down:=rule.get('spell_power_down'):
        runtime.buff(target,'RoleSpellMastery',-down,rounds,skill)
    if down:=rule.get('human_power_down'):
        runtime.buff(target,'RoleControl',-down,rounds,skill)
    if down:=rule.get('element_resistance_down'):
        for field in ELEMENT:runtime.buff(target,field,-down,rounds,skill)
    runtime.end()


def after_hit(runtime, pet, target, amount, family, active):
    if amount<=0 or pet['camp']==target['camp']:return
    ids=known(pet)
    if family in ELEMENT_FAMILIES:
        received_spell(runtime,pet,target,human=False)
        if 4799 in ids and active and target['hp']>0:
            rule=RULES[4799]
            dots=target.setdefault('role_dots',[])
            dots[:]=[dot for dot in dots if not (dot['skill']==4799 and dot['source']==pet['id'])]
            dots.append(dict(kind='gourd', source=pet['id'], skill=4799,
                             damage=amount*rule['dot_percent']//100,until=runtime.round+rule['rounds']))
        if 4833 in ids and active and runtime._presentation_actor==pet['id'] and runtime._presentation_skill!=10:
            runtime._guardian_spell_damage[pet['id']]=runtime._guardian_spell_damage.get(pet['id'],0)+amount
        return
    if family!='physical':return
    if 313 in ids and target['hp']>0 and chance(runtime,313):
        runtime.defer_guardian_reaction(retaliate_debuff,pet,target,313)
    if 4549 in ids and target['hp']>0:
        rule=RULES[4549]
        if chance(runtime,4549):
            steal=target['attack']*rule['attack_steal_percent']//100
            runtime.buff(target,'attack',-steal,rule['rounds'],4549)
            runtime.buff(pet,'attack',steal,rule['rounds'],4549)
        if chance(runtime,4549,'child_chance'):
            apply_status(runtime,target,'seal_child',rule['child_rounds'])
    if 4798 in ids and target['kind']!='hero' and runtime._presentation_primary==target['id']:
        base=RULES[4798]['base_disorder_chance']
        base+=max(0,pet.get('level',0)-target.get('level',0))*5
        base+=max(0,pet.get('strength',0)-target.get('strength',0))//5
        runtime.control(pet,target,'disorder',base=min(900,base),duration=1)
    if 4807 in ids and active and target['hp']>0:
        entry = next(row for row in pet['innate_skills'] if row['stunt_id'] == 4807)
        ascended = ascended_180_rule(entry)
        rule = ascended or RULES[4807]
        attack = pet.get('unmodified_attack', pet['role_initial_attack']) if ascended else pet['role_initial_attack']
        cap = attack * rule['attack_cap_percent'] // 100
        amount = min(target['hp'] * rule['current_hp_percent'] // 100, cap)
        if amount:
            runtime.defer_guardian_reaction(bone_damage, pet, target, amount,
                                            rule['hp_limit_percent'], cap if ascended else None)


def bone_damage(runtime, pet, target, amount, hp_limit_percent, damage_cap):
    if target['hp']<=0 or pet['hp']<=0:return
    runtime.group(pet,[target],4807)
    dealt=runtime.damage(pet,target,amount,'impact',active=False,damage_cap=damage_cap)
    target['hp_limit']=max(1,target.get('hp_limit',target['hpmax'])-dealt*hp_limit_percent//100)
    target['hp']=min(target['hp'],target['hp_limit'])
    runtime.bars(target)
    runtime.end()


def after_spell(runtime, pet, damage):
    rule=RULES[4833]
    targets=sorted(runtime.allies(pet),key=lambda unit:(unit['hp'],unit['id']))[:rule['targets']]
    if pet['hp']<=0 or not targets:return
    runtime.group(pet,targets,4833)
    for target in targets:runtime.heal(pet,target,damage*rule['heal_damage_percent']//100)
    runtime.end()


def round_end(runtime, pet):
    from native946_innate_effects import physical
    ids=known(pet)
    if pet['hp']<=0 or pet.get('removed'):return
    if 4768 in ids and not pet.get('invisible'):
        rule=RULES[4768]
        available=pet.get('role_lotus_entry_reduction',0)
        count=pet.get('role_lotus_conversions',0)
        transfer=rule['transfer_per_mille']
        if count<rule['max_transfers'] and available>=transfer:
            pet['role_lotus_conversions']=count+1
            pet['role_lotus_entry_reduction']=available-transfer
            runtime.buff(pet,'role_all_reduction',available-transfer,source=4768,permanent=True,locked=True)
            runtime.buff(pet,'role_damage_percent',(count+1)*transfer,source=4768,permanent=True,locked=True)
    if 4901 in ids:
        target=lowest(runtime.enemies(pet))
        if target and chance(runtime,4901):
            runtime.group(pet,[target],4897)
            physical(runtime,pet,target,4897,lost_hp=True)
            runtime.end()
    if 4902 in ids and not pet.get('role_dragon_owner_revived'):
        hero=owner(runtime,pet)
        if hero and hero['hp']<=0 and chance(runtime,4902):
            runtime.group(pet,[hero],4902)
            if runtime.revive(pet,hero,hero['hpmax']*RULES[4902]['recovery_percent']//100):
                pet['role_dragon_owner_revived']=True
            runtime.end()


def killed_target(runtime, pet, target, active):
    ids=known(pet)
    if not active or pet['hp']<=0 or pet['camp']==target['camp']:return
    if 4901 in ids and pet.get('role_fire_armor_round')!=runtime.round:
        rule=RULES[4901]
        count=min(rule['maximum_stacks'],pet.get('role_fire_armor_stacks',1)+1)
        pet['role_fire_armor_round']=runtime.round
        pet['role_fire_armor_stacks']=count
        amount=pet.get('role_fire_armor_base_hp',pet['hpmax'])*count*rule['hp_per_stack_percent']//100
        restore_max_hp(runtime,pet,4901,amount)
    if 4910 in ids and pet.get('role_curse_follow_round')!=runtime.round and chance(runtime,4910,'follow_chance'):
        candidates=runtime.enemies(pet)
        if candidates:
            pet['role_curse_follow_round']=runtime.round
            victim=candidates[runtime.rng.randrange(len(candidates))]
            runtime.defer_guardian_reaction(curse_follow,pet,victim)


def curse_follow(runtime, pet, target):
    from native946_innate_effects import elemental
    if pet['hp']<=0 or target['hp']<=0:return
    runtime.group(pet,[target],4909)
    elemental(runtime,pet,[target],4909,'thunder',hits=2,active=False)
    runtime.end()


def try_tomb(runtime, pet):
    for skill in (5022,4910):
        if skill not in known(pet):continue
        rule=RULES[skill]
        count=pet.get('role_tomb_count',0)
        if runtime.rng.randrange(1000)<max(rule['tomb_min'],rule['tomb_chance']-count*rule['tomb_loss']):
            pet['role_tomb_count']=count+1
            return True
    return False


def leaving(runtime, pet, attacker):
    ids=known(pet)
    if 4230 in ids and chance(runtime,4230):
        allies=runtime.allies(pet)
        if allies:runtime.defer_guardian_reaction(leave_heal,pet,allies)
    if 4770 in ids and 4233 in ids and not pet.get('role_fireball_death_used') and attacker['hp']>0:
        pet['role_fireball_death_used']=True
        runtime.defer_guardian_reaction(fireball_death,pet,attacker)


def leave_heal(runtime, pet, allies):
    targets=[unit for unit in allies if unit['hp']>0 and not unit.get('removed')]
    if not targets:return
    runtime.group(pet,targets,4230)
    for target in targets:runtime.heal(pet,target,target['hp']*RULES[4230]['heal_current_percent']//100)
    runtime.end()


def fireball_death(runtime, pet, attacker):
    from native946_innate_effects import elemental, elemental_base
    if attacker['hp']<=0:return
    runtime.group(pet,[attacker],4233)
    base=(elemental_base(pet,4233)+pet['mpmax']//10)*RULES[4770]['base_damage_percent']//100
    elemental(runtime,pet,[attacker],4233,'fire',base_damage=base,active=False)
    runtime.end()


def purifying_heal(runtime, pet, target):
    if 5021 not in known(pet) or not chance(runtime,5021):return
    runtime.cleanse(pet,target,('no_heal','no_mana','seal','faint','disorder','wenxin','soul_seal','jin_gu','entangle'))
    target.pop('no_revive_until',None)
