"""Build and run only the dashboard's bundled fictional audit producers."""
from datetime import datetime, timezone
import io
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ai_agent_network_watch import evaluate, read_policy, render_report
from network_watch_adapter import AuditAdapter, record_stream

EXAMPLES = Path(__file__).resolve().parent / "language_examples"
PROGRAMS = {
    "shell": (("sh", "$emit.sh"),),
    "java": (("javac", "-d", ".", "$AuditDemo.java"), ("java", "-cp", ".", "AuditDemo")),
    "cpp": (("c++", "-std=c++17", "$audit_demo.cpp", "-o", "demo"), ("./demo",)),
    "flex": (("flex", "-o", "demo.c", "$audit_lex.l"), ("cc", "demo.c", "-o", "demo"), ("./demo",)),
}


def run_language(name):
    with TemporaryDirectory(prefix="watch-language-") as directory:
        commands = PROGRAMS[name]
        for index, command in enumerate(commands):
            arguments = [
                str(EXAMPLES / value[1:]) if value.startswith("$") else value
                for value in command
            ]
            input_text = (
                (EXAMPLES / "decisions.txt").read_text(encoding="utf-8")
                if name == "flex" and index == len(commands) - 1 else ""
            )
            try:
                result = subprocess.run(
                    arguments, cwd=directory, input=input_text, capture_output=True,
                    encoding="utf-8", check=True, timeout=15,
                )
            except FileNotFoundError:
                raise ValueError(f"Required tool not found: {command[0]}") from None
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                raise ValueError(f"Bundled example failed while running {command[0]}.") from None
        audit = AuditAdapter(Path(directory) / "audit.jsonl", "audit-demo")
        record_stream(io.StringIO(result.stdout), audit)
        policy = read_policy(EXAMPLES / "policy.json")
        now = datetime.now(timezone.utc)
        findings = evaluate(audit.path, policy, now)
        return {
            "applications": sorted(policy),
            "findings": [
                {"app": app, "code": code, "outcome": outcome}
                for app, code, outcome in sorted(findings)
            ],
        }, render_report(findings, now)
