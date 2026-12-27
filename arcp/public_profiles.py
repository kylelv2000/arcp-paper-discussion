"""像素头像分配。已核实的旧资料仅在升级成员表时使用一次。"""
from secrets import choice

from arcp.publication_fields import https_url

CAT_STYLES = (
    'spectacles', 'orbit', 'wizard', 'sprout', 'beret', 'blossom',
    'pilot', 'crown', 'frog', 'beanie', 'sailor', 'duck',
)


def pick_avatar(used):
    """一个编号对应一款猫和一种配色。先用完这一组的所有造型再换色。"""
    size = len(CAT_STYLES)
    for start in range(0, len(used) + 1, size):
        available = [slot for slot in range(start, start + size) if slot not in used]
        if available:
            return choice(available)


# 按占卜所「组会长卷」37 个节点中讲解人首次出现的顺序去重，补入官网新增排期的讲解人。
# topic 摘自对应讲解的论文题目，仅表示讲过的主题。
# 主页来自 https://square16.org/zh/members/ 或讲者提供的个人站，未核实则留空。
LEGACY_PROFILES = (
    dict(name='时微淳', topic='大模型压缩与约束规划', url='https://william4s.github.io/'),
    dict(name='董宇航', topic='神经符号推理与 SMT 求解', url=''),
    dict(name='谭思成', topic='一阶定理证明与 Vampire', url=''),
    dict(name='汪子横', topic='概率模型检验与策略合成', url=''),
    dict(name='贾富琦', topic='增量 SAT 求解', url='https://fuqi-jia.github.io/'),
    dict(name='余伟杰', topic='语法约束解码与大模型蒸馏', url=''),
    dict(name='吕昆航', topic='大模型推理与受约束生成', url=''),
    dict(name='师朗辰', topic='投影枚举与近似模型计数', url=''),
    dict(name='黎江楠', topic='异或子句学习与 NP 完全性', url=''),
    dict(name='杜奕成', topic='约束规划与并行 SMT 求解', url=''),
    dict(name='韩瑞', topic='字符串序列与符号执行', url='https://ailuras.github.io/'),
    dict(name='孔俊杰', topic='', url=''),
)


def profile_fields(form, member=None):
    """仅解析两项允许成员本人维护的资料，是否公开由管理员决定。"""
    topic = form.get('topic', member.topic if member else '').strip()
    if len(topic) > 100:
        raise ValueError('研究主题不能超过 100 个字符。')
    homepage = form.get('homepage', member.homepage if member else '').strip(' ')
    return dict(topic=topic, homepage=https_url(homepage, '个人主页') if homepage else '')
