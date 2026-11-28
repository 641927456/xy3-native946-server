"""Classic two-slot 微瑕宝石 synthesis and the approved local supply."""

from collections import defaultdict
from secrets import randbelow
from time import monotonic

from native946_codec import packet, text_notice
from native946_sanjie_workshop import ITEMS


NPC = (2077, 3415)
ACTION = 'ordinary_gem'
BASE_TYPES = frozenset(range(1500, 1525, 5))
GEM_TYPES = frozenset(range(1500, 1525))
UPGRADABLE = GEM_TYPES - {kind+4 for kind in BASE_TYPES}
TEXT = '两颗颜色和等级相同的微瑕宝石可合成高一级宝石，最高五级。'


def option(label, op, **fields):
    return label, dict(kind=ACTION, op=op, **fields)


def menu(service):
    return service._menu(NPC[1], TEXT, [option('合成微瑕宝石', 'open'),
                                        option('批量合成同级宝石（本机）', 'groups'),
                                        option('领用一级微瑕宝石（本机）', 'supply_colors')])


def execute(service, nid, action):
    from native946_inventory_features import consume, give, owned
    from native946_inventory_locks import records as locked_items
    from native946_mall_bags import pages

    npc = service.validate(nid)
    if (npc['scene_id'], nid) != NPC:
        raise ValueError('请找流光居的乎伦儿合成宝石。')
    game, p = service.g, service.p
    op = action['op']
    if op == 'open':
        # Keep this 1033 session namespace disjoint from inventory-lock prompts.
        session = 600_000_000 + randbelow(1 << 28)
        game.ordinary_gem_session = (session, monotonic() + 300)
        return (packet(1183, ['string'], ['dlg_npc_chat']), packet(1238, ['number'], [session]))
    if op == 'supply_colors':
        return service._menu(nid, '本机提供五色一级微瑕宝石。请选择颜色。',
                             [option(ITEMS[str(kind)]['name'], 'supply_amount', item_type=kind) for kind in sorted(BASE_TYPES)])
    if op in ('supply_amount', 'supply'):
        kind = action['item_type']
        if kind not in BASE_TYPES:
            raise ValueError('只能领用一级微瑕宝石。')
        name = ITEMS[str(kind)]['name']
        if op == 'supply_amount':
            return service._menu(nid, f'一级{name}每颗占一格背包。',
                                 [option(f'领用{name}×{count}', 'supply', item_type=kind, amount=count)
                                  for count in (2, 16)])
        count = action['amount']
        if count not in (2, 16):
            raise ValueError('领取数量无效。')
        with p.transaction() as db:
            give(db, p, kind, count)
        return game.defer_packets(lambda: (*p.item_packets(), text_notice(f'获得一级{name}×{count}（本机）。')))
    if op == 'groups':
        groups = defaultdict(list)
        with p.transaction(write=False) as db:
            backpack = pages(db, p.cid)
            locked = locked_items(db, p.cid)
            rows = db.execute('SELECT id,type,page FROM inventory WHERE character_id=? AND type BETWEEN 1500 AND 1524 '
                              'ORDER BY type,id', (p.cid,))
            for row in rows:
                if row['page'] in backpack and row['type'] in UPGRADABLE and row['id'] not in locked:
                    groups[row['type']].append(row['id'])
        eligible = [(kind, ids[:len(ids) - len(ids) % 2]) for kind, ids in groups.items() if len(ids) >= 2]
        if not eligible:
            raise ValueError('背包里至少要有两颗未锁定的同色同级微瑕宝石。')
        page = action.get('page', 0)
        options = [option(f"{(kind-1500)%5+1}级{ITEMS[str(kind)]['name']}×{len(ids)} → {len(ids)//2}颗高一级宝石",
                          'batch', item_type=kind, items=ids) for kind, ids in eligible[page*8:page*8+8]]
        for label, index in (('上一页', page-1), ('下一页', page+1)):
            if 0 <= index and index*8 < len(eligible):
                options.append(option(label, 'groups', page=index))
        return service._menu(nid, '每两颗合成一颗，单次只升一级。', options)
    if op != 'batch':
        raise ValueError('请选择宝石服务。')
    kind, ids = action['item_type'], action['items']
    if kind not in UPGRADABLE or not ids or len(ids) % 2 or len(set(ids)) != len(ids):
        raise ValueError('请重新查询当前可批量合成的宝石。')
    with p.transaction() as db:
        rows = [owned(db, p.cid, iid) for iid in ids]
        if any(row['type'] != kind for row in rows):
            raise ValueError('微瑕宝石已变化，请重新查询。')
        for iid in ids:
            consume(db, p.cid, iid)
        give(db, p, kind+1, len(ids)//2)
    notice = text_notice(f"合成获得{(kind-1500)%5+2}级{ITEMS[str(kind+1)]['name']}×{len(ids)//2}。")
    return game.defer_packets(lambda: (*p.item_packets(), notice))


def matches(game, reader):
    from native946_login import MessageReader

    session = getattr(game, 'ordinary_gem_session', None)
    if not session:
        return False
    try:
        probe = MessageReader(reader.data[reader.offset:])
        count = probe.take(1)[0]
        if count > 2:
            return False
        for _ in range(count):
            probe.string()
        current = probe.integer()
        probe.finish()
        return current == session[0]
    except ValueError:
        return False


def submit(game, reader):
    from native946_inventory_features import consume, give, owned
    from native946_npc_services import NpcServices

    count = reader.take(1)[0]
    values = [reader.string() for _ in range(count)]
    session = reader.integer()
    reader.finish()
    active = getattr(game, 'ordinary_gem_session', None)
    if not active or active[0] != session or monotonic() > active[1]:
        raise ValueError('合成会话已失效，请重新打开。')
    # This native panel closes as soon as it submits the selection.
    game.ordinary_gem_session = None
    if not values:
        return ()
    if len(values) != 2 or any(not v.isdigit() or not 1 <= len(v) <= 10 for v in values):
        raise ValueError('请选择两颗微瑕宝石。')
    first, second = map(int, values)
    if first == second:
        raise ValueError('请分别选择两颗微瑕宝石。')
    npc = NpcServices(game).validate(NPC[1])
    if (npc['scene_id'], npc['npc_id']) != NPC:
        raise ValueError('请在流光居合成微瑕宝石。')
    p = game.progression
    with p.transaction() as db:
        left, right = (owned(db, p.cid, iid) for iid in (first, second))
        kind = left['type']
        if kind not in GEM_TYPES or right['type'] != kind:
            raise ValueError('只能合成两颗颜色和等级相同的微瑕宝石。')
        if kind not in UPGRADABLE:
            raise ValueError('五级微瑕宝石已达最高等级。')
        consume(db, p.cid, first)
        consume(db, p.cid, second)
        give(db, p, kind+1)
    notice = text_notice(f"合成获得{(kind-1500)%5+2}级{ITEMS[str(kind+1)]['name']}。")
    return game.defer_packets(lambda: (*p.item_packets(), notice))
