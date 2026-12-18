"""Build a private, credential-free macOS installation of the lab."""

import argparse
import hashlib
import os
import plistlib
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from buddy.evidence import REPO, catalog
from buddy.journal import HOME, db, initialize, latest, rows
from buddy.model import SHA
from buddy.research import exclusive

LABEL = "org.tradingbuddy.research."
DOMAIN = f"gui/{os.getuid()}"
AGENTS = Path.home() / "Library/LaunchAgents"
TASKS = ("serve", "daily")
SCRIPTS = """
opening_receipt_publication public_http_receipt scheduled_publisher_receipts
check_forward_coverage audit_ui_claims_vintages audit_nyfed_household_debt_vintages
audit_ui_claims_calendar audit_nyfed_household_debt_context audit_c29_cpi_vintages
observe_c29_cpi_release report_cpi_evidence fdic_margin_source review_fdic_margin_proposal
report_fdic_margin_evidence verify_release_claim
""".split()
ENGINE_SHA = "70311c4751ed3221e63f47769327dd088d7400f76dcfb81c66ec843db165814d"
BASE = "https://github.com/ggml-org/llama.cpp/releases/download/b12774/"


def fetch(file, url, expected):
    candidate = file if file.exists() else file.with_suffix(".part")
    if not file.exists():
        subprocess.run(
            [
                "curl",
                "--proto",
                "=https",
                "-fL",
                "--retry",
                "3",
                "-C",
                "-",
                "-o",
                str(candidate),
                url,
            ],
            check=True,
        )
    with candidate.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError(f"Checksum mismatch for {candidate}")
    candidate.replace(file)


def model():
    folder = HOME / "model"
    folder.mkdir(exist_ok=True)
    archive = folder / "engine.tar.gz"
    fetch(archive, BASE + "llama-b12774-bin-macos-arm64.tar.gz", ENGINE_SHA)
    if not (folder / "llama-b12774/llama-server").exists():
        subprocess.run(["tar", "-xzf", archive, "-C", folder], check=True)
    fetch(
        folder / "qwen.gguf",
        "https://huggingface.co/Qwen/Qwen3-14B-GGUF/resolve/main/Qwen3-14B-Q4_K_M.gguf",
        SHA,
    )
    print("Verified runtime archive and model")


def stage():
    releases = HOME / "releases"
    releases.mkdir(exist_ok=True)
    dest = Path(tempfile.mkdtemp(dir=releases))
    for relative in [
        "pyproject.toml",
        "lab/pyproject.toml",
        "lab/uv.lock",
        "research/proposals/c19-fdic-margin-opening-v1.json",
        "research/registrations/source-review-fdic-v1/bindings.json",
        *(f"scripts/{s}.py" for s in SCRIPTS),
    ]:
        (dest / relative).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(REPO / relative, dest / relative)
    for d in ("src", "lab/buddy", "lab/web/dist"):
        for path in (REPO / d).rglob("*"):
            if path.is_file() and (d.endswith("dist") or path.suffix == ".py"):
                to = dest / path.relative_to(REPO)
                to.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(path, to)
    lab = dest / "lab"
    if not (lab / "web/dist/index.html").exists():
        raise RuntimeError("Build web client first")
    subprocess.run(["uv", "sync", "--frozen", "--no-dev"], cwd=lab, check=True)
    return lab


def config(lab, task):
    spec = dict(
        Label=LABEL + task,
        ProgramArguments=[str(lab / ".venv/bin/python"), "-m", "buddy", task],
        WorkingDirectory=str(lab),
        Umask=0o077,
        StandardOutPath=str(HOME / (task + ".log")),
        StandardErrorPath=str(HOME / (task + ".err")),
        ProcessType="Background",
        ThrottleInterval=30,
    )
    if task == "daily":
        spec.update(StartCalendarInterval=dict(Hour=16, Minute=0))
    else:
        spec.update(RunAtLoad=True, KeepAlive=True)
    return spec


def remove(task):
    file = AGENTS / (LABEL + task + ".plist")
    if file.exists():
        old = plistlib.loads(file.read_bytes())
        if old["Label"] != LABEL + task or not Path(old["WorkingDirectory"]).is_relative_to(
            HOME / "releases"
        ):
            raise ValueError("Unexpected agent definition")
        service = DOMAIN + "/" + LABEL + task
        if subprocess.run(["launchctl", "print", service], capture_output=True).returncode == 0:
            subprocess.run(["launchctl", "bootout", service], check=True)
            for _ in range(40):
                if subprocess.run(["launchctl", "print", service], capture_output=True).returncode:
                    break
                time.sleep(0.25)
            else:
                raise RuntimeError(f"Timed out unloading {service}")
        file.unlink()


def activate(lab, task):
    remove(task)
    file = AGENTS / (LABEL + task + ".plist")
    file.write_bytes(plistlib.dumps(config(lab, task)))
    for delay in (0.2, 0.5, 1, 2, 4):
        time.sleep(delay)
        command = subprocess.run(["launchctl", "bootstrap", DOMAIN, file], capture_output=True)
        if command.returncode == 0:
            return
        if command.returncode != 5:
            break
    raise RuntimeError(command.stderr.decode())


def install():
    with exclusive(HOME), db() as c:
        print(catalog(c), flush=True)
    lab = stage()
    subprocess.run([lab / ".venv/bin/python", "-m", "buddy", "cycle"], cwd=lab, check=True)
    with exclusive(HOME), db() as c:
        brief = rows(c, ["digest"])[0]
        if set(brief["decisions"]) != {"C26", "C19", "C29"} or any(
            latest(c, "coverage", key)["status"] != "archived" for key in brief["decisions"]
        ):
            raise RuntimeError("Inspect staged archive coverage before activation")
        if any(
            v in ("incomplete", "review_required", "deferred") for v in brief["decisions"].values()
        ):
            raise RuntimeError("Resolve incomplete reviews before scheduling")
        if not (HOME / "model/qwen.gguf").exists():
            raise RuntimeError("Install the local model first")
        AGENTS.mkdir(exist_ok=True)
        for task in TASKS:
            activate(lab, task)
    print("Installed", lab)


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser()
    cli.add_argument("action", choices=["model", "install", "uninstall", "status"])
    action = cli.parse_args().action
    initialize()
    if action == "model":
        model()
    elif action == "install":
        install()
    elif action == "uninstall":
        with exclusive(HOME):
            for task in TASKS:
                remove(task)
    else:
        for task in TASKS:
            subprocess.run(["launchctl", "print", DOMAIN + "/" + LABEL + task])


if __name__ == "__main__":
    main()
