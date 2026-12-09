"""Profile a saved trace by model, action, observation and wait time. Each phase reports its measured count and slowest step without exposing prompts or page content."""
import argparse
import json
from pathlib import Path
import math


def summarize(data):
    if data["trace_version"] != 1:
        raise ValueError("unsupported trace version")
    phases = {}
    for phase in ("llm", "action", "observe", "wait"):
        samples = []
        for step in data["steps"]:
            value = step.get(phase + "_latency")
            if value is None:
                continue
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError("invalid latency for " + phase)
            samples.append((value, step["number"]))
        slowest = max(samples, key=lambda pair: pair[0]) if samples else None
        phases[phase] = {"measured_steps": len(samples),
                         "total_seconds": round(sum(value for value, _ in samples), 6),
                         "slowest_step": slowest[1] if slowest else None,
                         "max_seconds": round(slowest[0], 6) if slowest else None}
    return phases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="path to the saved input file")
    args = parser.parse_args()
    try:
        with args.input.open(encoding="utf-8-sig") as source:
            data = json.load(source)
        result = summarize(data)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(2, f"Invalid input: {exc}\n")
    print(json.dumps(result, ensure_ascii=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
