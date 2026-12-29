"""Measure exact whole-code recall and false matches without changing ranking."""
from collections import Counter
from general.expand import DATA
from general.eval_cursor import records, spans
from general.review import OUT, read


def main():
    public = list(records())
    controls = {
        "public":public,
        "spans":[(k,t) for _,k,t in spans(public)],
        "personal":[(r["keys"],r["raw"][0]) for r in read(OUT/"4b/ranked.jsonl")
                    if not r["edited"] and not r["manual"] and r["suggestion"]==r["raw"][0]],
        "reviewed":[(r["keys"],r["review_target"]) for r in read(OUT/"4b/audit-v1.jsonl")
                    if r["review"] in ("accept","correct")],
    }
    probes = {k:set() for group in controls.values() for k,_ in group}
    freq = Counter()
    def add(k,t):
        freq[k]+=1
        if k in probes:
            probes[k].add(t)
    def report(name):
        for lo,hi in [(2,3),(4,4),(5,24)]:
            counts = Counter(n for k,n in freq.items() if 2*lo <= len(k) <= 2*hi)
            print(name,lo,hi,"keys",sum(counts.values()),"unique",counts[1],"max",max(counts,default=0))
        for group,rows in controls.items():
            print(group,len(rows),Counter((len(k)//2,"same" if t in probes[k] else "different")
                    for k,t in rows if probes[k]))
    with (DATA/"poetry.tsv").open() as lines:
        for line in lines:
            _,k,t = line.rstrip().split("\t")
            add(k,t)
    report("poetry")
    for line in (DATA/"extra.tsv").open():
        source,k,t=line.rstrip().split("\t")
        if source in {"idiom","THUOCL_chengyu"}:
            add(k,t)
    report("poetry+idiom")

if __name__=="__main__":
    main()
