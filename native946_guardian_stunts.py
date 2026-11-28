"""Native 946 staged guardian active skills with explicit local balance."""
import json
from pathlib import Path


DATA = json.loads(Path(__file__).with_name('native946_guardian_stunts_data.json').read_text('utf-8'))
DEFAULTS = DATA['local_defaults']
RULES = {int(key): value for key, value in DATA['skills'].items()}
HUMAN = ('ReSeal', 'ReDisorder', 'ReFaint')
ELEMENT = ('ReFire', 'ReWater', 'ReThunder', 'ReWind')
# The original 946 INFO_WAR_LAST_STATUS entries for these combat states.
STATUS = {'jin_gu': 53, 'entangle': 52, 'no_heal': 43, 'no_mana': 44, 'seal_card': 250, 'seal_child': 251,
          'seal_artifact': 252, 'medicine_reversal': 5802, 'split_guardians': 220}


def active_rule(pet, skill):
    rule = RULES.get(skill)
    if rule is None or not any(row['stunt_id'] == skill for row in pet.get('innate_skills', ())):
        return None
    from native946_guardian_magic import InsufficientGuardianMana
    mana = rule.get('mana', DEFAULTS['mana'])
    if minimum := rule.get('all_mana_min_percent'):
        mana = pet['mp']
        if not mana or mana * 100 < pet['mpmax'] * minimum:
            raise InsufficientGuardianMana()
    if pet['mp'] < mana:
        raise InsufficientGuardianMana()
    hp = pet['hpmax'] * rule.get('hp_cost_per_mille', 0) // 1000
    if hp and pet['hp'] <= hp:
        raise ValueError('守护气血不足，无法施放该特技。')
    return dict(rule, mana=mana, hp=hp, element='support', target_side=rule.get('side', 'enemy'))


def cost_text(pet, rule):
    if rule.get('all_mana_min_percent'):
        return '当前所有法力'
    if hp := rule.get('hp_cost_per_mille'):
        return f'气血：{pet["hpmax"] * hp // 1000}'
    return f'法力：{rule.get("mana", DEFAULTS["mana"])}'


def description(pet, skill):
    from native946_guardian_innate import NATIVE_SKILLS
    rule = RULES[skill]
    label = NATIVE_SKILLS[skill]['intro'].rstrip('。')
    text = f'{label}。本机基础目标数 {rule["targets"]}。'
    if minimum := rule.get('all_mana_min_percent'):
        if minimum > 1:
            text += f'至少保有{minimum}%法力才可施放。'
    if rule.get('heal') == 'percent':
        text += f'治疗基准为目标最大气血的{rule.get("recovery_per_mille", DEFAULTS["recovery_per_mille"])/10:g}%。'
    if control := rule.get('control'):
        if control in ('seal', 'faint', 'disorder'):
            chance = rule.get('control_chance', DEFAULTS['control_chance'])
            text += f'本机基础命中{chance/10:g}%，持续{rule.get("rounds", DEFAULTS["rounds"])}回合。'
    return text


def combat_skills(pet):
    return [dict(skill_id=skill, cost=cost_text(pet, RULES[skill]), des=description(pet, skill))
            for skill in dict.fromkeys(row['stunt_id'] for row in pet.get('innate_skills', ())) if skill in RULES]


def apply_status(runtime, target, key, duration):
    from native946_role_battle import nums
    target['controls'][key] = max(target['controls'].get(key, 0), runtime.round + duration - 1)
    if key in STATUS:
        runtime.out.append(nums(2130, target['id'], STATUS[key], 0))


def cast_targets(runtime, pet, target_id, skill, rule):
    from native946_innate_effects import has
    side = rule['target_side']
    count = rule['targets']
    if side == 'self':
        return [pet]
    if side == 'ally':
        candidates = runtime.allies(pet)
        if rule.get('transfer_hp'):
            candidates = [unit for unit in candidates if unit is not pet]
        if rule.get('revive'):
            dead = runtime.allies(pet, dead=True)
            if skill == 4030:
                candidates = dead
            elif skill == 4049 or any(unit['id'] == target_id for unit in dead):
                candidates += dead
    else:
        selected = runtime.fighters.get(target_id)
        if side == 'any' and selected and selected['camp'] == pet['camp']:
            candidates = runtime.allies(pet)
        else:
            candidates = runtime.enemies(pet)
            if source := runtime.misdirection_source(pet):
                candidates = [source, *(unit for unit in candidates if unit is not source)]
                target_id = source['id']
        if rule.get('mana_targets'):
            count += sum(pet['mpmax'] >= threshold for threshold in rule['mana_targets'])
        if skill == 4769:
            conversions = pet.get('role_lotus_conversions', 0) if has(pet, 4768) else 0
            count += int(conversions >= 2) + int(conversions >= 5)
    return sorted(candidates, key=lambda unit: (unit['id'] != target_id, unit['id']))[:count]


def strike(runtime, pet, target, rule, count):
    from native946_book_combat import roll
    from native946_role_battle import nums
    scale = rule.get('physical_scale_per_mille', DEFAULTS['physical_scale_per_mille'])
    lead = pet
    if rule.get('accuracy'):
        lead = dict(lead, AttValue=lead.get('AttValue', 0) + rule['accuracy'])
    if rule.get('divided'):
        lead = dict(lead, attack=lead['attack'] + lead.get('strength', 0) * 3)
        scale = scale // max(1, count)
        if runtime.pvp(pet, target) and target.get('role_4814_hit_round') == runtime.round:
            scale //= 2
    landed = 0
    for _ in range(rule.get('hits', 1)):
        if target['hp'] <= 0 or pet['hp'] <= 0:
            break
        hit = roll(lead, target, runtime.rng)
        if hit['miss']:
            runtime.out.append(nums(2144, target['id']))
            continue
        if hit['effect']:
            runtime.out.append(nums(2162, target['id'], hit['effect']))
        amount = hit['damage'] * scale // 1000 + rule.get('flat_damage', 0)
        if runtime.damage(pet, target, amount, 'physical', preserve_numbers=True):
            landed += 1
    if landed and rule.get('divided'):
        target['role_4814_hit_round'] = runtime.round
    return landed


def recovery(pet, target, rule):
    if rule['heal'] == 'flat':
        return 200 + 20 * pet.get('level', 1) + pet.get('mag', 0) * 2
    return target['hpmax'] * rule.get('recovery_per_mille', DEFAULTS['recovery_per_mille']) // 1000


def ally_effect(runtime, pet, target, skill, rule, primary):
    from native946_book_combat import value
    rounds = rule.get('rounds', DEFAULTS['rounds'])
    if rule.get('heal'):
        amount = recovery(pet, target, rule)
        if target['hp'] <= 0 and rule.get('revive') and (primary or not rule.get('primary_revive')):
            revived=runtime.revive(pet, target, min(amount, rule.get('revive_cap', amount)))
            if revived and skill==4560:runtime.requeue_revived(target)
        elif target['hp'] > 0 and skill != 4030:
            runtime.heal(pet, target, amount, max_recovery=rule.get('heal_cap'))
    if rule.get('transfer_hp'):
        runtime.heal(pet, target, rule['hp'] * 2)
    if rule.get('hp_regen'):
        runtime.buff(target, 'role_hp_regen', rule['hp_regen'] + pet.get('level', 1), rounds, skill)
    if rule.get('physical_shield') and runtime.rng.randrange(1000) < DEFAULTS['chance']:
        runtime.grant_timed_shield(target, 'physical', rounds)
    if convert := rule.get('convert_resist'):
        family = HUMAN if convert.endswith('human') else ELEMENT
        if convert.startswith('to'):
            key = family[runtime.rng.randrange(len(family))]
            runtime.buff(target, key, target['defense'] - value(target, key), rounds, skill)
        else:
            power = max(value(target, key) for key in family)
            runtime.buff(target, 'defense', power - target['defense'], rounds, skill)


def modify_target(runtime, pet, target, skill, rule, primary):
    chance = rule.get('chance', DEFAULTS['chance'])
    if rule.get('scales_with_health'):
        chance = min(950, chance + pet['hpmax'] // 1000)
    duration = rule.get('rounds', DEFAULTS['rounds'])
    def procs():
        return chance >= 1000 or runtime.rng.randrange(1000) < chance

    if control := rule.get('control'):
        if control in ('jin_gu','entangle'):
            if runtime.rng.randrange(1000) < rule['control_chance']:
                apply_status(runtime, target, control, duration)
        else:
            runtime.control(pet, target, control, base=rule.get('control_chance', DEFAULTS['control_chance']),
                            duration=duration, primary=primary, chance_cap=rule.get('control_cap'))
    if heal := rule.get('medicine_per_mille'):
        if heal < 0:
            apply_status(runtime, target, 'medicine_reversal', duration)
            runtime.buff(target, 'role_medicine_reverse', -heal, duration, skill)
        else:runtime.buff(target, 'role_medicine_percent', heal, duration, skill)
    if rule.get('speed') and (not rule.get('chance') or procs()):
        amount = target['initiative'] * DEFAULTS['speed_per_mille'] // 1000
        runtime.buff(target, 'initiative', rule['speed'] * amount, duration, skill)
    if rule.get('defense_down'):
        runtime.buff(target, 'defense', -DEFAULTS['flat_defense_down'], duration, skill)
    if rule.get('human_resist_down') and (not rule.get('chance') or procs()):
        for key in HUMAN:
            runtime.buff(target, key, -DEFAULTS['human_resist_down'], duration, skill)
    if rule.get('no_heal') and procs():
        apply_status(runtime, target, 'no_heal', duration)
    if rule.get('wrath_down'):
        target['role_wrath'] = max(0, target['role_wrath'] - rule['wrath_down'])
        runtime.bars(target)
    for key in ('seal_card','seal_child','seal_artifact'):
        if rule.get(key):
            conversions = pet.get('role_lotus_conversions', 0)
            guaranteed = key == 'seal_artifact' and (conversions >= 5 or primary and conversions >= 2)
            if guaranteed or procs():
                apply_status(runtime, target, key, duration)
    if mode := rule.get('dispel'):
        if procs():
            if mode == 'all':
                runtime.remove_buffs(target, lambda buff: True)
            elif mode == 'one_positive':
                buffs = [buff for buff in target['role_buffs'] if buff['amount'] > 0 and not buff.get('locked')]
                if buffs:
                    chosen = buffs[runtime.rng.randrange(len(buffs))]
                    runtime.remove_buffs(target, lambda buff: buff is chosen)
            else:
                keys = ('attack', 'initiative', 'role_attack_buff') if mode == 'attack_speed' else ('defense', 'PhyAbsorbDegree')
                runtime.remove_buffs(target, lambda buff: buff['key'] in keys and buff['amount'] > 0)
    if mode := rule.get('cleanse'):
        if mode == 'all' or procs():
            runtime.cleanse(pet, target, (*target['controls'], 'poison', 'gushu') if mode == 'all' else ('seal',))


def cast(runtime, pet, target_id, skill):
    rule = active_rule(pet, skill)
    if rule is None:
        return False
    from native946_book_combat import value
    from native946_innate_effects import elemental, elemental_base, soul_cast
    from native946_role_battle import nums
    targets = cast_targets(runtime, pet, target_id, skill, rule)
    if not targets:
        raise ValueError('当前没有可以施法的目标。')
    soul_cast(runtime, pet)
    pet['mp'] -= rule['mana']
    pet['hp'] -= rule['hp']
    runtime.bars(pet)
    runtime.group(pet, targets, skill)
    targets = [unit for unit in targets if unit['camp'] == pet['camp'] or not runtime.misdirection_blocks(pet, unit)]
    transform = rule.get('transform')
    if transform == 'fire_bull':
        pet['role_fire_bull_until'] = runtime.round + 2
    elif transform == 'split_guardians':
        pets = [unit for unit in runtime.allies(pet) if unit['kind'] == 'pet'][:5]
        for unit in pets:
            runtime.buff(unit, 'attack', unit['attack'] // 5, 2, skill)
            apply_status(runtime, unit, 'split_guardians', 2)
        for target in targets:
            strike(runtime, pet, target, rule, len(targets))
            if runtime.rng.randrange(1000) < 400 and target['hp'] > 0:
                strike(runtime, pet, target, dict(rule, physical_scale_per_mille=1500), len(targets))
    if rule.get('random_chain') and targets:
        target = targets[0]
        for _ in range(rule['targets']):
            if pet['hp'] <= 0:break
            strike(runtime, pet, target, rule, 1)
            others = [unit for unit in runtime.enemies(pet) if unit is not target]
            if not others or runtime.rng.randrange(1000) >= 700:break
            target = others[runtime.rng.randrange(len(others))]
    pending_pills = []
    if rule.get('physical') and not rule.get('random_chain'):
        for target in targets:
            hits = strike(runtime, pet, target, rule, len(targets))
            if rule.get('pills'):
                pending_pills.extend([target] * hits)
    if spell := rule.get('spell'):
        base = elemental_base(pet, skill) * rule.get('spell_scale_per_mille', DEFAULTS['spell_scale_per_mille']) // 1000
        if rule.get('damage_scales_with_mana') or rule.get('fireball'):
            base += pet['mpmax'] // 10
        if rule.get('fireball'):
            roll = runtime.rng.randrange(100)
            base *= 1 if roll < 25 else 2 if roll < 60 else 4 if roll < 88 else 8
        elemental(runtime, pet, targets, skill, spell, base_damage=base, allow_critical=not rule.get('no_critical'),
                  critical_rate=rule.get('crit_per_mille',0), mana_drain_percent=10 if rule.get('mana_drain') else 0)
        if rule.get('repeat_fire') and runtime.rng.randrange(1000) < DEFAULTS['chance']:
            elemental(runtime, pet, targets, skill, 'fire', hits=rule['repeat_fire'], preserve_numbers=True)
    for index, target in enumerate(targets):
        if skill==4153 and index==0:
            from native946_guardian_reactions import purifying_heal
            purifying_heal(runtime,pet,target)
        if target['hp'] > 0 and target['camp'] != pet['camp']:
            if rule.get('shock'):
                runtime.shock(pet, target, primary=index == 0)
            if percent := rule.get('mana_damage_per_mille'):
                damage = pet['mpmax'] * percent // 1000
                if rule.get('anti_disintegrate'):
                    damage = max(0, damage - value(target, 'ReJieti'))
                actual = runtime.damage(pet, target, damage, 'sacrifice', primary=index == 0)
                if rule.get('drain_hp') and runtime.rng.randrange(1000) < DEFAULTS['chance']:
                    runtime.heal(pet, pet, actual // 4)
            if limit := rule.get('execute_below_percent'):
                if not target.get('boss') and target['hp'] * 100 < target['hpmax'] * limit:
                    runtime.damage(pet, target, target['hp'], 'execute', primary=index == 0)
            if rule.get('pure_poison'):
                amount = (pet['hpmax'] + pet['mpmax']) // 10
                runtime.damage(pet, target, amount, 'pure_poison', primary=index == 0)
                if target['hp'] > 0:
                    target.setdefault('role_dots', []).append(dict(kind='poison', source=pet['id'], skill=skill,
                        damage=amount, damage_family='pure_poison', until=runtime.round + rule['rounds'] - 1))
                    target['role_poison_icon'] = True
                    runtime.out.append(nums(2130, target['id'], 106, 0))
        if target['camp'] == pet['camp']:
            ally_effect(runtime, pet, target, skill, rule, index == 0)
        if target['hp'] > 0:
            modify_target(runtime, pet, target, skill, rule, index == 0)
    if count := rule.get('heal_allies'):
        allies = sorted(runtime.allies(pet), key=lambda unit: (unit['hp'] / max(1,unit['hpmax']), unit['id']))[:count]
        for ally in allies:
            runtime.heal(pet, ally, recovery(pet,ally,dict(rule,heal='flat')))
    runtime.end()
    for target in pending_pills:
        runtime.pet_passives(pet, target, kinds=rule['pills'])
    return True
