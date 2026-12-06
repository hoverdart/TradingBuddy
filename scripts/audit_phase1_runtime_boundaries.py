"""Verify frozen replay inputs in a process that rejects scoring and side effects."""

import contextlib
import io
import json
import os
import runpy
import sys
from pathlib import Path

SPLITS = ("exploration", "validation")
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
MONITOR_TOOL_ID = 3
MUTATIONS = {
    "os.chmod",
    "os.link",
    "os.mkdir",
    "os.remove",
    "os.rename",
    "os.rmdir",
    "os.symlink",
    "os.truncate",
}
EXPORT_FIELDS = {
    "split",
    "date_bounds",
    "symbol",
    "feed",
    "adjustment",
    "implementation",
    "availability_basis",
    "snapshot_manifest_sha256",
    "snapshot_checksum",
    "experiment_sha256",
    "risk_sha256",
    "exploration_spread_bps",
    "sessions",
    "sessions_by_minute_count",
    "bars",
}


class BoundaryViolation(AssertionError):
    """An input-only command attempted work outside the measured boundary."""


class ReplayInputGuard:
    def __init__(self, data):
        self.data = data
        self.active_split = None
        self.reads = {split: set() for split in SPLITS}
        self.denials = []

    def deny(self, reason):
        self.denials.append(reason)
        raise BoundaryViolation(reason)

    def check(self, event, args):
        # multiprocessing probes IPv6 support with an ephemeral loopback bind.
        if event == "socket.__new__" or (event == "socket.bind" and args[1] == ("::1", 0)):
            return
        if event.startswith(("socket.", "http.client.")):
            self.deny(f"Network audit event during replay verification ({event})")
        if event in MUTATIONS or event in {"subprocess.Popen", "os.system", "os.posix_spawn"}:
            self.deny(f"Mutation or process launch during replay verification ({event})")
        if event != "open":
            return
        name, _, flags = args
        if flags & WRITE_FLAGS:
            self.deny("File write during replay verification")
        if isinstance(name, int):
            return
        path = Path.cwd() / os.fsdecode(name)
        resolved = path.resolve()
        if "holdout" in path.parts or "holdout" in resolved.parts:
            self.deny("Holdout file open during replay verification")
        if not (path.is_relative_to(self.data) or resolved.is_relative_to(self.data)):
            return
        allowed = self.data / "approved" / str(self.active_split) / "XLF-sip-raw"
        if self.active_split not in SPLITS or not resolved.is_relative_to(allowed):
            self.deny("Data file outside the selected approved XLF snapshot")
        self.reads[self.active_split].add(resolved.relative_to(self.data).as_posix())


def require_disabled(call, message):
    try:
        call()
    except RuntimeError as error:
        if str(error) == message:
            return
        raise
    raise BoundaryViolation("A disabled execution boundary returned successfully")


def main():
    repo = Path(__file__).resolve().parents[1]
    os.chdir(repo)
    sys.dont_write_bytecode = True
    guard = ReplayInputGuard(repo / "data")
    sys.addaudithook(guard.check)

    from tradingbuddy import evaluation
    from tradingbuddy.config import read_config, require_strategy_execution_ready
    from tradingbuddy.execution.paper import PaperExecution

    experiment = read_config(repo / "configs/experiment_v0.yaml")
    risk = read_config(repo / "configs/risk_v0.yaml")
    if any(config["live_enabled"] is not False for config in (experiment, risk)):
        guard.deny("A frozen v0 configuration enables live execution")
    require_disabled(
        lambda: require_strategy_execution_ready(experiment),
        "Strategy execution is not implemented or enabled in Phases 0–1",
    )
    require_disabled(PaperExecution, "Paper submission is disabled in v0; live_enabled: false")
    scoring = {
        function.__code__
        for function in (
            evaluation.evaluate_approved,
            evaluation.evaluate_synthetic,
            evaluation._scenario_matrix,
            evaluation._summarize,
        )
    }

    def reject_scoring(code, _offset):
        guard.deny(f"Scoring function reached during replay verification ({code.co_name})")

    results = {}
    command = repo / "scripts/evaluate_replay.py"
    monitor = sys.monitoring
    monitor.use_tool_id(MONITOR_TOOL_ID, "phase1-replay-audit")
    monitor.register_callback(MONITOR_TOOL_ID, monitor.events.PY_START, reject_scoring)
    for code in scoring:
        monitor.set_local_events(MONITOR_TOOL_ID, code, monitor.events.PY_START)
    for split in SPLITS:
        guard.active_split = split
        sys.argv = [str(command), split, "--verify-inputs"]
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            runpy.run_path(str(command), run_name="__main__")
        report = json.loads(stdout.getvalue())
        if set(report) != EXPORT_FIELDS or report["split"] != split:
            guard.deny("The CLI did not produce the expected input-only receipt")
        results[split] = {
            "sessions": report["sessions"],
            "bars": report["bars"],
            "snapshot_manifest_sha256": report["snapshot_manifest_sha256"],
            "data_files_opened": sorted(guard.reads[split]),
        }
    if guard.denials:
        raise BoundaryViolation("; ".join(guard.denials))
    print(
        json.dumps(
            {
                "scope": "phase1_input_verification_runtime_boundary",
                "paper_submission_disabled": True,
                "strategy_start_disabled": True,
                "guard_denials": 0,
                "splits": results,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
