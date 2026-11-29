# -*- coding: utf-8 -*-
"""三界令任务流程表（经典版 40~100 级）逐场战斗规则。

数据来源：大话3经典版三界令任务流程表(1).xlsx
  * 01 三界令总览：七档任务、逐场顺序、掉落装备、三界令枚数
  * 02 参与规则：等级门槛、组队、每日次数、奖励口径、双倍无效
  * 03 逐场怪物要点：33 场战斗的怪物特点与施法/攻击方式

本模块只放「表格 → 可执行战斗事件」的数据，不含战斗引擎实现。
执行器在 native946_npc_quests.QuestBattle 里；引擎只在角色战斗模块预留
「死亡回调」和「三界令无敌标记」两个通用钩子。
"""

VERSION = 'sanjie-flow-20261129-table-v2'

# 表格 02 第 9 行：次数上限（按等级/转生），单位是每日可获三界令枚数。
DAILY_TOKEN_CAPS = (
    (0, 40, 102, 4),
    (1, 30, 102, 5),
    (1, 103, 122, 6),
    (2, 45, 122, 7),
    (2, 123, 142, 8),
)
# 表格 02 第 4 行：必须组队且至少 3 人。
TEAM_MIN = 3
# 表格 01 的三界令枚数（整轮完成发放）。
TIER_DROPS = {
    '御前比武': ['牛皮板带', '虎皮束腰', '双龙束腰', '青铜护镜', '禁卫军护镜', '天佑之铠'],
    '捉拿刺客': ['青玉镯赝品', '青玉镯', '琥珀青玉镯', '银光镯赝品', '银光镯', '辟邪银光镯'],
    '长安驱邪': ['珠翠项链', '琥珀项链', '五彩琥珀链', '精铁护镜', '百夫镜', '战魂镜', '军旅带', '将勇护腰', '战魂腰带'],
    '扬威西域': ['血珀镯', '斗弯镯', '斗弯血珀镯', '软玉镯', '化外镯', '化外软玉镯', '炼血石', '异域石', '异域炼血石'],
    '收服叛军': ['将军之带', '督军之带', '龙骧之带', '武卫之镜', '奋威之镜', '虎翼之镜'],
    '武林盟主': ['冰晶镯', '冰晶灵镯', '玉玑冰晶镯', '松明护符', '仙风护符', '仙风松明符', '罡风护腕', '罗汉镯', '灭风罗汉镯'],
    '破除邪阵': ['五彩镯', '五行镯', '奇门五行镯', '避水镯', '御水镯', '流光御水镯'],
}

def U(name, shape, **kw):
    return dict(name=name, shape=shape, **kw)


GHOST = lambda **kw: U('小鬼', 2083, **kw)
GHOST_BIG = lambda **kw: U('厉鬼', 2385, **kw)
ASSASSIN = lambda **kw: U('刺客', 2006, **kw)
STEPPE = lambda **kw: U('突厥散兵', 2005, **kw)
FLEE = lambda **kw: U('大唐逃兵', 2082, **kw)
CORPORAL = lambda **kw: U('伍长', 2582, **kw)
SWORD_BOY = lambda **kw: U('剑童', 2508, **kw)
SWORD_SLAVE = lambda **kw: U('剑奴', 2005, **kw)
DISCIPLE = lambda **kw: U('弟子', 2472, **kw)
PHANTOM = lambda **kw: U('幻影', 2006, **kw)
GUARD = lambda **kw: U('禁卫军', 2582, **kw)
UNDEAD = lambda **kw: U('战场亡灵', 2385, **kw)
DRUNK = lambda **kw: U('酒鬼', 3153, **kw)
GAMBLER = lambda **kw: U('赌鬼', 3154, **kw)
# 表格 03 本次改写的明确造型：小鬼甲 / 士兵 / 随从（原突厥刀客、刘洪盗）/ 骷髅怪 / 武僧。
GHOST_A = lambda **kw: U('小鬼甲', 2108, spells=('仙法3',), **kw)
SOLDIER = lambda **kw: U('战场亡灵', 2082, spells=('仙法3',), **kw)
STEPPE_BLADE = lambda **kw: U('随从', 3148, spells=('仙法3', '睡法'), **kw)
BANDIT = lambda **kw: U('随从', 2010, spells=('仙法5',), **kw)
HEALER_BANDIT = lambda **kw: U('随从', 2010, spells=('加血',), **kw)
SKELETON = lambda **kw: U('剑奴', 3158, spells=('仙法3', '物理'), **kw)
MONK = lambda name, **kw: U(name, 2011, spells=('人法',), **kw)
HERO_DISCIPLE = lambda name, shape, **kw: U(name, shape, spells=('仙法3', '物理'), **kw)

# ---------------------------------------------------------------------------
# 御前比武（40~49）
# ---------------------------------------------------------------------------
FIGHTS = {
'4103': dict(  # 西路军五虎：第五回合全员加攻，所有怪随机三阶仙法+倩女幽魂加血
    roster=[U('猛虎张涛', 2082, spells=('仙法3', '加血')),
            U('狂虎李姚', 2082, spells=('仙法3', '加血')),
            U('痴虎陈礼', 2082, spells=('仙法3', '加血')),
            U('病虎孙尉', 2082, spells=('仙法3', '加血')),
            U('醉虎方劲', 2082, spells=('仙法3', '加血'))],
    events=[
        dict(round=2, op='leave', unit='狂虎李姚',
             notice='李姚负伤暂退，五虎阵型散开！'),
        dict(round=5, op='return', unit='狂虎李姚',
             notice='李姚重新杀回阵中！'),
        dict(round=5, op='buff', stat='attack', amount=120, scope='enemies',
             condition='all_enemies_alive', notice='五虎见阵未破，一齐提起兵刃！'),
    ]),
'4108': dict(  # 东路军三杰
    roster=[U('武大智', 2582), U('武大勇', 2582), U('武大全', 2582)],
    events=[dict(watch=True, once=True, op='restore', scope='enemies',
                 condition='enemies_le', value=1, notice='东路军只剩一人，忽然状态尽复！')]),
'4111': dict(  # 大内双龙：第2回合 3 赌鬼+3 酒鬼，双龙随机人/仙/妖族法术
    roster=[U('南宫不忧', 2078, spells=('人法', '仙法3', '震慑3')),
            U('南宫不觉', 2078, spells=('人法', '仙法3', '震慑3'))],
    events=[
        dict(round=2, op='summon', units=[GAMBLER() for _ in range(3)] + [DRUNK() for _ in range(3)],
             notice='南宫不忧将昨日在城墙磨刀的酒壶和骰子丢了出来！'),
        dict(round=5, op='buff', stat='attack', amount=100, scope='enemies',
             condition='all_enemies_alive', notice='双龙见无人倒下，物理攻势骤然加厉！'),
    ]),
'2150': dict(  # 李天佑：玩家操作结束后立刻召 9 禁卫军，BOSS 持续随机加血
    roster=[U('李天佑', 2078, spells=('加血',))],
    events=[
        dict(round=1, op='summon', at='start', unit='李天佑',
             units=[GUARD(spells=('仙法3',)) for _ in range(9)],
             notice='李天佑一声令下，禁卫军如潮水般涌来！'),
    ]),
'2156': dict(  # 尉迟敬德：开局睡守护 10 回合，混世魔王斩+随机人族法术
    roster=[U('尉迟敬德', 2077, spells=('人法', '物理'))],
    events=[
        dict(round=1, op='sleep', unit='尉迟敬德', scope='guardians', duration=10, resistible=True,
             notice='尉迟敬德大喝一声，向我方守护施展昏睡。'),
        dict(round=2, op='big_strike', unit='尉迟敬德', interval=2, hits=3, factor=60,
             notice='尉迟敬德使出「混世魔王斩」！'),
    ]),
# ---------------------------------------------------------------------------
# 捉拿刺客（50~59）
# ---------------------------------------------------------------------------
'4113': dict(  # 四大侍卫
    roster=[U('秦武', 2582), U('李翦', 2582), U('周蒙', 2582), U('宋豹', 2582)],
    events=[
        dict(round=3, op='hp_half', unit='周蒙', scope='players',
             notice='周蒙喝道：修理！众人只觉气血去了大半。'),
        dict(round=5, op='buff', stat='defense', amount=120, scope='enemies',
             condition='all_enemies_alive', notice='四大侍卫结成守势，全体防御提高！'),
    ]),
'4117': dict(  # 侍卫长曹错
    roster=[U('曹错', 2078), U('秦武', 2582), U('李翦', 2582), U('宋豹', 2582), U('周蒙', 2582)],
    events=[dict(round=2, op='big_strike', unit='曹错', interval=3, hits=1, factor=180,
                 notice='曹错挥出「迎风十字斩」！')]),
'4118': dict(  # 刺客曾无名：带两个水系小怪，半血睡人物三回合
    roster=[U('曾无名', 2424, spells=('水系仙法', '睡法'))]
            + [U('水刺客', 3213, spells=('水系仙法',)) for _ in range(2)],
    events=[
        dict(watch=True, op='sleep', scope='heroes', duration=3,
             condition='unit_hp_below', unit='曾无名', pct=50, once=True,
             notice='曾无名见势不妙，袖中寒光一闪，众人眼前一黑！'),
    ]),
'4119': dict(  # 刺客钱无惧：前三回合无敌，五小怪用妖族技能
    roster=[U('钱无惧', 2083)]
            + [U('妖族刺客', 3213, spells=('震慑3', '封印', '仙法3')) for _ in range(5)],
    events=[dict(round=1, op='immune', unit='钱无惧', until_round=3,
                 notice='钱无惧周身泛起红光，前三回合免疫一切伤害（震慑仍可抽法力）！')]),
'4120': dict(  # 刺客贺无心
    roster=[U('贺无心', 2006)] + [ASSASSIN() for _ in range(9)],
    events=[dict(watch=True, op='restore', at='death', unit='贺无心',
                 condition='minions_le', value=0),
            dict(from_round=2, interval=1, op='summon_if_empty', at='start',
                 unit='贺无心', units=[ASSASSIN() for _ in range(9)],
                 notice='贺无心见手下尽殁，回气之后又唤来九名刺客！')]),
# ---------------------------------------------------------------------------
# 长安驱邪（60~69）
# ---------------------------------------------------------------------------
'4121': dict(  # 李二：小鬼造型改小鬼甲；无女玩家时再追加 3 只
    roster=[U('李二', 2378, spells=('物理',))] + [GHOST_A() for _ in range(3)],
    extra_if_no_female=[GHOST_A() for _ in range(3)],
    extra_notice='队中没有女玩家，李二又唤来三只小鬼甲！'),
'4122': dict(roster=[U('王麻子', 2378, spells=('仙法3',))]
                    + [U('鬼打手', 2083, spells=('仙法3',)) for _ in range(5)]),
'4123': dict(  # 何老实
    roster=[U('何老实', 2082)],
    events=[dict(round=2, op='summon', unit='何老实', units=[GHOST() for _ in range(9)],
                 notice='何老实仰天一啸，九个小鬼从墙根钻了出来！')]),
'4124': dict(  # 赵铁汉：九小怪随机仙法/黑风突刺/加血
    roster=[U('赵铁汉', 2082, spells=('仙法3',))]
            + [GHOST_BIG(spells=('仙法3',)) for _ in range(3)]
            + [GHOST_BIG(spells=('黑风突刺',)) for _ in range(3)]
            + [GHOST_BIG(spells=('加血',)) for _ in range(3)]),
# ---------------------------------------------------------------------------
# 扬威西域（70~79）
# ---------------------------------------------------------------------------
'4133': dict(  # 第一刀客屠吐克：召 7 名战场亡灵；BOSS 用睡法（走正常施法，可抵抗，不再强制锁死玩家）
    roster=[U('屠吐克', 2092, spells=('睡法', '人法', '物理'))],
    events=[
        dict(round=1, op='summon', at='end', unit='屠吐克', units=[SOLDIER() for _ in range(7)],
             notice='屠吐克刀锋一挥，七名战场亡灵自沙中爬起！'),
        dict(from_round=3, interval=1, op='self_growth', unit='屠吐克', hp=-500, attack=100,
             notice='屠吐克越战越勇，气血虽减，刀势更猛！'),
    ]),
'4134': dict(  # 第一射手骨铎路：小怪昵称改「随从」（突厥刀客造型），仙法+睡法
    roster=[U('骨铎路', 2005, spells=('混法5',))] + [STEPPE_BLADE() for _ in range(2)],
    events=[
        dict(round=1, op='immune', scope='unit', unit='骨铎路', rounds=2,
             notice='骨铎路弓弦一响，周身泛起金光，两回合内无敌！'),
        dict(watch=True, once=True, op='summon_on_minion_death', at='death',
             unit='骨铎路', units=[STEPPE_BLADE() for _ in range(4)],
             notice='骨铎路见随从倒下，又补上四名随从！'),
    ]),
'4135': dict(  # 第一刺客阿提娜：开场 3 个，随后 4 个、8 个
    roster=[U('阿提娜', 2006, spells=('睡法',))]
            + [U('阿提娜的分身', 2006, spells=('睡法',)) for _ in range(2)],
    phases=[
        dict(notice='三名阿提娜同时散开，又有四人现身！',
             roster=[U('阿提娜', 2006, spells=('睡法',))]
                     + [U('阿提娜的分身', 2006, spells=('睡法',)) for _ in range(3)]),
        dict(notice='四人化作八道影子，将你团团围住！',
             roster=[U('阿提娜', 2006, spells=('睡法',))]
                     + [U('阿提娜的分身', 2006, spells=('睡法',)) for _ in range(7)]),
    ]),
'4136': dict(  # 第一勇士额哈里：四随从按表格用突厥刀客造型
    roster=[U('额哈里', 2010, spells=('物理',))] + [STEPPE_BLADE() for _ in range(4)]),
'4137': dict(  # 花查花差：四小怪改刘洪（盗）造型，两 5 阶法术 + 两倩女幽魂加血
    roster=[U('花查花差', 2027, spells=('震慑5',))]
            + [BANDIT() for _ in range(2)] + [HEALER_BANDIT() for _ in range(2)],
    phases=[dict(notice='花查花差仰天长笑，第二阵原班人马再度上场！',
                 roster=[U('花查花差', 2027, spells=('震慑5',))]
                         + [BANDIT() for _ in range(2)] + [HEALER_BANDIT() for _ in range(2)])]),
# ---------------------------------------------------------------------------
# 收服叛军（80~89）
# ---------------------------------------------------------------------------
'4146': dict(  # 邹韦
    roster=[U('邹韦', 2582, spells=('睡法',))] + [U('叛军小兵', 2082) for _ in range(4)],
    events=[
        dict(watch=True, once=True, op='summon_if_empty', at='death', unit='邹韦',
             units=[U('叛军小兵', 2082) for _ in range(5)],
             notice='邹韦击掌，五名伏兵自两侧杀出！'),
    ]),
'4150': dict(  # 涂泗：改 2 逃兵+2 伍长；伍长第2回合随机召唤并会倩女幽魂加血
    roster=[U('涂泗', 2078, spells=('仙法3',))]
            + [FLEE() for _ in range(2)]
            + [CORPORAL(spells=('加血', '仙法3')) for _ in range(2)],
    events=[
        dict(from_round=2, interval=1, op='summon_random', unit='伍长',
             units=[FLEE(), CORPORAL(spells=('加血', '仙法3'))],
             notice='伍长呼喝，又一名逃兵或伍长加入战团！'),
        dict(round=2, op='flee', unit='大唐逃兵', chance=20,
             notice='一名胆小的唐兵趁乱逃走了。'),
        dict(round=2, op='shield', scope='unit', unit='伍长', family='faint',
             notice='伍长使出「九龙护体」！'),
    ]),
'4155': dict(  # 文启：先放无敌光罩，带 2 逃兵；两逃兵死后才召涂泗+3逃兵+1伍长
    roster=[U('文启', 2078, spells=('仙法3', '物理'))] + [FLEE() for _ in range(2)],
    events=[
        dict(round=1, op='immune_notice', unit='文启',
             notice='文启撑起无敌光罩，光罩散去前难以伤他分毫！'),
        dict(round=1, op='immune', scope='unit', unit='文启', rounds=1),
        dict(watch=True, once=True, op='summon_when', at='death', unit='文启', condition='minions_le', value=0,
             units=[U('涂泗', 2078, spells=('仙法3',))] + [FLEE() for _ in range(3)]
                   + [CORPORAL(spells=('加血', '仙法3'))],
             notice='文启大喊，涂泗带三名逃兵与一名伍长赶到！'),
    ]),
'4159': dict(  # 郭兆：开局 2 逃兵，首轮清场后涂泗+文启+2逃兵，文启死后再叫邹韦
    roster=[U('郭兆', 2078, spells=('加血', '仙法3'))] + [FLEE() for _ in range(2)],
    phases=[
        dict(notice='涂泗与文启带着两名逃兵杀到！',
             roster=[U('涂泗', 2078, spells=('仙法3',)),
                     U('文启', 2078, spells=('仙法3',)), FLEE(), FLEE()]),
    ],
    deaths=[
        dict(unit='文启', op='summon',
             units=[U('邹韦', 2582, spells=('睡法',))] + [U('叛军小兵', 2082) for _ in range(3)],
             notice='文启临死前叫来邹韦与三名小兵！'),
    ]),
# ---------------------------------------------------------------------------
# 武林盟主（90~99）
# ---------------------------------------------------------------------------
'4125': dict(  # 周威：剑奴改骷髅怪造型，数量按特点栏 5 个，仙法+物理
    roster=[U('周威', 2508, spells=('震慑5',))]
            + [SWORD_BOY(spells=(spell,)) for spell in ('仙法3', '仙法3', '人法', '人法')],
    deaths=[dict(unit='周威', op='summon', units=[SKELETON() for _ in range(5)],
                 notice='周威剑中跃出五名骷髅剑奴！')]),
'4126': dict(  # 妙手李方：出场李方+4 同造型分身，清场后再出 5 个一样的
    roster=[U('李方', 112, spells=('仙法3', '物理'))]
            + [U('李方的分身', 112, spells=('仙法3', '物理')) for _ in range(4)],
    phases=[dict(notice='又五个李方分身现身！',
                 roster=[U('李方的分身', 112, spells=('仙法3', '物理')) for _ in range(5)])]),
'4127': dict(  # 松明道人：四弟子（水玲珑/武尊神/杀破狼/慕容）+李方，清场后松明带四幻影
    roster=[U('松明道人', 3251, spells=('仙法3',)),
            HERO_DISCIPLE('水玲珑弟子', 303), HERO_DISCIPLE('武尊神弟子', 311),
            HERO_DISCIPLE('杀破狼弟子', 213), HERO_DISCIPLE('慕容弟子', 112),
            U('李方', 112, spells=('仙法3', '物理'))],
    events=[dict(round=1, op='immune', scope='unit', unit='松明道人', rounds=3,
                 notice='松明道人结起法坛，三回合内刀枪不入！')],
    phases=[dict(notice='松明道人带四名同造型幻影再度上场！',
                 roster=[U('松明道人', 3251, spells=('仙法3',)),
                         U('水玲珑幻影', 303, spells=('仙法3', '物理')),
                         U('武尊神幻影', 311, spells=('仙法3', '物理')),
                         U('杀破狼幻影', 213, spells=('仙法3', '物理')),
                         U('慕容幻影', 112, spells=('仙法3', '物理'))])]),
'4128': dict(  # 绝情仙子：五弟子改武僧造型+人族法术，BOSS 毒法+五阶混乱
    roster=[U('慕容红莲', 2509, spells=('毒法', '混法5'))]
            + [MONK(name) for name in ('绝爱', '绝情', '绝念', '绝心', '绝意')],
    events=[
        dict(round=1, op='sleep', scope='guardians', duration=10,
             notice='慕容红莲袖中白光一闪，我方守护尽数睡去！'),
        dict(round=3, op='sleep', scope='male_heroes', duration=3,
             notice='慕容红莲轻笑，男性角色被她点到睡穴！'),
    ]),
'4129': dict(  # 四绝阵：四 BOSS 全体放法，高抗混+高物理，无敌依次 3/4/5 回合解除
    roster=[U('李无锋', 2309, spells=('仙法3', '物理')),
            U('陈昂', 2010, immune_until=2, spells=('仙法3', '物理')),
            U('公孙治', 2310, immune_until=3, spells=('仙法3', '物理')),
            U('不空和尚', 2011, immune_until=4, spells=('仙法3', '物理'))],
    events=[dict(round=2, op='immune_notice', unit='陈昂',
                 notice='刀绝、掌绝、棒绝三人结阵，须待第 3、4、5 回合方能破其无敌（震慑可抽法力）。')]),
# ---------------------------------------------------------------------------
# 破除邪阵（100+，需先用五行剑触发）
# ---------------------------------------------------------------------------
'6025': dict(  # 枯木阵：四阶段，护阵 BOSS 必须最后死
    roster=[U('坠星劫小妖', 2082), U('洞渊蛟', 2030, last=True)],
    phases=[
        dict(notice='掩月劫开启，枯木阵第二重守阵者现身！',
             roster=[U('掩月劫小妖', 2082), U('洞渊蛟', 2030, last=True)]),
        dict(notice='落日劫开启，守阵者再次列阵！',
             roster=[U('落日劫小妖', 2082), U('洞渊蛟', 2030, last=True)]),
        dict(notice='枯木阵本阵显现，洞渊蛟全力一战！',
             roster=[U('枯木阵妖木', 2082), U('洞渊蛟', 2030, last=True)]),
    ]),
'6026': dict(  # 息土阵：严格按顺序击杀
    roster=[U('甲一', 2082, order=1), U('乙二', 2082, order=2), U('丙三', 2082, order=3),
            U('丁四', 2082, order=4), U('牛老根', 2061, order=5)],
    events=[dict(from_round=1, interval=1, op='aoe_damage', scope='players', unit='龟丞相',
                 pct=25, notice='龟丞相施展「苦海无边」，全场气血翻涌！')],
    deaths=[dict(unit='牛老根', op='summon', units=[U('龟丞相', 2061)],
                 notice='牛老根伏地，龟丞相自土中爬出！')]),
'6022': dict(  # 弱水阵：渔夫乱序死给小怪回 9999，河夫乱序死全场无敌，玄武三分身
    roster=[U('奈何渔夫', 2082, last=True), U('弱水鬼卒', 2083)],
    deaths=[dict(unit='奈何渔夫', op='heal_minions', amount=9999,
                 notice='奈何渔夫死得太早，众鬼卒气血回复！'),
            dict(unit='三途河夫', op='immune', rounds=2,
                 notice='三途河夫提早倒下，余下鬼卒结起护阵！')],
    phases=[
        dict(notice='三途阵展开，河夫率众挡路！',
             roster=[U('三途河夫', 2082), U('弱水鬼卒', 2083)]),
        dict(notice='玄武现身！', roster=[U('玄武', 2053)]),
        dict(notice='玄武化作第二分身，法术抗性尽失！',
             roster=[U('玄武·分身', 2053, weak='magic')]),
        dict(notice='玄武第三分身现世，物理防御薄弱！',
             roster=[U('玄武·分身', 2053, weak='physical')]),
    ]),
'6023': dict(  # 业火阵：每回合掉血 200，两阶段，BOSS 最后死
    roster=[U('业火妖兵', 2082), U('赤风妖', 2036, last=True)],
    events=[dict(from_round=1, interval=1, op='dot', scope='players', amount=200,
                 notice='业火阵中烈焰灼身，全体每回合掉血 200！')],
    phases=[dict(notice='业火阵第二重，妖兵实力大增！',
                 roster=[U('烈焰妖兵', 2385), U('赤风妖', 2036, last=True)])]),
'6024': dict(  # 次金阵：待机怪先杀、金甲妖无敌两回合且场上≤3才可杀、恶人虎半血狂暴
    roster=[U('待机妖', 2082, wait_first=True),
            U('金甲妖', 2582, immune_until=2),
            U('兽王阵妖兵', 2082), U('兽王阵妖兵', 2082)],
    deaths=[dict(unit='金甲妖', op='hp_half_players', enemies_at_least=3,
                 notice='金甲妖在场上仍有四只以上时倒下，妖气反噬全场！')],
    events=[dict(round=1, op='immune_notice', unit='金甲妖',
                 notice='金甲妖浑身金光：前两回合无敌，且须等场上只剩三只时才可击破。')],
    phases=[dict(notice='兽王阵破，恶人虎现身次金阵！',
                 roster=[U('恶人虎', 2037, immune_until_minions_le=2, enrage_hp=50)]
                        + [U('金甲妖兵', 2582) for _ in range(4)])]),
}


def fight_rule(npc_id):
    """返回某场战斗的复刻规则；没有专项机制时返回空字典。"""
    return FIGHTS.get(str(npc_id), {})


def daily_token_cap(rebirth, level):
    """按表格 02「次数上限（按等级/转生）」取每日可获三界令枚数。"""
    for r, low, high, cap in DAILY_TOKEN_CAPS:
        if r == int(rebirth) and low <= int(level) <= high:
            return cap
    return 0
