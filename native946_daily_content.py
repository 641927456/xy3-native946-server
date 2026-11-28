"""Daily content data and the 946 Three Realms Token exchange panels."""
import json
from pathlib import Path
from random import SystemRandom
from time import monotonic

from native946_codec import packet, text_notice


DATA = json.loads(Path(__file__).with_name('native946_daily_content_data.json').read_text('utf8'))
ITEMS = DATA['items']
EXCHANGE=DATA['sanjie_exchange']
STANDARD_STORE = (2001, 4101)
ADVANCED_STORE = (2001, 5500)
STANDARD_BUY = 1708
ADVANCED_BUY = 1714
NATIVE_BUYS = frozenset({STANDARD_BUY, ADVANCED_BUY})
SESSION_KIND = 'native_sanjie_exchange'
CURRENCY_TOKEN = 2
ITEM_CATEGORY = 1
TOKEN_TYPE = 8530
RENDE_TOKEN_TYPE = 8774
TOKEN_PAGE = 32
TOKEN_VIEW_ID = -TOKEN_TYPE
TOKEN_STACK_LIMIT = 9999
RNG = SystemRandom()


def exchange_balance(db,cid):
    row=db.execute('SELECT sanjie FROM native_npc_quest_wallet WHERE character_id=?',(cid,)).fetchone()
    return row[0] if row else 0


def exchange_goods(scene, nid, character):
    from native946_characters import ROLES

    offered = EXCHANGE['npcs'].get(f'{scene}:{nid}')
    if offered is None:
        return None
    race = character['race']
    role = ROLES[str(character['role_id'])]['name']
    goods = []
    for kind in offered:
        profile = EXCHANGE['goods'][str(kind)].get('equipment', {})
        if profile.get('native_race', race) == race and profile.get('role', '全部') in ('全部', role):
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
    return packet(1698, ['number'] * 4, [nid, CURRENCY_TOKEN, balance, max(TOKEN_STACK_LIMIT, balance)])


def exchange_menu(game,npc):
    nid=npc['npc_id']
    scene = npc['scene_id']
    goods=exchange_goods(scene,nid,game.character)
    if goods is None:return None
    if (scene, nid) in (STANDARD_STORE, ADVANCED_STORE):
        close = game.close_npc_dialogue()
        game.npc_service_session = dict(kind=SESSION_KIND, npc=nid, scene=scene, expires=monotonic()+120)
        offers = [(kind, EXCHANGE['goods'][str(kind)]) for kind in goods]
        if (scene, nid) == ADVANCED_STORE:
            rows = [dict(id=index, type=kind, ptype=good.get('currency', TOKEN_TYPE),
                         pcount=good['price'], cate=ITEM_CATEGORY)
                    for index, (kind, good) in enumerate(offers, 1)]
            return (close, *game.progression.item_packets(pages={TOKEN_PAGE}),
                    packet(1694, ['number', ('array', 'advitemexc_item')], [nid, rows]))
        rows = [dict(id=index, type=kind, token=good['price'],
                     needitem=-1, needsumm=-1, summ_rei=-1, summ_grade=-1)
                for index, (kind, good) in enumerate(offers, 1)]
        with game.progression.transaction(write=False) as db:
            balance = exchange_balance(db, game.progression.cid)
        return (close, packet(1686, ['number', 'number', ('array', 'excseller_item')],
                              [nid, CURRENCY_TOKEN, rows]), balance_packet(nid, balance))
    with game.progression.transaction(write=False) as db:
        balance=exchange_balance(db,game.progression.cid)
    game.dialog_actions=[dict(kind='sanjie_exchange',item=kind) for kind in goods]
    game.dialog_actions.append(dict(kind='close_dialogue'))
    labels=[f'{ITEMS[str(kind)]["name"]}（{EXCHANGE["goods"][str(kind)]["price"]}枚三界令）' for kind in goods]
    return game.menu(f'你有{balance}枚三界令。请选择要兑换的物品。',[*labels,'离开'],nid)


def exchange(game,nid,kind):
    from native946_npc_services import NpcServices

    npc = NpcServices(game).validate(nid)
    if (npc['scene_id'], nid) in (STANDARD_STORE, ADVANCED_STORE):
        raise ValueError('请重新打开三界令兑换窗口。')
    return redeem(game, npc['scene_id'], nid, kind, 1)


def receive(game, mid, reader):
    from native946_npc_services import NpcServices

    nid, kind = reader.integer(), reader.integer()
    if mid == STANDARD_BUY:
        amount, material, guardian = (reader.integer() for _ in range(3))
        if (amount, material, guardian) != (1, -1, -1):
            raise ValueError('普通兑换一次只能兑换一件商品。')
        store, panel = STANDARD_STORE, 'sanjieling_change_panel'
    else:
        category, amount = reader.integer(), reader.integer()
        if category != ITEM_CATEGORY:
            raise ValueError('此处没有该三界令商品。')
        store, panel = ADVANCED_STORE, 'shengzhu_change_panel'
    reader.finish()
    session = NpcServices(game)._session(SESSION_KIND, nid)
    if (session['scene'], nid) != store:
        raise ValueError('三界令兑换窗口不匹配。')
    return redeem(game, session['scene'], nid, kind, amount, panel=panel)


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


def redeem(game, scene, nid, kind, amount, *, panel=None):
    from native946_equipment import DATA as EQUIPMENT_RULES, persist, roll
    from native946_inventory_features import give

    if kind not in (exchange_goods(scene,nid,game.character) or ()):
        raise ValueError('此处没有该三界令商品。')
    progression=game.progression
    good=EXCHANGE['goods'][str(kind)]
    profile=good.get('equipment')
    currency=good.get('currency', TOKEN_TYPE)
    if amount < 1 or (profile and amount != 1):
        raise ValueError('兑换数量无效。')
    cost=good['price']*amount
    with progression.transaction() as db:
        balance=spend(db, progression.cid, currency, cost)
        if profile is None:
            give(db,progression,kind,amount)
        else:
            if 'craft_profile' in profile:
                recipe, attribute = profile['craft_profile']
                base = EQUIPMENT_RULES['crafting']['profiles'][recipe][attribute]
                profile = {**base, **profile, 'properties': roll(base, RNG)}
            page,slot=progression.free_bag_slot(progression._snapshot(db))
            iid=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,1)',
                           (progression.cid,kind,page,slot)).lastrowid
            persist(db,progression.cid,iid,profile,profile['properties'])
            db.execute('UPDATE native_equipment SET rule_version=? WHERE item_id=?',(EXCHANGE['version'],iid))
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
