"""自动推理与约束求解方向的公开论文选录，独立于讨论班排期。"""

SAT_SMT = 'SAT 与 SMT'
CONSTRAINT_OPTIMIZATION = '约束规划与优化'
MODEL_COUNTING = '模型计数与枚举'
NEUROSYMBOLIC = '神经符号推理'
RESEARCH_TOPICS = (SAT_SMT, CONSTRAINT_OPTIMIZATION, MODEL_COUNTING, NEUROSYMBOLIC)


def has_lead_author(authors):
    """仅按作者列表中的完整署名匹配，作者顺序不影响资格。"""
    return any(' '.join(name.split()).casefold() in ('feifei ma', '马菲菲')
               for name in authors)


# source 为收录论文的公开页面，url 指向论文。topic 由人工根据论文内容选定。
PUBLICATION_CATALOG = (
    dict(
        topic=NEUROSYMBOLIC,
        year=2026,
        venue='NeurIPS',
        title='Verifiable LLM-Guided Focal SMT Solving for Quantified Arrays',
        authors=['Kunhang Lv', 'Rui Han', 'Fuqi Jia', 'Yuhang Dong', 'Feifei Ma', 'Jian Zhang'],
        url='https://neurips.cc/virtual/2026/poster/148504',
        code='https://github.com/kylelv2000/LinguaArray',
        source='https://neurips.cc/virtual/2026/poster/148504',
    ),
    dict(
        topic=NEUROSYMBOLIC,
        year=2026,
        venue='EMNLP',
        title='SOLID: Infusing Symbolic Logic into LLMs via Dual-Verified Backward Reasoning',
        authors=['Weijie Yu', 'Yuhang Dong', 'Feifei Ma'],
        url='https://doi.org/10.18653/2026.emnlp-main.1528',
        code='https://github.com/ejie22/SOLID',
        source='https://aclanthology.org/2026.emnlp-main.1528/',
    ),
    dict(
        topic=NEUROSYMBOLIC,
        year=2026,
        venue='EMNLP',
        title='RIGOR: Atomic Semantic Normalization and Declarative Constraint Reasoning for Geometry Problem Solving',
        authors=[
            'Yuhang Dong', 'Weijie Yu', 'Ziheng Wang', 'Kunhang Lv',
            'Rui Han', 'Fuqi Jia', 'Minghao Yin', 'Feifei Ma',
        ],
        url='https://doi.org/10.18653/2026.emnlp-main.1385',
        code='https://github.com/dongyuhang22/RIGOR',
        source='https://aclanthology.org/2026.emnlp-main.1385/',
    ),
    dict(
        topic=SAT_SMT,
        year=2026,
        venue='ISSTA',
        title='Solving String Split Constraints via Structural Relaxation',
        authors=[
            'Rui Han', 'Ziheng Wang', 'Baoquan Cui', 'Yuhang Dong',
            'Fuqi Jia', 'Feifei Ma', 'Jian Zhang',
        ],
        url='https://doi.org/10.1145/3832221',
        code='https://github.com/Ailuras/SplitSMT',
        source='https://ailuras.github.io/',
    ),
    dict(
        topic=CONSTRAINT_OPTIMIZATION,
        year=2026,
        venue='FCS',
        title='AllDiff-LS: Solving Alldifferent Constraints with Efficient Local Search',
        authors=[
            'Rui Han', 'Minghao Liu', 'Yuhang Dong', 'Fuqi Jia',
            'Yiyuan Wang', 'Feifei Ma', 'Minghao Yin', 'Jian Zhang',
        ],
        url='https://doi.org/10.1007/s11704-025-41190-x',
        code='https://github.com/Ailuras/AllDIff-LS',
        source='https://ailuras.github.io/',
    ),
    dict(
        year=2026,
        venue='ASE',
        title='From Thread to Pool: Modeling and Static Detection of Thread Pool Misuses in Java Programs',
        authors=[
            'Baoquan Cui', 'Yucheng Qiu', 'Rui Han', 'Hang Gao',
            'Jian Zhang',
        ],
        url='https://doi.org/10.1145/3832783.3837508',
        code='https://github.com/cuixiaoyiyi/PoolGuard',
        source='https://ailuras.github.io/',
    ),
    dict(
        topic=NEUROSYMBOLIC,
        year=2026,
        venue='AAAI',
        title='LLM-Guided Quantified SMT Solving over Uninterpreted Functions',
        authors=[
            'Kunhang Lv', 'Yuhang Dong', 'Rui Han', 'Fuqi Jia',
            'Feifei Ma', 'Jian Zhang',
        ],
        url='https://doi.org/10.1609/aaai.v40i17.38445',
        code='https://github.com/kylelv2000/Aqua-Forte',
        source='https://ailuras.github.io/',
    ),
    dict(
        topic=CONSTRAINT_OPTIMIZATION,
        year=2025,
        venue='AAAI',
        title='A Complete Algorithm for Optimization Modulo Nonlinear Real Arithmetic',
        authors=[
            'Fuqi Jia', 'Yuhang Dong', 'Rui Han', 'Pei Huang',
            'Minghao Liu', 'Feifei Ma', 'Jian Zhang',
        ],
        url='https://doi.org/10.1609/aaai.v39i11.33224',
        code='https://github.com/fuqi-jia/AAAI25',
        source='https://ailuras.github.io/',
    ),
    dict(
        topic=NEUROSYMBOLIC,
        year=2025,
        venue='EMNLP',
        title='ConstraintLLM: A Neuro-Symbolic Framework for Industrial-Level Constraint Programming',
        authors=[
            'Weichun Shi', 'Minghao Liu', 'Wanting Zhang', 'Langchen Shi',
            'Fuqi Jia', 'Feifei Ma', 'Jian Zhang',
        ],
        url='https://doi.org/10.18653/v1/2025.emnlp-main.809',
        code='https://github.com/william4s/ConstraintLLM',
        source='https://square16.org/zh/members/weichun-shi/',
    ),
    dict(
        year=2024,
        venue='TASE',
        title='Automatic Construction of HD Maps for Simulation-Based Testing of Autonomous Driving Systems',
        authors=[
            'Siqi Wang', 'Changwen Li', 'Tiantian Sun', 'Fuqi Jia',
            'Rongjie Yan', 'Jun Yan',
        ],
        url='https://doi.org/10.1007/978-3-031-64626-3_24',
        code='',
        source='https://square16.org/zh/members/fuqi-jia/',
    ),
    dict(
        year=2024,
        venue='SAIV',
        title='Parallel Verification for δ-Equivalence of Neural Network Quantization',
        authors=[
            'Pei Huang', 'Yuting Yang', 'Haoze Wu', 'Ieva Daukantas',
            'Min Wu', 'Fuqi Jia', 'Clark Barrett',
        ],
        url='https://doi.org/10.1007/978-3-031-65112-0_4',
        code='',
        source='https://square16.org/zh/members/fuqi-jia/',
    ),
    dict(
        topic=SAT_SMT,
        year=2023,
        venue='ASE',
        title='PSMT: Satisfiability Modulo Theories Meets Probability Distribution',
        authors=[
            'Fuqi Jia', 'Rui Han', 'Xutong Ma', 'Baoquan Cui',
            'Minghao Liu', 'Pei Huang', 'Feifei Ma', 'Jian Zhang',
        ],
        url='https://doi.org/10.1109/ASE56229.2023.00183',
        code='https://github.com/Ailuras/ProbSMT',
        source='https://ailuras.github.io/',
    ),
    dict(
        topic=SAT_SMT,
        year=2023,
        venue='ISSTA',
        title='Improving Bit-Blasting for Nonlinear Integer Constraints',
        authors=[
            'Fuqi Jia', 'Rui Han', 'Pei Huang', 'Minghao Liu',
            'Feifei Ma', 'Jian Zhang',
        ],
        url='https://doi.org/10.1145/3597926.3598034',
        code='https://github.com/fuqi-jia/BLAN',
        source='https://ailuras.github.io/',
    ),
    dict(
        topic=SAT_SMT,
        year=2023,
        venue='ASE',
        title='NRAgo: Solving SMT(NRA) Formulas with Gradient-based Optimization',
        authors=[
            'Minghao Liu', 'Kunhang Lv', 'Pei Huang', 'Rui Han',
            'Fuqi Jia', 'Yu Zhang', 'Feifei Ma', 'Jian Zhang',
        ],
        url='https://doi.org/10.1109/ASE56229.2023.00013',
        code='https://github.com/minghao-liu/NRAgo',
        source='https://ailuras.github.io/',
    ),
    dict(
        topic=SAT_SMT,
        year=2023,
        venue='PRICAI',
        title='Investigating the Existence of Holey Latin Squares via Satisfiability Testing',
        authors=[
            'Minghao Liu', 'Rui Han', 'Fuqi Jia', 'Pei Huang',
            'Feifei Ma', 'Hantao Zhang', 'Jian Zhang',
        ],
        url='https://doi.org/10.1007/978-981-99-7022-3_38',
        code='https://github.com/minghao-liu/HLS',
        source='https://ailuras.github.io/',
    ),
    dict(
        topic=NEUROSYMBOLIC,
        year=2023,
        venue='NeurIPS',
        title='Suggesting Variable Order for Cylindrical Algebraic Decomposition via Reinforcement Learning',
        authors=[
            'Fuqi Jia', 'Yuhang Dong', 'Minghao Liu', 'Pei Huang',
            'Feifei Ma', 'Jian Zhang',
        ],
        url='https://doi.org/10.52202/075280-3325',
        code='https://github.com/dongyuhang22/GRL-SVO',
        source='https://square16.org/zh/members/yuhang-dong/',
    ),
    dict(
        topic=NEUROSYMBOLIC,
        year=2023,
        venue='AAAI',
        title='Can Graph Neural Networks Learn to Solve the MaxSAT Problem? (Student Abstract)',
        authors=[
            'Minghao Liu', 'Pei Huang', 'Fuqi Jia', 'Fan Zhang', 'Yuchen Sun',
            'Shaowei Cai', 'Feifei Ma', 'Jian Zhang',
        ],
        url='https://doi.org/10.1609/aaai.v37i13.26992',
        code='https://github.com/minghao-liu/GMS',
        source='https://ojs.aaai.org/index.php/AAAI/article/view/26992',
    ),
    dict(
        topic=MODEL_COUNTING,
        year=2022,
        venue='IJCAI',
        title='AllSATCC: Boosting AllSAT Solving with Efficient Component Analysis',
        authors=['Jiaxin Liang', 'Feifei Ma', 'Junping Zhou', 'Minghao Yin'],
        url='https://doi.org/10.24963/ijcai.2022/259',
        code='',
        source='https://www.ijcai.org/proceedings/2022/259',
    ),
    dict(
        topic=SAT_SMT,
        year=2021,
        venue='SAT',
        title='Efficient SAT-Based Minimal Model Generation Methods for Modal Logic S5',
        authors=['Pei Huang', 'Rundong Li', 'Minghao Liu', 'Feifei Ma', 'Jian Zhang'],
        url='https://doi.org/10.1007/978-3-030-80223-3_16',
        code='',
        source='https://square16.org/zh/members/feifei-ma/',
    ),
    dict(
        topic=MODEL_COUNTING,
        year=2019,
        venue='IJCAI',
        title='Approximating Integer Solution Counting via Space Quantification for Linear Constraints',
        authors=['Cunjing Ge', 'Feifei Ma', 'Xutong Ma', 'Fan Zhang', 'Pei Huang', 'Jian Zhang'],
        url='https://doi.org/10.24963/ijcai.2019/235',
        code='',
        source='https://www.ijcai.org/proceedings/2019/235',
    ),
)

# “关于我们”的初始选录仅收录马菲菲老师署名的本方向论文。
PUBLICATIONS = tuple(
    paper for paper in PUBLICATION_CATALOG
    if paper.get('topic') in RESEARCH_TOPICS and has_lead_author(paper['authors'])
)
