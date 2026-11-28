"""946 realm equipment enhancement, using item-bound state and native panels."""

from collections import Counter
from decimal import Decimal, ROUND_DOWN
from pathlib import Path
from secrets import choice, randbelow
from time import monotonic, time
import json

from native946_codec import packet, text_notice


REFERENCE_WIRE_VERSION = 2
DATA = json.loads(Path(__file__).with_name('native946_gear_enhancement_data.json').read_text('utf8'))
LOCAL = json.loads(Path(__file__).with_name('native946_gear_enhancement_rules.json').read_text('utf8'))
ITEMS = DATA['items']
NPC = (2436,7630)
SMELT_TYPES = frozenset(DATA['smelt_allowed'])
FRAGMENTS = {48308:47692,48309:47693}
POINT, MASTERY, SOUL, SMELT = 1, 2, 3, 4
REQUESTS = {3716,3717,3720,3964,3966,3980,4407,4408,4409,4764,4765}
WRITES = {3716,3717,3964,3966,4407,4408,4765}
LABELS = {POINT:'境装备套装点化', MASTERY:'境装备套装精通', SOUL:'境装备附魂', SMELT:'境装备熔炼'}
LOCAL_HINT = {
    POINT:'本机规则。可抽取的套装见结果提示，候选等概率。重新点化清除该侧精通。',
    MASTERY:'本机规则。按该品阶的原生范围，以1个百分点为单位等概率抽取精通。',
    SOUL:'本机规则。灵脉、海纳、再生等概率，附魂后在原生结果窗选择保留或更换。',
    SMELT:f"本机规则。每次固定增加{LOCAL['smelt_progress_per_attempt']}进度，费用、门槛、加成和每日次数采用原生表。",
}


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_gear_enhancements (
        item_id INTEGER PRIMARY KEY REFERENCES inventory(id) ON DELETE CASCADE,
        value TEXT NOT NULL DEFAULT '{}'
    )''')


def state(db,iid):
    row = db.execute('SELECT value FROM native_gear_enhancements WHERE item_id=?',(iid,)).fetchone()
    return json.loads(row[0]) if row else {}


def save(db,iid,value):
    db.execute('INSERT INTO native_gear_enhancements VALUES(?,?) ON CONFLICT(item_id) '
               'DO UPDATE SET value=excluded.value',(iid,json.dumps(value,ensure_ascii=False)))


def active_index(db,cid,iid):
    row = db.execute('SELECT set_index FROM native_equipment_active_attributes '
                     'WHERE character_id=? AND item_id=?',(cid,iid)).fetchone()
    return row[0] if row else 1


def side(value,index):
    return value.get('sides',{}).get(str(index),{})


def side_write(value,index):
    return value.setdefault('sides',{}).setdefault(str(index),{})


def scaled(amount,per_mille):
    return int((Decimal(str(amount))*per_mille/1000).to_integral_value(rounding=ROUND_DOWN))


def smelt_bonus(value):
    return DATA['smelt'][str(value.get('smelt_level',0))]['per_mille']


def adjusted_base(values, bonus):
    adjusted = {}
    for key,value in values.items():
        raw = Decimal(str(value))
        digits = Decimal(1) if raw==int(raw) else Decimal('0.1')
        amount = (raw*(1000+bonus)/1000).quantize(digits,rounding=ROUND_DOWN)
        adjusted[key] = int(amount) if digits==1 else float(amount)
    return adjusted


def apply_worn(db,cid,items,instances,slots,sockets):
    direct, battle = Counter(), Counter()
    worn = {item['id']:item for item in items if item['page']==slots and item['id'] in instances
            and instances[item['id']]['durability']>0}
    groups = {1: {}, 2: {}}
    adjusted = dict(instances)
    if not worn:
        return adjusted,direct,battle
    for row in db.execute('SELECT f.item_id,f.value,coalesce(a.set_index,1) AS side FROM native_gear_enhancements f '
                          'JOIN inventory i ON i.id=f.item_id LEFT JOIN native_equipment_active_attributes a '
                          'ON a.item_id=f.item_id WHERE i.character_id=? AND i.page=?',(cid,slots)):
        iid = row['item_id']
        if iid not in worn:
            continue
        value = json.loads(row['value'])
        base = instances[iid]
        kind = worn[iid]['type']
        if bonus := smelt_bonus(value):
            adjusted[iid] = dict(base,properties=adjusted_base(base['properties'],bonus))
        current = side(value,row['side'])
        soul = current.get('soul')
        if soul == 2008 and iid in sockets:
            sockets[iid] = {name:value+scaled(value,50) for name,value in sockets[iid].items()}
        if soul in (2010,2011):
            battle['RealmRegenMp' if soul==2010 else 'RealmRegenHp'] = 1
        suit = current.get('suit')
        recipe = DATA['point'].get(str(kind))
        if suit and recipe:
            groups[recipe['family']][base['slot']] = (suit,current.get('mastery',0))
    selected = {}
    for family, group in groups.items():
        anchor = group.get(2 if family==1 else 3)
        if not anchor:
            continue
        suit = anchor[0]
        matching = [value for name,value in group.values() if name==suit]
        if len(matching)>=2:
            config = DATA['suits'][suit]
            base = config['values'][len(matching)-2]
            amount = base+scaled(base, sum(matching)*10)
            selected[suit] = max(selected.get(suit,0),amount)
    for suit,amount in selected.items():
        for key in DATA['suits'][suit]['keys']:
            (direct if key in ('defense','hpmax','initiative','attack') else battle)[key] += amount
    return adjusted,direct,battle


def lines(db,cid,iid):
    value = state(db,iid)
    current = side(value,active_index(db,cid,iid))
    out = []
    if value.get('smelt_level') or value.get('smelt_exp'):
        out.append(f"熔炼 {value.get('smelt_level',0)}级 · 进度{value.get('smelt_exp',0)} · 基础属性+{smelt_bonus(value)/10:g}%")
    if soul := current.get('soul'):
        row = DATA['specs'][str(soul)]
        out.append(f"附魂特效：{row['Name']} · {row['Desc']}")
    if suit := current.get('suit'):
        out.append(f"点化套装：{suit} · {DATA['suits'][suit]['desc']} · 精通{current.get('mastery',0)}%")
    return '#r'.join(out)


def energy(db,cid):
    from native946_role_systems import state as role_state

    stamp = int(time())
    max_energy = LOCAL['gear_energy_max']
    balance = role_state(db,cid,'gear_workshop',{'energy':max_energy,'updated':stamp})
    ticks = max(0,stamp-balance['updated'])//60
    return min(max_energy,balance['energy']+ticks*LOCAL['gear_energy_per_minute']), stamp


def spend_energy(db,cid,amount):
    from native946_role_systems import save as save_role

    available,stamp = energy(db,cid)
    if available<amount:
        raise ValueError('装备精力不足。')
    save_role(db,cid,'gear_workshop',{'energy':available-amount,'updated':stamp})


def attributes(db,cid,iid):
    return {row['set_index']:row['properties'] for row in db.execute(
        'SELECT set_index,properties FROM native_equipment_attribute_sets WHERE item_id=? AND character_id=?',(iid,cid))}


def switch(db,cid,iid,target,sets):
    from native946_gear_sockets import preserve,rows
    from native946_refinement import save as save_refine,state as refinement

    old = active_index(db,cid,iid)
    if target not in sets or old==target:
        raise ValueError('请选择另一套已开启的境装备属性。')
    current = refinement(db,cid,iid)
    value = state(db,iid)
    if current['pending'] or side(value,old).get('soul_pending'):
        raise ValueError('请先处理待确认的炼化或附魂结果。')
    old_side = side_write(value,old)
    new_side = side_write(value,target)
    old_side['traits'] = dict(current,attempts=0)
    fresh = dict(new_side.get('traits',dict(traits=[],expires=0,lucky=0,pending={})),attempts=current['attempts'])
    save_refine(db,cid,iid,fresh)
    old_side['sockets'] = {pos:dict(row) for pos,row in rows(db,iid).items()}
    db.execute('DELETE FROM native_gear_sockets WHERE item_id=?',(iid,))
    if new_side.get('sockets'):
        preserve(db,iid,new_side['sockets'])
    db.execute('UPDATE native_equipment_attribute_sets SET properties=(SELECT properties FROM native_equipment WHERE item_id=?) '
               'WHERE item_id=? AND character_id=? AND set_index=?',(iid,iid,cid,old))
    db.execute('UPDATE native_equipment SET properties=? WHERE item_id=? AND character_id=?',(sets[target],iid,cid))
    db.execute('INSERT INTO native_equipment_active_attributes VALUES(?,?,?) ON CONFLICT(item_id) '
               'DO UPDATE SET set_index=excluded.set_index',(iid,cid,target))
    save(db,iid,value)


class GearEnhancements:
    def __init__(self,game):
        from native946_refinement import Refinement

        self.g,self.p = game,game.progression
        self.refinement = Refinement(game)
        self.cid = self.p.cid

    def access(self,nid=None):
        from native946_npc_services import NpcServices

        if (self.g.character['map_id'],nid if nid is not None else NPC[1])!=NPC:
            raise ValueError('请到汤谷墨佰仟处办理。')
        NpcServices(self.g).validate(NPC[1])

    def open(self,nid,tab):
        self.access(nid)
        self.g.gear_enhancement_session = (tab,monotonic()+600)
        return (packet(1183,['string'],['dlg_npc_chat']),packet(3718,['number'],[tab]),text_notice(LOCAL_HINT[tab]))

    def open_stone(self,target,iid):
        if target not in (0,self.cid) or self.g.battle:
            raise ValueError('请在战斗外由人物使用金乌灵石。')
        with self.p.transaction(write=False) as db:
            if self.refinement.item(db,iid)['type']!=47576:
                raise ValueError('请选择背包中的金乌灵石。')
        self.g.gear_enhancement_session = (POINT,monotonic()+600,'stone')
        return packet(3718,['number'],[POINT]),text_notice(LOCAL_HINT[POINT])

    def gear(self,db,iid):
        from native946_equipment import COMPLETION,records

        item = self.refinement.item(db,iid,equipped=True)
        instance = records(db,self.cid).get(iid)
        recipe = COMPLETION['jing'].get(str(item['type']))
        if (not recipe or not instance or item['amount']!=1 or instance['slot']!=recipe['part']
                or instance['requirements'].get('kind')!='境装备'):
            raise ValueError('请选择当前角色持有的原生境装备。')
        return item,instance,recipe['rank']

    def pay(self,db,recipe):
        from native946_refinement import debit

        for kind,count in recipe['items']:
            self.refinement.take(db,int(kind),int(count))
        debit(db,self.cid,recipe['cash'])

    def smelt(self,db,item,rank,stored,perform):
        from native946_role_systems import counter,day,save as save_role,state as role_state

        if item['type'] not in SMELT_TYPES or str(rank) not in DATA['max_level']:
            raise ValueError('该装备不支持熔炼。')
        level,exp = stored.get('smelt_level',0),stored.get('smelt_exp',0)
        maximum = DATA['max_level'][str(rank)]
        limit = DATA['limit']
        daily = role_state(db,self.cid,'gear_smelt')
        if perform:
            if level>=maximum:
                raise ValueError('该装备已达到熔炼等级上限。')
            counter(daily,'count',limit)
            cost = DATA['smelt'][str(level)]
            self.pay(db,cost)
            exp += LOCAL['smelt_progress_per_attempt']
            while level<maximum and exp>=DATA['smelt'][str(level)]['cap']:
                exp -= DATA['smelt'][str(level)]['cap']
                level += 1
            if level==maximum:
                exp = 0
            stored.update(smelt_level=level,smelt_exp=exp)
            save(db,item['id'],stored)
            save_role(db,self.cid,'gear_smelt',daily)
        used = daily.get('count',0) if daily.get('count_day')==day() else 0
        return packet(4763,['number']*4,[item['id'],level,exp,used])

    def point(self,db,item,instance,stored,current,mid):
        from native946_equipment_score import item_score
        from native946_gear_sockets import properties as gems
        from native946_refinement import state as refinement

        iid = item['id']
        recipe = DATA['point'].get(str(item['type']))
        if not recipe:
            raise ValueError('该境装备部位没有点化或精通配方。')
        if mid==3716:
            if item_score(instance,None,gems(db,iid),refinement(db,self.cid,iid)['traits'])<DATA['point_min_score']:
                raise ValueError(f"装备评价需要达到{DATA['point_min_score']}。")
            self.pay(db,recipe)
            current['suit'] = choice([name for name,suit in DATA['suits'].items() if recipe['family'] in suit['families']])
            current['mastery'] = 0
            save(db,iid,stored)
        elif mid==3717:
            if not current.get('suit'):
                raise ValueError('请先完成该侧套装点化。')
            recipe = DATA['mastery'][str(item['type'])]
            self.pay(db,recipe)
            low,high = recipe['limits']
            current['mastery'] = low+randbelow(high-low+1)
            save(db,iid,stored)
        return packet(3719,['number','number','string'],[iid,current.get('mastery',0)*10,current.get('suit','')])

    def soul(self,db,item,instance,stored,current,mid,option):
        from native946_equipment import description

        recipe = DATA['souls'].get(str(item['type']))
        if not recipe:
            raise ValueError('该境装备没有附魂配方。')
        iid = item['id']
        def desc(spec):
            row = DATA['specs'].get(str(spec))
            return description(instance)+(f"#r【特效】{row['Name']}#r{row['Desc']}" if row else '')
        if mid==3980:
            return packet(3979,['number','string'],[iid,desc(current.get('soul'))])
        if mid==3964:
            candidate = current.get('soul_pending')
            if candidate is None:
                self.pay(db,recipe)
                candidate = choice(LOCAL['soul_pool'])
                current['soul_pending'] = candidate
                save(db,iid,stored)
            return packet(3965,['number']*3+['string']*2,[iid,0,0,desc(current.get('soul')),desc(candidate)])
        if option not in (1,2) or not current.get('soul_pending'):
            raise ValueError('该装备没有待选择的附魂结果。')
        candidate = current.pop('soul_pending')
        if option==2:
            current['soul'] = candidate
        save(db,iid,stored)
        return packet(3979,['number','string'],[iid,desc(current.get('soul'))])

    def update(self, iid, result, *, extra=''):
        self.p._cached_snapshot = None
        hint = (text_notice(extra),) if extra else ()
        return self.g.defer_packets(lambda:(*self.p.item_packets(),*self.p.attribute_packets(),
            self.p.item_description(iid),packet(3757,['number'],[iid]),result,*hint),
            fallback=(result,*hint))

    def receive(self,mid,reader):
        if self.g.battle:
            raise ValueError('请结束战斗再办理境装备强化。')
        iid = reader.integer()
        option = reader.take(1)[0] if mid==3966 else reader.integer() if mid==4407 else None
        reader.finish()
        if mid in (4407,4408,4409):
            return self.plan_request(mid,iid,option)
        session = getattr(self.g,'gear_enhancement_session',None)
        if not session or session[1]<=monotonic():
            raise ValueError('请先在墨佰仟打开对应的境装备强化界面。')
        if session[2:]==('stone',):
            if mid not in (3716,3720):
                raise ValueError('请到汤谷墨佰仟处打开此页。')
        else:
            self.access()
        if mid in (3716,3717,4765):
            previous = getattr(self.g,'_last_realm_action',None)
            request = mid,iid
            if previous and previous[0]==request and monotonic()-previous[1]<1:
                return previous[2]
        with self.p.transaction(write=mid in WRITES) as db:
            item,instance,rank = self.gear(db,iid)
            value = state(db,iid)
            current = side_write(value,active_index(db,self.cid,iid))
            if mid in (4764,4765):
                result = self.smelt(db,item,rank,value,mid==4765)
            elif mid in (3716,3717,3720):
                result = self.point(db,item,instance,value,current,mid)
            else:
                result = self.soul(db,item,instance,value,current,mid,option)
        if mid in WRITES:
            if mid in (3716,3717,4765):
                self.g._last_realm_action = (request,monotonic(),result)
            return self.update(iid,result,extra=lines_for(current) if mid in (3716,3717) else '')
        return result

    def plan_request(self,mid,iid,option):
        from native946_equipment import description
        from native946_gear_sockets import rows as socket_rows
        from native946_progression import lua_data
        from native946_refinement import debit,describe,state as refinement

        with self.p.transaction(write=mid in WRITES) as db:
            _,instance,rank = self.gear(db,iid)
            if rank<2:
                raise ValueError('只有天品和神品境装备支持第二套属性。')
            sets = attributes(db,self.cid,iid)
            active = active_index(db,self.cid,iid)
            current = refinement(db,self.cid,iid)
            value = state(db,iid)
            if mid==4408:
                if sets or current['pending'] or side(value,active).get('soul_pending'):
                    raise ValueError('属性方案已经开启或仍有待确认的结果。')
                debit(db,self.cid,LOCAL['second_plan_cash'])
                raw = json.dumps(instance['properties'],ensure_ascii=False)
                db.executemany('INSERT INTO native_equipment_attribute_sets VALUES(?,?,?,?)',
                               [(iid,self.cid,index,raw) for index in (1,2)])
                side_write(value,2)['traits'] = dict(current,attempts=0)
                save(db,iid,value)
                sets = {1:raw,2:raw}
            elif mid==4407:
                if set(sets)!={1,2}:
                    raise ValueError('请先开启第二套属性。')
                debit(db,self.cid,LOCAL['switch_plan_cash'])
                switch(db,self.cid,iid,option,sets)
                active = option
                current = refinement(db,self.cid,iid)
                value = state(db,iid)
            entries = []
            slots = sets or {1:json.dumps(instance['properties'],ensure_ascii=False)}
            for index,raw in sorted(slots.items()):
                old = current if index==active else side(value,index).get('traits',{'traits':[]})
                values = instance['properties'] if index==active else json.loads(raw)
                sockets = socket_rows(db,iid) if index==active else side(value,index).get('sockets',{})
                gems = [[row['gem'],row['position'],row['gem_level']] for row in sockets.values()
                        if row['category']=='jing' and row['gem']]
                entries.append(dict(BaseTrait=description(dict(instance,properties=values)), ForgeTrait=describe(old),
                                    SuitData=side(value,index).get('suit',''),GemInfo=dict(JingGemInfo=gems)))
            result = packet(4405,['number']*5+['string'],[iid,len(slots),LOCAL['second_plan_cash'] if not sets
                           else LOCAL['switch_plan_cash'],0,current['attempts'],lua_data(entries)])
        return self.update(iid,result) if mid in WRITES else result

    def copy(self,db,iid,what):
        from native946_refinement import state as refinement

        _,instance,rank = self.gear(db,iid)
        sets = attributes(db,self.cid,iid)
        if rank<2 or set(sets)!={1,2}:
            raise ValueError('请选择已经开启第二套属性的天品或神品境装备。')
        active = active_index(db,self.cid,iid)
        value = state(db,iid)
        target = side_write(value,3-active)
        source = refinement(db,self.cid,iid)
        if source['pending'] or side(value,active).get('soul_pending'):
            raise ValueError('请先处理待确认的炼化或附魂结果。')
        if what=='forge' and not source['traits']:
            raise ValueError('当前方案没有可拓印的炼化属性。')
        if what=='forge' and target.get('traits',{}).get('traits')==source['traits']:
            raise ValueError('两套炼化属性相同。')
        base = instance['properties']
        if what=='base' and json.loads(sets[3-active])==base:
            raise ValueError('两套基础属性相同。')
        return (active,sets,value,source,target,DATA['copy'][what],base)

    def npc(self,nid,action):
        self.access(nid)
        from native946_npc_services import NpcServices
        from native946_refinement import debit
        from native946_progression import DATA as INVENTORY
        from native946_mall_bags import pages
        from native946_inventory import EQUIP_PAGES

        if action['op']=='open':
            return self.open(nid,action['tab'])
        service = NpcServices(self.g)
        if action['op']=='plans':
            return service._menu(nid,'选择境装备属性服务。开通与切换现金、装备精力恢复采用本机规则。',[
                (label,dict(kind='gear_enhancement',op='list',copy=mode))
                for mode,label in (('plan','开通或切换属性方案'),('forge','炼化拓印'),('base','基础属性拓印'))])
        mode = action['copy']
        if action['op']=='list':
            with self.p.transaction(write=False) as db:
                eligible = []
                allowed = (*pages(db,self.cid),*EQUIP_PAGES)
                for row in db.execute('SELECT id,type,page,slot FROM inventory WHERE character_id=? ORDER BY page,slot',(self.cid,)):
                    if row['page'] in allowed and str(row['type']) in DATA['souls']:
                        eligible.append(row)
                balance,_ = energy(db,self.cid)
            page = action.get('page',0)
            opts = [(f"{INVENTORY['items'][str(row['type'])]['name']}（{row['page']}页{row['slot']}格）",
                     dict(kind='gear_enhancement',op='quote',copy=mode,item=row['id'])) for row in eligible[page*8:(page+1)*8]]
            for label,index in (('上一页',page-1),('下一页',page+1)):
                if 0<=index and index*8<len(eligible):
                    opts.append((label,dict(action,page=index)))
            return service._menu(nid,f'选择装备。装备精力（本机独立恢复）{balance}/{LOCAL["gear_energy_max"]}。',opts)
        iid = action['item']
        if mode=='plan':
            if action['op']=='plan_apply':
                return self.plan_request(action['request'],iid,action.get('target'))
            with self.p.transaction(write=False) as db:
                self.gear(db,iid)
                current = active_index(db,self.cid,iid)
                opened = bool(attributes(db,self.cid,iid))
            quote = LOCAL['switch_plan_cash'] if opened else LOCAL['second_plan_cash']
            request = 4407 if opened else 4408
            label = '确认切换' if opened else '确认开通'
            return service._menu(nid,f'当前方案{current}，本机费用{quote}现金。',[
                (label,dict(action,op='plan_apply',request=request,target=3-current)),
                ('查看属性方案',dict(action,op='plan_apply',request=4409))])
        apply = action['op']=='copy'
        with self.p.transaction(write=apply) as db:
            active,sets,value,source,target,cost,base = self.copy(db,iid,mode)
            signature = (active,sets,value,source,base)
            material,cash,vim = cost
            if not apply:
                return service._menu(nid,f"将方案{active}拓印到方案{3-active}，覆盖该侧对应属性。"
                    f"消耗{ITEMS[str(material)]['name']}1个、{cash}现金、{vim}装备精力。",[
                    ('确认拓印',dict(action,op='copy',stamp=signature))])
            if action['stamp']!=signature:
                raise ValueError('装备状态已变化，请重新查看拓印报价。')
            spend_energy(db,self.cid,vim)
            self.refinement.take(db,material,1)
            debit(db,self.cid,cash)
            if mode=='forge':
                target['traits'] = dict(source,attempts=0,pending={})
                save(db,iid,value)
            else:
                db.execute('UPDATE native_equipment_attribute_sets SET properties=? WHERE item_id=? AND set_index=?',
                           (json.dumps(base,ensure_ascii=False),iid,3-active))
        return self.update(iid,text_notice('拓印完成。'))

    def fragments(self,target,iid):
        from native946_inventory_features import give

        if target not in (0,self.cid) or self.g.battle:
            raise ValueError('请在战斗外由人物合成附魂珠。')
        with self.p.transaction() as db:
            src = self.refinement.item(db,iid)
            output = FRAGMENTS[src['type']]
            self.refinement.take(db,src['type'],10)
            give(db,self.p,output)
        return self.g.defer_packets(lambda:(*self.p.item_packets(),text_notice('已合成'+ITEMS[str(output)]['name']+'。')))


def lines_for(current):
    name = current['suit']
    return f"点化套装：{name}。{DATA['suits'][name]['desc']}，当前精通{current.get('mastery',0)}%。"
