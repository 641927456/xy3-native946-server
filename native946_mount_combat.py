"""Mount-talisman bonuses and the three Water Beast skill groups."""

from native946_codec import packet
import re

from native946_mount_growth import ADVANCED, DATA, LOCAL, SPECIAL, WATER_BEAST, progress, rune, selected


WIRE_VERSION = 2
NORMAL_BONUSES = {
    801: {'initiative': 2, 'AttValue': 6, 'RoleLineupCombo': 2, 'FatalRate': 1},
    802: {'attack': 6, 'AttValue': 3},
    803: {'hpmax': 18, 'attack': 3},
    804: {'mpmax': 18, 'ReFire': 7, 'ReThunder': 7},
    805: {'mpmax': 18, 'ReWater': 7, 'ReWind': 7},
    806: {'mpmax': 12, 'ReFire': 4, 'ReThunder': 4, 'ReWater': 4, 'ReWind': 4},
    807: {'hpmax': 18, 'defense': 4, 'ReShock': 4, 'RePoison': 4},
    808: {'initiative': 2, 'ReFire': 4, 'ReThunder': 4, 'ReWater': 4, 'ReWind': 4},
    809: {'hpmax': 16, 'ReDisorder': 3, 'ReSeal': 3, 'ReFaint': 3},
    810: {'role_hp_regen': 5, 'DodValue': 5},
    811: {'mount_mp_regen': 5, 'DodValue': 5},
    812: {'role_hp_regen': 5, 'initiative': 2},
}
DIRECTION_BONUSES = {
    1: {'hpmax': 16, 'attack': 6, 'AttValue': 5, 'RoleLineupCombo': 3},
    2: {'hpmax': 26, 'defense': 5, 'ReSeal': 3, 'ReDisorder': 3, 'ReFaint': 3,
        'PhyAbsorbDegree': 3},
    3: {'mpmax': 24, 'initiative': 3, 'DodValue': 5},
}
ADVANCED_BONUSES = {
    4: {'hpmax': 26, 'mpmax': 20, 'attack': 6, 'initiative': 3},
    5: {'hpmax': 24, 'mpmax': 22, 'attack': 6, 'initiative': 3},
    6: {'hpmax': 30, 'mpmax': 26, 'defense': 5, 'ReSeal': 3, 'ReDisorder': 3, 'ReFaint': 3},
    7: {'hpmax': 30, 'mpmax': 26, 'initiative': 3, 'ReShock': 3, 'ReSeal': 3, 'ReDisorder': 3, 'ReFaint': 3},
    8: {'hpmax': 30, 'mpmax': 26, 'initiative': 4, 'attack': 7, 'RoleLineupCombo': 3, 'RoleSpellMastery': 4},
}
REALM_FIELDS = {
    '增加攻击': 'attack', '增加防御': 'defense', '增加命中': 'AttValue', '增加速度': 'initiative',
    '增加气血上限': 'hpmax', '增加法力上限': 'mpmax', '增加躲闪': 'DodValue', '抗混乱': 'ReDisorder',
    '抗封印': 'ReSeal', '抗昏睡': 'ReFaint', '抗毒伤害': 'EquipRePoisonDamage', '抗震慑': 'ReShock',
    '增加连击率': 'RoleLineupCombo', '增加致命率': 'FatalRate', '物理攻击吸收': 'PhyAbsorbDegree',
    '法术攻击吸收': 'RoleElementReduction', '增加仙法伤害': 'RoleSpellMastery', '每回合回血': 'role_hp_regen',
}
ACTIVE_SKILLS = {
    4070: 'enemy', 4079: 'ally', 4080: 'ally', 4081: 'ally', 4082: 'enemy', 4084: 'enemy',
}
OPENING_SKILLS = {4071, 4073, 4077}
ATTACK_SKILLS = {4065, 4066, 4067, 4068, 4069}
DESCRIPTIONS = {entry['id']: entry['desc'] for entries in SPECIAL.values() for entry in entries}


def decorate(db, cid, guardian):
    from native946_innate_training import effective_training
    from native946_mount_stunts import load_controls, load_training

    link = load_controls(db, cid).get(guardian['id'])
    if not link:
        return
    mount, direction = link['mount'], link['direction']
    prepared = progress(db, cid)
    fu = rune(prepared, mount, direction)
    if fu['spirit'] <= 0 or not fu['opened'] or selected(prepared, mount) != direction:
        return
    grade = fu['grade'] // 10 + 1 + fu['rei'] * 2
    if mount == WATER_BEAST:
        add_stats(guardian, DIRECTION_BONUSES[direction], grade)
        if equipment := prepared.get('equipment', {}).get(str(fu.get('gear', 0)), 0):
            add_stats(guardian, {'hpmax': 50, 'attack': 12, 'defense': 10}, equipment)
        training = load_training(db, cid, direction)
        given = (link['first_skill'], link['second_skill'])
        guardian['mount_stunts'] = {
            row['id']: {'level': effective_training(guardian, training[row['id']])['level'], 'race': row['race']}
            for row in SPECIAL[direction] if row['id'] in given
        }
    elif mount in ADVANCED:
        familiar = sum(fu['practice'].values()) // 20000
        add_stats(guardian, ADVANCED_BONUSES[direction], grade + familiar)
    else:
        for skill in fu['active']:
            familiar = min(10, fu['practice'].get(str(skill), 0) // 10000)
            add_stats(guardian, NORMAL_BONUSES[skill], grade + familiar)
    realm_bonuses(guardian, mount, direction, fu)


def realm_bonuses(guardian, mount, direction, fu):
    from native946_mount_mastery import mastery_level, realm_maximum

    level = mastery_level(fu)
    if not level:
        return
    desc = DATA['realm_targets'].get(f'{mount}:{direction}', '')
    for effect in desc.split('#r'):
        match = re.fullmatch(r'(.+?)\+([0-9]+(?:\.[0-9]+)?)(%)?', effect)
        if not match:
            continue
        name, amount, percent = match.groups()
        value = int(float(amount) * (10 if percent else 1)) * level // realm_maximum()
        fields = ('ReDisorder', 'ReSeal', 'ReFaint', 'ReWenXin') if name == '抗人法' else (REALM_FIELDS.get(name),)
        for key in fields:
            if key:
                guardian[key] = guardian.get(key, 0) + value


def add_stats(guardian, bonuses, scale):
    for key, value in bonuses.items():
        guardian[key] = guardian.get(key, 0) + value * scale


def active_rule(pet, skill):
    info = pet.get('mount_stunts', {}).get(skill)
    if info is None or skill not in ACTIVE_SKILLS:
        return None
    return dict(skill=skill, target_side=ACTIVE_SKILLS[skill], targets=1, mana=20 + info['level'] // 3)


def cast_list(pet):
    return [dict(skill_id=skill, cost=f"法力：{rule['mana']}", des=DESCRIPTIONS[skill])
            for skill in pet.get('mount_stunts', {}) if (rule := active_rule(pet, skill))]


def proc(runtime, pet, skill):
    data = pet.get('mount_stunts', {}).get(skill)
    if not data or pet.get('removed'):
        return False
    policy = LOCAL['stunt_trigger_per_mille']
    bonus = policy['race_bonus'] if data['race'] == pet.get('race') else 0
    rate = min(policy['max'], policy['base'] + data['level'] * policy['per_level_percent'] // 100 + bonus)
    return runtime.rng.randrange(1000) < rate


def eligible(pet, target):
    return target['hp'] > 0 and not target.get('removed') and target['camp'] != pet['camp']


def after_attack(runtime, pet, target):
    if not eligible(pet, target) or pet['hp'] <= 0 or pet.get('mount_attack_round') == runtime.round:
        return
    for skill in pet.get('mount_stunts', {}):
        if skill not in ATTACK_SKILLS or not proc(runtime, pet, skill):
            continue
        pet['mount_attack_round'] = runtime.round
        runtime.group(pet, [target], skill)
        if skill in (4065, 4069):
            runtime.control(pet, target, 'disorder' if skill == 4065 else 'seal', base=990, duration=1)
        elif skill == 4066:
            runtime.shock(pet, target)
        elif skill == 4067:
            scripted = bool(getattr(runtime, 'battle', None) and runtime.battle.zone.get('fixed_roster'))
            damage = (min(target['hp'], max(1, target['hpmax'] // 4)) if runtime.pvp(pet, target)
                      or scripted or runtime.sanjie_invulnerable(target) else target['hp'])
            runtime.damage(pet, target, damage, 'physical', active=False, fixed_power=True)
        elif skill == 4068:
            damage = max(1, min(target['hpmax'] // 5, pet.get('attack', 0) // 2))
            dealt = runtime.damage(pet, target, damage, 'poison', active=False)
            if dealt and target['hp'] > 0:
                target.setdefault('role_dots', []).append(dict(kind='poison', source=pet['id'], skill=skill,
                                                              damage=max(1, dealt // 3), until=runtime.round + 2))
                runtime.out.append(packet(2130, ['number'] * 3, [target['id'], 106, 0]))
                target['role_poison_icon'] = True
        runtime.end()
        return


def open_battle(runtime, actor):
    if runtime.state.get('mount_first_actor'):
        return
    runtime.state['mount_first_actor'] = actor['id']
    for pet in runtime.enemies(actor):
        if pet['kind'] != 'pet':
            continue
        for skill in pet.get('mount_stunts', {}):
            if skill not in OPENING_SKILLS or not proc(runtime, pet, skill):
                continue
            runtime.group(pet, [actor], skill)
            if skill == 4071:
                runtime.control(pet, actor, 'seal', base=990, duration=1)
            elif skill == 4073:
                runtime.mana(actor, -max(1, actor['mpmax'] // 8))
            else:
                runtime.damage(pet, actor, max(1, actor['hpmax'] // 10), 'physical', active=False,
                               fixed_power=True)
            runtime.end()
            if actor['hp'] <= 0:
                return
            break


def leave_tomb(runtime, guardian):
    if guardian.get('mount_tomb_triggered') or not proc(runtime, guardian, 4075):
        return False
    guardian['mount_tomb_triggered'] = True
    runtime.out.append(packet(2162, ['number'] * 2, [guardian['id'], 4075]))
    return True


def taunt_target(runtime, actor):
    until, source = actor.get('mount_taunt', (0, 0))
    if until < runtime.round:
        return None
    target = runtime.fighters.get(source)
    return target if target and eligible(actor, target) and not target.get('invisible') else None


def cast(runtime, pet, target_id, skill):
    rule = active_rule(pet, skill)
    if rule is None:
        return False
    if pet['mp'] < rule['mana']:
        from native946_guardian_magic import InsufficientGuardianMana
        raise InsufficientGuardianMana()
    targets = runtime.allies(pet) if rule['target_side'] == 'ally' else runtime.enemies(pet)
    target = next((t for t in targets if t['id'] == target_id), targets[0] if targets else None)
    if target is None:
        return True
    from native946_guardian_stunts import apply_status
    from native946_innate_effects import soul_cast

    soul_cast(runtime, pet)
    pet['mp'] -= rule['mana']
    runtime.bars(pet)
    runtime.group(pet, [target], skill)
    level = pet['mount_stunts'][skill]['level']
    if skill == 4070:
        target['mount_taunt'] = (runtime.round + 1, pet['id'])
    elif skill == 4079:
        runtime.buff(target, 'PhyAbsorbDegree', 30 + level // 2, 2, skill)
    elif skill == 4080:
        runtime.buff(target, 'EquipRePoisonDamage', 30 + level * 2, 2, skill)
    elif skill == 4081:
        if runtime.rng.randrange(1000) < 500 + min(350, level * 3):
            runtime.grant_invisibility(target, str(skill), runtime.round + 1)
    elif skill == 4082:
        stolen = min(target['mp'], max(1, (target['mpmax'] * (5 + level // 20)) // 100))
        runtime.mana(target, -stolen)
        runtime.mana(pet, stolen)
        if proc(runtime, pet, skill):
            apply_status(runtime, target, 'no_mana', 2)
    else:
        stolen = runtime.damage(pet, target, max(1, target['hpmax'] * (5 + level // 20) // 100),
                                'physical', active=False, fixed_power=True)
        runtime.heal(pet, pet, stolen)
        if proc(runtime, pet, skill):
            apply_status(runtime, target, 'no_heal', 2)
    runtime.end()
    return True
