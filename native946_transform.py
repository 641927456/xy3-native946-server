"""Native eight-kind / nine-slot transformation collection and appearance."""
import json
from pathlib import Path
from time import time

from native946_codec import packet, text_notice
from native946_inventory_features import DATA, RULES, consume, give, owned


EXCHANGE_NPC = (2011, 2614)
EXCHANGE_RULES = json.loads(Path(__file__).with_name('native946_transform_exchange_data.json').read_text('utf8'))
EXCHANGE_CARDS = {int(card): DATA['transform_cards'][card] for card in EXCHANGE_RULES['card_achievements']}
EXCHANGE_STATE = 'transform_card_exchange'
MAKEUP_REMOVER = 47396


def exchange_price(card):
    return EXCHANGE_CARDS[card]['trans_money'] * EXCHANGE_RULES['price_multiple']


def exchange_card_status(db, cid):
    from native946_role_systems import state

    redeemed = state(db, cid, EXCHANGE_STATE, {'redeemed': []})['redeemed']
    held = (kind for (kind,) in db.execute('SELECT DISTINCT type FROM inventory WHERE character_id=?', (cid,))
            if kind in EXCHANGE_CARDS)
    learned = (kind for (kind,) in db.execute('SELECT card_type FROM native_transform_cards WHERE character_id=?', (cid,))
               if kind in EXCHANGE_CARDS)
    return {**dict.fromkeys(redeemed, '已兑换'), **dict.fromkeys(held, '已持有'), **dict.fromkeys(learned, '已收录')}


def exchange_action(op, **fields):
    return dict(kind='lineup_npc', op='transform_exchange', step=op, **fields)

def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_transform_levels (
      character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
      kind INTEGER NOT NULL CHECK(kind BETWEEN 1 AND 8),level INTEGER NOT NULL DEFAULT 0,
      exp INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(character_id,kind))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_transform_cards (
      character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
      card_type INTEGER NOT NULL,PRIMARY KEY(character_id,card_type))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_transform_slots (
      character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
      kind INTEGER NOT NULL,slot INTEGER NOT NULL,card_type INTEGER NOT NULL,
      PRIMARY KEY(character_id,kind,slot))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_transform_state (
      character_id INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE,
      shape INTEGER NOT NULL DEFAULT 0,expires INTEGER NOT NULL DEFAULT 0)''')

class Transform:
    def __init__(self,game):self.g=game;self.p=game.progression
    def exchange(self, npc, action):
        from native946_achievements import TRANSFORM_KINDS, transform_level
        from native946_npc_services import NpcServices

        services = NpcServices(self.g)
        nid = npc['npc_id']
        if (npc['scene_id'], nid) != EXCHANGE_NPC:
            raise ValueError('请到花果山找崩将军兑换。')
        step = action['step']
        minimum = EXCHANGE_RULES['minimum_level']
        if step == 'buy':
            return self.redeem_card(action['card'])
        if step == 'buy_remover':
            price = EXCHANGE_RULES['makeup_remover_cash']
            with self.p.transaction() as db:
                self._purchase(db, MAKEUP_REMOVER, price)
            return self._exchange_reply(f'已用{price:,}现金兑换卸妆水×1。')
        if step == 'remover':
            price = EXCHANGE_RULES['makeup_remover_cash']
            with self.p.transaction(write=False) as db:
                cash = db.execute('SELECT gold FROM characters WHERE id=?', (self.p.cid,)).fetchone()[0]
            return services._menu(nid, f'本机兑换卸妆水，每瓶{price:,}现金，当前有{cash:,}现金。'
                                       '#r替换已经配置的变身卡时，从可用背包消耗一瓶。',
                                  [('确认兑换一瓶', exchange_action('buy_remover')),
                                   ('取消', dict(kind='close_dialogue'))], speaker=nid)

        with self.p.transaction(write=False) as db:
            cid = self.p.cid
            status = exchange_card_status(db, cid)
            level = transform_level(db, cid)
            cash = db.execute('SELECT gold FROM characters WHERE id=?', (cid,)).fetchone()[0]

        if step == 'catalog':
            choices = []
            for kind, name in enumerate(TRANSFORM_KINDS, 1):
                count = sum(card not in status for card, row in EXCHANGE_CARDS.items() if row['kind'] == kind)
                choices.append((f'{name}（{count} 张可兑换）', exchange_action('list', category=kind)))
            multiple = EXCHANGE_RULES['price_multiple']
            text = (f'任一变化术达到{minimum}级即可兑换，当前最高{level}级。'
                    f'#r每个角色每张限一次，兑换价为单次变身费用的{multiple}倍。'
                    '#r选择类别查看卡片。兑换后可在背包右键收录。')
            return services._menu(nid, text, choices, speaker=nid)
        if step == 'list':
            kind = action['category']
            choices = []
            for card, row in EXCHANGE_CARDS.items():
                if row['kind'] != kind:
                    continue
                label = status.get(card, f'{exchange_price(card):,} 现金')
                choices.append((f'{row["card_name"]}（{label}）', exchange_action('detail', card=card)))
            choices.append(('返回分类', exchange_action('catalog')))
            return services._menu(nid, f'{TRANSFORM_KINDS[kind - 1]}#r请选择卡片查看兑换条件。', choices, speaker=nid)
        if step != 'detail':
            raise ValueError('请重新打开变身卡兑换目录。')

        card = action['card']
        row = EXCHANGE_CARDS[card]
        price = exchange_price(card)
        choices = [('返回卡片列表', exchange_action('list', category=row['kind']))]
        if card not in status:
            choices.insert(0, ('确认兑换', exchange_action('buy', card=card)))
        text = (f'{row["card_name"]}需要{price:,}现金，当前有{cash:,}现金。'
                f'#r变化术要求{minimum}级，当前最高{level}级。')
        if card in status:
            text += '#r' + status[card] + '这张变身卡。'
        return services._menu(nid, text, choices, speaker=nid)

    def redeem_card(self, card):
        from native946_achievements import transform_level
        from native946_role_systems import save, state

        if card not in EXCHANGE_CARDS:
            raise ValueError('这张卡不在本机兑换目录。')
        cid = self.p.cid
        minimum = EXCHANGE_RULES['minimum_level']
        price = exchange_price(card)
        with self.p.transaction() as db:
            if transform_level(db, cid) < minimum:
                raise ValueError(f'任一变化术达到{minimum}级后才可兑换。')
            status = exchange_card_status(db, cid).get(card)
            if status:
                raise ValueError(f'{status}这张变身卡。')
            self._purchase(db, card, price)
            saved = state(db, cid, EXCHANGE_STATE, {'redeemed': []})
            saved['redeemed'].append(card)
            save(db, cid, EXCHANGE_STATE, saved)

        return self._exchange_reply(f'已用{price:,}现金兑换{EXCHANGE_CARDS[card]["card_name"]}，请在背包右键收录。')

    def _purchase(self, db, kind, cash):
        if not db.execute('UPDATE characters SET gold=gold-? WHERE id=? AND gold>=?',
                          (cash, self.p.cid, cash)).rowcount:
            raise ValueError('可用现金不足。')
        give(db, self.p, kind)

    def _exchange_reply(self, message):
        close = self.g.close_npc_dialogue()
        notice = text_notice(message)
        return self.g.defer_packets(lambda: (close, *self.p.item_packets(), *self.p.attribute_packets(), notice),
                                    fallback=(close, notice))

    def info(self,db,kind):
        if type(kind) is not int or not 1<=kind<=8:raise ValueError('变化术种类无效。')
        row=db.execute('SELECT level,exp FROM native_transform_levels WHERE character_id=? AND kind=?',(self.p.cid,kind)).fetchone()
        level,exp=tuple(row) if row else (0,0)
        return dict(index=kind,Level=level,Exp=exp,MaxExp=RULES['transform_level_exp'],
                    NeedCash=RULES['transform_study_cash']*(level+1),AddExp=RULES['transform_study_exp'])
    def messages(self,kind):
        from native946_progression import lua_data
        with self.p.transaction(write=False) as db:
            info=self.info(db,kind);slots={s:0 for s in range(1,info['Level']//8+1)}
            slots.update({r['slot']:r['card_type'] for r in db.execute('SELECT slot,card_type FROM native_transform_slots WHERE character_id=? AND kind=?',(self.p.cid,kind)) if r['slot'] in slots})
        return (packet(3460,['string'],[lua_data(info)]),packet(3461,['number','string'],[kind,lua_data(slots)]))
    def slot(self,db,kind,slot):
        info=self.info(db,kind)
        if type(slot) is not int or not 1<=slot<=min(9,info['Level']//8):raise ValueError('该卡槽尚未解锁，每8级解锁一个卡槽。')
        return db.execute('SELECT card_type FROM native_transform_slots WHERE character_id=? AND kind=? AND slot=?',(self.p.cid,kind,slot)).fetchone()
    def learn(self,iid):
        from native946_achievements import transform_card_completion_packets

        with self.p.transaction() as db:
            item=owned(db,self.p.cid,iid)
            meta=DATA['transform_cards'].get(str(item['type']))
            if not meta or not meta['kind']:raise ValueError('变身卡种类未定义。')
            if db.execute('SELECT 1 FROM native_transform_cards WHERE character_id=? AND card_type=?',(self.p.cid,item['type'])).fetchone():raise ValueError('已经收录过这张变身卡。')
            consume(db,self.p.cid,iid)
            db.execute('INSERT INTO native_transform_cards VALUES(?,?)',(self.p.cid,item['type']))
            completion = transform_card_completion_packets(db, self.p.cid, meta['kind'])
        self.g.last_event=dict(action='transform_card_learned',card_type=item['type'])
        return self.g.defer_packets(lambda:(*self.p.item_packets(),*self.messages(meta['kind']),
                                            *completion,text_notice('已收录'+meta['card_name']+'，解锁卡槽后即可配置。')))
    def receive(self,mid,r):
        from native946_progression import lua_data
        if self.g.battle is not None:raise ValueError('战斗中不能学习或使用变化术。')
        if mid==3465:
            r.finish()
            return (*self.messages(1),text_notice('七十二变本机规则：每次学习提升1级，现金为1000×下一等级；每8级解锁一槽。变身按卡片标价扣现金，持续1小时。花果山崩将军提供本机变身卡和卸妆水兑换。'))
        kind=r.integer()
        if mid==3466:r.finish();return self.messages(kind)
        arg=r.integer()
        if mid==3470:
            from native946_achievements import transform_completion_packets, transform_level

            r.finish()
            if arg not in (1,2):raise ValueError('学习次数无效。')
            with self.p.transaction() as db:
                info=self.info(db,kind);count=min(1 if arg==1 else 10,RULES['transform_max_level']-info['Level'])
                if count<=0:raise ValueError('该变化术已达到72级。')
                cost=sum(RULES['transform_study_cash']*(info['Level']+i+1) for i in range(count))
                if db.execute('SELECT gold FROM characters WHERE id=?',(self.p.cid,)).fetchone()[0]<cost:raise ValueError('学习变化术所需现金不足。')
                previous_level = transform_level(db, self.p.cid)
                new_level = info['Level'] + count
                db.execute('UPDATE characters SET gold=gold-? WHERE id=?',(cost,self.p.cid))
                db.execute('INSERT INTO native_transform_levels VALUES(?,?,?,0) ON CONFLICT(character_id,kind) DO UPDATE SET level=excluded.level,exp=0',(self.p.cid,kind,new_level))
                completion = transform_completion_packets(db, self.p.cid, previous_level, new_level)
            self.g.last_event=dict(action='transform_studied',kind=kind,count=count,cash=cost)
            return self.g.defer_packets(lambda:(*self.p.attribute_packets(),*self.messages(kind),*completion))
        selected=r.integer() if mid==3468 else None;r.finish()
        with self.p.transaction(write=mid in (3464, 3468)) as db:
            row=self.slot(db,kind,arg)
            if mid==3467:
                learned={r[0] for r in db.execute('SELECT card_type FROM native_transform_cards WHERE character_id=?',(self.p.cid,))}
                selected_cards={r[0] for r in db.execute('SELECT card_type FROM native_transform_slots WHERE character_id=? AND kind=?',(self.p.cid,kind))}
                pool={int(k):(1 if int(k) in selected_cards else 2 if int(k) in learned else 0) for k,v in DATA['transform_cards'].items() if v['kind']==kind}
                return packet(3462,['number']*2+['string'],[kind,arg,lua_data(pool)])
            if mid==3468:
                meta=DATA['transform_cards'].get(str(selected))
                if not meta or meta['kind']!=kind or not db.execute('SELECT 1 FROM native_transform_cards WHERE character_id=? AND card_type=?',(self.p.cid,selected)).fetchone():raise ValueError('尚未收录该类变身卡。')
                if db.execute('SELECT 1 FROM native_transform_slots WHERE character_id=? AND kind=? AND card_type=? AND slot<>?',(self.p.cid,kind,selected,arg)).fetchone():raise ValueError('这张变身卡已经配置在另一个卡槽中。')
                if row and row[0]!=selected:
                    from native946_inventory_locks import records
                    from native946_mall_bags import pages
                    from native946_player_market import is_held

                    bag_pages = pages(db, self.p.cid)
                    locked = records(db, self.p.cid)
                    removable = next((iid for iid, page in db.execute(
                        'SELECT id,page FROM inventory WHERE character_id=? AND type=? ORDER BY id',
                        (self.p.cid, MAKEUP_REMOVER)) if page in bag_pages and iid not in locked and not is_held(db, 1, iid)), None)
                    if removable is None:raise ValueError('更换已配置的变身卡需要一瓶可用的卸妆水。')
                    consume(db, self.p.cid, removable, 1)
                db.execute('INSERT INTO native_transform_slots VALUES(?,?,?,?) ON CONFLICT(character_id,kind,slot) DO UPDATE SET card_type=excluded.card_type',(self.p.cid,kind,arg,selected))
            elif mid==3469:
                return packet(3463,['number']*2+['string'],[kind,arg,lua_data(DATA['transform_cards'].get(str(row[0]),{}) if row else {})])
            elif mid==3464:
                if not row:raise ValueError('请先为卡槽配置一张变身卡。')
                meta=DATA['transform_cards'][str(row[0])]
                if not meta['shape']:raise ValueError('该卡造型尚未在本机资源中对应，未扣除现金。')
                if db.execute('SELECT gold FROM characters WHERE id=?',(self.p.cid,)).fetchone()[0]<meta['trans_money']:raise ValueError('变化所需现金不足。')
                db.execute('UPDATE characters SET gold=gold-? WHERE id=?',(meta['trans_money'],self.p.cid))
                db.execute('INSERT INTO native_transform_state VALUES(?,?,?) ON CONFLICT(character_id) DO UPDATE SET shape=excluded.shape,expires=excluded.expires',(self.p.cid,meta['shape'],int(time())+RULES['transform_seconds']))
            else:raise ValueError('变化术操作无效。')
        if mid==3464:
            from native946_cosmetics import Cosmetics
            self.g.last_event=dict(action='transform_applied',kind=kind,slot=arg)
            return self.g.defer_packets(lambda:(*self.p.attribute_packets(),*Cosmetics(self.g).visual_packets(),packet(1183,['string'],['dlg_new72trans_main'])))
        return self.g.defer_packets(lambda:(*self.p.item_packets(),*self.messages(kind)))
