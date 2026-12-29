"""Summarize local trial differences without treating space as a correct label."""
from collections import Counter
from general.review import LOG, read


def summary(events):
    selected, outcomes, disagreements = Counter(), Counter(), Counter()
    for event in events:
        selected[event["model"]] += 1
        outputs = {name: values[0] for name,values in event["candidates"].items()}
        different = len(set(outputs.values()))>1
        outcomes["different" if different else "same"] += 1
        if different:
            for model, top in outputs.items():
                if top == event["committed"]:
                    disagreements[model] += 1
    return dict(selected=dict(selected), comparisons=dict(outcomes),
                matched_commit_on_disagreement=dict(disagreements))


if __name__=="__main__":
    print(summary(read(LOG.with_name("comparison.jsonl"))))
