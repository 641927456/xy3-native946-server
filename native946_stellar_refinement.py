"""Classic client stellar refinement with explicitly local settlement rules."""

from decimal import Decimal
from re import fullmatch
from secrets import choice, randbelow
from time import monotonic, time

from native946_codec import packet, text_notice


VALUE, CHECK, COMMIT, DISMISS, RESTORE = 259, 277, 253, 272, 2702
REQUESTS = {VALUE, CHECK, COMMIT, DISMISS, RESTORE}
WRITES = {COMMIT, RESTORE}

# The 946 panel supplies the mandatory materials and slots for value materials.
# Cash, energy, sampling and extra-affix odds are local rules.
CASH, VIM = 10000, 100
MANDATORY = (6128, 6046)
VALUE_ITEMS = {6045: 130, 6134: 150, 6135: 165}
ITEMS = {
    str(kind): dict(name=f'九彩云龙珠({value})', icon=2029, max_stack=999 if kind == 6045 else 500,
                    trade_flag=1, desc=f'隐现云龙之纹的九彩宝珠，有#Y{value}#n的价值。'
                    '#r【功能】装备炼化、追加时的价值原料。价值越高，越容易得到极品装备')
    for kind,value in VALUE_ITEMS.items()
}
EXTRA_KEYS = ('Cor', 'Mag', 'Str', 'Spe')
PARTS = {'帽子': (3, 1), '项链': (5, 2), '衣服': (2, 3), '武器': (4, 4), '鞋子': (1, 5)}
RESISTS = {'抗混乱': 'DudsReDisorder', '抗封印': 'DudsReSeal', '抗昏睡': 'DudsReFaint'}
WEAPON = {
    '加强混乱': ('DudsAddDisorder', 2, 5, 1),
    '加强封印': ('DudsAddSeal', 2, 5, 1),
    '加强昏睡': ('DudsAddFaint', 2, 5, 1),
    '加强火法伤害': ('EquipElementFire', 4, 16, 1),
    '加强风法伤害': ('EquipElementWind', 3, 14, 1),
    '加强雷法伤害': ('EquipElementThunder', 5, 20, 1),
    '加强水法伤害': ('EquipElementWater', 3, 14, 1),
    '加强震慑': ('RoleLineupShock', 5, 10, 10),
    '加强毒伤害': ('EquipPoisonDamage', 20, 60, 10),
}
TRAIT_LABELS = {**{row[0]: name for name, row in WEAPON.items()}, **{key: name for name, key in RESISTS.items()}}
PERCENT_TRAITS = {'RoleLineupShock', 'EquipPoisonDamage'}
RULE_NOTICE = ('星辰精华炼化（本机规则）。每次消耗当前精华、天之痕和血玲珑各1个、10000现金及100精力。'
               '可选用最多3颗九彩云龙珠。随机属性在对应范围内等概率抽取。'
               '额外属性基础概率10%，炼化价值每满50加1个百分点。')


def profile(kind):
    from native946_daily_content import ESSENCE_GOODS

    entry = ESSENCE_GOODS.get(str(kind), {})
    if not entry.get('tooltip'):
        raise ValueError('该款星辰精华的属性还未核实。')
    fields = dict(part.split('：', 1) for part in entry['tooltip'].split('#r') if '：' in part)
    part = fields['部位']
    label = fields['随机属性']
    fixed = fullmatch(r'(.+?)([0-9]+(?:\.[0-9]+)?)(%)?', fields['固定属性'])
    if part not in PARTS or not fixed or fixed[1] != label:
        raise ValueError('该款星辰精华的炼化属性尚不受支持。')
    slot, animation = PARTS[part]
    if part == '武器':
        key, low, high, scale = WEAPON[label]
    elif label == '速度':
        key, low, high, scale = 'DudsDodAll', 1, 5, 1
    else:
        key, low, high, scale = RESISTS[label], 1, 5 if part == '鞋子' else 7, 1
    return slot, animation, key, int(Decimal(fixed[2])*scale), low, high, scale


def traits(rule, value):
    _, _, key, fixed, low, high, scale = rule
    amount = fixed+low+randbelow(high-low+1)
    result = [[key, amount if scale == 1 else amount/scale, 1]]
    if randbelow(100) < 10+value//50:
        result.append([choice(EXTRA_KEYS), 1+randbelow(15), 1])
    return result


class StellarRefinement:
    def __init__(self, game):
        from native946_refinement import Refinement

        self.game = game
        self.service = Refinement(game)
        self.p = game.progression

    def open(self, target, item_id):
        from native946_role_battle import current_vim
        from native946_role_systems import state

        if target not in (0, self.p.cid) or self.game.battle is not None:
            raise ValueError('请在战斗外由人物使用星辰精华。')
        with self.p.transaction(write=False) as db:
            item = self.service.item(db, item_id)
            profile(item['type'])
            vim = current_vim(state(db, self.p.cid, 'tianji', {}))
        self.game.stellar_source = (item_id, monotonic()+600)
        self.game.stellar_quote = None
        self.game.stellar_restore = None
        return packet(219, ['number']*4, [CASH, VIM, 0, vim]), text_notice(RULE_NOTICE)

    def source(self, db):
        active = getattr(self.game, 'stellar_source', None)
        if not active or active[1] <= monotonic():
            raise ValueError('请先右键使用背包中的星辰精华。')
        item = self.service.item(db, active[0])
        return item, profile(item['type'])

    def value_materials(self, db, ids, quantities):
        if len(ids) > 3 or sum(quantities) > 3:
            raise ValueError('一次炼化最多使用3颗九彩云龙珠。')
        materials = []
        value = 0
        for iid, quantity in zip(ids, quantities, strict=True):
            material = self.service.item(db, iid)
            worth = VALUE_ITEMS.get(material['type'])
            if worth is None or material['amount'] < quantity:
                raise ValueError('九彩云龙珠的类型或数量不符。')
            materials.append((material, quantity))
            value += worth*quantity
        return materials, value

    def forge(self, db, ids, quantities):
        from native946_equipment import records
        from native946_refinement import state

        if len(ids) < 3 or quantities[:3] != (1, 1, 1):
            raise ValueError('请放入一件装备、一个天之痕和一个血玲珑。')
        essence, rule = self.source(db)
        equip = self.service.item(db, ids[0])
        instance = records(db, self.p.cid).get(equip['id'])
        if (not instance or equip['amount'] != 1 or instance['slot'] != rule[0]
                or instance['requirements'].get('kind') in ('境装备', '仙器', '神兵', '圣武')
                or not 12 <= instance['grade'] <= 17):
            raise ValueError('请选择与精华部位相同的12至17级普通装备。')
        main = [self.service.item(db, iid) for iid in ids[1:3]]
        if tuple(row['type'] for row in main) != MANDATORY:
            raise ValueError('请依次放入天之痕与血玲珑。')
        optional, value = self.value_materials(db, ids[3:], quantities[3:])
        current = state(db, self.p.cid, equip['id'])
        if current['pending']:
            raise ValueError('请先处理该装备上一次炼化。')
        materials = [(essence, 1), (main[0], 1), (main[1], 1), *optional]
        return equip['id'], rule, materials, value, current

    def check_or_commit(self, ids, quantities, commit):
        from native946_mall_uses import consume
        from native946_progression import lua_data
        from native946_refinement import LABELS, debit, save
        from native946_role_battle import current_vim
        from native946_role_systems import save as save_role, state as role_state

        stamp = int(time())
        with self.p.transaction(write=commit) as db:
            iid, rule, materials, value, before = self.forge(db, ids, quantities)
            energy = role_state(db, self.p.cid, 'tianji', {})
            available = current_vim(energy, stamp)
            if available < VIM:
                raise ValueError(f'炼化需{VIM}精力。')
            cash = db.execute('SELECT gold FROM characters WHERE id=?', (self.p.cid,)).fetchone()[0]
            if cash < CASH:
                raise ValueError(f'炼化需{CASH}现金。')
            signature = (ids, quantities, materials[0][0]['id'], before)
            if not commit:
                self.game.stellar_quote = (signature, monotonic()+120)
                return packet(217, ['number','number'], [rule[1],1])
            quote = getattr(self.game, 'stellar_quote', None)
            if not quote or quote[0] != signature or quote[1] <= monotonic():
                raise ValueError('材料或属性已变化，请重新打开炼化界面。')
            for material, count in materials:
                consume(db, material, count)
            debit(db, self.p.cid, CASH)
            energy.update(vim=available-VIM, vim_at=stamp)
            save_role(db, self.p.cid, 'tianji', energy)
            result = dict(before, traits=traits(rule,value), expires=0, lucky=0, attempts=before['attempts']+1)
            save(db, self.p.cid, iid, result)
        self.game.stellar_source = None
        self.game.stellar_quote = None
        self.game.stellar_restore = (iid, before, result, monotonic()+120) if before['traits'] else None
        values = {LABELS.get(key,key): f'+{amount:g}'+('%' if key in PERCENT_TRAITS else '')
                  for key, amount, _ in result['traits']}
        reply = packet(218, ['string','number','byte'], [lua_data(values), iid, int(bool(before['traits']))])
        self.p._cached_snapshot = None
        return self.game.defer_packets(lambda: (*self.p.item_packets(), *self.p.attribute_packets(),
            packet(221, ['number'], [available-VIM]), self.p.item_description(iid), reply),
            fallback=(reply,))

    def restore(self, iid):
        from native946_refinement import save, state

        active = getattr(self.game, 'stellar_restore', None)
        if not active or active[0] != iid or active[3] <= monotonic():
            raise ValueError('没有可以保留的旧炼化属性。')
        _, before, result, _ = active
        with self.p.transaction() as db:
            self.service.item(db, iid)
            if state(db, self.p.cid, iid) != result:
                raise ValueError('装备炼化状态已变化。')
            save(db, self.p.cid, iid, dict(before, attempts=result['attempts']))
        self.game.stellar_restore = None
        self.p._cached_snapshot = None
        return self.game.defer_packets(lambda: (*self.p.attribute_packets(), self.p.item_description(iid),
            packet(217, ['number','number'], [0,0]), text_notice('已保留原有炼化属性。')))

    def receive(self, mid, reader):
        if mid == DISMISS:
            reader.finish()
            self.game.stellar_restore = None
            return ()
        if mid == RESTORE:
            iid = reader.integer()
            reader.finish()
            return self.restore(iid)
        operation = reader.integer()
        ids = tuple(reader.integer() for _ in range(reader.take(1)[0]))
        quantities = tuple(reader.integer() for _ in range(reader.take(1)[0]))
        owner = reader.integer() if mid == VALUE else self.p.cid
        reader.finish()
        try:
            if (operation != (3 if mid == COMMIT else 2) or owner != self.p.cid or len(ids) != len(quantities)
                    or len(set(ids)) != len(ids) or any(i <= 0 for i in ids) or any(n <= 0 for n in quantities)):
                raise ValueError('炼化操作或材料明细无效。')
            if mid == VALUE:
                with self.p.transaction(write=False) as db:
                    self.source(db)
                    _, value = self.value_materials(db, ids, quantities)
                return packet(198, ['number']*3, [VIM, CASH, value])
            return self.check_or_commit(ids, quantities, mid == COMMIT)
        except ValueError as error:
            if mid == VALUE:
                raise
            return packet(217, ['number','number'], [0,0]), text_notice(str(error))
