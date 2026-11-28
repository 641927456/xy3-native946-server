"""Ma Mengqi's stock 946 exchange window and transactional claims."""
import json
from pathlib import Path
from time import monotonic, time

from native946_codec import packet, text_notice


NPC = (2001, 1081)
CURRENCY = 45476
OPEN, DETAIL, BUY, QUERY = 1304, 1305, 1480, 1481
EQUIPMENT, MATERIALS = 1, 2
SESSION = 'shangyu_exchange'
PANEL = 'shangyu_item_exchange'
EQUIPMENT_DATA = json.loads(Path(__file__).with_name('native946_shangyu_equipment_data.json').read_text('utf8'))
EQUIPMENT_ITEMS = EQUIPMENT_DATA['items']
MENU = (
    ('我要兑换装备', EQUIPMENT),
    ('我要兑换物品', MATERIALS),
    ('我要转换装备', '装备转换'),
    ('我来维修戒指', '戒指维修'),
    ('我来维修披风', '披风维修'),
    ('打听一下详情', 'help'),
)
DIALOGUE = ('英雄闯荡江湖已久，想必积攒了不少的#G殇玉之灵#n，此物可在我这里兑换一些'
            '#G佩饰装备#n和#G物品#n，不妨来看一下？')

# configs.wdf 44f9ea53 AccTransConfig. The user confirmed that each
# pendant and ring grade costs the same across the four races.
YUANPO = (17719, 17722, 17725, 17728)
PENDANTS = {
    1: (17737, 17740, 17743, 17746, 17749, 21220, 21226, 21403),
    2: (17738, 17741, 17744, 17747, 17750, 21221, 21227, 21404),
    3: (17739, 17742, 17745, 17748, 17751, 21222, 21228, 21405),
    7: (19765, 19766, 19767, 19768, 19769, 21223, 21229, 21406),
}
RINGS = {
    1: (17069, 17072, 18990, 19685, 19688),
    2: (17070, 17073, 18991, 19686, 19689),
    3: (17071, 17074, 18992, 19687, 19690),
    7: (19760, 19761, 19762, 19763, 19764),
}
EQUIPMENT_QUOTES = {
    item: (base, cost)
    for chain, costs in (
        (YUANPO, (1000, 1500, 3000, 6000)),
        *((chain, (600, 3000, 5000, 7000, 10000, 25000, 35000, 45000)) for chain in PENDANTS.values()),
        *((chain, (200, 800, 1600, 3000, 5000)) for chain in RINGS.values()),
    )
    for item, base, cost in zip(chain, (0, *chain[:-1]), costs, strict=True)
}

# NeedScore from 44f9ea53 ItemExchangeConfig. Metadata from 505d8e68 ITEM.
PRICES = {45239: 5000, 45240: 15000, 45301: 10, 45381: 10}
ITEMS = {
    '45239': dict(name='冰元净魄', icon=6274, max_stack=99, trade_flag=1,
                  desc='玄冰凝气，净化凡体。冰寒之气萦绕的灵物，望之则心境平和、清气流转。具有神秘灵效。'
                       '#r【品级】凡品#r【功能】提升护驾的品级#r【使用方法】与#Y飞升#n的初级护驾一同炼气，可获得中级护驾。'
                       '#r【温馨提示】不会改变护驾的初值、龙骨和灵石属性'),
    '45240': dict(name='炎元炼魄', icon=6275, max_stack=99, trade_flag=1,
                  desc='炎阳铸体，炼化道胎。炎阳内敛的奇异物品，四周光华灼灼，令人不敢直视。具有神秘灵效。'
                       '#r【品级】上品#r【功能】提升护驾的品级#r【使用方法】与#Y飞升#n的中级护驾一同炼气，可获得高级护驾。'
                       '#r【温馨提示】不会改变护驾的初值、龙骨和灵石属性'),
    '45301': dict(name='女娲之殇', icon=2092, max_stack=999, trade_flag=0,
                  desc='自西梁创国便存在的上古晶玉，残留了古神的灵力，最早在秘境落胎泉中发现。'
                       '#R西梁女国集市（55，73）#n的#R西梁工部郎中#n正募集此物，修缮百灵塔。'
                       '#r【功能】#r    兑换秘境套装#r    兑换守护泉娃#r    在第二门神处兑换秘境积分#n#r【不可交易】'),
    '45381': dict(name='广灵丹', icon=6539, max_stack=99, trade_flag=1,
                  desc='用以培养灵兽的药丸，尤其为护驾所钟爱，可以为守护增加一定量的战斗经验，护驾使用更具神效。'
                       '为什么守护吃没护驾吃的效果好，那当然，你见过狗狗爱吃猫粮的吗#83'
                       '#r【使用方法】物品栏切换使用对象为守护，右键点击使用。'),
}
ITEMS.update(EQUIPMENT_ITEMS)


def near_npc(game, nid):
    from native946_npc_services import NpcServices

    if (game.character['map_id'], nid) != NPC:
        raise ValueError('请到长安找马梦启办理。')
    NpcServices(game).validate(nid)


def execute(game, nid, mode):
    near_npc(game, nid)
    close = game.close_npc_dialogue()
    if mode == 'help':
        return close, text_notice('可用殇玉之灵兑换装备和物品。二档起请把一件未加锁的上一档装备放在随身背包。')
    if mode not in (EQUIPMENT, MATERIALS):
        return close, text_notice(f'{mode}暂未开放。')
    game.npc_service_session = dict(kind=SESSION, mode=mode, expires=monotonic() + 180)
    # The native renderer populates both lists from INFO_ACCESSORIES_TRANS_CONFIG.
    return close, packet(OPEN, [('array', 'number'), 'number'], [list(PRICES) if mode == MATERIALS else [], mode])


def offer(game, mode, kind):
    if mode == MATERIALS:
        if kind in PRICES:
            return 0, PRICES[kind]
    else:
        race = game.character['race']
        if race in PENDANTS and kind in (*YUANPO, *PENDANTS[race], *RINGS[race]):
            return EQUIPMENT_QUOTES[kind]
    raise ValueError('该物品不在当前兑换货单中。')


def receive(game, mid, reader):
    kind = reader.integer()
    count = reader.integer() if mid == BUY else None
    reader.finish()
    session = game.npc_service_session or {}
    if session.get('kind') != SESSION or monotonic() > session['expires']:
        raise ValueError('请在马梦启处重新打开兑换窗口。')
    near_npc(game, NPC[1])
    mode = session['mode']
    base, cost = offer(game, mode, kind)
    if mid == QUERY:
        game.npc_service_session = {**session, 'selected': kind, 'expires': monotonic() + 180}
        return packet(DETAIL, ['number'] * 4 + ['string'], [kind, base, cost, 0, ''])

    if session.get('selected') != kind:
        raise ValueError('请先重新选中要兑换的物品。')
    if count < 1:
        raise ValueError('请输入有效的兑换数量。')
    if mode == EQUIPMENT and count != 1:
        raise ValueError('装备每次只能领取一件。')
    return redeem(game, kind, count, cost, equipment=mode == EQUIPMENT, base=base)


def available_items(db, cid, kind, pages, locked):
    return [
        row for row in db.execute(
            'SELECT i.* FROM inventory i '
            'LEFT JOIN native_market_holds h ON h.kind=1 AND h.asset=i.id '
            'LEFT JOIN cosmetic_expiry e ON e.item_id=i.id '
            'WHERE i.character_id=? AND i.type=? AND h.asset IS NULL '
            'AND (coalesce(e.expires,0)=0 OR e.expires>?) ORDER BY i.page,i.slot',
            (cid, kind, int(time())),
        ) if row['page'] in pages and row['id'] not in locked
    ]


def deduct(db, stacks, total):
    from native946_mall_uses import consume

    if sum(row['amount'] for row in stacks) < total:
        raise ValueError('背包中可用的殇玉之灵不足。')
    for row in stacks:
        debit = min(total, row['amount'])
        consume(db, row, debit)
        total -= debit
        if not total:
            return


def inherit_properties(previous, base, new):
    result = new.copy()
    for name, value in previous.items():
        delta = value - base.get(name, 0)
        if delta:
            result[name] = result.get(name, 0) + delta
    return result


def migrate_saved_pendants(db):
    """Fill the wear fields on pendants issued while this tier was preview-only for wear."""
    rows = db.execute(
        'SELECT e.item_id, e.requirements, i.type FROM native_equipment e '
        'JOIN inventory i ON i.id=e.item_id AND i.character_id=e.character_id '
        'WHERE e.rule_version=? AND e.slot=13 AND e.grade BETWEEN 6 AND 8 AND e.max_durability=0',
        (EQUIPMENT_DATA['version'],),
    ).fetchall()
    migrated = 0
    for row in rows:
        need = json.loads(row['requirements'])
        if not need.pop('accessory_wear_pending', False):
            continue
        meta = EQUIPMENT_ITEMS[str(row['type'])]
        need['level'] = meta['wear']['level']
        db.execute('UPDATE native_equipment SET requirements=?,durability=?,max_durability=? WHERE item_id=?',
                   (json.dumps(need, ensure_ascii=False), meta['durability'], meta['durability'], row['item_id']))
        migrated += 1
    return migrated


def award_equipment(db, progression, kind, base, previous):
    from native946_equipment import persist

    meta = EQUIPMENT_ITEMS[str(kind)]
    wear = meta['wear']
    profile = dict(reference_id=kind, grade=meta['grade'], slot=meta['slot'], role='全部',
                   need={'accessory_percent': meta['percent']},
                   level=wear.get('level', 0), rebirth=wear.get('rebirth', 0),
                   durability=meta['durability'], kind={12:'戒指',13:'玉佩',14:'元魄'}[meta['slot']])
    if meta['race']:
        profile['native_race'] = meta['race']
    for key in ('ascension', 'level_exempt'):
        if key in wear:
            profile[key] = wear[key]
    cid = progression.cid
    props = meta['properties']
    old = None
    if previous:
        iid = previous['id']
        old = db.execute('SELECT properties,durability,max_durability FROM native_equipment WHERE character_id=? AND item_id=?',
                         (cid, iid)).fetchone()
        old_base = EQUIPMENT_ITEMS[str(base)]['properties']
        if old:
            props = inherit_properties(json.loads(old['properties']), old_base, props)
        presets = db.execute('SELECT set_index,properties FROM native_equipment_attribute_sets '
                             'WHERE character_id=? AND item_id=?', (cid, iid)).fetchall()
        for preset in presets:
            rebased = inherit_properties(json.loads(preset['properties']), old_base, meta['properties'])
            db.execute('UPDATE native_equipment_attribute_sets SET properties=? WHERE character_id=? AND item_id=? AND set_index=?',
                       (json.dumps(rebased, ensure_ascii=False), cid, iid, preset['set_index']))
        # The new type occupies the consumed item's grid. Item-instance
        # references carry sockets, applied refinements and engravings forward.
        db.execute('UPDATE inventory SET type=? WHERE character_id=? AND id=?', (kind, cid, iid))
        db.execute('DELETE FROM native_equipment WHERE character_id=? AND item_id=?', (cid, iid))
    else:
        page, slot = progression.free_bag_slot()
        iid = db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,1)',
                         (cid, kind, page, slot)).lastrowid
    persist(db, cid, iid, profile, props)
    db.execute('UPDATE native_equipment SET rule_version=? WHERE character_id=? AND item_id=?',
               (EQUIPMENT_DATA['version'], cid, iid))
    if old and old['max_durability'] > 0:
        loss = max(0, old['max_durability'] - old['durability'])
        db.execute('UPDATE native_equipment SET durability=max(0,max_durability-?) WHERE character_id=? AND item_id=?',
                   (loss, cid, iid))
    return iid


def redeem(game, kind, count, cost, *, equipment, base):
    from native946_inventory_features import give
    from native946_inventory_locks import records
    from native946_mall_bags import pages
    from native946_refinement import state as refinement_state

    progression = game.progression
    cid = progression.cid
    total = cost * count
    previous = None
    iid = None
    with progression.transaction() as db:
        normal = pages(db, cid)
        locked = records(db, cid)
        if base:
            matches = [row for row in available_items(db, cid, base, normal, locked) if row['amount'] == 1]
            if len(matches) != 1:
                raise ValueError(f'请在随身背包中留一件可用的{ITEMS[str(base)]["name"]}，再领取下一档。')
            previous = matches[0]
            if refinement_state(db, cid, previous['id'])['pending']:
                raise ValueError('请先完成上一档装备的炼化选择。')
        deduct(db, available_items(db, cid, CURRENCY, normal, locked), total)
        if equipment:
            iid = award_equipment(db, progression, kind, base, previous)
        else:
            give(db, progression, kind, count)
    game.npc_service_session = None
    close = packet(1183, ['string'], [PANEL])
    notice = text_notice(f'兑换获得{ITEMS[str(kind)]["name"]}×{count}，消耗殇玉之灵×{total}。')

    def render():
        description = (progression.item_description(iid),) if iid is not None else ()
        return (*progression.item_packets(), *description, close, notice)

    return game.defer_packets(render, fallback=(close, notice))
