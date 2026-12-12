import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dompilot.actions import RunResult
from dompilot.cli import main

COMMAND = ["run", "--task", "check", "--url", "about:blank"]


class RunLimits(unittest.TestCase):
    @patch("dompilot.cli.OpenAIModel.from_env")
    @patch("dompilot.cli.Agent")
    def test_multiline_task_inputs(self, agent, model):
        agent.return_value.run.return_value = RunResult(status="stopped", reason="max_seconds")
        cmd = ["run", "--url", "about:blank", "--task-file"]
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            path = Path(tmp) / "task.txt"
            path.write_text("第一步\n第二步\n", encoding="utf-8-sig")
            self.assertEqual(main(cmd + [str(path)]), 3)
            self.assertEqual(agent.return_value.run.call_args.args[1], "第一步\n第二步")
            with patch("sys.stdin", io.StringIO("next\nline\n")):
                self.assertEqual(main(cmd + ["-"]), 3)
            self.assertEqual(agent.return_value.run.call_args.args[1], "next\nline")

    @patch("dompilot.cli.OpenAIModel.from_env")
    def test_bad_task_rejected_before_model_setup(self, model):
        cmd = ["run", "--url", "about:blank", "--task-file", "-"]
        for data in ("  \n", "a" * 2001, "a" * 3000 + "\n"):
            with patch("sys.stdin", io.StringIO(data)), redirect_stderr(io.StringIO()):
                self.assertEqual(main(cmd), 2)
        model.assert_not_called()

    @patch("dompilot.cli.OpenAIModel.from_env")
    @patch("dompilot.cli.Agent")
    def test_passes_limits_to_agent(self, agent, model):
        agent.return_value.run.return_value = RunResult(status="stopped", reason="max_seconds")
        with redirect_stdout(io.StringIO()):
            code = main(COMMAND + ["--max-seconds", "1.5", "--max-waits", "2",
                                   "--max-failures", "4"])
        self.assertEqual(code, 3)
        config = agent.call_args.args[1]
        self.assertEqual((config.max_seconds, config.max_waits, config.max_failures), (1.5, 2, 4))
        model.return_value.close.assert_called_once()

    @patch("dompilot.cli.OpenAIModel.from_env")
    def test_invalid_limits_rejected_before_loading_model(self, model):
        for option, value in (("--max-seconds", "inf"), ("--max-seconds", "nan"),
                              ("--max-waits", "0"), ("--max-failures", "-1")):
            with self.subTest(option=option, value=value), redirect_stderr(io.StringIO()):
                self.assertEqual(main(COMMAND + [option, value]), 2)
        model.assert_not_called()
