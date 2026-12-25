#!/usr/bin/env python3
"""Original page copy. Table facts come only from the rows passed in."""

from html import escape

from common import column_time, display_time, lastmod_day, parse_rank_value, score_index

# How to read each board. No scores, ranks, or history — those are filled from rows.
BOARD_GUIDE = {
    ("rank", "arena"): (
        "人类匿名投票打出的 Elo，只在这一张表里比大小。相邻几分常常落在投票起伏里，"
        "票数少的行更不要当成稳定领先。开源模型排名里的同名页用的是同一套分数，"
        "但会去掉闭源行，并保留总榜原名次。"
    ),
    ("rank", "artificial-analysis"): (
        "按智力指数从高到低。输出速度和价格是旁边的参考列，不能和指数加在一起，"
        "也不能换成 Arena 的 Elo 或 Epoch 的 ECI。开源模型排名里另有一页，刻度相同，"
        "名单只留来源标成开放权重的模型。"
    ),
    ("rank", "huggingface"): (
        "开源模型自动评测的平均分。上方说明写了收录条件；子项分用来看平均分从哪来，"
        "不能拿单项代替平均分。"
    ),
    ("rank", "livebench"): (
        "综合分是当次题目按来源权重加总的结果。长程智能体、推理、编程等分项可以和综合分方向不一致。"
        "题目会换，更早的综合分不要和这张表当成同一场考试。表上的升降比的是本站上一份快照，不是更早的月份。"
    ),
    ("rank", "epoch"): (
        "数学和科学推理的能力指数，点估计旁边有区间下限和区间上限。两行区间重叠时，"
        "名次先后只说明点估计谁高，不是已经拉开差距。可获得性是来源当时的标注。"
        "这列数字不能换算成 Elo 或智力指数。"
    ),
    ("video", "arena"): (
        "人类匿名对比两段文生视频后打出的 Arena 分数，只在这一张表里比大小。"
        "它和模型排名里的聊天盲测不是同一场对战，分数不能换算。"
        "相邻几分常常落在投票起伏里，票数少的行更不要当成稳定领先。"
    ),
    ("video", "image-to-video"): (
        "人类匿名对比两段由图生成的视频后打出的 Arena 分数，只在这一张图生视频表里比大小。"
        "它和文生视频、视频编辑、聊天盲测不是同一场对战，分数不能换算。"
        "相邻几分常常落在投票起伏里，票数少的行更不要当成稳定领先。"
    ),
    ("video", "video-edit"): (
        "人类匿名对比两段编辑结果后打出的 Arena 分数，只在这一张视频编辑表里比大小。"
        "输入是已有视频，不是从文字或图片从头生成。它和文生视频、图生视频、聊天盲测不是同一场对战，分数不能换算。"
        "票数少时，相邻名次更不稳。"
    ),
    ("coding", "webdev"): (
        "人类匿名对比两份按同一需求生成的页面后打出的 Arena 分数，只在这一张 WebDev 表里比大小。"
        "它和聊天盲测、智能体任务、自动编程评测不是同一场对战，分数不能换算。"
        "相邻几分常常落在投票起伏里，票数少的行更不要当成稳定领先。"
    ),
    ("coding", "agent"): (
        "按公开任务结果给出的 Agent 分数，只在这一张智能体表里比大小。"
        "它不是聊天 Elo，也不是 WebDev 投票分，不能和那些表换算。"
        "会话数写在表上。会话少时，相邻名次更不要当成已经拉开差距。"
    ),
    ("coding", "artificial-analysis"): (
        "按编程智能体指数从高到低。表上的指数是来源 0 到 1 的分数乘以 100，方便阅读，排序仍跟来源一致。"
        "单任务耗时是旁列，不决定名次。这一行的名字是智能体和模型的组合，不是单独的聊天模型。"
    ),
    ("coding", "terminal-bench"): (
        "按来源给出的解决率排列。模型和智能体写在同一行，因为同一模型换智能体后是另一条结果。"
        "试验次数是旁列。这个解决率不能换成 Arena 分数或编程智能体指数。"
    ),
    ("image", "arena"): (
        "人类匿名对比两张文生图后打出的 Arena 分数，只在这一张文生图表里比大小。"
        "它和图像编辑、视频生成、聊天盲测不是同一场对战，分数不能换算。"
        "相邻几分常常落在投票起伏里，票数少的行更不要当成稳定领先。"
    ),
    ("image", "image-edit"): (
        "人类匿名对比两张编辑后的图片后打出的 Arena 分数，只在这一张图像编辑表里比大小。"
        "输入是已有图片，不是从文字从头生成。它和文生图、视频编辑、聊天盲测不是同一场对战，分数不能换算。"
        "票数少时，相邻名次更不稳。"
    ),
    ("image", "artificial-analysis"): (
        "按页面默认总表的 Elo 从高到低。出场次数是旁列。"
        "同一来源页里还有按题材拆开的表，这一页只收出场次数最多的总表。"
        "这个 Elo 不能换成 Arena 文生图分数。"
    ),
    ("image", "editing"): (
        "按图像编辑总表的 Elo 从高到低。它和同一来源的文生图表不是同一场对战，分数不能换算。"
        "出场次数是旁列。权重列只区分来源是否给出开放权重地址。"
    ),
    ("open", "artificial-analysis"): (
        "从同一份智力指数里只留开放权重，并按指数重排。这里的第 1 名是开放权重里指数最高的，"
        "不一定是模型排名里那一页的第 1 名。速度和价格仍是旁列，不决定顺序。"
    ),
    ("open", "arena"): (
        "去掉许可里带 Proprietary 的模型，Elo 仍是总榜那一列。名次列保留总榜原号，"
        "相邻两行之间可以有空号，空号是被去掉的闭源模型，不是这一页漏排。"
    ),
    ("open", "open-weights"): (
        "来源本身只聚合开源模型的智力、速度和价格，本站没有为它配一张闭源总榜。"
        "某个模型不在表里，只说明这份名单没写它。排序看智力指数，速度和混合价格不决定名次。"
    ),
    ("open", "benchlm"): (
        "名次列是来源总榜上的原号，不是本页从 1 重新编号。空号是被去掉的非开放权重模型。"
        "综合分旁边的编程、智能体、推理是分项，价格不参与名次。这个序号和其他开源榜的第几名不是同一套。"
    ),
    ("open", "onyx"): (
        "排序用的是已公布基准的平均值（「已公布基准均值」列），不是字母等级。"
        "单项和均值回答的不是同一个问题，最低显卡也不参与排序。这是一张开源基准表，和盲测 Elo 无关。"
    ),
    ("open", "opencompass"): (
        "学术评测的开源子集，平均分只在留下来的开源行里重排。这里的第 1 名是该子集里平均分最高的，"
        "不是含对照模型的总榜第一。对照用的闭源或 API 行不会出现。参数量不参与排序。"
    ),
    ("open", "huggingface"): (
        "放在开源栏目，是为了和只收开放权重的榜并列。它和模型排名里的 Hugging Face 页是同一份自动评测，不是另一套分数。"
    ),
}

BOARD_DESC = {
    ("rank", "arena"): "Arena 人类盲测的 Elo 排名。相邻分差先看票数，开源页用同一套分数但保留总榜原名次。",
    ("rank", "artificial-analysis"): "Artificial Analysis 按智力指数排序。速度和价格只作旁列，开源页只留开放权重。",
    ("rank", "huggingface"): "Hugging Face 开源模型自动评测的平均分。子项分不代替平均分，开源栏目是同一张表。",
    ("rank", "livebench"): "LiveBench 综合分来自会更换的题目。分项可以和综合分方向不同，升降相对本站上一份快照。",
    ("rank", "epoch"): "Epoch 数学和科学能力指数，点估计带区间。区间重叠时，名次差不是稳定差距。",
    ("video", "arena"): "Arena 文生视频的人类盲测分数。只在本表比大小，不能换成聊天盲测的分数。票数少的相邻名次更不稳。",
    ("video", "image-to-video"): "Arena 图生视频的人类盲测分数。只在本表比大小，不能换成文生视频、视频编辑或聊天盲测的分数。票数少的相邻名次更不稳。",
    ("video", "video-edit"): "Arena 视频编辑的人类盲测分数。只在本表比大小，不能换成文生视频、图生视频或聊天盲测的分数。票数少的相邻名次更不稳。",
    ("coding", "webdev"): "Arena 网页开发的人类盲测分数。只在本表比大小，不能换成聊天盲测或智能体任务的分数。票数少的相邻名次更不稳。",
    ("coding", "agent"): "Arena 智能体任务的公开分数。只在本表比大小，不能换成聊天 Elo 或 WebDev 投票分。",
    ("coding", "artificial-analysis"): "Artificial Analysis 编程智能体指数。名字是智能体和模型的组合，耗时不参与排序。",
    ("coding", "terminal-bench"): "Terminal-Bench 按解决率排列。同一模型换智能体后是另一条结果，不能和其他编程榜换算。",
    ("image", "arena"): "Arena 文生图的人类盲测分数。只在本表比大小，不能换成图像编辑、视频生成或聊天盲测的分数。",
    ("image", "image-edit"): "Arena 图像编辑的人类盲测分数。只在本表比大小，不能换成文生图、视频编辑或聊天盲测的分数。",
    ("image", "artificial-analysis"): "Artificial Analysis 文生图总表的 Elo。只收出场次数最多的总表，不能换成 Arena 文生图分数。",
    ("image", "editing"): "Artificial Analysis 图像编辑总表的 Elo。和该来源的文生图表不是同一场对战。",
    ("open", "artificial-analysis"): "Artificial Analysis 的开放权重要智力指数。第 1 名不一定是总榜第 1 名，速度和价格不参与排序。",
    ("open", "arena"): "Arena 去掉闭源行后的 Elo。名次列保留总榜原号，空号是被去掉的闭源模型。",
    ("open", "open-weights"): "The Open Weights 的开源智力指数、速度和价格。不在表里只说明这份名单未收录。",
    ("open", "onyx"): "Onyx 用已公布基准的平均值排序，不用字母等级。显卡信息不参与名次。",
    ("open", "benchlm"): "BenchLM 开放权重行，名次是总榜原号。编程、智能体、推理是分项，价格不参与名次。",
    ("open", "opencompass"): "司南开源子集按平均分重排。第 1 名不是含对照模型的总榜第一，参数量不参与排序。",
    ("open", "huggingface"): "Hugging Face 自动评测在开源栏目的同一张表，不是另一套分数。",
}

RANK_MEASURE = {
    "arena": "Arena 用人类匿名投票的 Elo",
    "artificial-analysis": "Artificial Analysis 按智力指数排序，速度和价格不决定名次",
    "huggingface": "Hugging Face 是开源模型自动评测的平均分",
    "livebench": "LiveBench 的综合分来自会更换的题目",
    "epoch": "Epoch 是带区间的数学和科学能力指数",
}

OPEN_RULE = {
    "arena": "Arena 开源页保留总榜原名次，空号是去掉的闭源模型",
    "benchlm": "BenchLM 保留总榜原名次，空号是去掉的非开放权重模型",
    "opencompass": "司南按开源子集的平均分重排，不沿用含对照行的原名次",
    "artificial-analysis": "Artificial Analysis 只留开放权重，并按智力指数重排",
    "huggingface": "Hugging Face 与模型排名栏目是同一张自动评测表",
    "open-weights": "The Open Weights 来源本身只列开源模型",
    "onyx": "Onyx 用已公布基准的平均值排序，不用字母等级",
}

# Stable video-board order. Keys match the public URLs under /video.
VIDEO_BOARD_ORDER = (
    ("arena", "文生视频"),
    ("image-to-video", "图生视频"),
    ("video-edit", "视频编辑"),
)
CODING_BOARD_ORDER = (
    ("webdev", "WebDev"),
    ("agent", "Agent"),
    ("artificial-analysis", "编程智能体"),
    ("terminal-bench", "Terminal-Bench"),
)
IMAGE_BOARD_ORDER = (
    ("arena", "文生图"),
    ("image-edit", "图像编辑"),
    ("artificial-analysis", "文生图指数"),
    ("editing", "图像编辑指数"),
)

HOME_TITLE = "大模型排名：Arena、开源、视频、编程与生图"
HOME_H1 = "大模型排名与公开榜对照"

SECTION_TITLE = {
    "rank": "大模型排名：Arena、Artificial Analysis、LiveBench、Epoch",
    "open": "开源模型排名：Hugging Face 与开放权重",
    "video": "AI 视频生成排名：文生视频、图生视频与视频编辑",
    "coding": "编程与 Agent 排名：WebDev、智能体与 Terminal-Bench",
    "image": "AI 生图排名：文生图与图像编辑",
}
SECTION_H1 = {
    "rank": "大模型排名",
    "open": "开源模型排名",
    "video": "视频生成排名",
    "coding": "编程与 Agent 排名",
    "image": "生图与修图排名",
}
MODELS_TITLE = "大模型排名查询：按模型查看各榜名次"
MODELS_H1 = "按模型查看排名"
BLOG_TITLE = "大模型排名每周专栏"
BLOG_H1 = "每周专栏"

BOARD_TITLE = {
    ("rank", "arena"): "Arena 大模型盲测排名",
    ("rank", "artificial-analysis"): "Artificial Analysis 智力指数排名",
    ("rank", "huggingface"): "Hugging Face Open LLM 开源评测排名",
    ("rank", "livebench"): "LiveBench 大模型综合分排名",
    ("rank", "epoch"): "Epoch ECI 能力指数排名",
    ("video", "arena"): "Arena 文生视频排名",
    ("video", "image-to-video"): "Arena 图生视频排名",
    ("video", "video-edit"): "Arena 视频编辑排名",
    ("coding", "webdev"): "Arena WebDev 编程排名",
    ("coding", "agent"): "Arena Agent 智能体排名",
    ("coding", "artificial-analysis"): "Artificial Analysis 编程智能体排名",
    ("coding", "terminal-bench"): "Terminal-Bench 解决率排名",
    ("image", "arena"): "Arena 文生图排名",
    ("image", "image-edit"): "Arena 图像编辑排名",
    ("image", "artificial-analysis"): "Artificial Analysis 文生图 Elo 排名",
    ("image", "editing"): "Artificial Analysis 图像编辑 Elo 排名",
    ("open", "artificial-analysis"): "Artificial Analysis 开源智力指数排名",
    ("open", "arena"): "Arena 开源模型盲测排名",
    ("open", "open-weights"): "The Open Weights 开源智力指数排名",
    ("open", "benchlm"): "BenchLM 开源综合分排名",
    ("open", "onyx"): "Onyx 开源基准均值排名",
    ("open", "opencompass"): "OpenCompass 司南开源平均分排名",
    ("open", "huggingface"): "Hugging Face 开源评测排名",
}

HOME_FAQ = (
    (
        "这些公开榜会合成一个总排名吗？",
        "不会。每张榜的分数只在自己的表里比大小。模型页只把各榜已经列出的名次并排，不另算综合分。",
    ),
    (
        "榜单多久更新一次？",
        "每天 12:00（上海）同步。一张榜只有名次或排序用的分数相对上一份有变化，才写入新的历史快照。",
    ),
    (
        "开源模型排名和模型排名有什么差别？",
        "模型排名收各来源总榜，闭源和开放权重都在。开源模型排名只留开放权重；有的页保留总榜原名次，有的页在子集里重排。",
    ),
    (
        "视频、编程和生图的分数能和聊天盲测换算吗？",
        "不能。文生视频、WebDev、文生图等专项榜各自是另一场评测，分数不能换成 Arena 聊天 Elo 或智力指数。",
    ),
)

SECTION_FAQ = {
    "rank": (
        (
            "模型排名里的分数能互相换算吗？",
            "不能。Arena Elo、智力指数、LiveBench 综合分和 Epoch 能力指数测的不是一件事，只在同一张表里比大小。",
        ),
        (
            "为什么 Hugging Face 在开源栏目还有一页？",
            "那是同一张自动评测表的另一入口，规范地址是开源栏目页。两页行数据相同时，不另算一套分数。",
        ),
    ),
    "open": (
        (
            "开源页的第 1 名为什么有时不是总榜第 1 名？",
            "有的页去掉闭源行后仍保留总榜原名次，有的页在开放权重子集里重排。先看该页说明，再比较名次。",
        ),
        (
            "开源榜和模型排名能直接比第几名吗？",
            "不能直接比。先分清那张榜是保留原名次、子集重排，还是和模型排名同一张表。",
        ),
    ),
    "video": (
        (
            "文生视频、图生视频和视频编辑能合成一张榜吗？",
            "不能。三张表各自用人类匿名对比打分，分数不能互相换算，也不能换成聊天盲测的分数。",
        ),
        (
            "票数少的相邻名次能当成已经拉开差距吗？",
            "不要。票数写在表上。票数少时，相邻几分常常落在投票起伏里。",
        ),
    ),
    "coding": (
        (
            "WebDev、Agent 和 Terminal-Bench 能互相换算吗？",
            "不能。WebDev 是人类投票的 Arena 分数，Agent 是任务分数，编程智能体指数和解决率又是另外两套刻度。",
        ),
        (
            "智能体榜上的一行就是聊天模型总榜里的同一个名字吗？",
            "不一定。智能体榜上的一行常常是智能体加模型，不要直接当成聊天模型总榜里的同一个名字。",
        ),
    ),
    "image": (
        (
            "Arena 文生图和 Artificial Analysis 文生图是同一场对战吗？",
            "不是。两边都有自己的分数，不能换算。图像编辑和文生图也不是同一场对战。",
        ),
        (
            "生图分数能和视频生成或聊天盲测换算吗？",
            "不能。生图与修图的分数只在各自那一页里比，不能换成聊天盲测或视频生成的分数。",
        ),
    ),
}


def video_kind_labels(boards):
    """Labels for video boards actually present, in VIDEO_BOARD_ORDER."""
    present = set()
    for board in boards or []:
        if board.get("page") != "video":
            continue
        present.add(board.get("key"))
    return [label for key, label in VIDEO_BOARD_ORDER if key in present]


def board_kind_labels(boards, page, order):
    present = set()
    for board in boards or []:
        if board.get("page") != page:
            continue
        present.add(board.get("key"))
    return [label for key, label in order if key in present]


def _day(value):
    return lastmod_day(value)


def top_model_names(board, n=3):
    cols = list((board or {}).get("columns") or [])
    if "模型" not in cols:
        return []
    index = cols.index("模型")
    names = []
    for row in (board or {}).get("rows") or []:
        if index >= len(row):
            continue
        name = str(row[index]).strip()
        if name and name not in names:
            names.append(name)
        if len(names) >= n:
            break
    return names


def _fresh_bits(updated="", tops=None, count=0):
    bits = []
    names = [str(name).strip() for name in (tops or []) if str(name).strip()]
    if names:
        bits.append("当前第一是 " + names[0])
    if count:
        bits.append(f"共 {count} 张")
    day = _day(updated)
    if day:
        bits.append("更新于 " + day)
    return bits


def _with_fresh(base, updated="", tops=None, count=0):
    text = (base or "").strip()
    extra = _fresh_bits(updated, tops, count)
    if not extra:
        return text
    if text and not text.endswith("。"):
        text += "。"
    return text + "，".join(extra) + "。"


def home_title():
    return HOME_TITLE


def home_h1():
    return HOME_H1


def section_title(group):
    return SECTION_TITLE.get(group) or SECTION_H1.get(group) or group


def section_h1(group):
    return SECTION_H1.get(group) or group


def board_title(group, key, title=""):
    text = BOARD_TITLE.get((group, key))
    if text:
        return text
    name = (title or key or "这一页").strip()
    return f"{name} 排名"


def models_title():
    return MODELS_TITLE


def blog_title():
    return BLOG_TITLE


def blog_post_title(title):
    text = (title or "专栏").strip() or "专栏"
    if text.startswith("每周专栏"):
        return text
    return "每周专栏：" + text


def model_title(name):
    text = (name or "模型").strip() or "模型"
    return f"{text} 大模型排名"


def home_description(boards, synced_at=""):
    if not boards:
        return "对照多份公开榜的大模型排名、开源模型排名、视频生成排名、编程与 Agent 排名和生图与修图排名。数据尚未同步；每天 12:00（上海）拉取，失败不填猜测名次。"
    arena = next((b for b in boards if b.get("page") == "rank" and b.get("key") == "arena"), None)
    tops = top_model_names(arena, 1) if arena else []
    base = (
        f"对照 {len(boards)} 张公开榜的大模型排名、开源模型排名、视频生成排名、编程与 Agent 排名和生图与修图排名，"
        "不另算综合名次。每天 12:00（上海）同步，名次变化才记历史快照。"
    )
    return _with_fresh(base, synced_at, tops)


def section_description(group, boards, synced_at=""):
    items = [b for b in boards or [] if b.get("page") == group]
    count = len(items)
    lead = items[0] if items else None
    tops = top_model_names(lead, 1) if lead else []
    updated = synced_at
    if items:
        stamps = [str(b.get("rows_at") or b.get("fetched_at") or "") for b in items]
        stamps = [s for s in stamps if s]
        if stamps:
            updated = max(stamps)
    if group == "rank":
        base = f"模型排名按来源分开，当前 {count} 张，闭源与开放权重都在。各榜分数不能换算。每天中午同步，名次变化才留快照。"
    elif group == "open":
        base = f"开源模型排名当前 {count} 张，只留开放权重。有的页保留总榜原名次，有的页在子集里重排。每天中午同步。"
    elif group == "video":
        kinds = video_kind_labels(items)
        what = "、".join(kinds) if kinds else "视频"
        base = f"视频生成当前 {count} 张，收录{what}的公开名次，不能和聊天榜或开源榜的分数换算。每天中午同步，名次变化才留快照。"
    elif group == "coding":
        kinds = board_kind_labels(items, "coding", CODING_BOARD_ORDER)
        what = "、".join(kinds) if kinds else "编程与 Agent"
        base = f"编程与 Agent 当前 {count} 张，收录{what}的公开名次，不能和聊天榜或开源榜的分数换算。每天中午同步，名次变化才留快照。"
    elif group == "image":
        kinds = board_kind_labels(items, "image", IMAGE_BOARD_ORDER)
        what = "、".join(kinds) if kinds else "生图与修图"
        base = f"生图与修图当前 {count} 张，收录{what}的公开名次，不能和聊天榜、视频榜的分数换算。每天中午同步，名次变化才留快照。"
    else:
        base = "公开榜名次。每天 12:00（上海）同步，名次变化才记历史快照。"
    return _with_fresh(base, updated, tops)


def board_description(group, key, title, rows=None, columns=None, updated=""):
    text = BOARD_DESC.get((group, key))
    if not text:
        name = (title or key or "这一页").strip()
        text = f"{name}：该来源的公开名次。名次或排序用的分数有变化才记快照，不与其他榜换算。"
    board = {"columns": columns or [], "rows": rows or []}
    tops = top_model_names(board, 1) if rows else []
    return _with_fresh(text, updated, tops)


def models_description(count, groups=0, synced_at=""):
    if count <= 0:
        return "按模型查看各公开榜上的名次。现在还没有模型行，本站不另算综合分。"
    if groups:
        base = (
            f"按模型查看各公开榜上的当前名次，现有 {count} 页，按首字分成 {groups} 组。"
            "不同榜的名次不能平均，不另算综合分。"
        )
    else:
        base = f"按模型查看各公开榜上的当前名次，现有 {count} 页。不同榜的名次不能平均，不另算综合分。"
    return _with_fresh(base, synced_at)


def models_letter_title(bucket):
    if bucket == "0-9":
        return "以数字开头的模型"
    if bucket == "other":
        return "其他名称"
    if len(bucket) == 1 and "a" <= bucket <= "z":
        return f"以 {bucket.upper()} 开头的模型"
    return f"以「{bucket}」开头的模型"


def models_letter_description(bucket, count):
    title = models_letter_title(bucket)
    if bucket == "other":
        who = "名称不以字母、数字或汉字开头的模型"
    else:
        who = title
    return f"{who}有 {count} 个。点进名字看各公开榜上的名次，不另算综合分。"


def model_description(name, hits, updated=""):
    titles = []
    for hit in hits or []:
        title = str(hit.get("title") or "").strip()
        if title and title not in titles:
            titles.append(title)
    if not titles:
        return f"{name} 的排名。当前没有可并排的名次，本站不另算综合分。"
    if len(titles) > 3:
        base = f"{name} 在 {len(titles)} 张公开榜上的名次并排。各榜分数不能换算，不另算综合分。"
    else:
        shown = "」、「".join(titles)
        text = f"{name}在「{shown}」上的名次并排。各榜分数不能换算，不另算综合分。"
        if len(text) > 160:
            base = f"{name} 在 {len(titles)} 张公开榜上的名次并排。各榜分数不能换算，不另算综合分。"
        else:
            base = text
    extra = []
    first = next((hit for hit in hits or [] if str(hit.get("rank") or "").strip()), None)
    if first:
        extra.append(f"{first.get('title') or '其中一张榜'}第 {str(first.get('rank')).strip()} 名")
    day = _day(updated)
    if day:
        extra.append("更新于 " + day)
    if extra:
        if not base.endswith("。"):
            base += "。"
        return base + "，".join(extra) + "。"
    return base


def blog_index_description(count=0, latest=""):
    base = "每周一中午按当天已同步的名次写一篇，对照多张榜谁在前面。文章不随后续每日同步改写。"
    extra = []
    if count:
        extra.append(f"现有 {count} 篇")
    day = _day(latest)
    if day:
        extra.append("最近一篇写于 " + day)
    if extra:
        return base + "，".join(extra) + "。"
    return base


def blog_post_description(title, summary, published=""):
    heading = (title or "专栏").strip() or "专栏"
    text = (summary or "").strip()
    if text and not text.startswith(heading):
        base = f"{heading}。{text}"
    else:
        base = text or heading
    day = _day(published)
    if day and day not in base:
        if not base.endswith("。"):
            base += "。"
        return base + "定稿于 " + day + "。"
    return base


def _sections(sections):
    parts = ['<div class="prose">']
    for heading, paragraphs in sections:
        paras = [p for p in paragraphs if p]
        if not paras and not heading:
            continue
        if heading:
            parts.append(f"<h2>{escape(heading)}</h2>")
        for para in paras:
            parts.append(f"<p>{para}</p>")
    parts.append("</div>")
    return "".join(parts)


def _sync_counts(boards):
    counts = {"updated": 0, "same": 0, "failed": 0}
    for board in boards or []:
        counts[_sync_state(board)] += 1
    return counts


def _sync_state(board):
    if board.get("kept_previous") or board.get("error"):
        return "failed"
    if board.get("changed") is False:
        return "same"
    return "updated"


def home_prose(boards, synced_at=""):
    boards = list(boards or [])
    rank = [b for b in boards if b.get("page") == "rank"]
    opened = [b for b in boards if b.get("page") == "open"]
    video = [b for b in boards if b.get("page") == "video"]
    coding = [b for b in boards if b.get("page") == "coding"]
    image = [b for b in boards if b.get("page") == "image"]
    if not boards:
        return _sections([
            ("和单张来源榜的差别", [
                "这里把多份公开榜放在一起对照：模型排名、开源模型排名、视频生成、编程与 Agent、生图与修图各看各的，同一模型在不同榜上的名次不合并成综合分。",
            ]),
            ("同步与历史", [
                "同步定在每天 12:00（上海）。某一张榜的名次或排序用的分数变了，才写入新的历史快照；"
                "来源没变就沿用上一份，拉取失败也不填猜测名次。数据还没到这台机器时，下面不会列出榜单。",
            ]),
        ])
    counts = _sync_counts(boards)
    bits = []
    if counts["updated"]:
        bits.append(f"{counts['updated']} 张榜相对上一份有更新")
    if counts["same"]:
        bits.append(f"{counts['same']} 张来源未变、没有新快照")
    if counts["failed"]:
        bits.append(f"{counts['failed']} 张拉取失败，页面仍是上一份有效名次")
    status = ("这次同步里，" + "，".join(bits) + "。") if bits else ""
    synced = str(synced_at or "").strip()
    when = f"最近一次写入的时间是 {escape(display_time(synced))}。" if synced else ""
    placed = [f"「模型排名」{len(rank)} 张", f"「开源模型排名」{len(opened)} 张"]
    if video:
        placed.append(f"「视频生成」{len(video)} 张")
    if coding:
        placed.append(f"「编程与 Agent」{len(coding)} 张")
    if image:
        placed.append(f"「生图与修图」{len(image)} 张")
    extra_bits = []
    if video:
        kinds = video_kind_labels(video)
        if kinds == ["文生视频"]:
            extra_bits.append("文生视频的分数只在视频生成那一页里比")
        elif kinds:
            extra_bits.append("、".join(kinds) + "的分数各自只在自己那一页里比，不能互相换算，也不能换成聊天盲测的分数")
        else:
            extra_bits.append("视频生成的分数只在各自那一页里比，不能换成聊天盲测的分数")
    if coding:
        extra_bits.append("编程与 Agent 的分数只在各自那一页里比，不能换成聊天盲测的分数")
    if image:
        extra_bits.append("生图与修图的分数只在各自那一页里比，不能换成聊天盲测或视频生成的分数")
    if extra_bits:
        contrast = (
            "同一模型在聊天盲测、综合指数、学术表和其他专项榜上的位置经常不同；"
            "模型页只把各榜已经列出的名次并排，不另算综合名次。"
            + "。".join(extra_bits) + "。"
        )
        if video and not coding and not image:
            kinds = video_kind_labels(video)
            if kinds == ["文生视频"]:
                contrast = (
                    "同一模型在聊天盲测、综合指数、学术表和文生视频上的位置经常不同；"
                    "模型页只把各榜已经列出的名次并排，不另算综合名次。"
                    "文生视频的分数只在视频生成那一页里比。"
                )
            elif kinds:
                joined = "、".join(kinds)
                contrast = (
                    "同一模型在聊天盲测、综合指数、学术表和视频生成上的位置经常不同；"
                    "模型页只把各榜已经列出的名次并排，不另算综合名次。"
                    f"{joined}的分数各自只在自己那一页里比，不能互相换算，也不能换成聊天盲测的分数。"
                )
            else:
                contrast = (
                    "同一模型在聊天盲测、综合指数、学术表和视频生成上的位置经常不同；"
                    "模型页只把各榜已经列出的名次并排，不另算综合名次。"
                    "视频生成的分数只在各自那一页里比，不能换成聊天盲测的分数。"
                )
    else:
        contrast = (
            "同一模型在盲测、综合指数和学术表上的位置经常不同；"
            "模型页只把各榜已经列出的名次并排，不另算综合名次。"
        )
    return _sections([
        ("和单张来源榜的差别", [
            "这里同时放着" + "、".join(placed) + "，"
            "用来对照不同来源，而不是代替其中任何一张来源榜。" + contrast,
        ]),
        ("同步与历史", [
            "同步时间是每天 12:00（上海）。一张榜只有在名次或排序用的分数相对上一份发生变化时，"
            "才写入新的历史快照；来源没变就沿用上一份，拉取失败也不填猜测名次。"
            "卡片上的「已同步」「来源未变，沿用上一份」「本次拉取失败，仍是上一份」分别对应这三种结果。",
            (when + status).strip(),
        ]),
    ])


def _titles(boards):
    out = []
    for board in boards:
        title = str(board.get("title") or board.get("key") or "").strip()
        if title:
            out.append(title)
    return out


def section_prose(group, boards):
    boards = list(boards or [])
    items = [b for b in boards if b.get("page") == group]
    names = "、".join(escape(title) for title in _titles(items))
    if group == "rank":
        measures = [escape(RANK_MEASURE[b["key"]]) + "。" for b in items if b.get("key") in RANK_MEASURE]
        if measures:
            measure_lead = "这些表测的不是一件事，分数只在同一张表里比大小。"
        else:
            measure_lead = "每张表的分数只在自己表里比，不能跨榜换算。"
        shared = _shared_note(items, boards, other_page="open")
        listing = f"当前有：{names}。" if names else "这一栏还没有榜。"
        return _sections([
            ("这一栏收什么", [
                "模型排名是各来源的总榜或综合榜，闭源和开放权重都在，顺序跟随来源。" + listing,
                measure_lead,
                *measures,
                shared,
            ]),
            ("名次不要跨榜换算", [
                "分数刻度不同，不能把这一栏的第 1 名换成开源模型排名里的第 1 名。"
                "点模型名，看的是它在本站其他榜上已经写出的位置，不是把这些名次再合成一个。",
            ]),
            ("更新节奏", [
                "每天 12:00（上海）拉一次。名次或排序用的分数变了，回溯里才会多一个时间点；"
                "卡片写「来源未变」就是没有新快照。拉取失败的榜继续显示上一份有效行。",
            ]),
        ])
    if group == "open":
        rules = [escape(OPEN_RULE[b["key"]]) + "。" for b in items if b.get("key") in OPEN_RULE]
        unknown = [
            escape(str(b.get("title") or b.get("key")))
            for b in items
            if b.get("key") not in OPEN_RULE and (b.get("title") or b.get("key"))
        ]
        rules.extend(name + "的名次规则见该页说明。" for name in unknown)
        rule_text = "各页处理名次的方式不一样。" if rules else "进每一页先看它怎么处理名次。"
        rank_n = sum(1 for b in boards if b.get("page") == "rank")
        cross = ""
        if rank_n:
            cross = (
                f"模型排名栏目另有 {rank_n} 张。两边都出现的名字，要先分清那张榜是保留原名次、"
                "在子集里重排，还是和模型排名同一张表，再决定能不能比较。"
            )
        listing = f"当前有：{names}。" if names else "这一栏还没有榜。"
        return _sections([
            ("这一栏收什么", [
                "只讨论开放权重。" + listing,
                rule_text,
                *rules,
            ]),
            ("和模型排名怎么一起看", [
                cross or "模型排名栏目目前没有页。开源页自己的名次规则写在上面，不要和别的站的第 1 名直接比。",
            ]),
            ("更新节奏", [
                "也是每天 12:00（上海）同步。没变的榜不复制一份相同名次，拉取失败的榜继续显示上一份有效行。",
            ]),
        ])
    if group == "video":
        listing = f"当前有：{names}。" if names else "这一栏还没有榜。"
        kinds = video_kind_labels(items)
        if kinds == ["文生视频"] or not kinds:
            lead = "视频生成收的是文生视频模型的公开排名，不是聊天模型总榜。"
            measure = (
                "排序用的是人类匿名对比两段生成视频后的 Arena 分数。这个分数只在同一张表里比大小，"
                "不能换成模型排名里的盲测分数、智力指数或学术平均分。"
            )
            apart = (
                "聊天模型的名次在<a href=\"/rank\">模型排名</a>，开放权重在<a href=\"/open\">开源模型排名</a>。"
                "这些分数都不能和文生视频换算。同一个名字如果也出现在那些榜上，仍是另一场对战。"
            )
        else:
            joined = "、".join(kinds)
            lead = f"视频生成收的是{joined}的公开排名，不是聊天模型总榜。"
            measure = (
                "每一张表各自用人类匿名对比两段视频后的 Arena 分数排序。"
                f"分数只在同一张表里比大小，{joined}之间不能换算，"
                "也不能换成模型排名里的盲测分数、智力指数或学术平均分。"
            )
            apart = (
                "聊天模型的名次在<a href=\"/rank\">模型排名</a>，开放权重在<a href=\"/open\">开源模型排名</a>。"
                f"这些分数都不能和{joined}换算。同一个名字如果也出现在那些榜上，仍是另一场对战。"
            )
        return _sections([
            ("这一栏收什么", [
                lead + listing,
                measure,
            ]),
            ("和聊天榜怎么分开看", [
                apart,
                "票数写在表上。票数少时，相邻几分常常落在投票起伏里，不要当成已经拉开差距。",
            ]),
            ("更新节奏", [
                "每天 12:00（上海）拉一次。名次或 Arena 分数变了，回溯里才会多一个时间点；"
                "卡片写「来源未变」就是没有新快照。拉取失败的榜继续显示上一份有效行。",
            ]),
        ])
    if group == "coding":
        listing = f"当前有：{names}。" if names else "这一栏还没有榜。"
        kinds = board_kind_labels(items, "coding", CODING_BOARD_ORDER)
        joined = "、".join(kinds) if kinds else "编程与 Agent"
        return _sections([
            ("这一栏收什么", [
                f"编程与 Agent 收的是{joined}的公开排名，不是聊天模型总榜。" + listing,
                "每一张表用自己的分数排序。WebDev 是人类投票的 Arena 分数，Agent 是任务分数，"
                "编程智能体指数和 Terminal-Bench 解决率又是另外两套刻度。分数只在同一张表里比大小，不能互相换算。",
            ]),
            ("和聊天榜怎么分开看", [
                "聊天模型的名次在<a href=\"/rank\">模型排名</a>，开放权重在<a href=\"/open\">开源模型排名</a>。"
                f"这些分数都不能和{joined}换算。同一个名字如果也出现在那些榜上，仍是另一场评测。",
                "智能体榜上的一行常常是智能体加模型，不要把它直接当成聊天模型总榜里的同一个名字。",
            ]),
            ("更新节奏", [
                "每天 12:00（上海）拉一次。名次或排序用的分数变了，回溯里才会多一个时间点；"
                "卡片写「来源未变」就是没有新快照。拉取失败的榜继续显示上一份有效行。",
            ]),
        ])
    if group == "image":
        listing = f"当前有：{names}。" if names else "这一栏还没有榜。"
        kinds = board_kind_labels(items, "image", IMAGE_BOARD_ORDER)
        joined = "、".join(kinds) if kinds else "生图与修图"
        return _sections([
            ("这一栏收什么", [
                f"生图与修图收的是{joined}的公开排名，不是聊天模型总榜。" + listing,
                "Arena 表用人类匿名对比后的分数，Artificial Analysis 表用自己的 Elo。"
                f"分数只在同一张表里比大小，{joined}之间不能换算，也不能换成视频生成或聊天盲测的分数。",
            ]),
            ("和聊天榜、视频榜怎么分开看", [
                "聊天模型的名次在<a href=\"/rank\">模型排名</a>，视频生成在<a href=\"/video\">视频生成</a>。"
                f"这些分数都不能和{joined}换算。同一个名字如果也出现在那些榜上，仍是另一场对战。",
                "票数或出场次数写在表上。次数少时，相邻几分常常落在起伏里，不要当成已经拉开差距。",
            ]),
            ("更新节奏", [
                "每天 12:00（上海）拉一次。名次或排序用的分数变了，回溯里才会多一个时间点；"
                "卡片写「来源未变」就是没有新快照。拉取失败的榜继续显示上一份有效行。",
            ]),
        ])
    return _sections([
        ("这一栏收什么", ["按来源分开。点进一张榜看名次，点模型名看它在各榜的位置。"]),
    ])


def _shared_note(items, boards, other_page):
    other = [b for b in boards if b.get("page") == other_page]
    same, arena_pages, aa_pages, rest = [], [], [], []
    for board in items:
        key = board.get("key")
        if not any(item.get("key") == key for item in other):
            continue
        title = "「" + escape(str(board.get("title") or key or "")) + "」"
        if key == "huggingface":
            same.append(title)
        elif key == "arena":
            arena_pages.append(title)
        elif key == "artificial-analysis":
            aa_pages.append(title)
        elif title:
            rest.append(title)
    bits = []
    if arena_pages:
        bits.append("、".join(arena_pages) + "的开源页去掉闭源行，名次列仍是总榜原号")
    if aa_pages:
        bits.append("、".join(aa_pages) + "的开源页只留开放权重，并按智力指数重排")
    if same:
        bits.append("、".join(same) + "在开源栏目是同一张表，不是另一套分数")
    if rest:
        bits.append("、".join(rest) + "在开源栏目另有一页，以那一页的说明为准")
    if not bits:
        return ""
    return "其中" + "；".join(bits) + "。"


def _guide(group, key, title):
    text = BOARD_GUIDE.get((group, key))
    if text:
        return text
    name = (title or key or "这一页").strip()
    return f"{name}只列出该来源当次公开的名次和主分，不和其他榜换算。"


def _first_row_sentence(group, key, columns, rows, viewing, failed):
    cols = list(columns or [])
    body = list(rows or [])
    if viewing:
        prefix = "这份快照的第一行"
    elif failed:
        prefix = "上一份有效数据的第一行"
    else:
        prefix = "当前表的第一行"
    if not body:
        if viewing:
            return "这份快照里没有名次行。页面不另补猜测名次。"
        if failed:
            return "本次拉取没有拿到名次，页面不另补猜测名次。"
        return "这次没有可显示的名次行。页面不另补猜测名次。"
    model_at = next((i for i, col in enumerate(cols) if col == "模型"), None)
    rank_at = next((i for i, col in enumerate(cols) if col in ("排名", "总榜名次")), None)
    score_at = score_index(cols)
    row = body[0]
    name = str(row[model_at]).strip() if model_at is not None and model_at < len(row) else ""
    rank = str(row[rank_at]).strip() if rank_at is not None and rank_at < len(row) else ""
    score_name = cols[score_at] if score_at is not None else ""
    score = str(row[score_at]).strip() if score_at is not None and score_at < len(row) else ""
    if name:
        sentence = f"{prefix}是 {name}"
        extras = []
        if rank:
            extras.append(f"名次 {rank}")
        if score and score_name:
            extras.append(f"{score_name} {score}")
        if extras:
            sentence += "，" + "，".join(extras)
        sentence += f"。共 {len(body)} 行。"
    else:
        sentence = f"{prefix}没有可读的模型名。共 {len(body)} 行。"
    parsed = parse_rank_value(rank) if rank else None
    if parsed is not None and parsed != 1 and (group, key) in {("open", "arena"), ("open", "benchlm")}:
        sentence += "这一行的名次不是 1，名次列沿用来源编号，不是本页从 1 重新数。"
    if failed and not viewing:
        sentence += "本次拉取没有写成新快照。"
        return sentence
    if score_name:
        what = f"名次或「{score_name}」"
    else:
        what = "名次"
    if viewing:
        sentence += f"它能被单独留下，是因为当时{what}相对更早一份有变化。"
    else:
        sentence += f"只有{what}相对上一份有变化，才会多一份历史快照。"
    return sentence


def _other_video_sentence(key, boards):
    parts = []
    for board in boards or []:
        if board.get("page") != "video" or board.get("key") == key:
            continue
        other = str(board.get("key") or "")
        title = escape(str(board.get("title") or other))
        parts.append(f'<a href="/video/{escape(other)}">{title}</a>')
    if not parts:
        return ""
    return "同一栏目的其他表是" + "、".join(parts) + "。那些 Arena 分数不能和这一页换算。"


def _chat_arena_sentence(boards, kind):
    match = next((b for b in boards or [] if b.get("page") == "rank" and b.get("key") == "arena"), None)
    if not match:
        return f"模型排名里的聊天盲测是另一场对战，分数不能和这张{kind}表换算。"
    title = escape(str(match.get("title") or "聊天盲测"))
    return (
        f'聊天盲测在本站另有<a href="/rank/arena">{title}</a>。'
        f"那是文字回答的投票分数，和这张{kind}表不是同一场对战，不能换算。"
    )


def _video_cross_sentence(boards):
    videos = [b for b in boards or [] if b.get("page") == "video"]
    if len(videos) == 1 and videos[0].get("key") == "arena":
        video_title = escape(str(videos[0].get("title") or "文生视频"))
        return f'文生视频是另一张表，见<a href="/video/arena">{video_title}</a>，分数不能和这一页换算。'
    if not videos:
        return ""
    parts = []
    for board in videos:
        other = str(board.get("key") or "")
        title = escape(str(board.get("title") or other))
        parts.append(f'<a href="/video/{escape(other)}">{title}</a>')
    return "视频生成另有" + "、".join(parts) + "，那些分数不能和这一页换算。"


def _page_cross_sentence(boards, page, label):
    items = [b for b in boards or [] if b.get("page") == page]
    if not items:
        return ""
    parts = []
    for board in items:
        other = str(board.get("key") or "")
        title = escape(str(board.get("title") or other))
        parts.append(f'<a href="/{escape(page)}/{escape(other)}">{title}</a>')
    return f"{label}另有" + "、".join(parts) + "，那些分数不能和这一页换算。"


def _other_page_sentence(page, key, boards):
    parts = []
    for board in boards or []:
        if board.get("page") != page or board.get("key") == key:
            continue
        other = str(board.get("key") or "")
        title = escape(str(board.get("title") or other))
        parts.append(f'<a href="/{escape(page)}/{escape(other)}">{title}</a>')
    if not parts:
        return ""
    return "同一栏目的其他表是" + "、".join(parts) + "。那些分数不能和这一页换算。"


def _sibling_paragraph(group, key, boards):
    if group == "video":
        labels = dict(VIDEO_BOARD_ORDER)
        kind = labels.get(key) or "视频"
        chat = _chat_arena_sentence(boards, kind)
        others = _other_video_sentence(key, boards)
        return chat + others
    if group == "coding":
        labels = dict(CODING_BOARD_ORDER)
        kind = labels.get(key) or "编程"
        chat = _chat_arena_sentence(boards, kind)
        others = _other_page_sentence("coding", key, boards)
        return chat + others
    if group == "image":
        labels = dict(IMAGE_BOARD_ORDER)
        kind = labels.get(key) or "图像"
        chat = _chat_arena_sentence(boards, kind)
        others = _other_page_sentence("image", key, boards)
        video = _video_cross_sentence(boards)
        return chat + others + video
    other = "open" if group == "rank" else "rank"
    match = next((b for b in boards or [] if b.get("page") == other and b.get("key") == key), None)
    if not match:
        return ""
    href = "/" + escape(str(other)) + "/" + escape(str(key))
    title = escape(str(match.get("title") or key))
    if key == "huggingface":
        where = "开源模型排名" if other == "open" else "模型排名"
        return f"同一张表的另一入口在<a href=\"{href}\">{where}</a>。"
    if key == "arena":
        if group == "rank":
            extra = "Elo 是同一列；那一页去掉闭源行，并保留总榜原名次。"
        else:
            extra = "Elo 是同一列；这一页去掉了闭源行，那一页是含闭源模型的总榜。"
        text = f"同一来源在本站还有<a href=\"{href}\">{title}</a>。{extra}"
        if group == "rank":
            text += _video_cross_sentence(boards)
            text += _page_cross_sentence(boards, "coding", "编程与 Agent")
            text += _page_cross_sentence(boards, "image", "生图与修图")
        return text
    if key == "artificial-analysis":
        if group == "rank":
            extra = "智力指数刻度相同；那一页只留开放权重，并按指数重排。"
        else:
            extra = "智力指数刻度相同；这一页只留开放权重，那一页包含闭源模型。"
        return f"同一来源在本站还有<a href=\"{href}\">{title}</a>。{extra}"
    return (
        f"同一来源在本站还有<a href=\"{href}\">{title}</a>。"
        "两页是否同一套名次，以那一页开头的说明为准。"
    )


def board_prose(group, key, title, columns, rows, viewing=False, failed=False, boards=None):
    guide = escape(_guide(group, key, title))
    sibling = _sibling_paragraph(group, key, boards)
    lead = escape(_first_row_sentence(group, key, columns, rows, viewing, failed))
    if not rows:
        second = "这份快照没有名次行" if viewing else "这次没有名次行"
    elif viewing:
        second = "这份快照的第一行"
    elif failed:
        second = "表上仍是上一份"
    else:
        second = "这张表现在的第一行"
    return _sections([
        ("这一页在测什么", [guide, sibling]),
        (second, [lead]),
    ])


def models_prose(count, groups=0):
    if count <= 0:
        return _sections([
            ("这一页是什么", [
                "按模型把各榜里出现过的名字收成目录。点进去是本站页面，名次来自那些榜的当前表，不另做加权总分。",
                "现在还没有模型行。同步完成、榜单里有「模型」列之后，这里才会按首字分组列出名字。",
            ]),
        ])
    grouped = f"下面按首字母或首字分成 {groups} 组。" if groups else "下面按首字母或首字分组。"
    return _sections([
        ("这一页是什么", [
            f"按模型把各榜里出现过的名字收成目录，当前 {count} 页。{grouped}"
            "点进一组再点名字。名字页是本站页面，名次来自那些榜已经列出的数字，不另做加权总分。",
        ]),
        ("为什么会有好几个名次", [
            "每张榜的排序字段不同，开源页还可能删行或重排。组里卡片上的「共 N 个榜」只表示出现了几次，这些名次不能平均。"
            "写法只差空格、连字符或大小写的，会并到同一页。",
            "每天 12:00（上海）同步。某张榜当天没变或拉取失败时，模型页仍显示那一页沿用的上一份。",
        ]),
    ])


def models_letter_prose(bucket, count):
    title = escape(models_letter_title(bucket))
    if bucket == "other":
        lead = f"这一组是名称不以字母、数字或汉字开头的模型，共 {count} 个。"
    else:
        lead = f"这一组是{title}，共 {count} 个。"
    return _sections([
        ("这一组", [
            lead + "点进名字看它在各榜上的名次。这些名次不能平均，不另做加权总分。",
            "写法只差空格、连字符或大小写的，已经并到同一页。回到全部分组，从目录页再选一组即可。",
        ]),
    ])


def _hit_bits(hit):
    title = escape(str(hit.get("title") or "未命名榜"))
    rank = str(hit.get("rank") if hit.get("rank") is not None else "").strip()
    score = str(hit.get("score") if hit.get("score") is not None else "").strip()
    score_label = str(hit.get("score_label") or "").strip()
    bit = title
    if rank:
        bit += f" 第 {escape(rank)} 名"
    else:
        bit += "有一行，但没有名次数字"
    if score and score_label:
        bit += f"（{escape(score_label)} {escape(score)}）"
    elif score:
        bit += f"（主分 {escape(score)}）"
    return bit


def _hit_state(hit):
    if hit.get("kept_previous") or hit.get("error"):
        return "failed"
    if hit.get("changed") is False:
        return "same"
    return "updated"


def _cross_board_note(hits):
    open_keys = {hit.get("key") for hit in hits if hit.get("page") == "open"}
    rank_keys = {hit.get("key") for hit in hits if hit.get("page") == "rank"}
    bits = []
    if "arena" in open_keys:
        bits.append("Arena 的开源名次是总榜原号，空号是去掉的闭源模型")
    if "benchlm" in open_keys:
        bits.append("BenchLM 的名次是总榜原号")
    if "artificial-analysis" in open_keys:
        bits.append("Artificial Analysis 的开源名次是开放权重里按智力指数重排的")
    if "opencompass" in open_keys:
        bits.append("司南名次是开源子集里按平均分重排的")
    if "huggingface" in open_keys and "huggingface" in rank_keys:
        bits.append("Hugging Face 在两个栏目是同一张表")
    if not bits:
        return "开源榜和模型排名用的不是同一套名次，先看各榜页怎么编号。"
    return "对照时注意：" + "；".join(bits) + "。"


def model_prose(name, hits, aliases=None):
    hits = list(hits or [])
    safe = escape(name)
    if not hits:
        return _sections([
            ("各榜上的位置", [f"{safe} 当前没有可显示的榜单行。不另算综合分。"]),
        ])
    grouped = {}
    order = []
    for hit in hits:
        label = str(hit.get("label") or "榜单")
        if label not in grouped:
            order.append(label)
            grouped[label] = []
        grouped[label].append(hit)
    sentences = []
    for label in order:
        parts = [_hit_bits(hit) for hit in grouped[label]]
        sentences.append(f"在{escape(label)}里，" + "；".join(parts) + "。")
    reading = []
    ranks = []
    for hit in hits:
        value = parse_rank_value(hit.get("rank"))
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if value != int(value):
            continue
        ranks.append(int(value))
    if len(set(ranks)) >= 2:
        reading.append(
            f"这些名次从第 {min(ranks)} 到第 {max(ranks)}，跨度来自不同的榜，不是同一张表里的升降。"
        )
    labels = {str(hit.get("label") or "") for hit in hits}
    if "模型排名" in labels and "开源模型排名" in labels:
        note = _cross_board_note(hits)
        if note:
            reading.append(note)
    elif len(hits) == 1:
        reading.append("目前只在这一张榜上出现。其他榜没有这个名字，只说明那些名单未收录，不是本站把它删掉。")
    elif len(labels) == 1:
        reading.append("同一栏目里名次不同，是因为各榜的排序字段不一样，不是数据互相矛盾。")
    if "视频生成" in labels and labels - {"视频生成"}:
        note = _video_rank_note(hits)
        if note:
            reading.append(note)
    if "编程与 Agent" in labels and labels - {"编程与 Agent"}:
        reading.append("编程与 Agent 的名次来自另一场评测，不能和聊天榜或开源榜的名次当成同一套。")
    if "生图与修图" in labels and labels - {"生图与修图"}:
        reading.append("生图与修图的名次来自另一场评测，不能和聊天榜、开源榜或视频生成的名次当成同一套。")
    states = {_hit_state(hit) for hit in hits}
    if states == {"same"}:
        reading.append("这些榜最近一次同步都是来源未变，名次仍是上一份快照。")
    elif "failed" in states and states <= {"failed", "same"}:
        reading.append("其中有榜本次拉取失败，对应名次仍是该页保留的上一份有效数据。")
    elif states == {"updated"}:
        reading.append("这些榜在最近一次同步里名次有更新。")
    elif "updated" in states and ("same" in states or "failed" in states):
        reading.append("有的榜这次名次有更新，有的榜没有新快照，各行的时间并不相同。")
    alias_list = [str(item) for item in (aliases or []) if str(item).strip() and str(item) != name]
    alias_para = ""
    if alias_list:
        alias_para = (
            "来源里的写法还有：" + "、".join(escape(item) for item in alias_list) + "。"
            "这些写法并成同一页，名次不取平均。"
        )
    intro = f"{safe} 出现在 {len(hits)} 张榜上。各榜分数不能换算，这一页不另算综合分。"
    sections = [("各榜上的位置", [intro, *sentences, alias_para])]
    if reading:
        sections.append(("这些名次怎么一起看", reading))
    return _sections(sections)


def _video_rank_note(hits):
    keys = [hit.get("key") for hit in hits or [] if hit.get("page") == "video"]
    labels = [label for key, label in VIDEO_BOARD_ORDER if key in keys]
    if not labels:
        if any(hit.get("page") == "video" for hit in hits or []):
            labels = ["视频生成"]
        else:
            return ""
    return "、".join(labels) + "的名次来自另一场投票，不能和聊天榜或开源榜的名次当成同一套。"


def retired_model_description(name):
    text = f"{name} 已不在当前各榜。这一页只引用已保存快照，不补当前名次。"
    if len(text) > 160:
        return "该模型已不在当前各榜。这一页只引用已保存快照，不补当前名次。"
    return text


def retired_model_prose(name, count):
    safe = escape(name)
    if count <= 0:
        return _sections([
            ("这一页是什么", [
                f"{safe} 这个地址以前对应榜上的一行，当前各榜的表里已经没有它。",
                "已保存的快照里没有可引用的名次，本站不另补一个当前排名。",
                '要看仍在榜上的模型，去<a href="/models">按模型查看</a>。',
            ]),
        ])
    return _sections([
        ("这一页是什么", [
            f"{safe} 这个地址以前对应榜上的一行，当前各榜的表里已经没有它。",
            f"下面 {count} 条是本站已保存快照里，它最后一次还在该榜上时的记录。"
            "这些数字不是现在的名次，本站也不另补一个当前排名。",
            '要看仍在榜上的模型，去<a href="/models">按模型查看</a>。',
        ]),
    ])


def blog_index_prose(count):
    if count <= 0:
        return _sections([
            ("专栏写什么", [
                "专栏还没有文章。每周一中午同步之后写一篇，只用当时已经落在磁盘上的名次，不补后来的变化，也不编造分数。",
                "一篇里会并排提到盲测、智力指数和开放权重；磁盘上已有视频生成、编程与 Agent、生图与修图榜时，新的一篇也会写这些榜。全表和历史快照仍在各榜页。",
            ]),
        ])
    return _sections([
        ("专栏写什么", [
            "每周一中午的同步之后写一篇，只用当时已经落在磁盘上的名次，不补后来的变化，也不编造分数。"
            "新的一篇并排看盲测、智力指数、能力指数、开放权重，以及当时已经落盘的视频生成、编程与 Agent、生图与修图榜，不是把某一张来源榜再贴一遍。",
            f"下面 {count} 篇。摘要里的名字和名次以那一期写入时的数据为准，之后的每日同步不会改这篇文章。"
            "要查全表和历史快照，进对应榜单页。",
        ]),
    ])


def faq_html(items):
    rows = [(q, a) for q, a in (items or []) if q and a]
    if not rows:
        return ""
    parts = ['<div class="prose faq">', "<h2>常见问题</h2>"]
    for question, answer in rows:
        parts.append(f"<h3>{escape(question)}</h3>")
        parts.append(f"<p>{escape(answer)}</p>")
    parts.append("</div>")
    return "".join(parts)


def faq_items(group=""):
    if not group:
        return HOME_FAQ
    return SECTION_FAQ.get(group) or ()


def related_boards_html(group, key, boards):
    items = list(boards or [])
    same = []
    cross = []
    for board in items:
        page = str(board.get("page") or "")
        other = str(board.get("key") or "")
        title = str(board.get("title") or other).strip()
        if not page or not other or not title:
            continue
        href = f"/{page}/{other}"
        if page == group and other == key:
            continue
        link = f'<a href="{escape(href)}">{escape(title)}</a>'
        if page == group:
            same.append(link)
        elif page in ("rank", "open", "video", "coding", "image"):
            if (group, key) == ("rank", "huggingface") and (page, other) == ("open", "huggingface"):
                cross.append(link)
            elif (group, key) == ("open", "huggingface") and (page, other) == ("rank", "huggingface"):
                cross.append(link)
            elif other == key or (group in ("rank", "open") and page in ("rank", "open") and other in ("arena", "artificial-analysis", "huggingface")):
                cross.append(link)
            elif group == "rank" and key == "arena" and page in ("video", "coding", "image") and other in ("arena", "webdev"):
                cross.append(link)
            elif group in ("video", "coding", "image") and page == "rank" and other == "arena":
                cross.append(link)
            elif group == "image" and page == "video" and other == "arena":
                cross.append(link)
    bits = []
    if same:
        bits.append("同一栏目：" + "、".join(same))
    if cross:
        bits.append("对照着看：" + "、".join(cross))
    if not bits:
        return ""
    return (
        '<div class="prose related">'
        "<h2>相关榜单</h2>"
        "<p>这些页的分数不能和本页换算，只适合对照同一模型在不同评测里的位置。</p>"
        + "".join(f"<p>{bit}。</p>" for bit in bits)
        + "</div>"
    )


def blog_post_note(published):
    text = str(published or "").strip()
    if not text:
        return ""
    return (
        f'<p class="muted">这一期定稿于 {escape(column_time(text))}。'
        "之后每天中午的同步不会回改这篇文章；当天之后的名次以各榜页为准。</p>"
    )
