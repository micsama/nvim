"""X3. Prepare topical everyday prose, search queries and restaurant reviews."""
from collections import Counter, defaultdict
import csv
import json
import random
import re

import numpy as np

from training.corpus import causal_data as data, modern
from training.corpus.domain_data import ABC, DEST as DOMAINS, KNOWN, split_for
from training.corpus.key_switch_data import word_breaker
from training.corpus.prepare import convert
from training.model.key_actions import OUT, START

SOURCE = modern.DATA/"everyday"
DEST = OUT.parent/"everyday"
TOPICS = {
    "office": "申请|报名|通知|会议|流程|资料|发票|报销|提交|审核|签字|表格|审批|材料|工作|员工|上班|合同|办理|手续|证明|单位|邮件|招聘|打印|证件|政策|订单|查询|售后",
    "home": "家具|装修|洗衣|厨房|清洗|地板|瓷砖|门窗|卧室|卫生间|涂料|房子|房屋|玻璃|冰箱|空调|衣服|鞋子|布料|地面|房间|清理|安装|面板|卫生|楼房|水管|照明|租房|物业|家用",
    "device": "电脑|键盘|摄像|显示|鼠标|硬盘|苹果|相机|屏幕|耳机|内存|无线|电池|笔记本|路由|显卡|数码|充电|蓝牙|手机|配件|机型|芯片|平板|电视|传感器|设备|电源|网卡",
    "software": "系统|更新|程序|设置|升级|教程|文件|链接|网站|浏览器|配置|软件|代码|服务器|网页|视频|数据|界面|应用|输入|账号|账户|网络|下载|登录|注册|窗口|微信|淘宝|支付宝|功能|刷新|插件|开发",
    "shop": "价格|质量|性价比|款式|款型|型号|品牌|商家|购物|买|卖|商品|快递|退货|换货|物流|外卖|超市|退换|便宜|实惠|网购|实体店|包邮|保修",
}


def documents():
    topics = {g: re.compile(p) for g, p in TOPICS.items()}
    queries = {}
    for line in (SOURCE/"queries.train.tsv").open():
        qid, text = line.split("\t", 1)
        for group, topic in topics.items():
            if topic.search(text):
                queries[qid] = group, split_for("query/"+qid)
                yield *queries[qid], "query", text
                break

    # Keep a passage on the same side as its query. Skip cross-split matches.
    passages = {}
    for line in (SOURCE/"qrels.retrieval.train.tsv").open():
        qid, pid = line.split()
        if qid in queries:
            group, split = queries[qid]
            if passages.setdefault(pid, (group, split))[1] != split:
                passages[pid] = group, "test"
    with (SOURCE/"collection.tsv").open() as f:
        for line in f:
            pid, text = line.split("\t", 1)
            if pid in passages:
                yield *passages[pid], "prose", re.sub(r"<[^>]*>", "。", text)
    with (SOURCE/"asap-train.csv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            yield "reviews", split_for("review/"+row["id"]), "review", row["review"]


def prepare():
    DEST.mkdir(exist_ok=True)
    held = {r["targets"][0] for split in ("dev", "test")
            for r in map(json.loads, (DOMAINS/(split+".jsonl")).open())}
    data.initialize(held)
    rng = random.Random(206)
    segment = word_breaker(modern.DATA/"sources/jieba/jieba-dict.txt")
    pools = defaultdict(list)
    seen = set()
    counts, chars = Counter(), Counter()
    buffers = defaultdict(bytearray)
    for group, split, source, text in documents():
        if split == "test":
            continue
        parts = [t for t in modern.clauses([text]) if KNOWN.issuperset(t)
                 and t not in seen and not data.overlaps(t)]
        if split == "dev":
            if parts:
                pools[source].append(rng.choice(parts))
            continue
        for t in parts:
            if t in seen:
                continue
            seen.add(t)
            width = next(n for n in data.WIDTHS if n >= len(t))
            row = (chr(START)+t.translate(data.translate)).encode("utf-16le")
            buffers[group, width].extend(row.ljust((width+1)*2, b"\0"))
            counts[group] += 1
            chars[group] += len(t)
    print("windows", sum(counts.values()), dict(counts))
    print("characters", sum(chars.values()), dict(chars))
    np.savez(DEST/"mix.npz", **{f"{g}-{w}": np.frombuffer(b, "<i2").reshape(-1, w+1)
                               for (g, w), b in buffers.items()})
    # One public validation sample per document at most. All training rows stay available.
    with (DEST/"daily.jsonl").open("w") as out:
        for source, pool in pools.items():
            rng.shuffle(pool)
            n = 0
            for text in pool:
                if text in seen or not 5 <= len(text) <= 16:
                    continue
                starts = [i for i in segment(text) if 2 <= len(text)-i <= 8]
                i = rng.choice(starts) if starts and rng.random() < .5 else 0
                left, word = text[:i], text[i:]
                try:
                    raw = convert(text)["keys"][2*i:]
                    ABC.align(left, raw, word)
                except ValueError:
                    continue
                seen.add(text)
                print(json.dumps(dict(group=source, left=left, keys=raw, targets=[word]),
                                 ensure_ascii=False), file=out)
                n += 1
                if n == 1500:
                    break
            print(source, "validation", n)


if __name__ == "__main__":
    prepare()
