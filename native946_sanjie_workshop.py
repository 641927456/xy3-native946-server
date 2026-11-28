"""Native Three Realms upgrade recipes with user-confirmed local output profiles."""

from collections import Counter
import json
from pathlib import Path
from time import monotonic

from native946_codec import packet, text_notice


DATA = json.loads(Path(__file__).with_name('native946_sanjie_workshop_data.json').read_text('utf8'))
VERSION = DATA['version']
ITEMS = DATA['items']
RECIPES = {int(kind): row for kind, row in DATA['recipes'].items()}
MATERIALS = {int(kind): row for kind, row in DATA['materials'].items()}
GUIDES = RECIPES.keys() | MATERIALS.keys()
UPGRADE = {family[index]: (family[1], family[max(2, index + 1)], 10 + index)
           for family in DATA['types'] for index in range(3)}
RECIPE_GUIDES = {(row['slot'], row['source_grade']): kind for kind, row in RECIPES.items()}
COMBINE = 254
QUALITY = {10: '粗糙', 11: '普通', 12: '上品', 13: '精致'}
LOCAL_RULE = '#W【本机规则】沿用普通档单件属性、穿戴要求和套装数值，按品相独立计件。#n'
PARTS = {2: '项链', 4: '武器', 5: '鞋子', 6: '腰带', 7: '护心镜', 10: '护身符'}
WORKSHOP_PARTS = {1: (4,), 2: (4,), 4: (5, 10), 6: (2, 6, 7), 7: (4,)}
WEAPON_WORKSHOPS = {'武尊神': 1, '玄天姬': 2, '水玲珑': 2, '蝶翼': 2, '曼珠沙华': 2,
                    '皮影仙': 7, '画魂': 7, '夜蛟': 7}


def suit_definitions(normal_suits):
    return {str(normal_id + offset): dict(normal_suits[str(normal_id)], source=VERSION)
            for normal_id in range(947047, 947051) for offset in (4, 8)}


def output_profile(source_type):
    from native946_daily_content import LUYI_GOODS

    normal, result, source_grade = UPGRADE[source_type]
    grade = max(12, source_grade + 1)
    base = LUYI_GOODS[str(normal)]['equipment']
    return result, dict(base, reference_id=result, grade=grade,
                        sanjie_suit=base['sanjie_suit'] + 4 * (grade - 11), rule_version=VERSION)


def open_guide(game, item_id, target):
    from native946_inventory_features import owned

    p = game.progression
    if target not in (0, p.cid) or game.battle is not None:
        raise ValueError('请在战斗外由人物使用制作指引。')
    with p.transaction(write=False) as db:
        guide = owned(db, p.cid, item_id)['type']
    if guide not in GUIDES:
        raise ValueError('请选择三界套装制作指引。')
    game.sanjie_workshop_guide = (item_id, game.character['map_id'], monotonic() + 600)
    if material := MATERIALS.get(guide):
        return packet(192, ['number', 'number'], [material['cash'], item_id])
    return packet(200, ['number'], [item_id])


def combine(game, reader):
    from native946_crafting import validate_source
    from native946_equipment import persist, records
    from native946_fobao import description as seals
    from native946_gear_enhancements import state as enhancements
    from native946_gear_sockets import rows as sockets
    from native946_inventory_features import consume, give, owned
    from native946_refinement import debit, state as refinement

    count = reader.take(1)[0]
    supplied = [(reader.integer(), reader.integer()) for _ in range(count)]
    reader.finish()
    if not supplied or any(i <= 0 or n <= 0 for i, n in supplied) or len({i for i, _ in supplied}) != count:
        raise ValueError('请分别放入配方所需的原物品、材料和指引。')
    if game.battle is not None:
        raise ValueError('请先结束战斗再合成。')
    session = getattr(game, 'sanjie_workshop_guide', None)
    if not session or session[1] != game.character['map_id'] or session[2] < monotonic():
        raise ValueError('请先在背包中右键使用对应的制作指引。')
    p = game.progression
    with p.transaction() as db:
        selected = [(owned(db, p.cid, iid), amount) for iid, amount in supplied]
        guide_rows = [row for row, amount in selected if row['id'] == session[0] and amount == 1]
        if not guide_rows:
            raise ValueError('请放入当前打开的制作指引。')
        guide = guide_rows[0]['type']
        totals = Counter()
        for row, amount in selected:
            totals[row['type']] += amount
        new_id = None
        if material := MATERIALS.get(guide):
            result = material['result']
            cash = material['cash']
            if totals != {guide: 1, material['gem']: 1}:
                raise ValueError('此指引需要一颗对应颜色的五级微瑕宝石。')
            output = None
        else:
            recipe = RECIPES.get(guide)
            sources = [row for row, amount in selected if row['type'] in UPGRADE and amount == 1]
            if not recipe or len(sources) != 1:
                raise ValueError('请放入一件与指引匹配的仙族三界套装。')
            source, = sources
            if totals != {guide: 1, recipe['material']: recipe['amount'], source['type']: 1}:
                raise ValueError('材料种类或数量与制作指引不符。')
            old = records(db, p.cid).get(source['id'])
            if (not old or (old['slot'], old['grade']) != (recipe['slot'], recipe['source_grade'])
                    or UPGRADE[source['type']][2] != recipe['source_grade']):
                raise ValueError('原装备的部位或品相与制作指引不符。')
            result, output = output_profile(source['type'])
            _eligible(p.snapshot(), output)
            validate_source(db, p.cid, source, {'equip_grade': recipe['grade']}, COMBINE, old)
            if (sockets(db, source['id']) or enhancements(db, source['id']) or
                    seals(db, source['id']) or refinement(db, p.cid, source['id'])['traits']):
                raise ValueError('请先处理原装备的炼化、镶嵌或强化，原装备已保留。')
            cash = recipe['cash']
        debit(db, p.cid, cash)
        for row, amount in selected:
            consume(db, p.cid, row['id'], amount)
        if output is None:
            give(db, p, result)
        else:
            new_id = db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,1)',
                                (p.cid, result, source['page'], source['slot'])).lastrowid
            persist(db, p.cid, new_id, output, output['properties'])
        gold = db.execute('SELECT gold FROM characters WHERE id=?', (p.cid,)).fetchone()[0]
        inventory = p.item_packets()
    game.sanjie_workshop_guide = None
    notice = text_notice('合成完成，获得' + ITEMS[str(result)]['name'] + f'，消耗{cash}现金。')
    essential = (*inventory, packet(695, ['number', 'number'], [34, gold]), notice)
    return game.defer_packets(lambda: (*essential, p.item_description(new_id)) if new_id else essential,
                              fallback=essential)


def _eligible(snapshot, profile):
    from native946_characters import ROLES

    name = ROLES[str(snapshot['role_id'])]['name']
    if snapshot['race'] != 3 or name not in profile['role'].split(','):
        raise ValueError('该套装部位不适用于当前角色。')


def _workshop_parts(game, wid):
    from native946_characters import ROLES

    role = ROLES[str(game.character['role_id'])]
    if role['race'] != 3:
        return ()
    parts = WORKSHOP_PARTS.get(wid, ())
    return () if parts == (4,) and WEAPON_WORKSHOPS[role['name']] != wid else parts


def available(game, wid):
    return bool(_workshop_parts(game, wid))


def workshop_menu(workshop, nid, wid, action):
    from native946_daily_content import LUYI, equipment_details, equipment_role_limit
    from native946_equipment import profile_requirements, wear_issues
    from native946_inventory_features import give, owned
    from native946_mall_bags import pages

    p = workshop.p
    parts = _workshop_parts(workshop.g, wid)
    if not parts:
        raise ValueError('请找对应的仙族三界套装装备作坊。')

    def choice(label, op, **fields):
        return label, dict(kind='workshop', wid=wid, op='sanjie_' + op, **fields)

    op = action['op']
    if op == 'sanjie_menu':
        return workshop._menu(nid, '仙族三界套装可用制作指引升级。成品属性按本机规则。',
                              [choice('查看所持装备的升级预览', 'list'), choice('领用制作指引（本机）', 'parts')])
    if op == 'sanjie_parts':
        return workshop._menu(nid, '请选择指引适用部位。', [choice(PARTS[part], 'guides', slot=part) for part in parts])
    if op in ('sanjie_guides', 'sanjie_supply'):
        slot = action['slot']
        if slot not in parts:
            raise ValueError('制作指引与当前作坊不匹配。')
        guides = {guide: QUALITY[recipe['source_grade']] + '升' + QUALITY[recipe['grade']] + PARTS[slot] + '指引'
                  for guide, recipe in RECIPES.items() if recipe['slot'] == slot}
        material_guide = RECIPES[next(iter(guides))]['material'] + 5
        guides[material_guide] = ITEMS[str(material_guide)]['name']
        if op == 'sanjie_guides':
            return workshop._menu(nid, '领用装备指引后，可右键打开合成。每份材料指引合成一份材料。',
                                  [choice('领用' + label, 'supply', slot=slot, guide=guide, amount=1)
                                   for guide, label in guides.items()] +
                                  [choice('领用' + guides[material_guide] + '×10', 'supply', slot=slot,
                                          guide=material_guide, amount=10)])
        guide, amount = action['guide'], action['amount']
        if guide not in guides or amount not in ((1, 10) if guide == material_guide else (1,)):
            raise ValueError('制作指引数量无效。')
        with p.transaction() as db:
            give(db, p, guide, amount)
        return workshop.g.defer_packets(lambda: (*p.item_packets(), text_notice(f'获得{guides[guide]}×{amount}。')))

    snapshot = p.snapshot()
    if op == 'sanjie_list':
        with p.transaction(write=False) as db:
            bag_pages = pages(db, p.cid)
        eligible = [(row, instance) for row in snapshot['items'] if row['type'] in UPGRADE and row['page'] in bag_pages
                    and (instance := snapshot['equipment'].get(row['id'])) and instance['slot'] in parts]
        if not eligible:
            raise ValueError('请将本作坊对应的仙族三界装备放入背包。')
        page = action.get('page', 0)
        options = [choice(f"{QUALITY[instance['grade']]}{LUYI['items'].get(str(row['type']), ITEMS.get(str(row['type'])))['name']}"
                          f"（第{row['page']}页第{row['slot']}格）", 'quote', item=row['id'])
                   for row, instance in eligible[page*8:page*8+8]]
        for label, index in (('上一页', page-1), ('下一页', page+1)):
            if 0 <= index and index*8 < len(eligible):
                options.append(choice(label, 'list', page=index))
        return workshop._menu(nid, '请选择要预览升级的装备。', options)

    if op != 'sanjie_quote':
        raise ValueError('请选择三界作坊服务。')
    with p.transaction(write=False) as db:
        row = owned(db, p.cid, action['item'])
    old = snapshot['equipment'].get(row['id'])
    if not old or old['slot'] not in parts or UPGRADE.get(row['type'], (None, None, None))[2] != old['grade']:
        raise ValueError('该装备与当前作坊不匹配。')
    guide = RECIPE_GUIDES[old['slot'], old['grade']]
    recipe = RECIPES[guide]
    result, profile = output_profile(row['type'])
    _eligible(snapshot, profile)
    instance = dict(profile, requirements=profile_requirements(profile))
    failure = next(wear_issues(snapshot, instance, profile['slot']), None)
    warning = '#R不能装备：' + failure[1] if failure else ''
    tooltip = equipment_details(instance, snapshot, role_limit=equipment_role_limit(result, profile['role']), warning=warning)
    return workshop.tip(ITEMS[str(result)]['name'], '#r'.join((ITEMS[str(result)]['desc'], tooltip, LOCAL_RULE,
                        recipe['description'])))
