"""百年后的来客与神器试炼的对话、传送、战斗和角色进度。"""
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from random import Random
from secrets import token_hex
from time import monotonic, time

from native946_codec import packet, screen_notice, text_notice
from native946_role_systems import state, save, day
from native946_wilderness import WildBattle


def numbers(mid, *values):
    return packet(mid, ['number'] * len(values), values)

SYSTEM = 'field_trial'
DEFAULTS = dict(runs={}, visitor_rewards=0, relic_rewards=0, relic_stars=0,
                relic_claimed=[], relic_week='', relic_week_kills={}, high_day='',
                visitor_high=0, relic_high=0)

VISITOR_GIVER = (2001, 7510)      # 长安·苍穹月
RELIC_GIVER = (2001, 6859)        # 长安·罗炎
VISITOR_TARGET = (2431, 7511)     # 骊山·苍穹月
# 真服试炼守卫是接取后刷出的动态 NPC；独立编号段避开静态 6809 与巡守怪。
RELIC_NPC_BASE = 8_770_000
RELIC_NPC_STRIDE = 10
RELIC_TARGET = (2384, RELIC_NPC_BASE)

VISITOR = dict(
    key='visitor', name='百年后的来客', giver=VISITOR_GIVER,
    scene=2431, arrival=(110, 140), target=VISITOR_TARGET,
    target_cell=(111, 127), target_name='苍穹月', scene_name='骊山',
)
RELIC = dict(
    key='relic', name='神器试炼', giver=RELIC_GIVER,
    scene=2384, arrival=(69, 139), target=RELIC_TARGET,
    target_cell=(69, 139), target_name='巡山的小钻风', scene_name='狮驼岭',
)
TRIALS = {VISITOR['key']: VISITOR, RELIC['key']: RELIC}

# 百年后的来客：真服是连续三段（骊山 → 骊山古道 → 百年前的长安城），
# 每段与本图苍穹月对话后开打，打完自动送进下一段。
VISITOR_STAGES = [
    dict(scene=2431, npc=7511, arrival=(110, 140), cell=(111, 127), scene_name='骊山',
         brief='百年前的大唐，便是从这里开始崩坏的。少侠既来了，就先接下这一阵。',
         enemies=[('突厥刀将', 3128), ('突厥弩将', 3128), ('士兵', 2082), ('天兵', 2067)]),
    dict(scene=2432, npc=7517, arrival=(110, 111), cell=(121, 96), scene_name='五原',
         brief='追兵已追到古道。再挡他们一次，后面的路才走得下去！',
         enemies=[('天兵', 2067), ('天将', 2068), ('士兵', 2082), ('突厥刀将', 3128)]),
    dict(scene=2433, npc=7518, arrival=(270, 90), cell=(285, 77), scene_name='潼关',
         brief='前面便是百年前的长安城。最后一战，随我来！',
         enemies=[('天将', 2068), ('御鬼圣君', 2122), ('天兵', 2067), ('突厥弩将', 3128)]),
]
VISITOR_TARGETS = {(stage['scene'], stage['npc']): index
                   for index, stage in enumerate(VISITOR_STAGES)}

# 【刷怪】真服副本里不是点一下苍穹月就开打：场上会先刷出一批巡守妖兵，
# 走到怪身边点它才进入战斗，清完这一段的妖兵才轮得到与本图苍穹月交手。
# 怪物位置由「角色 + 段数」确定性生成，不写进存档；存档只记已清掉的怪
# （run['dead']），因此刷新场景包不会触发写事务，重登也不会让打过的怪复活。
FIELD_MOB_BASE = 8_750_000
FIELD_MOB_STRIDE = 100
VISITOR_MOBS = 5
MOB_MIN_GAP = 3
MOB_COUNT = {'简单': 2, '普通': 3, '困难': 3, '挑战': 4}   # 单场小怪战敌人数量

# 神器试炼：真服共十场，守卫由接取任务后动态刷出，造型沿用狮驼岭原生怪。
# 难度 → 战斗强度/怪物数量（真服难度只影响敌人与奖励，不改角色属性）
DIFFICULTY_POWER = {'简单': 1.0, '普通': 1.2, '困难': 1.35, '挑战': 1.7}
DIFFICULTY_LEVEL = {'简单': 0, '普通': 6, '困难': 10, '挑战': 16}
DIFFICULTY_COUNT = {'简单': 3, '普通': 4, '困难': 4, '挑战': 5}
RELIC_STAGE_COUNT = 10
# 昵称后的★数量就是难度标记：简单1★、普通2★、困难3★（挑战也按3★显示）。
RELIC_STARS = {'简单': 1, '普通': 2, '困难': 3, '挑战': 3}
# 真服怪物出手口径：45% 随机全系法术/特技，55% 物理；物理里 35% 走
# 混世魔王斩或黑发突刺，其余为普通攻击。
RELIC_SPELL_PERCENT = 45
RELIC_PHYSICAL_SKILL_PERCENT = 35
RELIC_SPELLS = ('仙法3', '仙法5', '火法3', '火法5', '水系仙法',
                '震慑3', '震慑5', '人法', '睡法', '混法5', '封印', '毒法', '蛊术')
RELIC_PHYSICAL_SKILLS = ('混世魔王斩', '黑发突刺')
# 战斗名牌颜色只认 c_init_fighter 的 color 字段（紧跟 weapon 之后的那个 number 参数），
# 客户端不会解析昵称里的 #cRRGGBB / #Y...#n —— 实机客户端日志显示这些标记会被原样画出来，
# 所以昵称字符串里不能再拼任何颜色标记。
# 该字段是打包 RGB（0xRRGGBB），0 表示不指定、客户端回退成默认绿色。
NAME_COLOR_DEFAULT = 0
ENEMY_NAME_COLOR = 0                   # 待标定：0 是客户端默认色
PET_NAME_COLOR = 0
HERO_NAME_COLORS = (0, 0, 0, 0, 0)     # 0转/1转/2转/3转/4转，标定后填
# color 在 c_init_fighter 里是 byte，只能是颜色编号，不是打包 RGB。
# 第一关 5 只怪分别发 1~5，打一场就能标定「几号是黄色」。
NAME_COLOR_CALIBRATION = (1, 2, 3, 4, 5)

VISITOR_DAILY_HIGH = 10          # 每日高额奖励次数（百年后的来客）
RELIC_DAILY_HIGH = 20            # 视频任务日志/官网：每日 20 次高额奖励
RELIC_BOX_STARS = (10, 20, 30)   # 每周★门槛：各可领一次嘉奖礼盒
# 嘉奖礼盒三档的数量与视频逐格对照；编号用本机物品表里的真实 type。
RELIC_BOX_REWARDS = {
    10: {45161: 5, 6110: 5, 6128: 10, 6108: 5, 6109: 3},
    20: {45161: 8, 6110: 8, 6128: 15, 6108: 8, 6109: 5},
    30: {45161: 10, 6110: 10, 46546: 5, 6109: 10, 6035: 3},
}
# 掉落必须用「真实物品编号」（progression.DATA['items'] 里的 type），
# 不能直接抄任务池 2001~2014 —— 那是参考物编号，只有经过 reward_map
# 才能换成真实物品；直接当 type 用会在 stack_limit 里 KeyError 掉线。
QUEST_ITEM_POOL = [45161, 6110, 6111, 6112, 6113, 6109, 6106, 6107, 6108, 6128]
RARE_ITEM = 6035

# 真服对话：苍穹月（截图逐字，正文为空，七行全是可点选项）
VISITOR_LABELS = ['尽管交给我吧', '不知做些什么', '我想过去看一看',
                  '我想查询队员获得的高额奖励次数', '狮山美景（挂机）',
                  '兑换限定守护猫妖', '我还没准备好，稍后再来']
# 真服难度窗：简单 / 困难 / 挑战
VISITOR_DIFFICULTIES = [
    ('简单', '简单'),
    ('困难（达到封圣120级可挑战）', '困难'),
    ('挑战（达到封圣185级可挑战）', '挑战'),
]
# 真服罗炎对话正文（截图逐字）
RELIC_TEXT = ('传闻云鹏王的法宝阴阳瓶被孙悟空用救命毫毛钻破，狮驼岭上常见许多吸收了阴阳之气的神石，'
              '是铸造和培养绝世神器的宝物。众位少侠可组队结伴前往寻找，必定有所收获！'
              '【领取双倍时间后可以获得双倍经验奖励】（角色等级达到130级后击杀怪物有机会获得'
              '绝世神器合成、培养道具。）')
RELIC_LABELS = ['前往狮驼岭试炼', '领取嘉奖礼盒（需飞升140级）', '查看队员完成次数', '如何进行试炼']
# 真服难度窗：标签里带等级范围；选项后另拼「本周尚未击杀/本周已击杀」
RELIC_DIFFICULTIES = [
    ('简单难度[适合110-139级参与]', '简单', 110),
    ('普通难度[适合140-159级参与]', '普通', 140),
    ('困难难度[适合160级以上参与]', '困难', 160),
]
# 真服「如何进行试炼」说明（截图逐字，数字绿色高亮）
RELIC_HELP = (
    '●本玩法最低参与等级为转生#G110#n级，队伍人数需至少#G3#n人；#r'
    '●每天可获得#G20#n次高额奖励；#r'
    '●每场战斗分为简单难度（适合#G110-139#n级玩家）、普通难度（适合#G140-159#n级玩家）、'
    '困难难度（适合#G160#n级以上玩家）；#r'
    '●每周每场战斗首次击杀可获得一个#G★#n标记，累积达到#G10★、20★、30★#n时可分别领取一个'
    '嘉奖礼盒，领奖和击杀标记每周一#G0#n点清空。')

# 十场守卫的名称、造型、对话与战斗阵容。enemies 按画面从上到下的顺序排列，
# 与战斗 slot 1..N 一一对应；造型编号取本机怪物/角色目录里同名（或同外形）单位。
# 对话按视频截图逐字录入；未逐字出现的场次沿用同一套狮驼岭口吻。
# 本站阵容与造型按玩家提供的十关战斗截图逐关还原：enemies 顺序＝画面从上到下的站位，
# 造型编号取自本机 946 造型表（resource/infos.wdf 的 977 条「编号→名称」目录）：
#   巡山小妖→4353 巡山妖        小钻风→4587           开山爪牙→3202 开山怪
#   守山虎精/虎先锋/狂虎先锋→2037 虎先锋                断战将→4338 幽冥鬼将
#   天灵兽/大天灵兽→4558 英招（长翅膀的虎）             铁角妖→4008 青冥妖
#   酒未央→711   宏罗→204 宓罗   易水寒→111   珠沙华→304 曼珠沙华   画魂→313
#   小白龙→2089 天马   八戒→2074 猪八戒   孙悟空→2073   沙僧→2075 沙悟净
#   侍女→2446/2540   公主→4538 铁扇公主   牛魔王→4537   红孩儿→4866 境·红孩儿
#   青锋→4520 白泽   青狮王分身→4581 青狮王   狮先锋→4584 吞天青狮   白象王/白象王分身→4582
#   魔王分身→4539 蛟魔王   鲲之幻影→4504 鲲   黄袍怪→4005   嗜血妖→4345 三清道人
#   血妖→2112 金甲夜叉   踏鹿→3250 冥寒灵鹿   拦路虎→2090 白虎
RELIC_STAGES = [
    dict(name='巡山的小钻风', shape=4587, cell=(69, 139),
         brief='呔！愚蠢的人类，竟然敢乱闯我们狮驼岭，知不知道这里是谁的地？'
               '#r（提示：英雄们速度将此小妖击杀，以免向妖王报信息来大麻烦。）',
         enemies=[('巡山小妖', 4353), ('小钻风', 4587), ('小钻风', 4587),
                  ('小钻风', 4587), ('巡山小妖', 4353)]),
    dict(name='巡山的小疾风', shape=3202, cell=(71, 140),
         brief='偶遇的勇士们，你们也是来此狮驼岭试炼神器的吗？相逢不如偶遇，就让我们先来切磋一下吧。'
               '#r（提示：请各位英雄做好准备，虽然是切磋但是也要努力取胜！）',
         enemies=[('酒未央', 711), ('宏罗', 204),
                  ('易水寒', 111), ('珠沙华', 304), ('画魂', 313)]),
    dict(name='总钻风', shape=4587, cell=(73, 141),
         brief='呦呵，这不是刚才打伤我兄弟的人吗？正愁找不到你们，竟然能自己送上门来了，'
               '不收拾收拾你们还真不知道花儿为什么这样红！'
               '#r（提示：一并将这个总钻风收拾了吧，没准还可以掉落出一些宝贝。）',
         enemies=[('守山虎精', 2037), ('小钻风', 4587), ('小钻风', 4587),
                  ('开山爪牙', 3202), ('开山爪牙', 3202), ('小钻风', 4587),
                  ('守山虎精', 2037)]),
    dict(name='巡山的小旋风', shape=3202, cell=(75, 139),
         brief='站住站住站住！别动别动别动！说你呢说你呢说你呢！我们受狮王所托在此拦截，已经等你们很久了。'
               '#r（提示：这狮驼岭妖王果然厉害，居然还可以请援兵？不过这援兵我也是不放在眼里的。）',
         enemies=[('小白龙', 2089), ('八戒', 2074),
                  ('孙悟空', 2073), ('沙僧', 2075)]),
    dict(name='青狮王分身', shape=4581, cell=(77, 141),
         brief='我乃青狮王座下先锋，此处只是一缕分身。想取神石，先过我这关！'
               '#r（提示：分身虽弱，胜在不肯退让。）',
         enemies=[('侍女', 2446), ('公主', 4538), ('牛魔王', 4537),
                  ('红孩儿', 4866), ('侍女', 2540)]),
    dict(name='白象王分身', shape=4582, cell=(79, 139),
         brief='象王有令，狮驼岭一草一木皆不可让外人取走。'
               '#r（提示：白象王分身力大，切莫轻敌。）',
         enemies=[('铁角妖', 4008), ('天灵兽', 4558), ('天灵兽', 4558),
                  ('小钻风', 4587), ('断战将', 4338), ('小钻风', 4587),
                  ('铁角妖', 4008)]),
    dict(name='云鹏王幻灵', shape=4583, cell=(81, 141),
         brief='阴阳瓶已破，云鹏王的幻灵仍在岭上徘徊。'
               '#r（提示：击破幻灵，方能继续深入。）',
         enemies=[('小钻风', 4587), ('青锋', 4520), ('青狮王分身', 4581),
                  ('血妖', 2112), ('黄袍怪', 4005), ('狮先锋', 4584),
                  ('嗜血妖', 4345)]),
    dict(name='狮驼岭妖将', shape=4587, cell=(83, 139),
         brief='狮王帐下妖将齐出，就在此地候着诸位少侠。'
               '#r（提示：妖将成群，宜先稳住阵脚。）',
         enemies=[('铁角妖', 4008), ('白象王分身', 4582), ('狂虎先锋', 2037),
                  ('断战将', 4338), ('天灵兽', 4558), ('小钻风', 4587),
                  ('虎先锋', 2037), ('铁角妖', 4008)]),
    dict(name='白象王', shape=4582, cell=(84, 141),
         brief='这白象王为狮驼岭妖王之一，武力不凡，不过在此只有一个分身驻守，'
               '英雄们速速前去，一定有所收获。'
               '#r（温馨提示：第1-9场已取胜的战斗可重复击杀）',
         enemies=[('铁角妖', 4008), ('狂虎先锋', 2037), ('愤怒的青狮王分身', 4581),
                  ('魔王分身', 4539), ('鲲之幻影', 4504), ('小钻风', 4587),
                  ('铁角妖', 4008), ('虎先锋', 2037)]),
    dict(name='青狮王', shape=4581, cell=(85, 139),
         brief='这青狮王为狮驼岭万妖之首，武力超群，想必也一定收藏了很多灵石珍宝，'
               '不过在此只有一个分身驻守，英雄尚可前往一战，一定有所收获。'
               '#r（温馨提示：第1-9场已取胜的战斗可重复击杀）',
         enemies=[('大天灵兽', 4558), ('断战将', 4338), ('踏鹿', 3250),
                  ('小钻风', 4587), ('鲲之幻影', 4504), ('鲲之幻影', 4504),
                  ('小钻风', 4587), ('拦路虎', 2090)]),
]


def _menu(game, nid, text, choices):
    game.dialog_actions = [action for _, action in choices]
    return game.menu(text, [label for label, _ in choices], nid)


def _giver(game, nid):
    key = (game.character['map_id'], nid)
    if key == VISITOR_GIVER: return VISITOR
    if key == RELIC_GIVER: return RELIC
    return None


def is_mob(nid):
    return FIELD_MOB_BASE <= nid < FIELD_MOB_BASE + len(VISITOR_STAGES) * FIELD_MOB_STRIDE


def relic_npc_id(stage):
    """第 stage（1~10）场守卫的场景编号。"""
    return RELIC_NPC_BASE + (max(1, min(int(stage), RELIC_STAGE_COUNT)) - 1) * RELIC_NPC_STRIDE


def is_relic_npc(nid):
    return (isinstance(nid, int) and RELIC_NPC_BASE <= nid <
            RELIC_NPC_BASE + RELIC_STAGE_COUNT * RELIC_NPC_STRIDE)


def stage_of_relic_npc(nid):
    if not is_relic_npc(nid):
        return None
    return (int(nid) - RELIC_NPC_BASE) // RELIC_NPC_STRIDE + 1


def _relic_run(game):
    return (_progress(game).get('runs') or {}).get('relic')


RELIC_TASK_BASE = 970000  # 任务日志条目：970001~970010 对应十场试炼


def append_task_records(progression, snapshot, trace, listing):
    """把进行中的神器试炼写进任务日志的「已接任务」列表。"""
    with progression.transaction(write=False) as db:
        value = state(db, progression.cid, SYSTEM, DEFAULTS)
    run = (value.get('runs') or {}).get('relic') or {}
    if not run or run.get('completed'):
        return
    stage = max(1, min(int(run.get('stage', 1)), RELIC_STAGE_COUNT))
    data = RELIC_STAGES[stage - 1]
    cell = data['cell']
    qid = RELIC_TASK_BASE + stage
    title = '神器试炼·第' + str(stage) + '场'
    text = ('前往#R狮驼岭（' + str(cell[0]) + '，' + str(cell[1]) + '）#n找到#R'
            + data['name'] + '#n并取胜。')
    description = ('队伍至少#G3#n人，角色达到#G1转110#n级；每日#G20#n次高额奖励。'
                   '每场可选简单/普通/困难难度；每周每场首杀获得#G★#n，'
                   '#G10#n、#G20#n、#G30#n★可回长安罗炎处领取嘉奖礼盒。')
    trace.append(dict(id=qid, title=title, txt=text, scene=RELIC['scene'],
                      x=cell[0], y=cell[1], tracetime=0))
    listing['其他'][qid] = dict(n=title, t=text, d=description, tr=1,
                                scene_id=RELIC['scene'], x=cell[0], y=cell[1],
                                npc_id=relic_npc_id(stage), auto_path=0)


def _relic_spawn(game):
    """当前场次守卫：只在狮驼岭且任务仍在进行时出现，位置随场次推进。"""
    if game.character['map_id'] != RELIC['scene']:
        return None
    run = _relic_run(game)
    if not run:
        return None
    stage = max(1, min(int(run.get('stage', 1)), RELIC_STAGE_COUNT))
    data = RELIC_STAGES[stage - 1]
    return dict(id=relic_npc_id(stage), name=data['name'], title=RELIC['name'],
                type=data['shape'], x=data['cell'][0], y=data['cell'][1])


@lru_cache(maxsize=8)
def _stage_cells(index):
    """本段任务点周围可达的格子（用于刷怪落点）。"""
    from native946_map import load_map
    from native946_npc_quests import encounter_cells
    stage = VISITOR_STAGES[index]
    anchor = load_map(stage['scene']).nearest_walkable(*stage['cell'])
    return encounter_cells(stage['scene'], anchor)


def _spawn(index, seed):
    """按段数确定性刷出一批妖兵：分布在任务点附近，彼此至少隔 3 格。"""
    stage = VISITOR_STAGES[index]
    cells = list(_stage_cells(index))
    rng = Random('%s:%s' % (seed, stage['scene']))
    rng.shuffle(cells)
    picked = []
    for cell in cells:
        if all(max(abs(cell[0] - x), abs(cell[1] - y)) >= MOB_MIN_GAP for x, y in picked):
            picked.append(cell)
        if len(picked) >= VISITOR_MOBS:
            break
    while len(picked) < VISITOR_MOBS:
        picked.append(cells[len(picked) % len(cells)])
    mobs = []
    for position, (x, y) in enumerate(picked):
        name, shape = stage['enemies'][position % len(stage['enemies'])]
        mobs.append(dict(id=FIELD_MOB_BASE + index * FIELD_MOB_STRIDE + position,
                         x=x, y=y, name=name, shape=shape))
    return mobs


def _visitor_run(game):
    return (_progress(game).get('runs') or {}).get('visitor')


def _mobs(game):
    """返回 (段号, 本场景里还没被打掉的妖兵)。不在本段场景时返回空列表。"""
    if game.character['map_id'] not in {scene for scene,_ in VISITOR_TARGETS}:
        return 0,[]
    run = _visitor_run(game) or {}
    if not run:
        return 0, []
    index = int(run.get('stage', 0))
    if index >= len(VISITOR_STAGES):
        return index, []
    if VISITOR_STAGES[index]['scene'] != game.character['map_id']:
        return index, []
    dead = {int(n) for n in (run.get('dead') or [])}
    return index, [m for m in _spawn(index, run.get('id',game.progression.cid))
                   if m['id'] not in dead]


class FieldTrials:
    """副本内任务怪的场景包：刷出、移动视野内补发、清掉后删除。"""

    def __init__(self, game):
        self.g = game

    def scene_packets(self, force=False):
        game = self.g
        previous = set() if force else set(getattr(game, '_field_mob_visible', ()))
        _, rows = _mobs(game)
        relic = _relic_spawn(game)
        if relic is not None:
            rows = [*rows, dict(relic, shape=relic['type'])]
        current = {mob['id'] for mob in rows}
        replies = [numbers(1604, nid) for nid in sorted(previous - current)]
        for mob in rows:
            if force or mob['id'] not in previous:
                replies.append(packet(1589, ['oci_npc'], [dict(
                    id=mob['id'], name=mob['name'], title=mob.get('title', '百年后的来客'),
                    type=mob['shape'],
                    class_type=1, x=mob['x'] * 20, y=mob['y'] * 20, dir=4, layer=1,
                    member_click=1)]))
        game._field_mob_visible = current
        return tuple(replies)

    def tick(self):
        now = monotonic()
        if now < getattr(self.g, '_field_mob_poll_at', 0):
            return ()
        self.g._field_mob_poll_at = now + 5
        return self.scene_packets()


def mob_look(game, nid):
    """点场景里的任务怪：近距离才可出手。"""
    index, rows = _mobs(game)
    mob = next((m for m in rows if m['id'] == nid), None)
    if mob is None:
        raise ValueError('这名妖兵已经离开了。')
    c = game.character
    if max(abs(mob['x'] - c['x']), abs(mob['y'] - c['y'])) > 12:
        return game.menu('请走近一些再出手。', npc_id=nid)
    stage = VISITOR_STAGES[index]
    game.dialog_actions = [dict(kind='field_trial', op='mob_fight', mob=nid),
                           dict(kind='field_trial', op='close')]
    return game.menu(mob['name'] + '在' + stage['scene_name'] + '一带巡守，挡住去路。',
                     ['出手', '离开'], nid)


def relic_look(game, nid):
    """点当前场次的动态守卫：显示真服台词、难度与本周首杀状态。"""
    spawn = _relic_spawn(game)
    if spawn is None or spawn['id'] != nid:
        raise ValueError('这名守卫已经离开了。')
    c = game.character
    if max(abs(spawn['x'] - c['x']), abs(spawn['y'] - c['y'])) > 12:
        return game.menu('请走近一些再交谈。', npc_id=nid)
    run = _relic_run(game) or {}
    stage = max(1, min(int(run.get('stage', 1)), RELIC_STAGE_COUNT))
    value = _progress(game)
    kills = value.get('relic_week_kills') or {}
    snapshot = game.progression.snapshot()
    advanced = snapshot['rebirth'] or snapshot['ascension'] or snapshot['sanctification']
    choices = []
    for label, difficulty, min_level in RELIC_DIFFICULTIES:
        status = '本周已击杀' if '%d:%s' % (stage, difficulty) in kills else '本周尚未击杀'
        text = label + '（' + status + '）'
        if snapshot['level'] < min_level or not advanced:
            text = '#R' + text + '#n'
        choices.append((text, dict(kind='field_trial', op='relic_fight', difficulty=difficulty)))
    if stage > 1:
        choices.append(('重温已胜场次', dict(kind='field_trial', op='relic_replay')))
    choices.append(('离开', dict(kind='field_trial', op='close')))
    return _menu(game, nid, RELIC_STAGES[stage - 1]['brief'], choices)


def _progress(game):
    with game.progression.transaction(write=False) as db:
        return _fresh(state(db, game.progression.cid, SYSTEM, DEFAULTS))


def _team_counts(game, trial):
    cid=game.progression.cid
    key=trial['key']
    daily=VISITOR_DAILY_HIGH if trial is VISITOR else RELIC_DAILY_HIGH
    with game.progression.transaction(write=False) as db:
        team=game.party_service.team(cid,db)
        members=team['members'] if team and team['leader_id']==cid else [game.character]
        lines=[]
        for member in members:
            value=_fresh(state(db,member['id'],SYSTEM,DEFAULTS))
            name=member['name'].replace('#','＃')
            left=value[key+'_high']
            line=f'{name}  今日已获#G{daily-left}#n次高额奖励，剩余#G{left}#n次。'
            if trial is RELIC:
                line+=f'累计完成#G{value["relic_rewards"]}#n次，本周#G{value["relic_stars"]}#n★。'
            lines.append(line)
    return '#r'.join(lines)


def _week():
    now = datetime.now(timezone(timedelta(hours=8)))
    year, week, _ = now.isocalendar()
    return '%d-W%02d' % (year, week)


def _fresh(value):
    """每日高额次数与每周★标记的滚动重置（调用方决定是否落盘）。"""
    today = day()
    if value.get('high_day') != today:
        value['high_day'] = today
        value['visitor_high'] = VISITOR_DAILY_HIGH
        value['relic_high'] = RELIC_DAILY_HIGH
    stamp = _week()
    if value.get('relic_week') != stamp:
        value['relic_week'] = stamp
        value['relic_stars'] = 0
        value['relic_claimed'] = []
        value['relic_week_kills'] = {}
    return value


def _games(game,trial,difficulty):
    pairs=VISITOR_DIFFICULTIES if trial is VISITOR else RELIC_DIFFICULTIES
    if difficulty not in {pair[1] for pair in pairs}:
        raise ValueError('无法选择该难度。')
    team=game.party_service.team(game.progression.cid)
    games=game.party_service.participants(game)
    if not team or team['leader_id']!=game.progression.cid or len(games)<3:
        raise ValueError('需要至少3人到齐，由队长发起。')
    active={row['character_id'] for row in team['members'] if not row['away']
            and game.party_service.online(row['character_id']) is not None}
    if active!={g.progression.cid for g in games}:
        raise ValueError('请等参战队友到齐。')
    for g in games:
        player=g.progression.snapshot()
        if trial is RELIC:
            level={'简单':110,'普通':140,'困难':160}[difficulty]
            advance=player['rebirth'] or player['ascension'] or player['sanctification']
        else:
            level={'简单':110,'困难':120,'挑战':185}[difficulty]
            advance=difficulty=='简单' or player['sanctification']
        if player['level']<level or not advance:
            raise ValueError(g.character['name']+'尚未达到该难度的参与条件。')
    return games

def _require_run(games,trial,run,*,mob=None):
    for g in games:
        member=_progress(g)['runs'].get(trial['key'],{})
        if not run.get('id') or member.get('id')!=run['id'] or member['stage']!=run['stage']:
            raise ValueError('队员任务不同步，请回发布使处重新领取。')
        if trial is VISITOR:
            dead=member.get('dead',[])
            if (mob is None and len(dead)<VISITOR_MOBS) or (mob is not None and mob['id'] in dead):
                raise ValueError('队员的巡守妖兵进度不同步。')

def _save_run(game, trial, difficulty):
    games=_games(game,trial,difficulty)
    run_id=token_hex(16)
    with game.progression.transaction() as db:
        for member in games:
            cid=member.progression.cid
            value = _fresh(state(db, cid, SYSTEM, DEFAULTS))
            stage = 1 if trial is RELIC else 0
            npc = relic_npc_id(1) if trial is RELIC else trial['target'][1]
            value['runs'][trial['key']] = dict(id=run_id,difficulty=difficulty, scene=trial['scene'],
                                               npc=npc, x=trial['target_cell'][0],
                                               y=trial['target_cell'][1], name=trial['target_name'],
                                               stage=stage, dead=[], day=day())
            save(db, cid, SYSTEM, value)


def _transfer(game, trial, difficulty):
    from native946_map import load_map
    x, y = load_map(trial['scene']).nearest_walkable(*trial['arrival'])
    reply = game.change_scene(dict(id=-trial['scene'], to=trial['scene'], arrival=(x, y)),
                              ('field_trial', trial['scene']))
    notice = text_notice(
        '#G' + trial['name'] + '#n（' + difficulty + '）已开始。前往#R' + trial['scene_name']
        + '#n（' + str(trial['target_cell'][0]) + '，' + str(trial['target_cell'][1])
        + '）寻找#R' + trial['target_name'] + '#n。')
    return (*reply, *game.progression.task_packets(), notice)


def _stage_transfer(game, stage, request):
    from native946_map import load_map
    x, y = load_map(stage['scene']).nearest_walkable(*stage['arrival'])
    return game.change_scene(dict(id=-stage['scene'], to=stage['scene'], arrival=(x, y)),
                             ('field_trial', request))


def menu(game, npc):
    """命中两个发布使或副本内任务点 NPC 时返回真服对话，否则 None 交给原逻辑。"""
    key = (npc['scene_id'], npc['npc_id'])
    nid = npc['npc_id']
    if key not in (VISITOR_GIVER, RELIC_GIVER, *VISITOR_TARGETS):
        return None
    if key == VISITOR_GIVER:
        actions = [dict(kind='field_trial', op='visitor_accept'),
                   dict(kind='field_trial', op='visitor_rules'),
                   dict(kind='field_trial', op='visitor_look'),
                   dict(kind='field_trial', op='visitor_count'),
                   dict(kind='field_trial', op='visitor_idle'),
                   dict(kind='field_trial', op='visitor_cat'),
                   dict(kind='field_trial', op='close')]
        game.dialog_actions = actions
        return game.menu('', VISITOR_LABELS, nid)
    if key == RELIC_GIVER:
        actions = [dict(kind='field_trial', op='relic_accept'),
                   dict(kind='field_trial', op='relic_box'),
                   dict(kind='field_trial', op='relic_count'),
                   dict(kind='field_trial', op='relic_help')]
        game.dialog_actions = actions
        return game.menu(RELIC_TEXT, RELIC_LABELS, nid)
    if key in VISITOR_TARGETS:
        return _target_menu(game, key, nid)
    return None


def _target_menu(game, key, nid):
    close = ('离开', dict(kind='field_trial', op='close'))
    back = ('返回长安', dict(kind='field_trial', op='back'))
    runs = _progress(game).get('runs') or {}
    if key in VISITOR_TARGETS:
        index = VISITOR_TARGETS[key]
        run = runs.get('visitor')
        if not run:
            return _menu(game, nid, '你还没有接下百年后的来客。请先回长安找苍穹月。',
                         [close, back])
        stage = int(run.get('stage', 0))
        if stage >= len(VISITOR_STAGES):
            return _menu(game, nid, '这一趟百年因果已经了结。可以回长安复命，或再走一遍。',
                         [back, ('再走一趟', dict(kind='field_trial', op='restart',
                                                  difficulty=run.get('difficulty') or '简单'))])
        if stage > index:
            return _menu(game, nid, '这一段的差事已经了结了，去下一处找苍穹月吧。',
                         [back, close])
        if stage < index:
            return _menu(game, nid, '还没轮到这里。先去' + VISITOR_STAGES[stage]['scene_name']
                         + '找苍穹月。', [back, close])
        data = VISITOR_STAGES[index]
        dead = {int(n) for n in (run.get('dead') or [])}
        left = max(0, VISITOR_MOBS - len(dead))
        if left:
            text = ('（' + run['difficulty'] + '难度）' + data['brief']
                    + '#r此地尚有#G' + str(left) + '#n名妖兵未清，先清掉他们再来。')
            return _menu(game, nid, text,
                         [('查看妖兵方位', dict(kind='field_trial', op='mob_trace')), back])
        text = '（' + run['difficulty'] + '难度）' + data['brief']
        return _menu(game, nid, text,
                     [('迎战', dict(kind='field_trial', op='fight')), back])


def _difficulty_menu(game, trial, nid):
    text = '请选择任务难度，高难度任务将获得高额奖励'
    pairs = VISITOR_DIFFICULTIES if trial is VISITOR else RELIC_DIFFICULTIES
    return _menu(game, nid, text,
                 [(pair[0], dict(kind='field_trial', op='pick', trial=trial['key'],
                                 difficulty=pair[1])) for pair in pairs])


def execute(game, nid, action):
    trial = _giver(game, nid)
    op = action['op']
    if op == 'close':
        return game.close_npc_dialogue()
    if game.battle:raise ValueError('请先结束当前战斗。')
    if op == 'back':
        # 骊山没有地面传送门，任务点对话里保留一条回长安的退路，避免被困。
        from native946_map import load_map
        x, y = load_map(2001).nearest_walkable(573, 67)
        return game.change_scene(dict(id=-2001, to=2001, arrival=(x, y)), ('field_trial', 'back'))
    if op == 'mob_fight':
        return _start_mob_fight(game, nid)
    if op == 'mob_trace':
        index, rows = _mobs(game)
        if not rows:
            raise ValueError('此地的妖兵已经清完了。')
        c = game.character
        mob = min(rows, key=lambda m: abs(m['x'] - c['x']) + abs(m['y'] - c['y']))
        from native946_navigation import npc_auto_trace
        game.dialog_open = False
        game.dialog_actions = []
        return (packet(1183, ['string'], ['dlg_npc_chat']),
                npc_auto_trace(c['map_id'], mob['x'], mob['y'], mob['id'], mob['name']))
    if op in ('visitor_accept', 'relic_accept'):
        if trial is None: raise ValueError('请与活动发布使对话。')
        return _difficulty_menu(game, trial, nid)
    if op == 'pick':
        target = TRIALS.get(action.get('trial') or '')
        if target is None or target is not trial: raise ValueError('活动不存在。')
        _save_run(game, target, action.get('difficulty') or '简单')
        return _transfer(game, target, action.get('difficulty') or '简单')
    if op == 'relic_fight':
        if not is_relic_npc(nid):
            raise ValueError('请与试炼守卫对话。')
        return _start_relic_battle(game, nid, action.get('difficulty') or '简单',
                                   stage=action.get('stage'), replay=bool(action.get('stage')))
    if op == 'relic_replay':
        run = _relic_run(game) or {}
        current = max(1, min(int(run.get('stage', 1)), RELIC_STAGE_COUNT))
        if current <= 1:
            raise ValueError('还没有可以重温的场次。')
        stages = [(f'第{n}场', dict(kind='field_trial', op='relic_replay_pick', stage=n))
                  for n in range(1, min(current - 1, RELIC_STAGE_COUNT - 1) + 1)]
        return _menu(game, nid, '请选择要重温的已胜场次（不影响当前进度）。',
                     [*stages, ('返回', dict(kind='field_trial', op='close'))])
    if op == 'relic_replay_pick':
        replay_stage = int(action.get('stage') or 0)
        run = _relic_run(game) or {}
        if not 1 <= replay_stage < int(run.get('stage', 1)):
            raise ValueError('该场次尚未取胜。')
        return _menu(game, nid, '请选择重温难度：',
                     [(label, dict(kind='field_trial', op='relic_fight',
                                   difficulty=difficulty, stage=replay_stage))
                      for label, difficulty, _ in RELIC_DIFFICULTIES] +
                     [('返回', dict(kind='field_trial', op='close'))])
    if op == 'restart':
        difficulty = action.get('difficulty') or '简单'
        _save_run(game, VISITOR, difficulty)
        return _transfer(game, VISITOR, difficulty)
    if op == 'visitor_rules':
        if trial is not VISITOR: raise ValueError('请在苍穹月处查询。')
        text = ('百年前的大唐遭逢大难，我与同伴自百年之后逆行而来。'
                '少侠若肯相助，可从简单、困难、挑战三档中择一而行。'
                '#r简单档门槛#G110#n级；困难需#G封圣120#n级，挑战需#G封圣185#n级。'
                '#r每日高额奖励次数有限，难度越高奖励越丰厚。')
        return _menu(game, nid, text, [('我明白了', dict(kind='field_trial', op='visitor_accept')),
                                       ('离开', dict(kind='field_trial', op='close'))])
    if op == 'visitor_look':
        if trial is not VISITOR: raise ValueError('请在苍穹月处查询。')
        from native946_world import world

        c=game.character
        scene=c['map_id']
        route=world().npc_route(scene,nid,1,(c['x'],c['y']),c)
        return game.change_scene(route,(scene,nid,1,'npc'))
    if op == 'visitor_count':
        if trial is not VISITOR: raise ValueError('请在苍穹月处查询。')
        text = _team_counts(game,VISITOR)
        return _menu(game, nid, text, [('返回', dict(kind='field_trial', op='visitor_accept')),
                                       ('离开', dict(kind='field_trial', op='close'))])
    if op == 'visitor_idle':
        return _menu(game, nid, '狮山美景暂未开放。',
                     [('离开', dict(kind='field_trial', op='close'))])
    if op == 'visitor_cat':
        return _menu(game, nid, '限定守护猫妖的兑换暂未开放。',
                     [('离开', dict(kind='field_trial', op='close'))])
    if op == 'relic_help':
        return _menu(game, nid, RELIC_HELP, [('返回', dict(kind='field_trial', op='relic_accept')),
                                             ('离开', dict(kind='field_trial', op='close'))])
    if op == 'relic_box':
        from native946_temp_inventory import award
        cid = game.progression.cid
        snapshot=game.progression.snapshot()
        if snapshot['level']<140 or not (snapshot['ascension'] or snapshot['sanctification']):
            raise ValueError('达到飞升140级才可领取嘉奖礼盒。')
        with game.progression.transaction() as db:
            value = _fresh(state(db, cid, SYSTEM, DEFAULTS))
            stars = int(value.get('relic_stars', 0) or 0)
            claimed = [int(n) for n in (value.get('relic_claimed') or [])]
            ready = [n for n in RELIC_BOX_STARS if stars >= n and n not in claimed]
            if ready:
                tier = ready[0]
                claimed.append(tier)
                value['relic_claimed'] = claimed
                save(db, cid, SYSTEM, value)
                loot = RELIC_BOX_REWARDS[tier]
                award(db, game.progression, f'relic-box:{cid}:{value["relic_week"]}:{tier}', loot)
                from native946_progression import DATA as PROGRESSION_DATA
                goods = '、'.join(
                    PROGRESSION_DATA['items'].get(str(kind), {}).get('name', str(kind))
                    + ' ×#G' + str(amount) + '#n' for kind, amount in loot.items())
                text = ('你领取了#G' + str(tier) + '★#n嘉奖礼盒，获得' + goods
                        + '。#r本周击杀标记：#G' + str(stars) + '#n★。')
                game.progression._cached_snapshot=None
                return game.defer_packets(lambda:(*game.progression.item_packets(),
                    _menu(game, nid, text, [('返回', dict(kind='field_trial', op='relic_accept')),
                                            ('离开', dict(kind='field_trial', op='close'))])))
            text = ('嘉奖礼盒需飞升#G140#n级，并在每周击杀标记累积到#G10★、20★、30★#n时领取。'
                    '#r本周击杀标记：#G' + str(stars) + '#n★。')
            if all(n in claimed for n in RELIC_BOX_STARS):
                text += '#r本周三档嘉奖礼盒都已领取，下周一#G0#n点重置。'
            else:
                need = next(n for n in RELIC_BOX_STARS if n not in claimed)
                text += '#r还差#G' + str(max(0, need - stars)) + '#n★可领取下一档嘉奖礼盒。'
        return _menu(game, nid, text, [('返回', dict(kind='field_trial', op='relic_accept')),
                                       ('离开', dict(kind='field_trial', op='close'))])
    if op == 'relic_count':
        if trial is not RELIC: raise ValueError('请在罗炎处查询。')
        text = _team_counts(game,RELIC)
        return _menu(game, nid, text, [('返回', dict(kind='field_trial', op='relic_accept')),
                                       ('离开', dict(kind='field_trial', op='close'))])
    if op == 'fight':
        return _start_fight(game, nid)
    raise ValueError('这个选项暂时不可用。')


def _start_fight(game, nid):
    key = (game.character['map_id'], nid)
    runs = _progress(game).get('runs') or {}
    if key in VISITOR_TARGETS:
        index = VISITOR_TARGETS[key]
        run = runs.get('visitor')
        if not run:
            raise ValueError('请先回长安找苍穹月接取百年后的来客。')
        if int(run.get('stage', 0)) != index:
            raise ValueError('这一段已经打过了，请去找下一处的苍穹月。')
        trial, stage, difficulty = VISITOR, index, run.get('difficulty') or '简单'
    else:
        raise ValueError('这里没有可以迎战的目标。')
    from native946_npc_quests import enter_quest_battle
    games=_games(game,trial,difficulty)
    _require_run(games,trial,run)
    return enter_quest_battle(game, games,
                              lambda: FieldTrialBattle(game, games, trial, difficulty, stage))


def _start_relic_battle(game, nid, difficulty, *, stage=None, replay=False):
    """在当前场次守卫处选择难度开打；重温场次不会回退十场进度。"""
    current = stage_of_relic_npc(nid)
    spawn = _relic_spawn(game)
    if current is None or spawn is None or spawn['id'] != nid:
        raise ValueError('这名守卫已经离开了。')
    run = _relic_run(game)
    if not run:
        raise ValueError('请先回长安找罗炎接取神器试炼。')
    stage = int(stage or current)
    if not 1 <= stage <= RELIC_STAGE_COUNT:
        raise ValueError('该场次不存在。')
    progress = int(run.get('stage', 1))
    if stage > progress:
        raise ValueError('请挑战当前场次的守卫。')
    if stage == progress and replay:
        raise ValueError('当前场次可直接挑战，无需重温。')
    from native946_npc_quests import enter_quest_battle
    games = _games(game, RELIC, difficulty)
    _require_run(games, RELIC, run)
    return enter_quest_battle(
        game, games,
        lambda: FieldTrialBattle(game, games, RELIC, difficulty, stage - 1, replay=replay))


def _start_mob_fight(game, nid):
    """与场景里的任务怪开战：小怪战不推进段数，也不消耗高额次数。"""
    index, rows = _mobs(game)
    mob = next((m for m in rows if m['id'] == nid), None)
    if mob is None:
        raise ValueError('这名妖兵已经离开了。')
    c=game.character
    if max(abs(mob['x']-c['x']),abs(mob['y']-c['y']))>12:
        raise ValueError('请走近一些再出手。')
    run = _visitor_run(game) or {}
    difficulty = run.get('difficulty') or '简单'
    games=_games(game,VISITOR,difficulty)
    _require_run(games,VISITOR,run,mob=mob)
    from native946_npc_quests import enter_quest_battle
    return enter_quest_battle(
        game, games,
        lambda: FieldTrialBattle(game, games, VISITOR, difficulty, index, mob=mob))


# ------------------------------------------------------------------ 战斗与结算

def battle_reward(trial, difficulty, level, *, high, rng):
    """单场活动战斗的结算值：经验/现金/守护经验/道具，高额次数翻倍经验。"""
    power = DIFFICULTY_POWER.get(difficulty, 1.0)
    experience = int(level * level * 3 * power)
    if high:
        experience *= 2
    gold = int(level * (3 + 2 * power))
    drops = {}
    chance = {'简单': 50, '普通': 70, '困难': 85, '挑战': 100}.get(difficulty, 60)
    if rng.randint(1, 100) <= chance:
        amount = 1 if difficulty in ('简单', '普通') else rng.randint(1, 2)
        drops[rng.choice(QUEST_ITEM_POOL)] = amount
    rare = {'困难': 4, '挑战': 8}.get(difficulty, 0)
    if rare and rng.randint(1, 100) <= rare:
        drops[RARE_ITEM] = drops.get(RARE_ITEM, 0) + 1
    mount_experience = experience // 2 if trial is RELIC else 0
    relic_skill_experience = experience // 4 if trial is RELIC else 0
    return dict(victory=True, experience=experience, gold=gold,
                guardian_experience=experience // 2, mount_experience=mount_experience,
                relic_skill_experience=relic_skill_experience, drops=drops, high=bool(high))


def reward_text(value):
    lines = ['您获得#G' + str(value.get('experience', 0)) + '#n经验']
    if value.get('guardian_experience'):
        lines.append('守护获得#G' + str(value['guardian_experience']) + '#n经验')
    if value.get('mount_experience'):
        lines.append('坐骑获得#G' + str(value['mount_experience']) + '#n经验')
    if value.get('relic_skill_experience'):
        lines.append('神器技能获得#G' + str(value['relic_skill_experience']) + '#n经验')
    if value.get('gold'):
        lines.append('您获得#G' + str(value['gold']) + '#n两现金')
    if value.get('first'):
        lines.append('本周首次击杀此战斗，恭喜获得领奖#G★#n，本周已拥有#G'
                     + str(value.get('stars', 0)) + '#n★；累积到#G10★、20★、30★#n时可在罗炎处领取嘉奖礼盒。')
    delivery = value.get('loot_delivery') or {}
    if delivery.get('bag'):
        lines.append('物品已放入道具栏。')
    if delivery.get('temporary'):
        lines.append('道具栏已满，物品已放入摘星袋。')
    if delivery.get('waiting'):
        lines.append('摘星袋已满，剩余奖励已保留。')
    if not value.get('high') and not value.get('mob'):
        lines.append('#r今日高额奖励次数已用完，本次为普通奖励。')
    return '#r'.join(lines)


class FieldTrialBattle(WildBattle):
    """百年后的来客 / 神器试炼 的活动战斗：固定阵容，胜利后在同一事务内写进度。"""

    def __init__(self, leader, games, trial, difficulty, stage=0, mob=None, replay=False):
        self.trial = trial
        self.mob = mob
        self.replay = bool(replay)
        self.difficulty = difficulty if difficulty in DIFFICULTY_POWER else '简单'
        limit = (RELIC_STAGE_COUNT if trial is RELIC else len(VISITOR_STAGES)) - 1
        self.stage = max(0, min(int(stage or 0), limit))
        level = max(1, max(g.progression.snapshot()['level'] for g in games))
        power = DIFFICULTY_POWER[self.difficulty]
        enemy_level = max(10, level + DIFFICULTY_LEVEL.get(self.difficulty, 0))
        if trial is RELIC:
            pool = RELIC_STAGES[self.stage]['enemies']
        else:
            pool = VISITOR_STAGES[self.stage]['enemies']
        if mob:
            count = MOB_COUNT.get(self.difficulty, 3)
        elif trial is RELIC:
            count = len(pool)          # 每场阵容照截图，怪物数不随难度增删
        else:
            count = DIFFICULTY_COUNT.get(self.difficulty, 3)
        # 场景里的巡逻妖兵比本图的头目弱一档，清怪不该比决战还难。
        scale = 0.75 if mob else 1.0
        stars = '★' * RELIC_STARS.get(self.difficulty, 1)
        templates = []
        for index in range(count):
            name, shape = pool[index]
            # 难度越高血/攻/防越高；防按等级与难度一起放大。
            hp = int((60 + enemy_level * 30) * power * scale)
            if trial is RELIC and not mob and self.stage == 0 and index < len(NAME_COLOR_CALIBRATION):
                color = NAME_COLOR_CALIBRATION[index]
            else:
                color = ENEMY_NAME_COLOR
            templates.append(dict(
                type=shape, name=name + (stars if trial is RELIC and not mob else ''),
                guardian_type=0, name_color=color,
                combat_stats=dict(hpmax=hp, mpmax=120 + enemy_level * 2,
                                  attack=int((2 + enemy_level * 2) * power * scale),
                                  initiative=int((1 + enemy_level * 2) * power),
                                  defense=max(0, int(enemy_level * power // 6)))))
        label = mob['name'] if mob else (RELIC_STAGES[self.stage]['name']
                                         if trial is RELIC else '')
        zone = dict(scene_name=trial['name'] + ('·' + label if label else ''),
                    levels=[enemy_level, enemy_level],
                    enemies=templates, fixed_roster=True,
                    entry_notice=trial['name'] + '（' + self.difficulty + '）战斗开始。')
        super().__init__(leader, games, zone)

    def display_name(self, fighter):
        """战斗单位昵称原样发送；颜色只能走 c_init_fighter 的 color 字段。"""
        return fighter['name']

    def name_color(self, fighter):
        """名牌颜色编号：怪物/守护取配置，人物/队友按转生实时取编号。"""
        if fighter['kind'] == 'enemy':
            return fighter.get('name_color', ENEMY_NAME_COLOR)
        if fighter['kind'] == 'pet':
            return PET_NAME_COLOR
        game = self.games.get(fighter.get('owner'))
        rebirth = 0
        if game is not None:
            try:rebirth = int(game.progression.snapshot().get('rebirth', 0) or 0)
            except (TypeError, ValueError):rebirth = 0
        return HERO_NAME_COLORS[min(max(rebirth, 0), len(HERO_NAME_COLORS) - 1)]

    def enemy_action(self, runtime, actor, targets):
        """神器试炼怪物出手：45% 随机全系法术/特技，其余物理（其中 35% 特技）。"""
        if self.trial is not RELIC or not targets or actor['hp'] <= 0 or actor.get('removed'):
            return False
        target = targets[runtime.rng.randrange(len(targets))]
        roll = runtime.rng.randrange(100)
        if roll < RELIC_SPELL_PERCENT:
            from native946_npc_quests import SANJIE_SPELL_SKILLS
            spell = RELIC_SPELLS[runtime.rng.randrange(len(RELIC_SPELLS))]
            sid = SANJIE_SPELL_SKILLS.get(spell)
            if sid:
                before = len(runtime.out)
                runtime.cast(actor, sid, target['id'])
                if len(runtime.out) > before:
                    return True
        elif runtime.rng.randrange(100) < RELIC_PHYSICAL_SKILL_PERCENT:
            from native946_npc_quests import SANJIE_SPELL_SKILLS
            skill = RELIC_PHYSICAL_SKILLS[runtime.rng.randrange(len(RELIC_PHYSICAL_SKILLS))]
            sid = SANJIE_SPELL_SKILLS.get(skill)
            if sid:
                before = len(runtime.out)
                runtime.cast(actor, sid, target['id'])
                if len(runtime.out) > before:
                    return True
        before = len(runtime.out)
        runtime.attack(actor, target)
        return len(runtime.out) > before

    def settle(self, db, victory):
        if self.state['settled']:
            return
        from native946_temp_inventory import award
        from native946_double_time import experience_rates

        now=int(time())
        for cid, g in self.games.items():
            if not db.execute('INSERT OR IGNORE INTO native_role_system_events VALUES(?,?,?,?)',
                              (cid,SYSTEM,self.id,now)).rowcount:
                continue
            value = _fresh(state(db, cid, SYSTEM, DEFAULTS))
            high = False
            if victory and not self.mob:
                key = 'visitor_high' if self.trial['key'] == 'visitor' else 'relic_high'
                left = int(value.get(key, 0) or 0)
                if left > 0:
                    value[key] = left - 1
                    high = True
            rng = Random('%s:%s:%s' % (self.id, cid, self.difficulty))
            reward = (battle_reward(self.trial, self.difficulty,
                                    g.progression.snapshot()['level'], high=high, rng=rng)
                      if victory else dict(victory=False, experience=0, gold=0,
                                           guardian_experience=0, drops={}, high=False))
            if victory and self.mob:
                # 巡逻怪只给基础收益（不占高额次数），免得刷小怪把高额次数刷空。
                reward['experience'] = max(1, reward['experience'] // 3)
                reward['guardian_experience'] = max(1, reward['experience'] // 2)
                reward['gold'] = max(1, reward['gold'] // 2)
                reward['mob'] = True
            pet_experience=reward['guardian_experience']
            neidan_rate=1
            if victory and self.trial is RELIC:
                hero_rate, guardian_rate, neidan_rate=experience_rates(db,cid,now)
                reward['experience']=reward['experience']*hero_rate//100
                reward['guardian_experience']=pet_experience*guardian_rate
                reward['mount_experience']=reward.get('mount_experience',0)*hero_rate//100
                reward['relic_skill_experience']=reward.get('relic_skill_experience',0)*hero_rate//100
            run = value['runs'].get(self.trial['key'])
            if victory and run:
                if self.mob:
                    dead = [int(n) for n in (run.get('dead') or [])]
                    if self.mob['id'] not in dead:
                        dead.append(self.mob['id'])
                    run['dead'] = dead
                elif self.trial['key'] == 'visitor':
                    run['stage'] = int(run.get('stage', 0)) + 1
                    run['dead'] = []
                    if run['stage'] >= len(VISITOR_STAGES):
                        value['visitor_rewards'] = int(value.get('visitor_rewards', 0)) + 1
                else:
                    value['relic_rewards'] = int(value.get('relic_rewards', 0)) + 1
                    stage = self.stage + 1
                    kills = value.setdefault('relic_week_kills', {})
                    mark = '%d:%s' % (stage, self.difficulty)
                    if mark not in kills:
                        kills[mark] = 1
                        value['relic_stars'] = int(value.get('relic_stars', 0)) + 1
                        reward['first'] = True
                    reward['stars'] = int(value.get('relic_stars', 0))
                    if not self.replay:
                        if stage < RELIC_STAGE_COUNT:
                            run['stage'] = stage + 1
                        else:
                            run['stage'] = stage
                            run['completed'] = True
            save(db, cid, SYSTEM, value)
            g.characters.settle_battle(g.character['owner'], cid,
                                       'field:%s:%s' % (self.id, cid), victory,
                                       experience=reward['experience'], gold=reward['gold'],
                                       advance_quest=False)
            g.auto_level()
            for pet in self.state['participants'][cid].values():
                g.summons.settle(pet['id'], self.id, pet['hp'], pet['mp'], victory,
                                 experience=reward['guardian_experience'],neidan_experience=pet_experience*neidan_rate,
                                 stunt_experience=pet_experience)
            if reward['drops']:
                reward['loot_delivery'] = award(
                    db, g.progression, self.id, reward['drops'],
                    offline=self.service.online(cid) is None)
            self.state.setdefault('rewards', {})[cid] = reward
        self.state['settled'] = True

    def finish_messages(self, cid, victory):
        g = self.games[cid]
        value = self.state.get('rewards', {}).get(cid, {})
        if not victory:
            return (text_notice('已离开' + self.trial['name'] + '战斗，本次没有结算奖励。'),)
        packets = [screen_notice(reward_text(value))]
        if self.mob:
            # 打死一只就从场上抹掉一只，并把剩余数量告诉玩家。
            visible = set(getattr(g, '_field_mob_visible', ()))
            visible.discard(self.mob['id'])
            g._field_mob_visible = visible
            packets.append(numbers(1604, self.mob['id']))
            run = (_progress(g).get('runs') or {}).get('visitor') or {}
            left = max(0, VISITOR_MOBS - len({int(n) for n in (run.get('dead') or [])}))
            if left:
                packets.append(text_notice('已清掉' + self.mob['name'] + '，此地还剩'
                                           + str(left) + '名妖兵。'))
            else:
                packets.append(text_notice('此地的妖兵已经清完，去苍穹月处复命。'))
            return tuple(packets)
        if self.trial['key'] == 'visitor':
            run = (_progress(g).get('runs') or {}).get('visitor') or {}
            stage = int(run.get('stage', 0))
            if stage < len(VISITOR_STAGES):
                data = VISITOR_STAGES[stage]
                packets.extend(_stage_transfer(g, data, data['scene']))
                packets.append(_dialog(g, data['npc'], data['brief']))
                return tuple(packets)
            last = VISITOR_STAGES[-1]
            packets.append(_dialog(g, last['npc'],
                                   '受你相助，百年前的这场大难算是化解了。回长安复命吧。'))
            return tuple(packets)
        stage = self.stage + 1 if self.replay else max(
            1, min(int(((_progress(g).get('runs') or {}).get('relic') or {}).get('stage', 1)),
                   RELIC_STAGE_COUNT))
        text = '第#G' + str(stage) + '#n场试炼已取胜。'
        if stage < RELIC_STAGE_COUNT:
            text += '#r下一场的守卫正在前方等候，可继续挑战。'
        else:
            text += '#r十场试炼已全部完成，可回长安找罗炎领取嘉奖礼盒。'
        text += '#r（温馨提示：第1-9场已取胜的战斗可重复击杀）'
        packets.extend(g.progression.task_packets())
        packets.append(_dialog(g, relic_npc_id(stage), text))
        return tuple(packets)


def _dialog(game, npc, text):
    game.dialog_open = True
    game.dialog_npc = npc
    game.dialog_actions = [dict(kind='field_trial', op='close')]
    return game.menu(text, ['离开'], npc_id=npc)
