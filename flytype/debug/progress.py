"""Show training progress from the logs under private/key-actions/runs/.

python debug/progress.py           print once
python debug/progress.py -w        refresh every 10 s (Ctrl-C to quit)
"""
import re
import sys
import time
from pathlib import Path

RUNS = Path(__file__).resolve().parents[1] / "private/key-actions/runs"
STEP = re.compile(r"^(\S+) (\d+) (\d+) (\S+) \S+ ([\d.]+)")


def clock(seconds):
    m = int(seconds) // 60
    return f"{m//60}h{m%60:02d}m" if m >= 60 else f"{m}m"


def report():
    lines = []
    for log in sorted(RUNS.glob("*/*.log")):
        stages = {}
        for line in log.open(errors="replace"):
            if m := STEP.match(line):
                stages[m[1]] = (int(m[2]), int(m[3]), float(m[4]), float(m[5]))
        if not stages:
            continue
        age = time.time() - log.stat().st_mtime
        lines.append(f"{log.parent.name}/{log.name}" + ("" if age < 120 else f"（{clock(age)}前停止更新）"))
        for stage, (step, total, loss, spent) in stages.items():
            done = step / total
            bar = "█" * int(done*30) + "·" * (30-int(done*30))
            eta = "完成" if step >= total else f"剩 {clock(spent/done - spent)}" if step else ""
            lines.append(f"  {stage:28} {bar} {done:6.1%} {step}/{total}  loss {loss:.3f}  已 {clock(spent)}  {eta}")
    return "\n".join(lines) or "没有训练日志"


if __name__ == "__main__":
    if "-w" not in sys.argv[1:]:
        print(report())
        sys.exit()
    try:
        while True:
            print("\033[H\033[J" + time.strftime("%H:%M:%S") + "\n" + report(), flush=True)
            time.sleep(10)
    except KeyboardInterrupt:
        pass
