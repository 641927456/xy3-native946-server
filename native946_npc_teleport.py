"""三界令传送使 齐冠：按档位把玩家送到三界令战场。

真服截图：长安「三界令传送使 / 齐冠」对话框为
「御前比武（30~60级）」「扬威西域（55~85级）」「收服叛军（80~110级）」「离开」。
2026-11-28 按《大话3经典版三界令任务流程表》重建为七档，传送线路同步改为七条，
落点一律取该档第一场目标所站的可走格，确保"送到首个对手旁"。
档位名称与等级区间取自 native946_reference_rules.json activities.sanjie.tiers。
"""
from pathlib import Path
import json

from native946_map import load_map
from native946_world import world

REFERENCE_WIRE_VERSION = 1
NPC = (2001, 4198)          # 长安 三界令传送使 齐冠
APPROACH_CELLS = 12         # 与原生对话一致的交谈距离（格）
RULES = Path(__file__).with_name('native946_sanjie_data.json')


def tiers():
    """七档线路直接取自运行时三界令数据，避免与主线规则表不同步。"""
    data = json.loads(RULES.read_text('utf8'))
    result = []
    for index, tier in enumerate(data['tiers']):
        low = int(tier['level'])
        high = int(data['tiers'][index + 1]['level']) - 1 if index + 1 < len(data['tiers']) else None
        first = tier['targets'][0]
        result.append(dict(branch=tier['branch'], level_range=[low, high],
                           scene_id=first['scene_id'], npc_id=first['npc_id'],
                           name=first['name']))
    return result


def destination(index):
    tier = tiers()[index]
    npc = world().npc(tier['scene_id'], tier['npc_id'])
    return tier['scene_id'], npc['x'] // 20, npc['y'] // 20


def tier_label(tier):
    low, high = tier['level_range']
    if high is None:
        return '%s（%s级以上）' % (tier['branch'], low)
    return '%s（%s~%s级）' % (tier['branch'], low, high)


def menu(game, npc):
    if (npc['scene_id'], npc['npc_id']) != NPC:
        return None
    tiers_data = tiers()
    choices = [(tier_label(tier), dict(kind='npc_teleport', op='go', branch=index))
               for index, tier in enumerate(tiers_data)]
    choices.append(('离开', dict(kind='npc_teleport', op='close')))
    game.dialog_actions = [value for _, value in choices]
    return game.menu('可传送：', [label for label, _ in choices], npc['npc_id'])


def execute(game, nid, action):
    if game.battle is not None:
        raise ValueError('战斗中不能传送。')
    scene = game.character['map_id']
    if (scene, nid) != NPC:
        raise ValueError('这里没有三界令传送使。')
    npc = world().npc(scene, nid)
    if npc is None:
        raise ValueError('这里没有三界令传送使。')
    character = game.character
    if max(abs(npc['x'] // 20 - character['x']), abs(npc['y'] // 20 - character['y'])) > APPROACH_CELLS:
        raise ValueError('请走近三界令传送使再交谈。')
    op = action.get('op')
    if op == 'close':
        game.dialog_actions = []
        game.dialog_open = False
        return game.menu('', [], nid)
    if op != 'go':
        raise ValueError('这条传送线路不可用。')
    branch = action.get('branch')
    if type(branch) is not int or not 0 <= branch < len(tiers()):
        raise ValueError('这条传送线路不可用。')
    target, arrival_x, arrival_y = destination(branch)
    x, y = load_map(target).nearest_walkable(arrival_x, arrival_y)
    route = dict(id='npctele' + str(branch), to=target, arrival=[x, y])
    result = game.change_scene(route, (scene, nid, branch, 'npctele'))
    game.last_event['npc_teleport'] = dict(npc=nid, branch=tiers()[branch]['branch'], to=target,
                                           position=[x, y])
    return result