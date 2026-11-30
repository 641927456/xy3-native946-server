"""Native mount realm panels, material recipes, and additional control slots."""

from native946_codec import packet, text_notice
from native946_mount_growth import DATA, MountGrowth, WATER_BEAST, available, direction_name
from native946_mount_growth import pay_items, progress, store_rune


WIRE_VERSION = 2
STONE = 46519
POLICY = DATA['local']['realm']
RECIPES = {int(mount): tuple(tuple(item) for item in rows) for mount, rows in DATA['recipe'].items()}
CRAFT_ITEMS = {rows[0][0]: mount for mount, rows in RECIPES.items()}
EQUIPMENT = {int(kind): int(upgrade) for kind, upgrade in DATA['equipment'].items()}
UPGRADES = {upgrade: kind for kind, upgrade in EQUIPMENT.items()}
EQUIPMENT_ITEMS = {*EQUIPMENT, *UPGRADES}
GEAR_POLICY = DATA['local']['equipment']
WRITES = {2309, 2682, 2683, 4525}
REQUESTS = WRITES | {2301, 2681, 2685}


def mastery_level(fu):
    phase = fu.get('realm', 0)
    return max(0, phase - 1) * POLICY['stars'] + fu.get('stars', 0)


def realm_maximum():
    return POLICY['levels'] * POLICY['stars']


class MountMastery(MountGrowth):
    def stone_shop(self):
        from native946_npc_services import NpcServices
        from native946_mount_growth import NPC

        self.master()
        price = GEAR_POLICY['star_stone_cash']
        choices = [(f'{count}枚驭风石（{count * price}两）',
                    dict(kind='mount_growth', op='buy_stones', count=count)) for count in (1, 10)]
        choices.append(('离开', dict(kind='close_dialogue')))
        return NpcServices(self.game)._menu(NPC[1], '本服补给，驭风石用于提升坐骑境界。',
                                           choices, speaker=NPC[1])

    def buy_stones(self, count):
        from native946_inventory_features import give

        self.master()
        if count not in (1, 10):
            raise ValueError('请选择有效的购买数量。')
        cost = count * GEAR_POLICY['star_stone_cash']
        with self.p.transaction() as db:
            if not db.execute('UPDATE characters SET gold=gold-? WHERE id=? AND gold>=?',
                              (cost, self.p.cid, cost)).rowcount:
                raise ValueError('随身金钱不足。')
            give(db, self.p, STONE, count)
        return self.game.defer_packets(lambda: (*self.p.item_packets(), *self.p.attribute_packets(),
                                                 text_notice('已购得驭风石。')))

    def gear_shop(self):
        from native946_npc_services import NpcServices
        from native946_mount_growth import NPC

        self.master()
        with self.p.transaction(write=False) as db:
            self.owned(db, WATER_BEAST)
            gear = progress(db, self.p.cid).get('equipment', {})
        choices = []
        for kind in sorted(EQUIPMENT_ITEMS):
            level = gear.get(str(UPGRADES.get(kind, kind)), 0)
            if level != int(kind in UPGRADES):
                continue
            name = DATA['materials'][str(kind)]['name']
            cost = GEAR_POLICY['upgrade_stones' if kind in UPGRADES else 'base_stones']
            choices.append((f'{name}（{cost}枚驭风石）', dict(kind='mount_growth', op='gear_buy', item=kind)))
        choices.append(('离开', dict(kind='close_dialogue')))
        return NpcServices(self.game)._menu(NPC[1], '本服坐骑装备补给。兑换后在背包中使用。',
                                           choices, speaker=NPC[1])

    def buy_gear(self, kind):
        from native946_inventory_features import give

        self.master()
        if kind not in EQUIPMENT_ITEMS:
            raise ValueError('坐骑装备或材料无效。')
        with self.p.transaction() as db:
            self.owned(db, WATER_BEAST)
            gear = progress(db, self.p.cid).get('equipment', {})
            level = gear.get(str(UPGRADES.get(kind, kind)), 0)
            if level != int(kind in UPGRADES) or db.execute(
                'SELECT 1 FROM inventory WHERE character_id=? AND type=?', (self.p.cid, kind)
            ).fetchone():
                raise ValueError('当前已经拥有该装备或材料。')
            cost = GEAR_POLICY['upgrade_stones' if kind in UPGRADES else 'base_stones']
            pay_items(db, self.p.cid, ((STONE, cost),))
            give(db, self.p, kind)
        return self.game.defer_packets(lambda: (*self.p.item_packets(), text_notice('已兑换坐骑装备或材料。')))

    def craft(self, item_id, target):
        from native946_inventory_locks import require_unlocked
        from native946_mall_bags import pages
        from native946_mall_mounts import put_feature
        from native946_mall_uses import MallUses, features

        if self.game.battle or target not in (0, self.p.cid):
            raise ValueError('请在战斗外用人物合成坐骑。')
        hero = self.p.snapshot()
        if not hero['ascension'] or hero['level'] < 160:
            raise ValueError('人物达到飞升160级后可合成此坐骑。')
        with self.p.transaction() as db:
            item = db.execute('SELECT * FROM inventory WHERE id=? AND character_id=?',
                              (item_id, self.p.cid)).fetchone()
            if not item or item['type'] not in CRAFT_ITEMS or item['page'] not in pages(db, self.p.cid):
                raise ValueError('请使用有效背包内的坐骑主材料。')
            require_unlocked(db, self.p.cid, item_id)
            mount = CRAFT_ITEMS[item['type']]
            owned = features(db, self.p.cid)
            if f'mount:{mount}' in owned:
                raise ValueError('已经拥有此坐骑。')
            if mount in (28, 41) and f'mount:{WATER_BEAST}' not in owned:
                raise ValueError('此坐骑需先取得避水金睛兽。')
            pay_items(db, self.p.cid, RECIPES[mount])
            put_feature(db, self.p.cid, f'mount:{mount}', item['type'])
        return self.game.defer_packets(lambda: (*self.p.item_packets(), MallUses(self.game).mounts(),
                                                 self.panel(mount), text_notice('坐骑已合成并永久解锁。')))

    def detail(self, mount, direction):
        with self.p.transaction(write=False) as db:
            self.owned(db, mount)
            fu = self.require(progress(db, self.p.cid), mount, direction)
        current = mastery_level(fu)
        phase, stars = fu.get('realm', 0), fu.get('stars', 0)
        ready = fu['rei'] >= 2 and fu['grade'] >= 140
        if current >= realm_maximum() or not ready:
            next_phase, next_stars, cash, stone = phase, stars, 0, 0
        elif stars == POLICY['stars']:
            next_phase, next_stars = phase + 1, 0
            cash, stone = POLICY['promotion_cash'], POLICY['promotion_stone']
        else:
            next_phase, next_stars = max(1, phase), stars + 1
            cash, stone = POLICY['cash_per_star'], POLICY['stone_per_star']
        complete = DATA['realm_targets'].get(f'{mount}:{direction}', '强化该灵符的管制效果。')
        detail = (f'当前已完成{current}/{realm_maximum()}星。' if ready
                  else '灵符达到2转140级后开放坐骑境界。')
        return packet(2680, ['number'] * 4 + [('array', 'string'), 'string', 'number', 'number',
                                             'string', 'number', 'number', 'number'],
                      [mount, direction, phase, stars, complete.split('#r'), detail,
                       next_phase, next_stars, f'消耗驭风石{stone}枚。' if stone else '',
                       cash, STONE if stone else 0, stone])

    def open(self, mount, direction):
        with self.p.transaction(write=False) as db:
            owned = self.owned(db, mount)
            record = progress(db, self.p.cid)
            self.require(record, mount, direction)
        mounts = [int(key[6:]) for key in owned if key.startswith('mount:')
                  and available(record, int(key[6:]))]
        names = [direction_name(mount, n) for n in available(record, mount)]
        return (packet(2684, ['number', 'number', ('array', 'number'), ('array', 'string')],
                       [mount, direction, mounts, names]), self.detail(mount, direction))

    def advance(self, mount, direction, *, next_realm=False):
        with self.p.transaction() as db:
            self.owned(db, mount)
            record = progress(db, self.p.cid)
            fu = self.require(record, mount, direction)
            if fu['rei'] < 2 or fu['grade'] < 140:
                raise ValueError('灵符须达到2转140级。')
            if mastery_level(fu) >= realm_maximum():
                raise ValueError('此灵符的境界已经达到上限。')
            phase = fu.get('realm', 0)
            stars = fu.get('stars', 0)
            if next_realm:
                if stars != POLICY['stars']:
                    raise ValueError('请先完成当前境界的全部星级。')
                cash, stone = POLICY['promotion_cash'], POLICY['promotion_stone']
                fu.update(realm=phase + 1, stars=0)
            else:
                if stars == POLICY['stars']:
                    raise ValueError('请先提升至下一境界。')
                cash, stone = POLICY['cash_per_star'], POLICY['stone_per_star']
                fu.update(realm=max(1, phase), stars=stars + 1)
            if not db.execute('UPDATE characters SET gold=gold-? WHERE id=? AND gold>=?',
                              (cash, self.p.cid, cash)).rowcount:
                raise ValueError('随身金钱不足。')
            pay_items(db, self.p.cid, ((STONE, stone),))
            store_rune(db, self.p.cid, record, mount, direction, fu)
        return self.game.defer_packets(lambda: (self.detail(mount, direction), self.panel(mount, direction),
                                                 *self.p.item_packets(), *self.p.attribute_packets()))

    def unlock_slot(self, mount, direction):
        cost = DATA['slot_costs'].get(str(mount))
        if not cost:
            raise ValueError('此坐骑的灵符没有额外管制槽。')
        with self.p.transaction() as db:
            self.owned(db, mount)
            record = progress(db, self.p.cid)
            fu = self.require(record, mount, direction)
            if fu.get('extra_slot'):
                raise ValueError('额外管制槽已开启。')
            pay_items(db, self.p.cid, cost)
            fu['extra_slot'] = True
            store_rune(db, self.p.cid, record, mount, direction, fu)
        return self.game.defer_packets(lambda: (*self.p.item_packets(), self.panel(mount, direction),
                                                 text_notice('额外管制槽已开启。')))

    def gear_panel(self, direction):
        with self.p.transaction(write=False) as db:
            self.owned(db, WATER_BEAST)
            record = progress(db, self.p.cid)
            self.require(record, WATER_BEAST, direction)
            inventory = record.get('equipment', {})
        equipped = {record['runes'].get(f'{WATER_BEAST}:{slot}', {}).get('gear', 0): slot
                    for slot in available(record, WATER_BEAST)}
        rows = []
        for gear, level in inventory.items():
            kind = int(gear)
            meta = DATA['materials'][gear]
            slot = equipped.get(kind, 0)
            rows.append(dict(equip_no=kind, name=meta['name'], shape=meta['icon'], ctrl_lingfu=slot,
                             ctrl_zuoqi=WATER_BEAST if slot else 0, desc='提高管制守护的气血、攻击与防御。',
                             equip_name=meta['name'], score=level * 100, is_high=int(level > 1)))
        return packet(2264, [('array', 'zuoqi_equip_info')], [rows])

    def gear_item(self, item_id, target):
        from native946_mall_bags import pages
        from native946_mall_uses import consume

        if self.game.battle or target not in (0, self.p.cid):
            raise ValueError('请在战斗外由人物使用坐骑装备或材料。')
        with self.p.transaction() as db:
            self.owned(db, WATER_BEAST)
            item = db.execute('SELECT * FROM inventory WHERE id=? AND character_id=?',
                              (item_id, self.p.cid)).fetchone()
            if not item or item['type'] not in EQUIPMENT_ITEMS or item['page'] not in pages(db, self.p.cid):
                raise ValueError('请把坐骑装备或材料放入有效背包。')
            record = progress(db, self.p.cid)
            equipped = record.setdefault('equipment', {})
            kind = item['type']
            gear = str(UPGRADES.get(kind, kind))
            level = equipped.get(gear, 0)
            if kind in EQUIPMENT and level:
                raise ValueError('已经拥有此坐骑装备。')
            if kind in UPGRADES and level != 1:
                raise ValueError('此材料需要对应的未提升坐骑装备。')
            consume(db, item)
            equipped[gear] = level + 1
            from native946_role_systems import save
            from native946_mount_growth import SYSTEM
            save(db, self.p.cid, SYSTEM, record)
        return self.game.defer_packets(lambda: (*self.p.item_packets(), self.gear_panel(1),
                                                 text_notice('坐骑装备培养成功。')))

    def equip_gear(self, direction, enabled, item):
        if enabled not in (0, 1):
            raise ValueError('未知坐骑装备操作。')
        with self.p.transaction() as db:
            self.owned(db, WATER_BEAST)
            record = progress(db, self.p.cid)
            fu = self.require(record, WATER_BEAST, direction)
            if str(item) not in record.get('equipment', {}):
                raise ValueError('尚未取得该坐骑装备。')
            if enabled:
                for slot in available(record, WATER_BEAST):
                    previous = record['runes'].get(f'{WATER_BEAST}:{slot}')
                    if previous and previous.get('gear') == item:
                        previous['gear'] = 0
            elif fu.get('gear') != item:
                raise ValueError('此灵符当前未使用该装备。')
            fu['gear'] = item if enabled else 0
            store_rune(db, self.p.cid, record, WATER_BEAST, direction, fu)
        return self.game.defer_packets(lambda: (
            packet(2271, ['number', 'number', 'byte'], [item, direction, enabled]),
            self.panel(WATER_BEAST, direction), self.gear_panel(direction), *self.game.summons.sync()))

    def receive(self, mid, reader):
        if mid in WRITES and self.game.battle:
            raise ValueError('请先完成当前战斗。')
        if mid == 2301:
            direction = reader.integer()
            reader.finish()
            return self.gear_panel(direction)
        if mid == 2309:
            direction, enabled, item = reader.integer(), reader.integer(), reader.integer()
            reader.finish()
            return self.equip_gear(direction, enabled, item)
        mount, direction = reader.integer(), reader.integer()
        if mid == 4525:
            reader.integer()
        reader.finish()
        if mid == 2685:
            return self.open(mount, direction)
        if mid == 2681:
            return self.detail(mount, direction)
        if mid == 4525:
            return self.unlock_slot(mount, direction)
        return self.advance(mount, direction, next_realm=mid == 2683)
