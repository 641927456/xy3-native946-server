"""Native temporary inventory pages and permanent bag/guardian expansion."""
from time import time,monotonic
from native946_codec import packet
from native946_codec import text_notice


def _stage(db,cid):
    from native946_role_growth import jing

    row=db.execute('SELECT rebirth,ascension,sanctification FROM cultivation_state WHERE character_id=?',(cid,)).fetchone()
    rebirth,ascension,sanctification=row or (0,0,0)
    return rebirth,ascension,sanctification,jing(db,cid)['level']


def _permanent_count(db,cid,key):
    row=db.execute('SELECT value FROM cosmetic_features WHERE character_id=? AND key=?',(cid,key)).fetchone()
    return min(3,max(0,row[0])) if row else 0


def pages(db,cid,withdraw=False):
    # HERO_D.get_item_count uses the character stage for normal pages 8–13.
    rebirth,ascension,sanctification,jing=_stage(db,cid)
    if jing>0:
        count=6
    elif sanctification>0:
        count=5
    elif ascension>0:
        count=4
    else:
        count=1+rebirth
    result=list(range(8,8+min(6,max(1,count))))
    row=db.execute("SELECT expires FROM cosmetic_features WHERE character_id=? AND key='bag_temp'",(cid,)).fetchone()
    if row and (withdraw or not row[0] or row[0]>time()):result.append(15)
    result.extend(range(16,16+_permanent_count(db,cid,'bag_item')))
    return tuple(result)

def summon_limit(db,cid):
    # Native stage capacity is capped at 20 before the three paid slots.
    rebirth,ascension,sanctification,jing=_stage(db,cid)
    base=min(20,5+3*rebirth+4*ascension+3*sanctification+2*int(jing>0))
    return base+_permanent_count(db,cid,'bag_summon')

class Bags:
    def __init__(self,game):self.g=game;self.p=game.progression
    def sync(self, *, guardian_capacity=False):
        with self.p.transaction(write=False) as db:
            temp=db.execute("SELECT expires FROM cosmetic_features WHERE character_id=? AND key='bag_temp'",(self.p.cid,)).fetchone()
            expiry=temp[0] if temp else 0
            status=0 if not temp else 1 if not expiry or expiry>time() else 2
            values=[(46,status),(47,expiry),(79,_permanent_count(db,self.p.cid,'bag_item'))]
            if guardian_capacity:
                values.append((85,summon_limit(db,self.p.cid)))
        self.g.temporary_bag_expires_at = expiry if status == 1 else 0
        return tuple(packet(695,['number']*2,[attr,value]) for attr,value in values)+(packet(694,[],[]),)

    def expire(self):
        expiry = getattr(self.g, 'temporary_bag_expires_at', 0)
        if expiry and expiry <= time():
            return self.sync()
        return ()

    def choose(self,item_id):
        self.g.dialog_actions=[dict(kind='mall_use',op='bag_expand',target=target,item_id=item_id) for target in (1,3)]
        return self.g.menu('请选择永久百纳袋的用途。每种最多扩充三次，确认成功后消耗一个百纳袋。',
                           ['扩充一页物品栏','扩充一个守护携带栏'],self.p.cid)
    def open(self,target,page=0,line=0,item_id=0):
        if target not in (1,3):raise ValueError('当前百纳袋用于扩充物品栏或守护携带栏。')
        with self.p.transaction(write=False) as db:
            key='bag_item' if target==1 else 'bag_summon'
            row=db.execute('SELECT value FROM cosmetic_features WHERE character_id=? AND key=?',(self.p.cid,key)).fetchone();count=row[0] if row else 0
        if count>=3:raise ValueError('此类百纳袋已达到原生说明的三次扩容上限。')
        if target==1 and page not in (0,count+1):raise ValueError('扩容页已变化，请重新打开。')
        if target==3 and (page or line):raise ValueError('守护栏扩容参数无效。')
        self.g.cosmetic_extension=dict(target=target,page=page,line=line,item_id=item_id,until=monotonic()+180)
        return packet(4040,['number']*3+[('array','number'),'number'],[target,page,line,[55655,65655],1])
    def confirm(self,target,page,line):
        s=getattr(self.g,'cosmetic_extension',None)
        if not s or (target,page,line)!=(s['target'],s['page'],s['line']) or s['until']<monotonic():raise ValueError('扩容会话已失效，请重新打开。')
        from native946_mall_uses import consume
        with self.p.transaction() as db:
            normal = pages(db, self.p.cid)
            slots = ','.join('?' for _ in normal)
            query = f'''SELECT i.* FROM inventory i
                        LEFT JOIN cosmetic_expiry e ON e.item_id=i.id
                        WHERE i.character_id=? AND i.page IN ({slots})
                          AND i.type IN (55655,65655) AND i.amount>0
                          AND (coalesce(e.expires,0)=0 OR e.expires>?)'''
            params = (self.p.cid, *normal, time())
            if s['item_id']:
                row = db.execute(query + ' AND i.id=?', (*params, s['item_id'])).fetchone()
            else:
                row = db.execute(query + '''
                    AND NOT EXISTS (SELECT 1 FROM native_object_locks l
                                    WHERE l.kind='item' AND l.object_id=i.id)
                    AND NOT EXISTS (SELECT 1 FROM native_market_holds h
                                    WHERE h.kind=1 AND h.asset=i.id)
                    ORDER BY i.id LIMIT 1''', params).fetchone()
            if row is None:
                raise ValueError('背包中没有可用的永久百纳袋，请确认道具有效且未加锁。')
            key='bag_item' if target==1 else 'bag_summon';current=db.execute('SELECT value FROM cosmetic_features WHERE character_id=? AND key=?',(self.p.cid,key)).fetchone()
            count=current[0] if current else 0
            if count>=3:raise ValueError('扩容已达到上限。')
            consume(db,row)
            db.execute('INSERT INTO cosmetic_features VALUES(?,?,?,0) ON CONFLICT(character_id,key) DO UPDATE SET value=excluded.value',(self.p.cid,key,count+1))
        self.g.cosmetic_extension=None
        return self.g.defer_packets(lambda:(*self.p.item_packets(),*self.sync(guardian_capacity=target==3),
                                            *self.g.summons.sync(),text_notice('百纳袋扩容成功。')))
