import json
import re

from guarded_actions.cli import main


def test_submit_then_decide_across_two_runs(tmp_path, capsys):
    base = ["--state-dir", str(tmp_path)]
    assert main([*base, "submit", "refund 300 on order A200"]) == 3
    thread = re.search(r"thread: (\w+)", capsys.readouterr().out).group(1)
    assert main([*base, "decide", thread, "--approve", "--by", "Dana"]) == 0
    assert "refunded 300.00" in capsys.readouterr().out
    audit = [json.loads(x) for x in (tmp_path / "audit.jsonl").read_text().splitlines()]
    assert audit[-1]["approver"] == "Dana"


def test_small_refund_and_refusal_exit_codes(tmp_path, capsys):
    base = ["--state-dir", str(tmp_path)]
    assert main([*base, "submit", "refund 20 on order A100"]) == 0
    assert main([*base, "submit", "refund 5000 on order A300"]) == 1
    assert "not done" in capsys.readouterr().out


def test_deciding_on_nothing_is_an_error(tmp_path, capsys):
    assert main(["--state-dir", str(tmp_path), "decide", "nope", "--approve", "--by", "Dana"]) == 2
    assert "nothing is waiting" in capsys.readouterr().err


def test_bad_request_length_is_an_error(tmp_path):
    assert main(["--state-dir", str(tmp_path), "submit", "  "]) == 2
    assert main(["--state-dir", str(tmp_path), "submit", "x" * 2000]) == 2
