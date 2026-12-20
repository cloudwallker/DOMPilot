"""Summarize measured step timings without exposing prompts or page content."""

import argparse
import json
import math
from pathlib import Path


def summarize(data, threshold=None):
    if threshold is not None and (not math.isfinite(threshold) or threshold < 0):
        raise ValueError("threshold must be finite and nonnegative")
    if type(data["trace_version"]) is not int or data["trace_version"] != 1:
        raise ValueError("unsupported trace version")
    phase_names = ("llm", "action", "observe", "wait")
    if not isinstance(data["steps"], list):
        raise ValueError("steps must be an array")
    measurements = {name: [] for name in phase_names}
    peaks = {}
    exceeded = dict.fromkeys(phase_names, 0)
    for step in data["steps"]:
        if not isinstance(step, dict) or type(step.get("number")) is not int or step["number"] < 1:
            raise ValueError("step number must be a positive integer")
        marked = step.get("measured_phases")
        if "measured_phases" in step and (
            not isinstance(marked, list) or any(name not in phase_names for name in marked)
        ):
            raise ValueError("invalid measured phases")
        for phase, samples in measurements.items():
            value = step.get(phase + "_latency")
            if value is not None and (
                type(value) not in (int, float) or not math.isfinite(value) or value < 0
            ):
                raise ValueError("invalid latency for " + phase)
            if marked is not None:
                if phase not in marked:
                    continue
                if value is None:
                    raise ValueError("missing recorded latency for " + phase)
            elif value is None:
                continue
            elif value == 0:
                # Old v1 traces filled every phase with zero, even after DONE.
                model_returned = step.get("usage") is not None or step.get("decision") is not None
                if not (
                    (phase == "llm" and model_returned)
                    or (phase == "action" and step.get("result") is not None)
                ):
                    continue
            samples.append(value)
            if phase not in peaks or value > peaks[phase][0]:
                peaks[phase] = value, step["number"]
            if threshold is not None and value > threshold:
                exceeded[phase] += 1
    phases = {}
    for phase, samples in measurements.items():
        slowest = peaks.get(phase)
        phases[phase] = {
            "measured_steps": len(samples),
            "total_seconds": round(math.fsum(samples), 6),
            "slowest_step": slowest[1] if slowest else None,
            "max_seconds": round(slowest[0], 6) if slowest else None,
        }
        if threshold is not None:
            phases[phase]["over_threshold"] = exceeded[phase]
    return phases


def compare_phases(current, baseline):
    """Compare per-measurement means even when traces have different lengths."""
    report = {}
    for phase in ("llm", "action", "observe", "wait"):
        def mean(samples):
            count = samples["measured_steps"]
            return samples["total_seconds"] / count if count else None

        now, prior = mean(current[phase]), mean(baseline[phase])
        delta = None if now is None or prior is None else round(now - prior, 6)
        report[phase] = {
            **current[phase],
            "baseline_steps": baseline[phase]["measured_steps"],
            "baseline_mean_seconds": None if prior is None else round(prior, 6),
            "mean_seconds": None if now is None else round(now, 6),
            "mean_delta_seconds": delta,
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="path to the saved input file")
    parser.add_argument("--over-seconds", type=float, help="count measured phases strictly above this duration")
    parser.add_argument("--baseline", type=Path, help="compare per-phase means against an earlier trace")
    args = parser.parse_args()
    try:
        with args.input.open(encoding="utf-8-sig") as source:
            data = json.load(source)
        result = summarize(data, args.over_seconds)
        if args.baseline:
            with args.baseline.open(encoding="utf-8-sig") as source:
                result = compare_phases(result, summarize(json.load(source)))
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        parser.exit(2, f"Invalid input: {exc}\n")
    print(json.dumps(result, ensure_ascii=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
