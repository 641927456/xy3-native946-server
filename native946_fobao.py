"""Buddhist treasures and native 946 seal sockets."""

from collections import Counter
import json
from secrets import choice, randbelow
from time import monotonic

from native946_codec import packet, text_notice
from native946_gear_enhancements import DATA, LOCAL, save, state


NPC = (2021,2708)
REFERENCE_WIRE_VERSION = 2
SERVICE = 'fobao'
TREASURES = {int(kind):row for kind,row in DATA['fobao'].items()}
DUST = {int(kind):row for kind,row in DATA['dust'].items()}
ITEMS = {str(kind):row['meta'] for kind,row in {**TREASURES,**DUST}.items()}
SEALS = {1:'灵玉',2:'神木',3:'琥珀',5:'玄璧'}
INLAY_CASH = 2000
PEARL_CASH = 30000
SHORT = {'封':'加强封印','混':'加强混乱','睡':'加强昏睡','毒':'加强毒伤害',
         '慑':'加强震慑','防':'加强加防','攻':'加强加攻','速':'加强加速',
         '蛊':'加强蛊术','生':'加强再生','消':'加强消融','狂':'狂暴率','命':'致命率',
         '血':'最大气血','法':'最大法力','雷':'加强雷法','水':'加强水法','风':'加强风法','火':'加强火法'}
MAP = {'加强毒伤':'加强毒伤害','增加气血':'最大气血','增加法力':'最大法力',
       '增加速度':'速度','每回合法力':'回合回法','每回合回法':'回合回法',
       '加强水法伤害':'加强水法','加强火法伤害':'加强火法',
       '加强风法伤害':'加强风法','加强雷法伤害':'加强雷法'}
FALLBACK = {1:'抗封印',2:'攻击',3:'最大气血',4:'最大气血',5:'防御'}


def properties(kind):
    from native946_equipment import ALIASES,suit_effect_supported

    row = TREASURES[kind]
    if row['reference']:
        return row['reference']
    basic, large, medium = LOCAL['fobao_values'][row['quality']]
    for raw in row['labels']:
        label = ALIASES.get(MAP.get(raw,raw),MAP.get(raw,raw))
        if suit_effect_supported(label):
            break
    else:
        name = row['meta']['name'].split('(')[0]
        label = SHORT.get(name[-1],FALLBACK[row['seal']])
    if label in ('最大气血','最大法力','攻击','防御','回合回血','回合回法'):
        number = large
    elif label in ('速度','躲闪','命中'):
        number = medium
    else:
        number = basic
    return {label:number}


def held_sockets(db,iid):
    return state(db,iid).get('seals',[])


def description(db,iid):
    out = []
    for index,hole in enumerate(held_sockets(db,iid),1):
        gem = hole.get('gem',0)
        attr = ', '.join(f'{name}+{value}' for name,value in properties(gem).items()) if gem else '空'
        name = TREASURES[gem]['meta']['name']+' · ' if gem else ''
        out.append(f"{index}号{SEALS[hole['seal']]}印结：{name}{attr}")
    return '#r'.join(out)


def worn_properties(db,cid,page,level):
    from native946_training import state as training

    result = {}
    stage = None
    for iid,value in db.execute('SELECT e.item_id,e.value FROM native_gear_enhancements e '
                               'JOIN inventory i ON i.id=e.item_id WHERE i.character_id=? AND i.page=?',(cid,page)):
        holes = json.loads(value).get('seals',())
        if not holes:
            continue
        if stage is None:
            stage = training(db,cid)
        for hole in holes:
            gem = hole.get('gem',0)
            row = TREASURES.get(gem)
            if row and level>=row['level'] and stage['rebirth']>=row['rebirth']:
                result.setdefault(iid,Counter()).update(properties(gem))
    return result


def view(holes):
    rows = []
    for hole in holes:
        gem = hole.get('gem',0)
        desc = '#r'.join(f'{name}+{value}' for name,value in properties(gem).items()) if gem else ''
        rows.append(dict(stype=gem or -1,sdesc=desc,cate=hole['seal']))
    return packet(211,[('array','equipsocketinfo')],[rows])


class Fobao:
    def __init__(self,game):
        from native946_refinement import Refinement

        self.game,self.p = game,game.progression
        self.assets = Refinement(game)

    def access(self,nid=NPC[1]):
        from native946_npc_services import NpcServices

        if (self.game.character['map_id'],nid)!=NPC:
            raise ValueError('请到化生寺付梓堂找空知。')
        NpcServices(self.game).validate(nid)

    def open(self,nid,option):
        self.access(nid)
        self.game.fobao_until = monotonic()+600
        price = LOCAL['fobao_open_cash']
        panel = packet(209,['number'],[price]) if option=='open' else packet(208,[],[])
        return (packet(1183,['string'],['dlg_npc_chat']),panel,
                text_notice(f'佛门至宝（本机规则）。开印{price}现金，获得1至3个印结。镶嵌按部位、印结和属性需求校验。'))

    def npc(self,nid,action):
        from native946_daily_content import TOKEN_TYPE,spend
        from native946_inventory_features import give
        from native946_npc_services import NpcServices

        self.access(nid)
        if action['op'] in ('open','inlay'):
            return self.open(nid,action['op'])
        if action['op'].startswith('polish'):
            return self.polish(nid,action)
        price = LOCAL['fobao_exchange_tokens']
        offered = LOCAL['fobao_exchange_types']
        if action['op'] in ('dust','buy_dust'):
            price,offered = LOCAL['fobao_dust_tokens'],DUST
            if action['op']=='dust':
                return NpcServices(self.game)._menu(nid,f'本机兑换，每件{price}枚三界令。',[
                    (DUST[kind]['meta']['name'],dict(kind=SERVICE,op='buy_dust',item=kind)) for kind in DUST])
        if action['op']=='browse':
            return NpcServices(self.game)._menu(nid,f'本机兑换，每件{price}枚三界令。',[
                (TREASURES[kind]['meta']['name'],dict(kind=SERVICE,op='buy',item=kind)) for kind in offered])
        kind = action['item']
        if kind not in offered:
            raise ValueError('货单已变化。')
        with self.p.transaction() as db:
            spend(db,self.p.cid,TOKEN_TYPE,price)
            give(db,self.p,kind)
        close = self.game.close_npc_dialogue()
        return self.game.defer_packets(lambda:(close,*self.p.item_packets(),text_notice('兑换成功。')))

    def polish(self,nid,action):
        from native946_inventory_features import give
        from native946_mall_bags import pages
        from native946_mall_uses import consume
        from native946_npc_services import NpcServices
        from native946_refinement import debit
        from native946_training import state as training

        balance = LOCAL['fobao_polish_cash']
        cost = LOCAL['fobao_polish_material']
        op = action['op']
        if op=='polish':
            with self.p.transaction(write=False) as db:
                allowed = pages(db,self.p.cid)
                choices = [(f"{DUST[row['type']]['meta']['name']}（{row['page']}页{row['slot']}格）",
                            dict(kind=SERVICE,op='polish_quote',item=row['id']))
                           for row in db.execute('SELECT id,type,page,slot FROM inventory WHERE character_id=? ORDER BY page,slot',
                                                 (self.p.cid,))
                           if row['page'] in allowed and row['type'] in DUST]
            page = action.get('page',0)
            visible = choices[page*8:(page+1)*8]
            for label,index in (('上一页',page-1),('下一页',page+1)):
                if 0<=index and index*8<len(choices):
                    visible.append((label,dict(action,page=index)))
            return NpcServices(self.game)._menu(nid,'请选择蒙尘佛门至宝。',visible)
        with self.p.transaction(write=op=='polish_apply') as db:
            source = self.assets.item(db,action['item'])
            row = DUST.get(source['type'])
            level = db.execute('SELECT level FROM characters WHERE id=?',(self.p.cid,)).fetchone()[0]
            if not row or level<row['level'] or training(db,self.p.cid)['rebirth']<row['rebirth']:
                raise ValueError('开光需要2转120级和一件蒙尘佛门至宝。')
            if op=='polish_quote':
                return NpcServices(self.game)._menu(nid,
                    f'本机开光消耗鬼血石{cost[1]}个和{balance}现金，等概率产出同类佳品。',[
                    ('确认开光',dict(action,op='polish_apply'))])
            pool = [kind for kind,item in TREASURES.items() if item['seal']==row['seal'] and item['quality']=='佳品'
                    and item['rebirth']<=row['rebirth'] and item['level']==row['level']]
            if not pool:
                raise ValueError('该佛门至宝没有可用的开光产物。')
            self.assets.take(db,*cost)
            debit(db,self.p.cid,balance)
            consume(db,source)
            give(db,self.p,choice(pool))
        return self.game.defer_packets(lambda:(*self.p.item_packets(),*self.p.attribute_packets(),text_notice('开光完成。')))

    def targets(self,instance,gem):
        row = TREASURES.get(gem)
        if row is None or instance['slot'] not in row['slots']:
            raise ValueError('佛门至宝的适用部位不符。')
        need = row['need']
        if need:
            from native946_equipment import CORE
            stats = instance['requirements'].get('need',{})
            if max(stats.get(need[0],0),stats.get(CORE[need[0]],0))<need[1]:
                raise ValueError('装备没有达到该佛门至宝的属性需求。')
        if row['special'] and instance['requirements'].get('kind') not in ('神兵','圣武','仙器','境装备'):
            raise ValueError('该佛门至宝仅限神兵、圣武、仙器或境装备。')
        return row

    def receive(self,mid,iid,supplied):
        from native946_equipment import records
        from native946_mall_uses import consume
        from native946_refinement import debit

        self.access()
        writes = mid!=263
        with self.p.transaction(write=writes) as db:
            self.assets.item(db,iid,equipped=True)
            instance = records(db,self.p.cid).get(iid)
            if not instance or instance['slot'] not in LOCAL['fobao_slots']:
                raise ValueError('该装备部位没有开放佛门至宝印结。')
            value = state(db,iid)
            sockets = value.get('seals',[])
            if not writes:
                return view(sockets)
            if mid==265:
                if sockets:
                    raise ValueError('装备已经开印。')
                debit(db,self.p.cid,LOCAL['fobao_open_cash'])
                sockets = [dict(seal=choice(tuple(SEALS)),gem=0) for _ in range(1+randbelow(3))]
            else:
                if not sockets or len(supplied)!=len(sockets):
                    raise ValueError('印结状态已变化，请重新选择装备。')
                placed = [value for value in supplied if value!=-1]
                if not placed or len(set(placed))!=len(placed) or min(placed)<1:
                    raise ValueError('请选择不同的佛门至宝放入印结。')
                durability = 0
                cash = 0
                for hole,material in zip(sockets,supplied,strict=True):
                    if material==-1:
                        continue
                    obj = self.assets.item(db,material)
                    row = self.targets(instance,obj['type'])
                    if row['seal'] not in (4,hole['seal']):
                        raise ValueError('该佛门至宝与印结种类不匹配。')
                    previous = TREASURES.get(hole['gem'])
                    durability += row['durability']-(previous['durability'] if previous else 0)
                    cash += PEARL_CASH if row['seal']==4 else INLAY_CASH
                    consume(db,obj)
                    hole['gem'] = obj['type']
                debit(db,self.p.cid,cash)
                db.execute('UPDATE native_equipment SET max_durability=max(1,max_durability+?), '
                           'durability=min(max(1,max_durability+?),max(0,durability+?)) WHERE item_id=?',
                           (durability,durability,durability,iid))
            value['seals'] = sockets
            save(db,iid,value)
            result = view(sockets)
        self.p._cached_snapshot = None
        return self.game.defer_packets(lambda:(*self.p.item_packets(),*self.p.attribute_packets(),
            self.p.item_description(iid),result,text_notice('佛门至宝印结已保存。')),fallback=(result,))
