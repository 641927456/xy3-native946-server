"""946 珍宝阁 in-game auctions and persistent settlement."""
import json
from datetime import datetime,timedelta,timezone
from time import time

from native946_codec import packet,text_notice
from native946_inventory_locks import require_unlocked
from native946_mall_bags import pages
from native946_player_market import (DATA, LOCAL_RULES, asset, cash, guard_capacity, hold, is_held,
                                     release, schema as stall_schema, transfer_item)
from native946_progression import DATA as ITEMS, Progression, lua_data
from native946_storage import transaction
from native946_trade import move_guardians

REQUESTS=frozenset(range(4576,4585))|{4586,4761,5275,5276}
ICON=125
CONFIG=DATA['auction']['BaseConfig']
MIN_PRICE={1:{int(k):v['MinPrice'] for k,v in DATA['auction']['GemConfig'].items()},
           2:{int(k):v['MinPrice'] for k,v in DATA['auction']['SummonConfig'].items()}}
HK=timezone(timedelta(hours=8))
TABS={0:2,1:1}
GEM_FILTER_TYPES={1:47659,2:47660,3:47661,4:47662}
# The stock up panels cap the starting price and minimum raise separately.
MAX_START=3_000_000
MAX_RAISE=10_000
PER_PAGE=10


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_player_auctions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        seller INTEGER NOT NULL REFERENCES characters(id), kind INTEGER NOT NULL,
        asset INTEGER NOT NULL, type INTEGER NOT NULL,
        starting INTEGER NOT NULL, raise_by INTEGER NOT NULL, price INTEGER NOT NULL,
        begin_at INTEGER NOT NULL, end_at INTEGER NOT NULL, hard_end INTEGER NOT NULL,
        bid_at INTEGER NOT NULL DEFAULT 0, bidder INTEGER REFERENCES characters(id),
        deposit INTEGER NOT NULL DEFAULT 0, due_at INTEGER NOT NULL DEFAULT 0,
        state TEXT NOT NULL DEFAULT 'open', earned INTEGER NOT NULL DEFAULT 0,
        returned INTEGER NOT NULL DEFAULT 0, seller_taken INTEGER NOT NULL DEFAULT 0,
        buyer_taken INTEGER NOT NULL DEFAULT 0)''')
    db.execute('CREATE INDEX IF NOT EXISTS native_player_auctions_due ON native_player_auctions(state,end_at,due_at)')
    db.execute('CREATE INDEX IF NOT EXISTS native_player_auctions_seller ON native_player_auctions(seller,kind,state)')
    db.execute('''CREATE TABLE IF NOT EXISTS native_player_auction_attention (
        auction INTEGER NOT NULL REFERENCES native_player_auctions(id) ON DELETE CASCADE,
        cid INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,PRIMARY KEY(auction,cid))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_player_auction_cooldown (
        kind INTEGER NOT NULL,asset INTEGER NOT NULL,until INTEGER NOT NULL,PRIMARY KEY(kind,asset))''')
    db.execute('''CREATE TABLE IF NOT EXISTS native_player_auction_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT, cid INTEGER NOT NULL REFERENCES characters(id), message TEXT NOT NULL)''')


def ensure_schema(progression):
    with progression.transaction(write=False) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_player_auction_messages'").fetchone():
            return
    from native946_guardian_jade import schema as jade_schema
    from native946_player_market import install_asset_guards
    with progression.transaction() as db:
        stall_schema(db)
        jade_schema(db)
        schema(db)
        install_asset_guards(db)


def boundary(day,clock):
    return int(datetime.combine(day,datetime.strptime(clock,'%H:%M:%S').time(),HK).timestamp())


def wallet(db,cid,delta):
    if not delta:return
    owner=db.execute('SELECT owner FROM characters WHERE id=?',(cid,)).fetchone()[0]
    db.execute('INSERT OR IGNORE INTO mall_account_wallet(owner) VALUES(?)',(owner,))
    # The mall's development display may simulate unlimited balance. A
    # player-to-player market can transfer only persisted, finite funds.
    if not db.execute('UPDATE mall_account_wallet SET yubo=yubo+? WHERE owner=? AND yubo+?>=0',
                      (delta,owner,delta)).rowcount:
        raise ValueError('玉帛余额不足。珍宝阁使用账号实际到账的玉帛。')

def balance_packet(db, owner):
    saved=db.execute('SELECT yubo FROM mall_account_wallet WHERE owner=?',(owner,)).fetchone()
    return packet(814,['number'],[saved[0] if saved else 0])


def latest(db,auction):
    row=db.execute('SELECT * FROM native_player_auctions WHERE id=?',(auction,)).fetchone()
    if row is None:raise ValueError('珍宝阁商品已不存在。')
    return row


def notify(db,cid,message):
    db.execute('INSERT INTO native_player_auction_messages(cid,message) VALUES(?,?)',(cid,message))


def take_notices(game):
    with game.progression.transaction(write=False) as db:
        if not db.execute('SELECT 1 FROM native_player_auction_messages WHERE cid=? LIMIT 1',
                          (game.progression.cid,)).fetchone():
            return ()
    with game.progression.transaction() as db:
        messages=[text_notice(row[0]) for row in db.execute(
            'SELECT message FROM native_player_auction_messages WHERE cid=? ORDER BY id',(game.progression.cid,))]
        db.execute('DELETE FROM native_player_auction_messages WHERE cid=?',(game.progression.cid,))
        if getattr(game,'_auction_view',None):
            messages.append(balance_packet(db,game.progression.owner))
        return tuple(messages)


def name_for(db,row):
    if row['kind']==1:return ITEMS['items'][str(row['type'])]['name']
    value=db.execute('SELECT name FROM summons WHERE id=?',(row['asset'],)).fetchone()
    return value[0] if value else '守护'


def settle_due(db,now):
    rows=db.execute("SELECT * FROM native_player_auctions WHERE (state='open' AND end_at<=?) OR "
                    "(state='waiting' AND due_at<=?) ORDER BY id",(now,now)).fetchall()
    for row in rows:
        name=name_for(db,row)
        if row['state']=='open' and row['bidder'] is None:
            db.execute("UPDATE native_player_auctions SET state='unsold' WHERE id=?",(row['id'],))
            notify(db,row['seller'],CONFIG['UnSoldMailMsg']%name)
        elif row['state']=='open' and now<row['due_at']:
            db.execute("UPDATE native_player_auctions SET state='waiting' WHERE id=?",(row['id'],))
            notify(db,row['seller'],CONFIG['SoldMailMsg']%(name,row['price']))
            notify(db,row['bidder'],CONFIG['WinMailMsg']%name)
        else:
            db.execute("UPDATE native_player_auctions SET state='timeout',earned=? WHERE id=?",
                       (row['deposit']//2,row['id']))
            notify(db,row['seller'],f'珍宝阁商品{name}未收到尾款，可取回商品及竞拍费用的50%。')
            notify(db,row['bidder'],CONFIG['GiveupBuyerMailMsg']%name)


def tick(game):
    now=int(time())
    service=game.party_service
    if now>=getattr(service,'auction_tick_at',0):
        service.auction_tick_at=now+1
        with transaction(game.characters.database) as db:
            due=db.execute("SELECT 1 FROM native_player_auctions WHERE (state='open' AND end_at<=?) OR "
                           "(state='waiting' AND due_at<=?) LIMIT 1",(now,now)).fetchone()
        if due:
            with transaction(game.characters.database,write=True) as db:settle_due(db,now)
    if now<getattr(game,'_auction_notice_at',0):return ()
    game._auction_notice_at=now+2
    return take_notices(game)


def _guardian_eligible(db,row,now):
    sid=row['id']
    from native946_guardian_chamber import AVAILABLE
    if not db.execute('SELECT 1 FROM summons WHERE id=? AND '+AVAILABLE,(sid,)).fetchone():
        raise ValueError('这只守护不在可上架的携带栏。')
    if row['fight'] or row['show'] or is_held(db,2,sid):
        raise ValueError('请取消守护参战和展示，并确认守护未上架。')
    if (db.execute("SELECT 1 FROM native_object_locks WHERE kind='summon' AND object_id=?",(sid,)).fetchone()
            or db.execute('SELECT 1 FROM native_guardian_equipment WHERE summon_id=?',(sid,)).fetchone()
            or db.execute('SELECT 1 FROM native_guardian_jade WHERE summon_id=?',(sid,)).fetchone()):
        raise ValueError('请先解除守护锁并卸下装备和宝玉。')
    origin=row['grant_key']
    if origin.startswith('guardian-lottery:'):
        receipt=db.execute("SELECT created FROM native_guardian_lottery_orders WHERE id=? AND character_id=? AND operation='redeem'",
                           (int(origin.rsplit(':',1)[-1]),row['character_id'])).fetchone()
        if receipt is None or receipt[0]+90*86400>now:
            raise ValueError('守护天缘产出的绑定守护须满90天。')
    elif not origin.startswith('auction-bound:'):
        raise ValueError('这只守护缺少可核实的原生绑定来源。')


class Auction:
    def __init__(self,game):
        self.g=game
        self.p=game.progression
        self.cid=self.p.cid

    def owner_progression(self,db,cid):
        peer=self.g.party_service.online(cid)
        if peer:return peer.progression
        owner=db.execute('SELECT owner FROM characters WHERE id=?',(cid,)).fetchone()[0]
        return Progression(self.g.characters.database,owner,cid)

    def check_access(self,db):
        if not LOCAL_RULES['auction_single_zone']:
            raise ValueError('当前服务器的珍宝阁未开放。')
        if db.execute('SELECT level FROM characters WHERE id=?',(self.cid,)).fetchone()[0]<CONFIG['GradeLimit']:
            raise ValueError(CONFIG['GradeLimitHint'])

    def open(self):
        if self.g.battle:raise ValueError('请先结束战斗。')
        now=int(time())
        with self.p.transaction(write=False) as db:
            self.check_access(db)
            return (balance_packet(db,self.p.owner),self.panel(db,1,0,now))

    def view_row(self,db,row,state=1):
        kind,type_id=row['kind'],row['type']
        bidder=db.execute('SELECT name FROM characters WHERE id=?',(row['bidder'],)).fetchone()
        attention=db.execute('SELECT count(*) FROM native_player_auction_attention WHERE auction=?',(row['id'],)).fetchone()[0]
        result=dict(GoodsSN=row['id'],GoodsType=int(kind==1),Name=name_for(db,row),State=state,
                    StartingPrice=row['starting'],MinRaisePrice=row['raise_by'],Price=row['price'],
                    CurPrice=row['price'],SoldPrice=row['price'],BeginTime=row['begin_at'],EndTime=row['end_at'],
                    CurUserId=row['bidder'] or 0,CurUserName=bidder[0] if bidder else '',CurHostName='本机',
                    AttentionCount=attention,RarePayRate=CONFIG['PayRate'],EarnYubo=row['earned'])
        if kind==1:
            gem=db.execute('SELECT * FROM native_guardian_jade WHERE item_id=?',(row['asset'],)).fetchone()
            main=json.loads(gem['main']) if gem else []
            bonus=json.loads(gem['bonus']) if gem else []
            result.update(GemItemType=type_id,GemLevel=gem['level'] if gem else 1,
                          GemSkillAttIndex=gem['skill'] if gem else -1,
                          GemBaseAtt=dict(Index=main[0][0],Quality=main[0][1]) if main else {},
                          GemExtAttList=[dict(Index=index,Quality=quality) for index,quality in bonus])
        else:
            guard=db.execute('SELECT * FROM summons WHERE id=?',(row['asset'],)).fetchone()
            result.update(SummonType=type_id,Grade=guard['level'],flyreigrade=guard['level'],
                          LabelData=dict(NationItem=0,JingStunt='',LongGuData={},FullFestivalPoint=0,TotalPoint=0,FullPoint=0))
        return result

    def panel(self,db,tab,category,now,page=1,summon_type=0,filter_=None):
        kind=TABS.get(category)
        if tab not in (1,2,3) or category not in (0,1):raise ValueError('珍宝阁标签无效。')
        self.g._auction_view=(tab,category,page,summon_type,filter_)
        if tab==1:
            rows=db.execute("SELECT * FROM native_player_auctions WHERE state='open' AND kind=? ORDER BY end_at,id",
                            (kind,)).fetchall()
            if kind==2 and summon_type>0:rows=[row for row in rows if row['type']==summon_type]
            if kind==1 and filter_:
                rows=[row for row in rows if self.gem_matches(db,row,filter_)]
            total=max(1,(len(rows)+PER_PAGE-1)//PER_PAGE)
            page=min(page,total)
            marked={r[0]:1 for r in db.execute('SELECT auction FROM native_player_auction_attention WHERE cid=?',(self.cid,))}
            goods=[self.view_row(db,r) for r in rows[(page-1)*PER_PAGE:page*PER_PAGE]]
            return packet(4572,['number','number','string','string'],[page,total,lua_data(marked),lua_data(goods)])
        if tab==2:
            state={'open':1,'unsold':2,'waiting':3,'timeout':4}
            rows=db.execute("SELECT * FROM native_player_auctions WHERE seller=? AND kind=? AND returned=0 "
                            "AND state IN ('open','unsold','waiting','timeout') ORDER BY id",(self.cid,kind))
            return packet(4573,['string'],[lua_data({r['id']:self.view_row(db,r,state[r['state']]) for r in rows})])
        sold,bought={},{}
        for row in db.execute("SELECT * FROM native_player_auctions WHERE "
                              "(seller=? AND state IN ('paid','timeout')) OR "
                              "(bidder=? AND state IN ('waiting','paid','timeout')) "
                              "ORDER BY id DESC LIMIT 100",(self.cid,self.cid)):
            state=5 if row['state']=='waiting' else 6 if row['state']=='timeout' else 2
            if row['seller']==self.cid:
                sold[row['id']]=self.view_row(db,row,2 if row['seller_taken'] else 1)
            else:
                bought[row['id']]=self.view_row(db,row,4 if row['buyer_taken'] else state)
        return packet(4574,['string','string'],[lua_data(sold),lua_data(bought)])

    @staticmethod
    def gem_matches(db,row,filters):
        gem=db.execute('SELECT * FROM native_guardian_jade WHERE item_id=?',(row['asset'],)).fetchone()
        if gem is None:return False
        if filters['gem_type']>0 and row['type']!=GEM_FILTER_TYPES.get(filters['gem_type']):return False
        if filters['level_min']>0 and gem['level']<filters['level_min']:return False
        if filters['level_max']>0 and gem['level']>filters['level_max']:return False
        if filters['skill_att']>0 and gem['skill']!=filters['skill_att']:return False
        main,bonus=json.loads(gem['main']),json.loads(gem['bonus'])
        if filters['main_att']>0 and all(k!=filters['main_att'] for k,_ in main):return False
        if filters['sub_att_num']>0 and len(bonus)<filters['sub_att_num']:return False
        return filters['sub_att']<=0 or any(k==filters['sub_att'] for k,_ in bonus)

    def publish(self,db,kind,iid,price,raise_by,now):
        row=asset(db,self.cid,kind,iid)
        if not MIN_PRICE[kind].get(row['type'],MAX_START+1)<=price<=MAX_START:
            raise ValueError('商品种类或起拍价不符合珍宝阁规则。')
        if not 10<=raise_by<=MAX_RAISE or raise_by%10:raise ValueError('最低加价必须为10的正倍数。')
        cooldown=db.execute('SELECT until FROM native_player_auction_cooldown WHERE kind=? AND asset=?',(kind,iid)).fetchone()
        if cooldown and cooldown[0]>now:raise ValueError('商品仍处于珍宝阁再次上架冷却期。')
        if kind==1:
            require_unlocked(db,self.cid,iid)
            if row['page'] not in pages(db,self.cid) or row['amount']!=1:
                raise ValueError('请从背包选择单件宝玉。')
            if not db.execute('SELECT 1 FROM native_guardian_jade WHERE item_id=? AND summon_id IS NULL AND skill>0',
                              (iid,)).fetchone():
                raise ValueError('仅可上架未装备且带有特殊效果技能的宝玉。')
        else:
            _guardian_eligible(db,row,now)
        own,global_max=(CONFIG['MaxSellGemCount'],CONFIG['ServerGemLimit']) if kind==1 else (
            CONFIG['MaxSellSummonCount'],CONFIG['ServerSummonLimit'])
        if db.execute("SELECT count(*) FROM native_market_holds WHERE kind=? AND venue='auction' AND owner=?",
                      (kind,self.cid)).fetchone()[0]>=own:
            raise ValueError('已达到当前角色的珍宝阁上架数量上限。')
        if db.execute("SELECT count(*) FROM native_player_auctions WHERE kind=? AND state IN ('open','waiting')",
                      (kind,)).fetchone()[0]>=global_max:
            raise ValueError('当前交易分区的上架数量已达上限。')
        cash(db,self.cid,-CONFIG['SellGemCash' if kind==1 else 'SellCash'])
        hold(db,self.cid,kind,iid,'auction',price)
        day=datetime.fromtimestamp(now,HK).date()+timedelta(days=1)
        db.execute('INSERT INTO native_player_auctions(seller,kind,asset,type,starting,raise_by,price,begin_at,end_at,hard_end) '
                   'VALUES(?,?,?,?,?,?,?,?,?,?)',(self.cid,kind,iid,row['type'],price,raise_by,price,
                    boundary(day,CONFIG['AuctionBeginTime']),boundary(day,CONFIG['AuctionEndTime']),
                    boundary(day,CONFIG['AuctionOverTimeEndTime'])))
        return self.panel(db,2,int(kind==1),now)

    def bid(self,db,row,price,now):
        if row['state']!='open' or not row['begin_at']<=now<row['end_at']:
            raise ValueError('当前不在此商品的竞拍时间内。')
        if self.cid in (row['seller'],row['bidder']):
            raise ValueError('卖家和当前最高出价者不能继续竞价。')
        previous=row['bidder']
        minimum=row['price']+row['raise_by'] if previous else row['starting']
        if not minimum<=price<=((1<<40)-1):raise ValueError('竞拍价低于当前最低报价或超过上限。')
        count=db.execute("SELECT count(*) FROM native_player_auctions WHERE bidder=? AND kind=? AND state IN ('open','waiting')",
                         (self.cid,row['kind'])).fetchone()[0]
        if count>=CONFIG['MaxGemBiddingCount' if row['kind']==1 else 'MaxBiddingCount']:
            raise ValueError('已达到同时竞拍数量上限。')
        deposit=(price+9)//10
        wallet(db,self.cid,-deposit)
        if previous:
            wallet(db,previous,row['deposit'])
            notify(db,previous,CONFIG['LoseMailMsg']%(name_for(db,row),row['deposit'],'玉帛'))
        end=min(row['hard_end'],max(row['end_at'],now+CONFIG['OverTimeInterval']))
        day=datetime.fromtimestamp(end,HK).date()+timedelta(days=1)
        due=boundary(day,'22:00:00')
        db.execute('UPDATE native_player_auctions SET bidder=?,price=?,deposit=?,bid_at=?,end_at=?,due_at=? WHERE id=?',
                   (self.cid,price,deposit,now,end,due,row['id']))
        buyer=self.g.character['name']
        return packet(4575,['number']*4+['string']*2,[row['id'],price,end,self.cid,buyer,'本机'])

    def finish(self,db,mid,row,now):
        sid,kind,iid=row['seller'],row['kind'],row['asset']
        state=row['state']
        if mid==4582:
            if self.cid!=sid or row['returned'] or not (state in ('unsold','timeout')
                    or state=='open' and not row['bidder'] and now<row['begin_at']):
                raise ValueError('当前不能下架或取回该商品。')
            release(db,sid,kind,iid,'auction')
            db.execute("UPDATE native_player_auctions SET returned=1,state=? WHERE id=?",
                       ('closed' if state=='open' else state,row['id']))
            return self.panel(db,2,int(kind==1),now)
        if mid==4761:
            if self.cid!=row['bidder'] or state!='waiting' or now>=row['due_at']:
                raise ValueError('该订单当前不能支付尾款。')
            wallet(db,self.cid,-(row['price']-row['deposit']))
            rate=CONFIG['SellGemFeeRate' if kind==1 else 'SellSummonFeeRate']
            # Native help specifies 20%; round the tax up to a whole unit.
            from math import ceil
            earned=row['price']-ceil(row['price']*rate)
            db.execute("UPDATE native_player_auctions SET state='paid',earned=? WHERE id=?",(earned,row['id']))
            notify(db,sid,CONFIG['FinalPaySuccMailMsg']%(name_for(db,row),row['price'],earned,'玉帛'))
        elif mid==4583:
            if self.cid!=sid or state not in ('paid','timeout') or row['seller_taken'] or row['earned']<=0:
                raise ValueError('该订单当前没有可提取的玉帛。')
            wallet(db,self.cid,row['earned'])
            db.execute('UPDATE native_player_auctions SET seller_taken=1 WHERE id=?',(row['id'],))
        elif mid==4584:
            if self.cid!=row['bidder'] or state!='paid' or row['buyer_taken']:
                raise ValueError('该订单当前没有可领取的商品。')
            owned=asset(db,sid,kind,iid)
            if kind==2:guard_capacity(db,self.cid,owned)
            release(db,sid,kind,iid,'auction')
            if kind==1:
                transfer_item(db,owned,self.cid,1)
            else:
                move_guardians(db,sid,self.cid,{sid:[owned],self.cid:[]})
                db.execute('UPDATE summons SET grant_key=? WHERE id=?',(f"auction-bound:{row['id']}",iid))
            cooldown=CONFIG['GemTradeCD' if kind==1 else 'TradeCD']*86400
            db.execute('INSERT INTO native_player_auction_cooldown VALUES(?,?,?) ON CONFLICT(kind,asset) '
                       'DO UPDATE SET until=excluded.until',(kind,iid,now+cooldown))
            db.execute('UPDATE native_player_auctions SET buyer_taken=1 WHERE id=?',(row['id'],))
        return self.panel(db,3,int(kind==1),now)

    def receive(self,mid,reader):
        if self.g.battle:raise ValueError('请先结束战斗。')
        if mid==4578:
            reader.finish()
            self.g._auction_view=None
            from native946_cosmetics import Cosmetics
            return Cosmetics(self.g).currency_packets()
        now=int(time())
        # Due settlements commit independently of an attempted bid or pickup.
        with self.p.transaction() as db:settle_due(db,now)
        with self.p.transaction() as db:
            reply=self._receive(db,mid,reader,now)
            balance=balance_packet(db,self.p.owner) if mid in (4583,4761,4577) else None
        self.p._cached_snapshot=None
        if mid==4577:
            for peer in tuple(self.g.party_service.games.values()):
                view=getattr(peer,'_auction_view',None)
                if peer is not self.g and view and view[0]==1 and not peer.battle:
                    self.g.party_service.enqueue(peer,reply)
        if balance:return (reply,balance)
        if mid in (4581,4582,4584,5275):
            return (reply,*self.p.attribute_packets(),*self.p.item_packets(),*self.g.summons.sync())
        return reply

    def _receive(self,db,mid,reader,now):
        self.check_access(db)
        if mid in (4579,4586):
            if mid==4579:
                tab,category=reader.integer(),reader.integer();reader.finish()
                return self.panel(db,tab,category,now)
            page,summon_type,category=[reader.integer() for _ in range(3)]
            from native946_codec import SCHEMAS
            filters={key:reader.integer() for key,_ in SCHEMAS['player_auction_gem_filter']}
            reader.finish()
            return self.panel(db,1,category,now,max(1,page),summon_type,filters)
        if mid in (4581,5275):
            iid,price,raise_by=[reader.integer() for _ in range(3)];reader.finish()
            return self.publish(db,1 if mid==5275 else 2,iid,price,raise_by,now)
        sn=reader.integer()
        if mid in (4576,4577):
            value=reader.integer();reader.finish()
            row=latest(db,sn)
            if mid==4577:return self.bid(db,row,value,now)
            if value not in (0,1) or row['state']!='open':raise ValueError('当前无法变更商品关注。')
            if value:db.execute('INSERT OR IGNORE INTO native_player_auction_attention VALUES(?,?)',(sn,self.cid))
            else:db.execute('DELETE FROM native_player_auction_attention WHERE auction=? AND cid=?',(sn,self.cid))
            tab,category,page,summon_type,filters=getattr(self.g,'_auction_view',None) or (1,int(row['kind']==1),1,0,None)
            return self.panel(db,tab,category,now,page,summon_type,filters)
        reader.finish()
        row=latest(db,sn)
        if mid in (4580,5276):
            if row['state']!='open' and self.cid not in (row['seller'],row['bidder']):
                raise ValueError('该拍品已下架。')
            if mid==4580 and row['kind']==2:
                from native946_guardian_ui import GuardianUI
                from native946_summons import Summons
                from types import SimpleNamespace
                holder=row['bidder'] if row['buyer_taken'] else row['seller']
                peer=self.g.party_service.online(holder)
                if peer is None:
                    progression=self.owner_progression(db,holder)
                    peer=SimpleNamespace(progression=progression,summons=Summons(progression))
                return GuardianUI(peer).information(row['asset'])
            if mid==5276 and row['kind']==1:
                from native946_guardian_jade import DATA as JADE_DATA, jade_attributes
                jade=db.execute('SELECT * FROM native_guardian_jade WHERE item_id=?',(row['asset'],)).fetchone()
                if jade is None:raise ValueError('该宝玉的属性已失效。')
                main,bonus,fixed=jade_attributes(jade)
                fields=JADE_DATA['AttConfig']
                details=[ITEMS['items'][str(row['type'])]['desc'],f"等级：{jade['level']}"]
                details.extend(f"{fields[index-1]['AttName']} +{value}" for index,value in (*main,*bonus,*fixed))
                if jade['skill']:
                    details.append(JADE_DATA['SkillAttConfig'][jade['skill']-1]['AttName'])
                # The native auction gem widget sets id=0 and separately sends GoodsSN.
                return packet(791,['number','string','number','number','number','number','byte','string','carve_info'],
                              [0,'#r'.join(details),0,0,0,0,0,'',{}])
            raise ValueError('显示类别与拍品不一致。')
        return self.finish(db,mid,row,now)
