"""Two small entry points: inspect/act manually, or run the model loop."""

from collections import Counter
import argparse
import json
import shlex
import sys
from pathlib import Path

from .actions import RunConfig, build_action_space, compact_json, validate_decision
from .agent import Agent
from .browser import BrowserSession
from .model import OpenAIModel


def parse_manual(command, snapshot):
    words = shlex.split(command)
    if not words:
        raise ValueError("empty_command")
    name, *args = words
    name = name.upper()
    required = {
        "CLICK": 1,
        "TYPE_TEXT": 2,
        "SELECT": 2,
        "SCROLL_UP": 0,
        "SCROLL_DOWN": 0,
        "WAIT": 0,
        "DONE": 0,
        "BLOCKED": 0,
    }
    if name not in required or len(args) != required[name]:
        raise ValueError('使用 CLICK 1、TYPE_TEXT 1 "text"、SELECT 1 "value" 或无参数动作')
    action = {"action": name, "reason": "人工输入"}
    if args:
        action["target"] = int(args[0])
    if name in {"TYPE_TEXT", "SELECT"}:
        action["text" if name == "TYPE_TEXT" else "value"] = args[1]
    return validate_decision(
        compact_json({"snapshot_id": snapshot.snapshot_id, "decision": action}),
        snapshot,
        build_action_space(snapshot),
    )


def manual(url, config):
    with BrowserSession(config) as browser:
        browser.open(url)
        while True:
            snapshot = browser.observe()
            if snapshot.blocked_reason or browser.blocked_reason:
                print(f"BLOCKED: {snapshot.blocked_reason or browser.blocked_reason}")
                return 2
            print(f"\n{snapshot.snapshot_id}  {snapshot.title}\n{snapshot.url}")
            print(snapshot.feedback)
            for target in snapshot.targets:
                print(
                    f"[{target.id}] {target.kind} — {target.name} "
                    f"value={target.value!r} actions={','.join(target.actions)}"
                )
                if target.options:
                    print("    options:", compact_json([o.model_dump() for o in target.options]))
            print("controls:", ", ".join(build_action_space(snapshot).controls))
            try:
                decision = parse_manual(input("dompilot> "), snapshot)
            except EOFError:
                return 0
            except ValueError as exc:
                print(f"输入被拒绝：{exc}")
                continue
            if decision.decision.action in {"DONE", "BLOCKED"}:
                print("手动会话结束。DONE 不代表已经独立验证。")
                return 0 if decision.decision.action == "DONE" else 2
            result = browser.execute(decision)
            print(compact_json(result.model_dump()))
            browser.settle()


def main(argv=None):
    parser = argparse.ArgumentParser(description="DOMPilot：学习结构化动作空间的微型浏览器 Agent")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("manual", "run"):
        child = commands.add_parser(name)
        child.add_argument("--url", required=True)
        child.add_argument("--headless", action="store_true")
        if name == "run":
            task_input = child.add_mutually_exclusive_group(required=True)
            task_input.add_argument("--task")
            task_input.add_argument("--task-file", type=Path, help="UTF-8 file or - for stdin")
            child.add_argument("--max-steps", type=int, default=20)
            child.add_argument("--max-seconds", type=float, default=180, help="run time budget")
            child.add_argument("--max-waits", type=int, default=3, help="consecutive WAIT limit")
            child.add_argument("--max-failures", type=int, default=3, help="failure limit")
            child.add_argument("--run-dir", type=Path, default=Path("runs"))
    summary = commands.add_parser("trace-summary", help="summarize a saved local v1 trace")
    summary.add_argument("path", type=Path, help="JSON file produced by DOMPilot")
    args = parser.parse_args(argv)
    model = None
    try:
        if args.command == "trace-summary":
            with args.path.open(encoding="utf-8-sig") as source:
                trace = json.load(source)
            if not isinstance(trace, dict) or trace.get("trace_version") != 1 or not isinstance(trace.get("steps"), list):
                raise ValueError("expected a DOMPilot v1 trace with a steps list")
            counts = Counter()
            missing = 0
            for step in trace["steps"]:
                if not isinstance(step, dict):
                    raise ValueError("expected a trace step object")
                envelope = step.get("decision")
                decision = envelope.get("decision") if isinstance(envelope, dict) else None
                action = decision.get("action") if isinstance(decision, dict) else None
                if isinstance(action, str) and action:
                    counts[action] += 1
                else:
                    missing += 1
            print(json.dumps({"steps": len(trace["steps"]), "actions": dict(sorted(counts.items())),
                              "steps_without_decision": missing}, ensure_ascii=False))
            return 0
        config = RunConfig(
            headless=args.headless,
            max_steps=getattr(args, "max_steps", 20),
            max_seconds=getattr(args, "max_seconds", 180),
            max_waits=getattr(args, "max_waits", 3),
            max_failures=getattr(args, "max_failures", 3),
            run_dir=getattr(args, "run_dir", Path("runs")),
        )
        if args.command == "manual":
            return manual(args.url, config)
        task = args.task
        if args.task_file is not None:
            try:
                if args.task_file == Path("-"):
                    task = sys.stdin.read(2004)
                else:
                    with args.task_file.open(encoding="utf-8-sig") as stream:
                        task = stream.read(2004)
            except (OSError, UnicodeError):
                raise ValueError("无法读取 UTF-8 任务文件") from None
            task = task.removeprefix("\ufeff").removesuffix("\n").removesuffix("\r")
        if not task.strip() or len(task) > 2000:
            raise ValueError("任务须为 1 到 2000 个字符，不能全为空白")
        model = OpenAIModel.from_env()
        result = Agent(model, config).run(args.url, task)
        if result.status == "done_unverified":
            print("模型认为任务完成，尚未独立验证。")
        print(json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2))
        if result.reason == "interrupted":
            return 130
        return {
            "done_unverified": 0,
            "verified_success": 0,
            "blocked": 2,
            "stopped": 3,
            "verification_failed": 1,
            "error": 1,
        }[result.status]
    except KeyboardInterrupt:
        return 130
    except ValueError as exc:
        print(f"配置或输入错误：{exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"运行失败：{exc}", file=sys.stderr)
        return 1
    finally:
        if model is not None:
            model.close()


if __name__ == "__main__":
    raise SystemExit(main())
