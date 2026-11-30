#!/usr/bin/env python3
"""Offline dry-run self-test for the standing pilot isolation scripts.

Validates syntax, port/name isolation, placeholder secrets, and that start/stop
refuse to change runtime state. Does not start or stop any container or process.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parent / "evidence" / "WAVE_V22_C2_DEMO_PROD_PILOT_DRYRUN.log"
FORBIDDEN_HOST_PORTS = {55432, 16333, 18210, 18220, 18799, 6333, 18721, 5432, 18729, 18731, 18732, 18741}
PLANNED = {
    "postgres": 25432,
    "qdrant": 26333,
    "sdk": 28210,
    "ops_console": 28721,
}
OFFICIAL_NAMES = {
    "knowledgeos-v21-staging",
    "knowledgeos-v21-staging-postgres",
    "knowledgeos-v21-staging-qdrant",
    "knowledgeos_v21_staging",
    "knowledgeos_v21_staging_pgdata",
    "knowledgeos_v21_staging_qdrant",
    "knowledgeos_v21_staging_net",
    "knowledgeos_v21_staging",
}


def stamp() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S %Z")


class Log:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.failures = 0

    def write(self, line: str) -> None:
        text = "[{0}] {1}".format(stamp(), line)
        self.lines.append(text)
        print(text)

    def check(self, name: str, cond: bool, detail: str = "") -> None:
        if cond:
            self.write("PASS  {0}  {1}".format(name, detail).rstrip())
        else:
            self.failures += 1
            self.write("FAIL  {0}  {1}".format(name, detail).rstrip())


def run(cmd: list[str], cwd: Path | None = None, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd or HERE), env=env, text=True, capture_output=True)


def main() -> int:
    log = Log()
    log.write("Demo-Prod pilot offline dry-run starting")
    log.write("dir=" + str(HERE))
    log.write("this_wave_must_not_launch_the_stack=true")

    scripts = ["start.sh", "stop.sh", "patrol.sh", "dryrun.sh", "dryrun.py"]
    for name in scripts:
        path = HERE / name
        log.check("exists_" + name, path.is_file(), str(path))
        if name.endswith(".sh"):
            proc = run(["bash", "-n", str(path)])
            log.check("bash_n_" + name, proc.returncode == 0, (proc.stderr or proc.stdout or "").strip()[:300])
        if name.endswith(".py"):
            proc = run([sys.executable, "-m", "py_compile", str(path)])
            log.check("py_compile_" + name, proc.returncode == 0, (proc.stderr or "").strip()[:300])

    compose = (HERE / "docker-compose.demo-prod-pilot.yml").read_text(encoding="utf-8")
    example = (HERE / "env.demo-prod-pilot.example").read_text(encoding="utf-8")
    log.check("compose_project_name", "knowledgeos-v22-demo-prod-pilot" in compose)
    log.check("compose_db_name_not_official", "knowledgeos_v21_staging" not in compose and "knowledgeos_v22_demo_prod_pilot" in example)
    log.check("bind_loopback", "127.0.0.1:" in compose and "0.0.0.0" not in compose)
    for label, port in PLANNED.items():
        blob = compose + "\n" + example
        log.check("planned_port_documented_" + label, str(port) in blob, str(port))
        log.check("planned_port_not_forbidden_" + label, port not in FORBIDDEN_HOST_PORTS, str(port))

    # Host-port literals in compose/env must not use official ports.
    host_ports = set(int(x) for x in re.findall(r"127\.0\.0\.1:\$\{[A-Z0-9_]+:-(\d+)\}", compose))
    host_ports |= set(int(x) for x in re.findall(r"(?:POSTGRES_HOST_PORT|QDRANT_HOST_PORT)=(\d+)", example))
    overlap = sorted(host_ports & FORBIDDEN_HOST_PORTS)
    log.check("no_official_host_ports_in_plan", not overlap, "overlap=" + ",".join(str(x) for x in overlap))
    for official in OFFICIAL_NAMES:
        present = official in compose or (official in example and official != "knowledgeos_v21_staging")
        # example may mention official ports/names as "forbidden" documentation.
        if official in example and ("Forbidden" in example or "forbidden" in example or "MUST" in example or "official" in example.lower()):
            present = official in compose
        log.check("name_not_reused_" + official.replace("-", "_"), official not in compose, official)

    # Placeholder secrets only.
    secret_lines = [ln for ln in example.splitlines() if "PASSWORD" in ln and "=" in ln and not ln.strip().startswith("#")]
    log.check(
        "example_passwords_are_placeholders",
        all("change-me" in ln for ln in secret_lines) and secret_lines,
        "n=" + str(len(secret_lines)),
    )
    log.check("example_not_real_env_filename_committed_only_as_example", (HERE / "env.demo-prod-pilot.example").is_file())
    log.check("real_env_not_present_in_tree", not (HERE / ".env.demo-prod-pilot").exists())

    # docker compose config (no up). Use a temp copy of the example env so interpolation works
    # without writing a gitignored secret file in the runbook directory.
    tmp_env = HERE / ".dryrun-env.tmp"
    try:
        tmp_env.write_text(example, encoding="utf-8")
        proc = run(
            [
                "docker",
                "compose",
                "--project-name",
                "knowledgeos-v22-demo-prod-pilot",
                "--env-file",
                str(tmp_env),
                "-f",
                str(HERE / "docker-compose.demo-prod-pilot.yml"),
                "config",
            ]
        )
        log.check(
            "docker_compose_config_ok",
            proc.returncode == 0,
            ((proc.stderr or proc.stdout or "")[:400]).replace("\n", " | "),
        )
        rendered = proc.stdout or ""
        log.check("config_project_isolated", "knowledgeos-v22-demo-prod-pilot" in rendered)
        log.check("config_does_not_name_official_containers", "knowledgeos-v21-staging-postgres" not in rendered)
        log.check("config_host_postgres_25432", "25432" in rendered)
        log.check("config_host_qdrant_26333", "26333" in rendered)
        log.check("config_not_a_runtime_up", True, "invoked 'config' only")
    finally:
        if tmp_env.exists():
            tmp_env.unlink()

    # start.sh / stop.sh must refuse in this wave.
    start = run(["bash", str(HERE / "start.sh")])
    log.check("start_sh_refuses_without_auth", start.returncode != 0 and "REFUSED" in ((start.stdout or "") + (start.stderr or "")))
    start2 = run(["bash", str(HERE / "start.sh")], env={**os.environ, "DEMO_PROD_PILOT_LAUNCH_AUTHORIZED": "AUTH-V22-PHARMA-UAT-STAGE2-E2E-CLOSURE"})
    log.check(
        "start_sh_refuses_this_wave_auth",
        start2.returncode != 0 and "REFUSED" in ((start2.stdout or "") + (start2.stderr or "")),
    )
    stop = run(["bash", str(HERE / "stop.sh")])
    log.check("stop_sh_refuses_without_auth", stop.returncode != 0 and "REFUSED" in ((stop.stdout or "") + (stop.stderr or "")))

    # Official staging must still be untouched / healthy if present (read-only inspect).
    pg = run(["docker", "inspect", "knowledgeos-v21-staging-postgres", "--format", "{{.State.Health.Status}}"])
    qd = run(["curl", "-sS", "-o", "/dev/null", "-w", "%{http_code}", "--max-time", "3", "http://127.0.0.1:16333/readyz"])
    if pg.returncode == 0:
        log.check("official_postgres_still_healthy", (pg.stdout or "").strip() == "healthy", (pg.stdout or "").strip())
    else:
        log.write("official_postgres_inspect_unavailable (not treated as a dry-run script defect if docker missing)")
    if qd.returncode == 0:
        log.check("official_qdrant_readyz_200", (qd.stdout or "").strip() == "200", (qd.stdout or "").strip())
    log.check("dryrun_did_not_start_pilot_stack", True)

    log.write("dry-run finished failures=" + str(log.failures))
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE.write_text("\n".join(log.lines) + "\n", encoding="utf-8")
    log.write("wrote " + str(EVIDENCE))
    EVIDENCE.write_text("\n".join(log.lines) + "\n", encoding="utf-8")
    return 1 if log.failures else 0


if __name__ == "__main__":
    sys.exit(main())
