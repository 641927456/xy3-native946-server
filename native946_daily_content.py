"""Daily content data and the 946 Three Realms Token exchange panels."""
import json
from hashlib import sha256
from importlib import reload
from pathlib import Path
from random import SystemRandom
from sys import modules
from time import monotonic

from native946_codec import packet, text_notice
from native946_sanjie_workshop import ITEMS as WORKSHOP_ITEMS, VERSION as WORKSHOP_VERSION, suit_definitions

# The running maintenance controller reloads this exchange registry before
# refreshing gameplay and inventory consumers.
if 'native946_shangyu' in modules:
    reload(modules['native946_shangyu'])

DATA = json.loads(Path(__file__).with_name('native946_daily_content_data.json').read_text('utf8'))
ITEMS = DATA['items']
EXCHANGE=DATA['sanjie_exchange']
LVFENG = json.loads(Path(__file__).with_name('native946_lvfeng_catalog.json').read_text('utf8'))
LVFENG_GOODS = LVFENG['goods']
LVFENG_REVISION = sha256(json.dumps(list(LVFENG_GOODS.items()), ensure_ascii=False).encode('utf8')).hexdigest()
LUYI = json.loads(Path(__file__).with_name('native946_luyi_catalog.json').read_text('utf8'))
LUYI_GOODS = LUYI['goods']
LUYI_ROLE_EXTENSION_VERSION = LUYI.get('local_extension_version', LUYI['version'])
LUYI_ESSENCES = json.loads(Path(__file__).with_name('native946_luyi_essences.json').read_text('utf8'))
ESSENCE_GOODS = LUYI_ESSENCES['goods']
ESSENCE_CATEGORY = LUYI_ESSENCES['category']
ESSENCE_USE_NOTE = '右键开启星辰精华炼化（本机结算规则）。'
SANJIE_EQUIPMENT = json.loads(Path(__file__).with_name('native946_sanjie_equipment_data.json').read_text('utf8'))
SANJIE_SUITS = {**SANJIE_EQUIPMENT['suits'], **LUYI['suits'], **suit_definitions(LUYI['suits'])}
SANJIE_RULE_VERSIONS = frozenset((EXCHANGE['version'], SANJIE_EQUIPMENT['version'], LUYI['version'],
                                LUYI_ROLE_EXTENSION_VERSION, WORKSHOP_VERSION))
LEGACY_SANJIE_SUITS = SANJIE_EQUIPMENT['legacy_suits']
STANDARD_STORE = (2001, 4101)
ADVANCED_STORE = (2001, 5500)
STANDARD_BUY = 1705
ADVANCED_BUY = 1714
NATIVE_BUYS = frozenset({STANDARD_BUY, ADVANCED_BUY})
NATIVE_VIEWS = frozenset({1494, 1706, 1707})
SESSION_KIND = 'native_sanjie_exchange'
CURRENCY_TOKEN = LUYI['currency']
ITEM_CATEGORY = 1
EQUIPMENT_CATEGORY = 1
ALL_GRADES = -1
GRADE_RANGES = (-1, 49, 50, 70, 90, 100, 110)
CATALOG_ROWS = 4
STANDARD_LIMIT_DISPLAY = 3300
STANDARD_PANEL = 'common_change_panel'
RECYCLE_PANEL = 'sanjieling_huishou_panel'
LU_YI_OPTIONS = ('我要兑换一些装备。', '我要兑换一些炼化用品。',
                 '我有些装备用不着了，卖给你。', '随便看看，你忙吧。')
LU_YI_DIALOGUE = ('除了好装备外，最近我还引进了一些炼化道具#Y星辰精华#n，只要携带足够的三界令我就可以换给你。'
                  '我也可以回收一些你用过的旧的三界令装备，不过价格就只有一半了哦…')
STAT_LABELS = {'连击率':'连击几率', '反击率':'反击几率', '致命率':'致命几率', '狂暴率':'狂暴几率',
               '抗中毒':'抗中毒几率', **{f'抗{element}':f'抗{element}法' for element in '风雷水火'}}
STATS_WITHOUT_PERCENT_SIGN = frozenset({'抗混乱', '抗封印', '抗昏睡', '抗中毒几率', '加强消融'})
# The client indexes WEAPON_COLOR_TEXT by weapon_color + 1 (b9fe7661).
WEAPON_COLOR_TEXT = ('一帆风顺', '二龙腾飞', '三阳开泰', '四季发财',
                     '五谷丰登', '六畜兴旺', '七星报喜', '八仙过海')
TOKEN_TYPE = 8530
RENDE_TOKEN_TYPE = 8774
HONGYI_TOKEN_TYPE = 8775
TOKEN_ITEM_TYPES = (RENDE_TOKEN_TYPE, HONGYI_TOKEN_TYPE)
TOKEN_PAGE = 32
TOKEN_VIEW_ID = -TOKEN_TYPE
PREVIEW_ID_OFFSET = 1_000_000
ROLL_STATE = 'sanjie_exchange_rolls'
CLOUDED_TREASURES = frozenset({40037, 40038, 40039, 40040})
PEACH = 6029
RNG = SystemRandom()

ITEMS.update(SANJIE_EQUIPMENT['items'])
ITEMS.update(LUYI['items'])
ITEMS.update(WORKSHOP_ITEMS)
ITEMS.update({kind: LUYI_ESSENCES['item'] for kind in ESSENCE_GOODS})
for kind, item in LVFENG['items'].items():
    ITEMS.setdefault(kind, item)
EXCHANGE['goods'].update(SANJIE_EQUIPMENT['goods'])
EXCHANGE['goods'].update(LVFENG_GOODS)
EXCHANGE['goods'].update(LUYI_GOODS)
EXCHANGE['npcs']['2001:5500'] = [int(kind) for kind in LVFENG_GOODS]
EXCHANGE['npcs']['2001:4101'] = [int(kind) for kind in LUYI_GOODS]


def exchange_balance(db,cid):
    row=db.execute('SELECT sanjie FROM native_npc_quest_wallet WHERE character_id=?',(cid,)).fetchone()
    return row[0] if row else 0


def exchange_goods(scene, nid, character):
    from native946_characters import ROLES

    offered = EXCHANGE['npcs'].get(f'{scene}:{nid}')
    if offered is None:
        return None
    if (scene, nid) == ADVANCED_STORE:
        return offered
    race = character['race']
    role = ROLES[str(character['role_id'])]['name']
    goods = []
    for kind in offered:
        good = EXCHANGE['goods'][str(kind)]
        profile = good.get('equipment', {})
        roles = good.get('role', profile.get('role', '全部')).split(',')
        if profile.get('native_race', race) == race and ('全部' in roles or role in roles):
            goods.append(kind)
    return goods


def token_item_view(db, cid, items):
    # The advanced panel counts type 8530 on TASK_PAGE. The wallet is the
    # only balance that can be spent. This item exists only in client packets.
    balance = exchange_balance(db, cid)
    if not balance:
        return None
    occupied = {item['slot'] for item in items if item['page'] == TOKEN_PAGE}
    grid = next(slot for slot in range(1, len(occupied) + 2) if slot not in occupied)
    return dict(id=TOKEN_VIEW_ID, type=TOKEN_TYPE, page=TOKEN_PAGE, grid=grid,
                amount=balance, name='三界令', icon=7002, can_trade=0)


def balance_packet(nid, balance):
    return packet(1685, ['number'] * 4, [nid, CURRENCY_TOKEN, balance, max(STANDARD_LIMIT_DISPLAY, balance)])


def exchange_menu(game,npc):
    nid=npc['npc_id']
    scene = npc['scene_id']
    if (scene, nid) == STANDARD_STORE:
        game.dialog_actions = [dict(kind='sanjie_exchange', op=op) for op in ('open', 'refine', 'recycle')]
        game.dialog_actions.append(dict(kind='close_dialogue'))
        return game.menu(LU_YI_DIALOGUE, LU_YI_OPTIONS, nid, speaker=nid)
    if (scene, nid) == ADVANCED_STORE:
        game.dialog_actions = [dict(kind='sanjie_exchange', op='open'), dict(kind='close_dialogue')]
        return game.menu('你可以用各种三界令在我这里兑换一些提升修为的物品，勤于三界事务，日后定会收获颇丰的。',
                         ('我想通过三界令兑换物品', '退出对话'), nid, speaker=nid)
    return open_exchange(game, scene, nid)


def standard_catalog(goods, grade, *, source=LUYI_GOODS):
    level_filter = GRADE_RANGES[grade] if grade != ALL_GRADES else None
    rows = {}
    catalog = []
    for kind in goods:
        good = source[str(kind)]
        if level_filter is not None:
            level = good['filter_level']
            if not level:
                continue
            if not (level == level_filter or grade == 1 and level < level_filter
                    or grade == len(GRADE_RANGES) - 1 and level > level_filter):
                continue
        y = rows.setdefault(good['y'], len(rows) + 1)
        catalog.append(dict(id=-PREVIEW_ID_OFFSET-kind, type=kind, x=good['x'], y=y, suitindex=-1,
                            token=good['price'], needitem=-1, needsumm=-1, summ_rei=-1, summ_grade=-1))
    pages = (len(rows) + CATALOG_ROWS - 1) // CATALOG_ROWS
    return catalog, pages


def standard_view(game, nid, session, grade=ALL_GRADES):
    essence = session['operation'] == 'refine'
    source = ESSENCE_GOODS if essence else LUYI_GOODS
    category = ESSENCE_CATEGORY if essence else EQUIPMENT_CATEGORY
    rows, pages = standard_catalog(session['goods'], grade, source=source)
    session['preview_goods'] = frozenset(row['type'] for row in rows)
    with game.progression.transaction(write=False) as db:
        balance = exchange_balance(db, game.progression.cid)
    return (packet(1683, ['number'] * 6 + [('array', 'commexcseller_item')],
                   [nid, category, grade, CURRENCY_TOKEN, max(1, pages), 0, rows]),
            balance_packet(nid, balance))


def open_exchange(game, scene, nid, operation='open'):
    goods=exchange_goods(scene,nid,game.character)
    if goods is None:return None
    if (scene, nid) in (STANDARD_STORE, ADVANCED_STORE):
        close = game.close_npc_dialogue()
        game.npc_service_session = dict(kind=SESSION_KIND, npc=nid, scene=scene,
                                        expires=monotonic()+120, preview_goods=frozenset(goods),
                                        exact_equipment_preview=True, operation=operation)
        # The native tooltip sends this ID through s_new_item_string. The
        # purchase callbacks still send the item type.
        if (scene, nid) == ADVANCED_STORE:
            game.npc_service_session['catalog_revision'] = LVFENG_REVISION
            rows = [dict(id=-PREVIEW_ID_OFFSET-int(kind), type=int(kind), ptype=good['currency'],
                         pcount=good['price'], cate=ITEM_CATEGORY)
                    for kind, good in LVFENG_GOODS.items()]
            return (close, *game.progression.item_packets(pages={TOKEN_PAGE}),
                    packet(1694, ['number', ('array', 'advitemexc_item')], [nid, rows]))
        session = game.npc_service_session
        if operation == 'recycle':
            session['preview_goods'] = frozenset()
            with game.progression.transaction(write=False) as db:
                balance = exchange_balance(db, game.progression.cid)
            return (close, packet(1183, ['string'], [STANDARD_PANEL]),
                    packet(1323, ['number'] * 3 + [('array', 'seller_item')],
                           [nid, balance, max(STANDARD_LIMIT_DISPLAY, balance), []]),
                    text_notice('旧装备回收的范围和报价待核实。'))
        session['goods'] = tuple(map(int, ESSENCE_GOODS)) if operation == 'refine' else goods
        view = standard_view(game, nid, session)
        return (close, packet(1183, ['string'], [RECYCLE_PANEL]), *view)
    with game.progression.transaction(write=False) as db:
        balance=exchange_balance(db,game.progression.cid)
    game.dialog_actions=[dict(kind='sanjie_exchange',item=kind) for kind in goods]
    game.dialog_actions.append(dict(kind='close_dialogue'))
    labels=[f'{ITEMS[str(kind)]["name"]}（{EXCHANGE["goods"][str(kind)]["price"]}枚三界令）' for kind in goods]
    return game.menu(f'你有{balance}枚三界令。请选择要兑换的物品。',[*labels,'离开'],nid)


def equipment_profile(profile):
    craft = profile.get('craft_profile')
    if not craft:
        return profile
    from native946_equipment import DATA as EQUIPMENT_RULES

    recipe, attribute = craft
    return {**EQUIPMENT_RULES['crafting']['profiles'][recipe][attribute], **profile}


def roll_signature(profile):
    return sha256(json.dumps(profile, sort_keys=True, ensure_ascii=False).encode('utf8')).hexdigest()


def equipment_roll(db, cid, kind, profile, signature, *, redeeming=False, expected=None):
    from native946_equipment import roll
    from native946_role_systems import save, state

    rolls = state(db, cid, ROLL_STATE, {})
    key = str(kind)
    quote = rolls.get(key)
    properties = quote['properties'] if quote and quote['signature'] == signature else roll(profile, RNG)
    if redeeming:
        if expected is not None and expected != (signature, properties):
            raise ValueError('本件装备的预览已失效，请重新打开兑换窗口。')
        if rolls.pop(key, None) is not None:
            save(db, cid, ROLL_STATE, rolls)
    elif not quote or quote['signature'] != signature:
        rolls[key] = dict(signature=signature, properties=properties)
        save(db, cid, ROLL_STATE, rolls)
    return properties


def preview_roll(progression, kind, profile, signature):
    from native946_role_systems import state

    with progression.transaction(write=False) as db:
        quote = state(db, progression.cid, ROLL_STATE, {}).get(str(kind))
    if quote and quote['signature'] == signature:
        return quote['properties']
    # Creation is serialized with purchases on the same character and item type.
    with progression.transaction() as db:
        return equipment_roll(db, progression.cid, kind, profile, signature)


def equipment_rule_version(kind):
    if good := LUYI_GOODS.get(str(kind)):
        return LUYI_ROLE_EXTENSION_VERSION if good.get('data_source') == '本机扩展' else LUYI['version']
    return SANJIE_EQUIPMENT['version'] if str(kind) in SANJIE_EQUIPMENT['goods'] else EXCHANGE['version']


def equipment_role_limit(kind, role):
    if kind == 11808 and role != '全部':
        # The supplied 紫兰灵裳 profile is narrower than the static client text.
        return f'#W【角色限制】{role}'
    return ''


def stat_value(name, value, is_percent):
    if is_percent and STAT_LABELS.get(name, name) not in STATS_WITHOUT_PERCENT_SIGN:
        return f'{value:+.1f}%'
    return f'{value:+g}'


def suit_details(suit_id, snapshot):
    from native946_equipment import SANJIE_FLAT, suit_effect_supported, suit_piece_counts, worn_instances

    lines = ['#r#G套装:#n']
    suit = SANJIE_SUITS[str(suit_id)]
    worn = worn_instances(snapshot['items'], snapshot['equipment'], snapshot['equipment_page'])
    pieces = suit_piece_counts(worn).get(str(suit_id), 0)
    for count, effects in sorted(suit['thresholds'].items(), key=lambda tier:int(tier[0])):
        for name, (value, is_percent) in effects.items():
            supported = suit_effect_supported(name)
            color = '#c00FFFF' if supported and pieces >= int(count) else '#c808080'
            text = STAT_LABELS.get(name, name) + stat_value(name, value, is_percent and name not in SANJIE_FLAT)
            if name == '加强水上限':
                text += '点'
            lines.append(f'{color}[{count}]' + text + ('' if supported else '（待核）'))
    return lines


def equipment_details(instance, snapshot, *, role_limit='', warning='', dye=''):
    from native946_equipment import ALIASES, CORE, PERCENT, SANJIE_FLAT, SANJIE_PERCENT

    def stat(name, value, is_percent):
        return STAT_LABELS.get(name, name) + stat_value(name, value, is_percent)

    need = instance['requirements']
    lines = [f"#W【等级】{instance['grade']}", f"#W【耐久】{instance['durability']}"]
    if role_limit:
        lines.append(role_limit)
    if need['level']:
        level = f"{need['rebirth']}转{need['level']}" if need['rebirth'] else str(need['level'])
        lines.append(f'#W【等级需求】{level}')
    else:
        lines.append('#W【无需等级需求】')
    lines.extend(f'#W【{name}需求】{need[name]}' for name in CORE if need.get(name))
    if need.get('balanced'):
        lines.append(f"#W【属性需求】两项基础能力达到{need['balanced']}")
    if instance['properties']:
        display_percent = need.get('display_percent')
        if display_percent is None:
            display_percent = {name for name in instance['properties'] if name not in SANJIE_FLAT
                               and (ALIASES.get(name, name) in PERCENT or name in SANJIE_PERCENT)}
        lines.append(' '.join('#Y'+stat(name, value, name in display_percent)
                              for name, value in instance['properties'].items()))
    if dye:
        lines.extend(('#cFF6600【染色】', f'#cFF6600　{dye}'))
    if warning:
        lines.append(warning)
    if suit_id := need.get('sanjie_suit'):
        lines.extend(suit_details(suit_id, snapshot))
    elif need.get('kind') == '三界令套装':
        lines.append('#cb4b4b4套装档位待核，本机暂无加成。')
    return '#r'.join(lines)+'#n'


def equipment_comparison(before, after, instance, issues):
    from native946_equipment import CORE, DIRECT, FLAT_SECONDARY, PERCENT, SANJIE_FLAT, SANJIE_PERCENT

    lines = []
    for field, reason in issues:
        if field == 'level':
            lines.append('#R等级不足')
        elif field in CORE:
            lines.append(f'#Y【{field}需求】{instance["requirements"][field]} #R（{field}不足）')
        else:
            lines.append('#R' + reason.rstrip('。'))

    secondary = {key:(name, 10) for name, key in {**PERCENT, **SANJIE_PERCENT}.items()}
    secondary.update({key:(name, 1) for name, key in {**FLAT_SECONDARY, **SANJIE_FLAT}.items()})
    changes = [(name, after[key] - before[key], 1) for name, key in {**DIRECT, **CORE}.items()]
    changes.extend((name, (after['cultivation'].get(key, 0) - before['cultivation'].get(key, 0)) / scale, scale)
                   for key, (name, scale) in secondary.items())
    for name, delta, scale in changes:
        if delta:
            color = '#G' if delta > 0 else '#R'
            lines.append(f'#Y{STAT_LABELS.get(name, name)}{color}{stat_value(name, delta, scale != 1)}')
    return '#r'.join(lines) + '#n' if lines else ''


def item_use_note(kind):
    if str(kind) in ESSENCE_GOODS:
        return ESSENCE_USE_NOTE
    if kind == PEACH:
        return '人物未封圣时，在背包将使用对象切为人物后右键，为一项已学且未满的常规师门法术增加熟练度。封圣后的用途待核。'
    if kind == 6021:
        return '在背包右键查看本张地图的坐标，到目标附近后再次右键挖宝。'
    if kind == 8611:
        return '找本门师父选择「捐献物品获得师门贡献」。'
    if kind in CLOUDED_TREASURES:
        return '蒙尘至宝需先开光，再镶嵌。空知师傅的开光及佛宝镶嵌在本机暂未接通。'
    return ''


def use_peach(game, target, item_id):
    from native946_inventory_features import consume, owned
    from native946_role_battle import profile
    from native946_school import SKILLS, practice_limit

    if target not in (0, game.character['id']) or game.battle:
        raise ValueError('请在场外将三千年蟠桃用在人物身上。')
    progression = game.progression
    with progression.transaction() as db:
        if owned(db, progression.cid, item_id)['type'] != PEACH:
            raise ValueError('请选择三千年蟠桃。')
        character = progression._snapshot(db)
        if character['sanctification']:
            raise ValueError('封圣后三千年蟠桃的使用条件及丹田之气转换待核。')
        limit = practice_limit(character)
        ordinary = {skill for spells in SKILLS.values() for skill in spells}
        choices = [(skill, rank) for skill, rank in character['skills'].items()
                   if skill in ordinary and rank < limit]
        if not choices:
            raise ValueError('没有可提升且未满熟练度的师门法术。')
        skill, rank = RNG.choice(choices)
        gain = min(66, limit - rank)
        db.execute('UPDATE learned_skills SET rank=rank+? WHERE character_id=? AND skill_id=?',
                   (gain, progression.cid, skill))
        consume(db, progression.cid, item_id)
    progression._cached_snapshot = None
    notice = text_notice(f"{profile(skill)['name']}熟练度增加{gain}。")
    return game.defer_packets(lambda:(*progression.skill_packets(), *progression.item_packets(item_ids={item_id}), notice),
                              fallback=(notice,))


def preview_packet(item_id, desc, *, score=-1, comparison=''):
    carve_type = -1 if score >= 0 else -2
    return packet(791, ['number','string','number','number','number','number','byte','string','carve_info'],
                  [item_id, desc, 0, score, -1, -1, bool(comparison), comparison, {'ctype': carve_type}])


def preview(game, item_id, *, compare=False):
    session = game.npc_service_session or {}
    kind = -item_id - PREVIEW_ID_OFFSET
    # The purchase timeout need not remove read-only tips from an open panel.
    if (session.get('kind') != SESSION_KIND or session['scene'] != game.character['map_id']
            or kind not in session.get('preview_goods', ())):
        return ()

    if (session['scene'], session['npc']) == ADVANCED_STORE:
        if session.get('catalog_revision') != LVFENG_REVISION:
            return ()
        return preview_packet(item_id, LVFENG_GOODS[str(kind)].get('tooltip', ''))

    if session.get('operation') == 'refine':
        tooltip = ESSENCE_GOODS[str(kind)].get('tooltip', '')
        return preview_packet(item_id, tooltip or '#W该款属性待核，暂不可兑换。#n')

    good = EXCHANGE['goods'][str(kind)]
    profile = good.get('equipment')
    if profile is None:
        if (session['scene'], session['npc']) == STANDARD_STORE:
            snapshot = game.progression.snapshot() if good.get('sanjie_suit') or good.get('preview_equipment') else None
            if detail := good.get('preview_equipment'):
                from native946_equipment import profile_requirements

                instance = dict(detail, requirements=profile_requirements(detail))
                desc = equipment_details(instance, snapshot)
                pending = '、'.join(good.get('unresolved_effects', ())) or '部分属性'
                return preview_packet(item_id, desc+f'#r#W{pending}结算待核，暂不可兑换。#n')
            lines = [f"#W【等级】{good['grade']}", '#W装备实例属性待核，暂不可兑换。']
            if suit_id := good.get('sanjie_suit'):
                lines.extend(suit_details(suit_id, snapshot))
            return preview_packet(item_id, '#r'.join(lines)+'#n')
        note = item_use_note(kind)  # The native tooltip already displays the static description.
        return preview_packet(item_id, f'#W【本机使用】{note}#n' if note else '')
    from native946_equipment import CORE, profile_requirements, wear_issues
    from native946_equipment_score import item_score
    from native946_cosmetics import default_weapon_model

    profile = equipment_profile(profile)

    def render():
        if 'craft_profile' in profile:
            signature = roll_signature(profile)
            properties = preview_roll(game.progression, kind, profile, signature)
            session.setdefault('equipment_previews', {})[kind] = (signature, properties)
        else:
            properties = profile['properties']
        instance = dict(grade=profile['grade'], durability=profile['durability'], slot=profile['slot'],
                        role=profile['role'], requirements=profile_requirements(profile), properties=properties)
        progression = game.progression
        comparison = ''
        if compare:
            with progression.transaction(write=False) as db:
                snapshot = progression._snapshot(db)
                projected = progression._snapshot(db, compare_equipment=(kind, instance))
        else:
            snapshot = progression.snapshot()
        issues = tuple(wear_issues(snapshot, instance, instance['slot']))
        warning = ''
        if issues:
            field, reason = issues[0]
            if field == 'level':
                reason = '等级不够'
            elif field in CORE:
                reason = f'{field}属性不够'
            warning = '#R不能装备：' + reason
        model = default_weapon_model(snapshot['role_id'], kind) if instance['slot'] == 4 else None
        color = model % 10 if model is not None else None
        dye = WEAPON_COLOR_TEXT[color] if color is not None and color < len(WEAPON_COLOR_TEXT) else ''
        desc = equipment_details(instance, snapshot, role_limit=equipment_role_limit(kind, instance['role']),
                                 warning=warning, dye=dye)
        if compare:
            comparison = equipment_comparison(snapshot, projected, instance, issues)
        return preview_packet(item_id, desc, score=item_score(instance, None, {}, ()), comparison=comparison)

    # Item queries enter through a read transaction. Reserve a random result
    # after that read ends so real inventory tips keep their normal path.
    return game.defer_packets(render) if 'craft_profile' in profile else render()


def exchange(game, nid, action):
    from native946_npc_services import NpcServices

    npc = NpcServices(game).validate(nid)
    store = npc['scene_id'], nid
    operation = action.get('op')
    if operation == 'open' and store in (STANDARD_STORE, ADVANCED_STORE):
        return open_exchange(game, *store)
    if store == STANDARD_STORE and operation in ('refine', 'recycle'):
        return open_exchange(game, *store, operation)
    if store in (STANDARD_STORE, ADVANCED_STORE):
        raise ValueError('请重新打开三界令兑换窗口。')
    return redeem(game, *store, action['item'], 1)


def receive(game, mid, reader):
    from native946_npc_services import NpcServices

    nid, kind = reader.integer(), reader.integer()
    if mid == STANDARD_BUY:
        amount, material, guardian = (reader.integer() for _ in range(3))
        if (amount, material, guardian) != (1, -1, -1):
            raise ValueError('普通兑换一次只能兑换一件商品。')
        store, panel = STANDARD_STORE, STANDARD_PANEL
    else:
        category, amount = reader.integer(), reader.integer()
        if category != ITEM_CATEGORY:
            raise ValueError('此处没有该三界令商品。')
        store, panel = ADVANCED_STORE, 'shengzhu_change_panel'
    reader.finish()
    session = NpcServices(game)._session(SESSION_KIND, nid)
    if (session['scene'], nid) != store:
        raise ValueError('三界令兑换窗口不匹配。')
    if not session.get('exact_equipment_preview'):
        raise ValueError('兑换说明已更新，请重新打开兑换窗口。')
    if store == ADVANCED_STORE and session.get('catalog_revision') != LVFENG_REVISION:
        raise ValueError('兑换货单已更新，请重新打开兑换窗口。')
    essence = session.get('operation') == 'refine' and store == STANDARD_STORE
    if (not essence and session.get('operation') != 'open') or kind not in session['preview_goods']:
        raise ValueError('此处没有该三界令商品。')
    return redeem(game, session['scene'], nid, kind, amount, panel=panel, essence=essence)


def receive_view(game, mid, reader):
    from native946_npc_services import NpcServices

    nid = reader.integer()
    session = NpcServices(game)._session(SESSION_KIND, nid)
    if (session['scene'], nid) != STANDARD_STORE:
        raise ValueError('请在吕毅处办理。')
    operation = session.get('operation')
    if mid == 1494:
        reader.integer()
        reader.finish()
        if operation != 'recycle':
            raise ValueError('请重新打开三界令回收窗口。')
        raise ValueError('旧装备回收暂未开放。')
    if operation not in ('open', 'refine'):
        raise ValueError('请重新打开三界令兑换窗口。')
    if mid == 1706:
        kind = reader.integer()
        reader.finish()
        if kind not in session['preview_goods']:
            return ()
        if operation == 'refine':
            condition = (ESSENCE_USE_NOTE if ESSENCE_GOODS[str(kind)].get('tooltip')
                         else '该款属性待核，暂不可兑换。') + ';'
        else:
            condition = '其它条件;' if 'equipment' in LUYI_GOODS[str(kind)] else '装备实例属性待核，暂不可兑换。;'
        return packet(1682, ['number', 'number', 'string'], [nid, kind, condition])
    category, grade, start_page, _ = (reader.integer() for _ in range(4))
    reader.finish()
    # The per-role catalog fits in one wire record array. The client requests
    # page one when changing the filter and pages locally after loading it.
    expected = ESSENCE_CATEGORY if operation == 'refine' else EQUIPMENT_CATEGORY
    filters = (ALL_GRADES,) if operation == 'refine' else (-1, *range(1, len(GRADE_RANGES)))
    if category != expected or grade not in filters or start_page != 1:
        raise ValueError('兑换分类无效。')
    return standard_view(game, nid, session, grade)


def spend(db, cid, currency, cost):
    if currency == TOKEN_TYPE:
        if not db.execute('UPDATE native_npc_quest_wallet SET sanjie=sanjie-? '
                          'WHERE character_id=? AND sanjie>=?', (cost, cid, cost)).rowcount:
            raise ValueError('三界令不足。')
        return exchange_balance(db, cid)

    from native946_inventory_locks import records
    from native946_mall_uses import consume

    locked = records(db, cid)
    stacks = [row for row in db.execute(
        'SELECT * FROM inventory WHERE character_id=? AND type=? AND page=? ORDER BY slot',
        (cid, currency, TOKEN_PAGE)) if row['id'] not in locked]
    available = sum(row['amount'] for row in stacks)
    if available < cost:
        raise ValueError(f"可用{ITEMS[str(currency)]['name']}不足。")
    remaining = cost
    for row in stacks:
        count = min(remaining, row['amount'])
        consume(db, row, count)
        remaining -= count
        if not remaining:
            break
    return available - cost


def lvfeng_item_detail(db, item):
    if not LVFENG_GOODS.get(str(item['type']), {}).get('needs_detail'):
        return ''
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_lvfeng_awards'").fetchone():
        return ''
    row = db.execute('SELECT tooltip FROM native_lvfeng_awards WHERE item_id=?', (item['id'],)).fetchone()
    return row[0] if row else ''


def give_lvfeng_item(db, progression, kind, amount, tooltip):
    from native946_inventory_features import give

    if not tooltip:
        destinations = {TOKEN_PAGE: 24} if kind in TOKEN_ITEM_TYPES else None
        give(db, progression, kind, amount, destinations=destinations)
        return

    # The items with an instance tooltip have a stack limit of one. Persist
    # the observed vendor attributes on the awarded IDs, including after trade.
    db.execute('''CREATE TABLE IF NOT EXISTS native_lvfeng_awards (
                  item_id INTEGER PRIMARY KEY REFERENCES inventory(id) ON DELETE CASCADE,
                  tooltip TEXT NOT NULL)''')
    last = db.execute('SELECT coalesce(max(id),0) FROM inventory').fetchone()[0]
    give(db, progression, kind, amount)
    db.execute('INSERT INTO native_lvfeng_awards(item_id,tooltip) '
               'SELECT id,? FROM inventory WHERE id>? AND character_id=? AND type=?',
               (tooltip, last, progression.cid, kind))


def redeem(game, scene, nid, kind, amount, *, panel=None, essence=False):
    from native946_equipment import persist, roll
    from native946_inventory_features import give

    store = (scene, nid)
    if essence:
        good = ESSENCE_GOODS.get(str(kind)) if store == STANDARD_STORE else None
        if not good or not good.get('tooltip'):
            raise ValueError('该款星辰精华的属性待核，暂不可兑换。')
    elif kind not in (exchange_goods(scene,nid,game.character) or ()):
        raise ValueError('此处没有该三界令商品。')
    else:
        good = (LVFENG_GOODS if store == ADVANCED_STORE else EXCHANGE['goods'])[str(kind)]
    progression=game.progression
    advanced = store == ADVANCED_STORE
    profile=good.get('equipment')
    currency=good.get('currency', TOKEN_TYPE)
    if store == STANDARD_STORE and profile is None and not essence:
        raise ValueError('该装备的实例属性仍待核实，暂不可兑换。')
    if not 1 <= amount <= 99 or ((profile or essence) and amount != 1):
        raise ValueError('兑换数量无效。')
    tooltip = good.get('tooltip', '') if advanced else ''
    if advanced and good.get('needs_detail') and not tooltip:
        raise ValueError('该商品的实例属性仍待核实，暂不可兑换。')
    cost=good['price']*amount
    with progression.transaction() as db:
        balance=spend(db, progression.cid, currency, cost)
        if advanced:
            give_lvfeng_item(db, progression, kind, amount, tooltip)
        elif profile is None:
            give(db,progression,kind,amount)
        else:
            profile = equipment_profile(profile)
            if 'craft_profile' not in profile:
                properties = profile['properties']
            elif panel is None:
                properties = roll(profile, RNG)
            else:
                expected = game.npc_service_session.get('equipment_previews', {}).get(kind)
                properties = equipment_roll(db, progression.cid, kind, profile, roll_signature(profile),
                                            redeeming=True, expected=expected)
            page,slot=progression.free_bag_slot(progression._snapshot(db))
            iid=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,1)',
                           (progression.cid,kind,page,slot)).lastrowid
            persist(db,progression.cid,iid,profile,properties)
            db.execute('UPDATE native_equipment SET rule_version=? WHERE item_id=?',(equipment_rule_version(kind),iid))
    progression._cached_snapshot=None
    name=ITEMS[str(kind)]['name']
    token_name = '三界令' if currency == TOKEN_TYPE else ITEMS[str(currency)]['name']
    notice = text_notice(f'兑换获得{name}×{amount}，花费{cost}枚{token_name}，剩余{balance}枚。')
    if panel is None:
        close = game.close_npc_dialogue()
        return game.defer_packets(lambda:(close, *progression.item_packets(), notice), fallback=(close, notice))
    # The native request has no purchase nonce. Each successful open can
    # authorize one submission, including an advanced multi-item purchase.
    game.npc_service_session = None
    close = packet(1183, ['string'], [panel])
    refresh = (balance_packet(nid, balance),) if (scene, nid) == STANDARD_STORE else ()
    return game.defer_packets(lambda:(*progression.item_packets(), *refresh, close, notice), fallback=(close, notice))
