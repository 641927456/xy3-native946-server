"""Persistent holds and the 946 player stall protocols."""
import json
from pathlib import Path
from time import monotonic,time

from native946_codec import packet, text_notice
from native946_mall_bags import pages, summon_limit
from native946_storage import transaction
from native946_trade import ITEM_TYPES, MAX_CASH, Trade, guardian_block, move_guardians

DATA = json.loads(Path(__file__).with_name('native946_player_market_data.json').read_text('utf8'))
LOCAL_RULES = DATA['local_rules']
BUY_TYPES = frozenset(DATA['purchase_types'])
BUY_GROUPS = {int(key): frozenset(row) for key, row in DATA['purchase_groups'].items()}
MAX_PRICE = 999_999_999
HOLD_ERROR = '物品或守护正在摆摊或拍卖，请先下架。'
OFFLINE_BASE = 20_000_000
REQUESTS = frozenset(range(1912, 1923)) | {3511, 3512, 3513, 3514, 3515}


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_market_holds (
        kind INTEGER NOT NULL, asset INTEGER NOT NULL, owner INTEGER NOT NULL,
        venue TEXT NOT NULL CHECK(venue IN ('stall','auction')), price INTEGER NOT NULL,
        PRIMARY KEY(kind,asset))''')
    db.execute('CREATE INDEX IF NOT EXISTS native_market_holds_owner ON native_market_holds(owner,venue)')
    db.execute('''CREATE TABLE IF NOT EXISTS native_stalls (
        cid INTEGER PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE,
        name TEXT NOT NULL, scene INTEGER NOT NULL, x INTEGER NOT NULL, y INTEGER NOT NULL,
        until INTEGER NOT NULL DEFAULT 0)''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_stall_orders (
        cid INTEGER NOT NULL REFERENCES native_stalls(cid) ON DELETE CASCADE,
        type INTEGER NOT NULL, price INTEGER NOT NULL CHECK(price>0),
        amount INTEGER NOT NULL CHECK(amount>0), PRIMARY KEY(cid,type))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_stall_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, cid INTEGER NOT NULL REFERENCES characters(id),
        buyer TEXT NOT NULL, itemname TEXT NOT NULL, itemamount INTEGER NOT NULL,
        needcash INTEGER NOT NULL, timestamp INTEGER NOT NULL, unread INTEGER NOT NULL DEFAULT 1)''')


def install_asset_guards(db):
    # Listed assets stay in their native slots so ITEM_D:sell and
    # SUMMON_D:sell can grey out the original entries.
    for kind, table, key in ((1, 'inventory', 'id'), (2, 'summons', 'id'),
                             (1, 'native_guardian_jade', 'item_id')):
        columns=[row[1] for row in db.execute(f'PRAGMA table_info({table})')]
        if not columns:continue
        for action in ('UPDATE', 'DELETE'):
            # Some existing flows write every guardian's fight/show fields
            # even when their values stay unchanged.
            if action == 'UPDATE' and kind == 2:
                relevant = ' AND (' + ' OR '.join(f'OLD."{col}" IS NOT NEW."{col}"' for col in columns if col!=key) + ')'
            else:
                relevant = ''
            db.execute(f'''CREATE TRIGGER IF NOT EXISTS native_market_{table}_{action.lower()}
                BEFORE {action} ON {table}
                WHEN EXISTS(SELECT 1 FROM native_market_holds WHERE kind={kind} AND asset=OLD.{key}){relevant}
                BEGIN SELECT RAISE(ABORT,'{HOLD_ERROR}'); END''')
    for table in ('native_guardian_equipment','native_guardian_jade'):
        if not db.execute(f'PRAGMA table_info({table})').fetchone():continue
        for action in ('INSERT','UPDATE'):
            target='NEW.summon_id' if action=='INSERT' else 'NEW.summon_id,OLD.summon_id'
            db.execute(f'''CREATE TRIGGER IF NOT EXISTS native_market_{table}_attach_{action.lower()}
                BEFORE {action} ON {table}
                WHEN EXISTS(SELECT 1 FROM native_market_holds WHERE kind=2 AND asset IN ({target}))
                BEGIN SELECT RAISE(ABORT,'{HOLD_ERROR}'); END''')


def hold(db, cid, kind, asset, venue, price):
    if is_held(db,kind,asset):
        raise ValueError(HOLD_ERROR)
    install_asset_guards(db)
    db.execute('INSERT INTO native_market_holds VALUES(?,?,?,?,?)',(kind,asset,cid,venue,price))

def is_held(db,kind,asset):
    return db.execute('SELECT 1 FROM native_market_holds WHERE kind=? AND asset=?',(kind,asset)).fetchone() is not None

def release(db, cid, kind, asset, venue):
    if not db.execute('DELETE FROM native_market_holds WHERE owner=? AND kind=? AND asset=? AND venue=?',
                      (cid,kind,asset,venue)).rowcount:
        raise ValueError('该商品已不在当前货架。')


def numbers(mid,*values):
    return packet(mid,['number']*len(values),values)


def bag_slot(db,cid):
    occupied={(r[0],r[1]) for r in db.execute('SELECT page,slot FROM inventory WHERE character_id=?',(cid,))}
    for page in pages(db,cid):
        for slot in range(1,25):
            if (page,slot) not in occupied:return page,slot
    raise ValueError('接收方背包已满。')


def cash(db,cid,delta):
    if not db.execute('UPDATE characters SET gold=gold+? WHERE id=? AND gold+? BETWEEN 0 AND ?',
                      (delta,cid,delta,MAX_CASH)).rowcount:
        raise ValueError('现金不足或余额超过上限。')


def transfer_item(db,row,recipient,amount):
    page,slot=bag_slot(db,recipient)
    if amount==row['amount']:
        db.execute('UPDATE inventory SET character_id=?,page=?,slot=? WHERE id=?',
                   (recipient,page,slot,row['id']))
        return row['id']
    db.execute('UPDATE inventory SET amount=amount-? WHERE id=?',(amount,row['id']))
    return db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,?,?,?,?)',
                      (recipient,row['type'],page,slot,amount)).lastrowid


def asset(db,cid,kind,iid):
    table = 'inventory' if kind == 1 else 'summons'
    row=db.execute(f'SELECT * FROM {table} WHERE character_id=? AND id=?',(cid,iid)).fetchone()
    if row is None:raise ValueError('物品或守护已不属于当前角色。')
    return dict(row)


def guard_capacity(db,cid,row):
    from native946_growth import species
    from native946_guardian_chamber import carried_count
    from native946_training import state
    from native946_summons import guardian_level_cap
    level=db.execute('SELECT level FROM characters WHERE id=?',(cid,)).fetchone()[0]
    if (state(db,cid)['rebirth']*1000+level<species(row['type'])['take_grade_num']
            or row['level']>guardian_level_cap(level,row)):
        raise ValueError('接收方未达到守护携带条件。')
    if carried_count(db,cid)>=summon_limit(db,cid):
        raise ValueError('接收方的守护栏已满。')


def sign(mid,stall):
    return packet(mid,['number','string','number','number','number'],
                  [stall['cid'],stall['name'],1,1,0])


def log_packet(row):
    return packet(1907,['store_log_item'],[dict(row,quan='')])


def close_stall(db,cid):
    refund=db.execute('SELECT coalesce(sum(price*amount),0) FROM native_stall_orders WHERE cid=?',(cid,)).fetchone()[0]
    if refund:
        # Refund is an existing liability, even if unrelated rewards raised the
        # character's balance between placement and close.
        db.execute('UPDATE characters SET gold=gold+? WHERE id=?',(refund,cid))
    db.execute("DELETE FROM native_market_holds WHERE owner=? AND venue='stall'",(cid,))
    db.execute('DELETE FROM native_stalls WHERE cid=?',(cid,))

def stall_open(game):
    with game.progression.transaction(write=False) as db:
        return db.execute('SELECT 1 FROM native_stalls WHERE cid=? AND until=0',(game.progression.cid,)).fetchone() is not None


def offline_id(iid):
    return OFFLINE_BASE < iid < OFFLINE_BASE*2


def finish_session(db_path,cid,*,login=False):
    with transaction(db_path) as db:
        row=db.execute('SELECT until FROM native_stalls WHERE cid=?',(cid,)).fetchone()
    if row and (login or not row[0]):
        with transaction(db_path,write=True) as db:
            current=db.execute('SELECT until FROM native_stalls WHERE cid=?',(cid,)).fetchone()
            if current and (login or not current[0]):close_stall(db,cid)
    if not login:return ()
    with transaction(db_path) as db:
        logs=db.execute('SELECT * FROM native_stall_log WHERE cid=? AND unread=1 ORDER BY id',(cid,)).fetchall()
    if not logs:return ()
    with transaction(db_path,write=True) as db:
        db.executemany('UPDATE native_stall_log SET unread=0 WHERE id=?',((row['id'],) for row in logs))
    return tuple(text_notice(f"摆摊记录：{row['buyer']}成交{row['itemname']}×{row['itemamount']}，"
                             f"金额{abs(row['needcash'])}。") for row in logs)


def scene_packets(game,*,force=False):
    char=game.character
    with game.progression.transaction(write=False) as db:
        rows=db.execute('SELECT s.*,c.role_id FROM native_stalls s JOIN characters c ON c.id=s.cid '
                        'WHERE s.scene=? AND (s.until=0 OR s.until>?)',(char['map_id'],int(time()))).fetchall()
    old=getattr(game,'_market_visible',{})
    current={}
    spawned=[]
    for row in rows:
        if max(abs(char[key]-row[key]) for key in ('x','y'))>96:continue
        if row['until']:
            if game.party_service.online(row['cid']) is not None:continue
            iid=OFFLINE_BASE+row['cid']
            current[iid]=row['name']
            if force or old.get(iid)!=row['name']:
                if not force and iid in old:spawned.append(numbers(1604,iid))
                spawned.append(packet(1589,['oci_npc'],[dict(id=iid,name=row['name'],title='离线摊位',
                    type=row['role_id'],class_type=1,x=row['x']*20,y=row['y']*20,dir=4,layer=1,member_click=1)]))
        elif game.party_service.online(row['cid']) is not None and row['cid']!=game.progression.cid:
            iid=row['cid']
            current[iid]=row['name']
            if force or old.get(iid)!=row['name']:spawned.append(sign(1908,row))
    removed=[] if force else [numbers(1604 if offline_id(iid) else 1904,iid) for iid in old.keys()-current.keys()]
    game._market_visible=current
    return (*removed,*spawned)


def tick(game):
    now=int(time())
    service=game.party_service
    if now>=getattr(service,'stall_tick_at',0):
        service.stall_tick_at=now+5
        with game.progression.transaction(write=False) as db:
            expired=[row[0] for row in db.execute('SELECT cid FROM native_stalls WHERE until>0 AND until<=?',(now,))]
        if expired:
            with game.progression.transaction() as db:
                for cid in expired:close_stall(db,cid)
    if now<getattr(game,'_stall_scene_tick_at',0):return ()
    game._stall_scene_tick_at=now+2
    return scene_packets(game)


class Stalls:
    def __init__(self,game):
        self.g=game
        self.p=game.progression
        self.cid=self.p.cid
        self.service=game.party_service
        self.outbox=[]

    def snapshot_packets(self,game,*,bag=False,guardians=False):
        p=game.progression
        p._cached_snapshot=None
        return (*p.attribute_packets(),*(p.item_packets() if bag else ()),
                *(game.summons.sync() if guardians else ()))

    def sync_peer(self,cid,*replies,bag=False,guardians=False):
        other=self.service.online(cid)
        if other is not None:
            self.outbox.append((other,replies,bag,guardians,True))

    def publish(self,scene,*replies):
        for other in tuple(self.service.games.values()):
            if other is not self.g and other.character['map_id']==scene and not other.battle:
                self.outbox.append((other,replies,False,False,False))

    def own(self,db):
        row=db.execute('SELECT * FROM native_stalls WHERE cid=? AND until=0',(self.cid,)).fetchone()
        if row is None:raise ValueError('请先打开自己的摊位。')
        return row

    def target(self,db,target,offline):
        cid=target-OFFLINE_BASE if offline else target
        row=db.execute('SELECT * FROM native_stalls WHERE cid=?',(cid,)).fetchone()
        char=self.g.character
        if (row is None or bool(row['until'])!=offline or offline and row['until']<=int(time())
                or not offline and self.service.online(cid) is None
                or char['map_id']!=row['scene']
                or max(abs(char[key]-row[key]) for key in ('x','y'))>12):
            raise ValueError('摊位已收摊、到期或距离过远。')
        return row

    def lists(self,db,stall,offline=False):
        from native946_progression import DATA as ITEMS
        items,guards=[],[]
        for listing in db.execute("SELECT * FROM native_market_holds WHERE owner=? AND venue='stall' ORDER BY asset",
                                  (stall['cid'],)):
            kind,iid,price=listing['kind'],listing['asset'],listing['price']
            row=asset(db,stall['cid'],kind,iid)
            if kind==1:
                items.append(dict(type=row['type'],amount=row['amount'],id=iid,usable=int('icon' in ITEMS['items'][str(row['type'])]),price=price))
            else:
                guards.append(dict(id=iid,price=price,showtype=row['type'],name=row['name'],grade=row['level'],
                                   rei=row.get('rebirth',0),fly=row.get('ascension',0),
                                   feng=row.get('sanctification',0),jing=row.get('jing',0)))
        fields=['number','string',('array','store_price_item'),('array','price_summon_store')]
        values=[stall['cid']+(OFFLINE_BASE if offline else 0),stall['name'],items,guards]
        return packet(3509,fields,values) if offline else packet(
            1906,[*fields,'number',('array','number'),('array','number')],[*values,0,[],[]])

    def look(self,iid):
        with self.p.transaction(write=False) as db:
            return self.lists(db,self.target(db,iid,True),True)

    def needs(self,db,stall,offline=False):
        orders=[dict(row) for row in db.execute('SELECT type,price,amount FROM native_stall_orders WHERE cid=? ORDER BY type',
                                                (stall['cid'],))]
        if offline:return packet(3516,['number',('array','store_need_item')],[OFFLINE_BASE+stall['cid'],orders])
        return packet(1909,[('array','store_need_item'),('array','store_need_item'),'number'],
                      [orders,[],int(stall['cid']==self.cid)])

    def append_log(self,db,cid,itemname,amount,price):
        row=dict(cid=cid,buyer=self.g.character['name'],itemname=itemname,itemamount=amount,
                 needcash=price,timestamp=int(time()))
        db.execute('INSERT INTO native_stall_log(cid,buyer,itemname,itemamount,needcash,timestamp) '
                   'VALUES(:cid,:buyer,:itemname,:itemamount,:needcash,:timestamp)',row)
        return log_packet(row)

    def receive(self,mid,reader):
        if self.g.battle:raise ValueError('请先结束战斗。')
        transfer=mid in (1912,1917,3511,3512)
        if transfer:
            signature=(mid,reader.data[reader.offset:])
            previous=getattr(self.g,'_stall_last_transfer',None)
            if previous and signature==previous[0] and monotonic()<previous[1]:
                raise ValueError('这笔摊位交易已处理，请查看更新后的商品数量。')
        with self.p.transaction(write=mid not in (1915,1919,3513,3515)) as db:
            result=self._receive(db,mid,reader)
            pending=[]
            for game,replies,bag,guardians,sync in self.outbox:
                if sync:
                    replies=(*self.snapshot_packets(game,bag=bag,guardians=guardians),*replies)
                pending.append((game,replies))
        if transfer:self.g._stall_last_transfer=(signature,monotonic()+1)
        elif mid in (1915,1919,3513):self.g._stall_last_transfer=None
        for game,replies in pending:
            self.service.enqueue(game,*replies)
        return result

    def _receive(self,db,mid,reader):
        char=self.g.character
        if mid==1921:
            reader.finish()
            from native946_world import INSTANCE_SCENES,world
            if self.service.team(self.cid) or char['map_id'] in INSTANCE_SCENES or char['map_id'] not in world().scenes:
                raise ValueError('请先离队，并在普通场景中摆摊。')
            owner_name=char['name'].encode('gb18030')[:6].decode('gb18030',errors='ignore')
            db.execute('INSERT INTO native_stalls(cid,name,scene,x,y) VALUES(?,?,?,?,?) ON CONFLICT(cid) DO NOTHING',
                       (self.cid,owner_name+'的小摊',char['map_id'],char['x'],char['y']))
            stall=self.own(db)
            self.publish(stall['scene'],sign(1908,stall))
            logs=db.execute('SELECT * FROM native_stall_log WHERE cid=? ORDER BY id DESC LIMIT 60',(self.cid,)).fetchall()
            return (sign(1910,stall),*(log_packet(row) for row in reversed(logs)))
        if mid in (1915,1919,3513):
            target=reader.integer();reader.finish()
            stall=self.target(db,target,mid==3513)
            return self.lists(db,stall) if mid==1915 else self.needs(db,stall,mid==3513)
        if mid in (1912,1917,3511,3512):
            target,iid,amount,price=[reader.integer() for _ in range(4)]
            kind=reader.integer() if mid in (1917,3512) else None
            reader.finish()
            offline=mid in (3511,3512)
            stall=self.target(db,target,offline)
            if self.cid==stall['cid']:raise ValueError('不能在自己的摊位成交。')
            if not 1<=amount<=999 or not 1<=price<=MAX_PRICE:raise ValueError('数量或价格无效。')
            if kind is None:return self.buy(db,stall,iid,amount,price,offline)
            return self.fill(db,stall,iid,amount,price,kind,offline)
        stall=self.own(db)
        if mid==1913:
            reader.finish()
            close_stall(db,self.cid)
            reply=numbers(1904,self.cid)
            self.publish(stall['scene'],reply)
            return (reply,*self.snapshot_packets(self.g))
        if mid==1916:
            raw=reader.string();reader.finish()
            name=raw.decode('gb18030').strip()
            if not 1<=len(name.encode('gb18030'))<=12 or any(c in '#\r\n' or not c.isprintable() for c in name):
                raise ValueError('摊位名须为 1 到 12 字节的有效文本。')
            db.execute('UPDATE native_stalls SET name=? WHERE cid=?',(name,self.cid))
            reply=sign(1908,dict(stall,name=name))
            self.publish(stall['scene'],reply)
            return reply
        if mid in (1914,1922):
            iid=reader.integer()
            price=reader.integer() if mid==1922 else None
            kind=reader.integer();reader.finish()
            if kind not in (1,2):raise ValueError('当前摊位可上架背包物品和守护。')
            if mid==1914:
                release(db,self.cid,kind,iid,'stall')
                return numbers(1905,iid,kind)
            if not 1<=price<=MAX_PRICE:raise ValueError('价格超出允许范围。')
            if db.execute("SELECT 1 FROM native_market_holds WHERE owner=? AND venue='stall' AND asset=?",
                          (self.cid,iid)).fetchone():
                raise ValueError('该商品已上架，请先下架。')
            row=asset(db,self.cid,kind,iid)
            if kind==1:
                Trade.validate(db,self.cid,0,[row],realm=True)
            else:
                from native946_guardian_chamber import AVAILABLE
                legal=db.execute('SELECT 1 FROM summons WHERE id=? AND '+AVAILABLE,(iid,)).fetchone()
                reason=guardian_block(db,row)
                if reason or not legal:raise ValueError(reason or '该守护当前不可上架。')
            hold(db,self.cid,kind,iid,'stall',price)
            return numbers(1911,iid,price,kind)
        if mid in (1918,1920):
            item_type=reader.integer()
            amount=reader.integer() if mid==1920 else 0
            price=reader.integer() if mid==1920 else 0
            kind=reader.integer();reader.finish()
            if kind!=1:raise ValueError('原生收购入口当前支持物品。')
            old=db.execute('SELECT price,amount FROM native_stall_orders WHERE cid=? AND type=?',
                           (self.cid,item_type)).fetchone()
            if mid==1918:
                if old is None:raise ValueError('收购条目已不存在。')
                db.execute('DELETE FROM native_stall_orders WHERE cid=? AND type=?',(self.cid,item_type))
                db.execute('UPDATE characters SET gold=gold+? WHERE id=?',(old['price']*old['amount'],self.cid))
            else:
                from native946_trade import TRADE_ITEM_TYPES
                valid_types = BUY_GROUPS.get(item_type, (item_type,))
                if item_type not in BUY_TYPES or not any(t in TRADE_ITEM_TYPES for t in valid_types):
                    raise ValueError('该类别当前无法通过原生摊位收购。')
                if not 1<=amount<=999 or not 1<=price<=MAX_PRICE:raise ValueError('收购数量或价格无效。')
                if old is not None:raise ValueError('请先撤销原收购条目。')
                if db.execute('SELECT count(*) FROM native_stall_orders WHERE cid=?',(self.cid,)).fetchone()[0]>=24:
                    raise ValueError('收购栏已满。')
                bag_slot(db,self.cid)
                cash(db,self.cid,-price*amount)
                db.execute('INSERT INTO native_stall_orders VALUES(?,?,?,?)',(self.cid,item_type,price,amount))
            return (self.needs(db,stall),*self.snapshot_packets(self.g))
        if mid==3515:
            reader.finish()
            # The local server uses the authorized free mode, so no points are
            # reserved or deducted by the original duration picker.
            return (numbers(3510,0,LOCAL_RULES['offline_max_hours']),text_notice('本机免费离线摆摊。'))
        hours=reader.integer();reader.finish()
        if not 1<=hours<=LOCAL_RULES['offline_max_hours']:raise ValueError('离线摆摊时长无效。')
        if not db.execute("SELECT 1 FROM native_market_holds WHERE owner=? AND venue='stall' UNION ALL "
                          "SELECT 1 FROM native_stall_orders WHERE cid=?",(self.cid,self.cid)).fetchone():
            raise ValueError('请先设置出售或收购商品。')
        db.execute('UPDATE native_stalls SET until=? WHERE cid=?',(int(time())+hours*3600,self.cid))
        return (numbers(1904,self.cid),packet(1650,[],[]))

    def buy(self,db,stall,iid,amount,price,offline):
        from native946_progression import DATA as ITEMS
        seller=stall['cid']
        listing=db.execute("SELECT * FROM native_market_holds WHERE owner=? AND asset=? AND venue='stall'",
                           (seller,iid)).fetchone()
        if listing is None or listing['price']!=price:raise ValueError('商品已售出或单价发生变化，请刷新。')
        kind=listing['kind']
        row=asset(db,seller,kind,iid)
        if kind==2:
            if amount!=1:raise ValueError('一次只能购买一只守护。')
            guard_capacity(db,self.cid,row)
            name=row['name']
        else:
            if amount>row['amount']:raise ValueError('商品数量不足，请刷新。')
            name=ITEMS['items'][str(row['type'])]['name']
        cash(db,self.cid,-amount*price)
        cash(db,seller,amount*price)
        release(db,seller,kind,iid,'stall')
        remaining=0
        if kind==1:
            transfer_item(db,row,self.cid,amount)
            remaining=row['amount']-amount
            if remaining:hold(db,seller,kind,iid,'stall',price)
        else:
            move_guardians(db,seller,self.cid,{seller:[row],self.cid:[]})
        log=self.append_log(db,seller,name,amount,amount*price)
        down=(numbers(1911,iid,price,kind),) if remaining else (numbers(1905,iid,kind),)
        self.sync_peer(seller,*down,log,bag=kind==1,guardians=kind==2)
        changed=numbers(3517,OFFLINE_BASE+seller,iid,remaining) if offline else self.lists(db,stall)
        return (changed,*self.snapshot_packets(self.g,bag=kind==1,guardians=kind==2))

    def fill(self,db,stall,iid,amount,price,kind,offline):
        from native946_progression import DATA as ITEMS
        if kind!=1:raise ValueError('原生收购入口当前支持物品。')
        recipient=stall['cid']
        row=asset(db,self.cid,1,iid)
        Trade.validate(db,self.cid,0,[dict(row,amount=amount)],realm=True)
        candidates=db.execute('SELECT * FROM native_stall_orders WHERE cid=? AND price=? AND amount>=? ORDER BY type=? DESC,type',
                              (recipient,price,amount,row['type']))
        order=next((entry for entry in candidates if row['type'] in BUY_GROUPS.get(entry['type'],(entry['type'],))),None)
        if order is None:raise ValueError('收购数量、种类或单价发生变化，请刷新。')
        cash(db,self.cid,amount*price)
        transfer_item(db,row,recipient,amount)
        if order['amount']==amount:
            db.execute('DELETE FROM native_stall_orders WHERE cid=? AND type=?',(recipient,order['type']))
        else:
            db.execute('UPDATE native_stall_orders SET amount=amount-? WHERE cid=? AND type=?',
                       (amount,recipient,order['type']))
        log=self.append_log(db,recipient,ITEMS['items'][str(row['type'])]['name'],amount,-amount*price)
        owner_stall=dict(stall)
        self.sync_peer(recipient,log,
                       packet(1909,[('array','store_need_item'),('array','store_need_item'),'number'],
                              [[dict(r) for r in db.execute('SELECT type,price,amount FROM native_stall_orders WHERE cid=?',
                                                           (recipient,))],[],1]),bag=True)
        return (self.needs(db,owner_stall,offline),*self.snapshot_packets(self.g,bag=True))
