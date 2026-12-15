#!/usr/bin/env python3
from __future__ import annotations
"""Run trigger and functional evaluations across all ElevenLabs skills.

Functional evals run cursor-agent with workspace = each eval's scratch folder only; skill
SKILL.md files and the rest of the repo are not writable by the nested agent.

Trigger evals run cursor-agent in an isolated temporary workspace directory (outside the repo),
with the skill staged under that workspace's Cursor project skills directory so nothing is
written under the real repo and the nested agent cannot create folders in the repo root.

Usage:
    # Run everything
    python evals/run_all.py

    # Trigger evals only
    python evals/run_all.py --trigger-only

    # Functional evals only
    python evals/run_all.py --functional-only

    # Specific skills
    python evals/run_all.py --skills text-to-speech agents

    # Custom model and parallelism
    python evals/run_all.py --model gpt-5.4-high --workers 5
"""

import argparse
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent
EVALS_DIR = Path(__file__).parent

# Cursor Agent CLI (https://cursor.com/docs/cli/using); override with CURSOR_AGENT if needed.
CURSOR_AGENT_BIN = os.environ.get("CURSOR_AGENT", "cursor-agent")
# Default GPT-5.4 tier (see `cursor-agent --list-models`).
DEFAULT_CURSOR_MODEL = "gpt-5.4-medium"
AUDIO_FILENAME_RE = re.compile(
    r"(?<![\w.-])[\w.-]+\.(?:mp3|wav|mp4|m4a|flac|ogg|webm|aac)(?![\w.-])"
)


def _ensure_cursor_agent_available() -> None:
    """Fail fast if the configured cursor-agent binary is not available on PATH."""
    if shutil.which(CURSOR_AGENT_BIN) is None:
        print(
            f"Error: cursor-agent binary '{CURSOR_AGENT_BIN}' not found on PATH.\n"
            "Install the cursor-agent CLI and/or set the CURSOR_AGENT environment "
            "variable to the correct binary name or path.",
            file=sys.stderr,
        )
        sys.exit(1)


_ensure_cursor_agent_available()

# Cursor discovers project skills from `.cursor/skills/` in the agent workspace.
# Trigger evals stage a uniquely named copy in each temporary workspace so the
# eval is isolated from the user's global skills and from other parallel runs.
CURSOR_PROJECT_SKILLS_DIR = Path(".cursor") / "skills"
EVAL_INSTALL_SUFFIX = "-eval-"


def _rewrite_skill_frontmatter_name(content: str, new_name: str) -> str:
    """Rewrite the `name:` field in SKILL.md frontmatter so the installed copy
    presents itself under its unique install name (otherwise cursor-agent may
    dedupe against a same-named skill the user already has installed)."""
    lines = content.split("\n")
    if not lines or lines[0].strip() != "---":
        return content
    end_idx = None
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            end_idx = i
            break
    if end_idx is None:
        return content
    for i in range(1, end_idx):
        if lines[i].startswith("name:"):
            lines[i] = "name: %s" % new_name
            break
    return "\n".join(lines)


def install_skill_for_eval(
    skill_name: str,
    skill_path: Path,
    workspace_dir: Path,
    run_id: str,
) -> tuple[str, Path]:
    """Stage a copy of the repo skill in the temp workspace for cursor-agent."""
    install_name = "%s%s%s" % (skill_name, EVAL_INSTALL_SUFFIX, run_id)
    install_dir = workspace_dir / CURSOR_PROJECT_SKILLS_DIR / install_name
    install_dir.mkdir(parents=True, exist_ok=True)
    content = (skill_path / "SKILL.md").read_text()
    rewritten = _rewrite_skill_frontmatter_name(content, install_name)
    (install_dir / "SKILL.md").write_text(rewritten)
    return install_name, install_dir


ALL_SKILLS = [
    "text-to-speech",
    "speech-to-text",
    "speech-engine",
    "realtime",
    "migration",
    "agents",
    "sound-effects",
    "music",
    "voice-changer",
    "voice-isolator",
    "dubbing",
    "setup-api-key",
    "onboarding",
]


def parse_skill_md(skill_path: Path) -> tuple:
    """Parse a SKILL.md file, returning (name, description, full_content)."""
    content = (skill_path / "SKILL.md").read_text()
    lines = content.split("\n")
    if lines[0].strip() != "---":
        raise ValueError("SKILL.md missing frontmatter")
    end_idx = None
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            end_idx = i
            break
    if end_idx is None:
        raise ValueError("SKILL.md missing closing ---")
    name = ""
    description = ""
    fm_lines = lines[1:end_idx]
    i = 0
    while i < len(fm_lines):
        line = fm_lines[i]
        if line.startswith("name:"):
            name = line[len("name:"):].strip().strip('"').strip("'")
        elif line.startswith("description:"):
            value = line[len("description:"):].strip()
            if value in (">", "|", ">-", "|-"):
                parts = []
                i += 1
                while i < len(fm_lines) and (fm_lines[i].startswith("  ") or fm_lines[i].startswith("\t")):
                    parts.append(fm_lines[i].strip())
                    i += 1
                description = " ".join(parts)
                continue
            else:
                description = value.strip('"').strip("'")
        i += 1
    if not name:
        raise ValueError("SKILL.md missing 'name' in frontmatter")
    if not description:
        raise ValueError("SKILL.md missing 'description' in frontmatter")
    return name, description, content


def run_single_trigger_query(
    query: str,
    skill_name: str,
    skill_path: Path,
    timeout: int,
    model: str = None,
) -> bool:
    """Run a single query and return whether the skill was triggered.

    cursor-agent has no dedicated `Skill` tool — invoking a skill is a plain
    `readToolCall` against the skill's SKILL.md. We treat reading either the
    eval install or the canonical-name install as the trigger signal: when the
    user already has a same-name skill installed, cursor-agent often picks that
    one instead, but since both share the same description that still
    constitutes a true positive for the description being tested.
    Workspace is a throwaway temp dir so the nested agent cannot create files
    in the real repo root.
    """
    workspace_dir = Path(tempfile.mkdtemp(prefix="skills-eval-trigger-"))
    try:
        install_name, _ = install_skill_for_eval(
            skill_name,
            skill_path,
            workspace_dir,
            uuid.uuid4().hex[:8],
        )
        m = model or DEFAULT_CURSOR_MODEL
        cmd = [
            CURSOR_AGENT_BIN,
            "-p",
            "--output-format", "stream-json",
            "--trust",
            "--workspace",
            str(workspace_dir),
            "--model",
            m,
            query,
        ]

        env = dict(os.environ)

        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=str(workspace_dir),
            env=env,
        )
        assert process.stdout is not None

        triggered = False
        start_time = time.time()
        line_queue: queue.Queue[str | None] = queue.Queue()

        def _process_stream_line(raw_line: str) -> bool:
            """Parse one stream-json line. Returns True if processing should stop."""
            nonlocal triggered
            line = raw_line.strip()
            if not line:
                return False
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                return False

            event_type = event.get("type")
            if event_type == "tool_call":
                tc = event.get("tool_call", {})
                read_call = tc.get("readToolCall")
                if read_call:
                    path = read_call.get("args", {}).get("path", "")
                    if "SKILL.md" in path and (install_name in path or ("/skills/%s/" % skill_name) in path):
                        triggered = True
            elif event_type == "result":
                return True

            return triggered

        def _read_stdout_lines() -> None:
            """Stream newline-delimited JSON from the child process on all platforms."""
            try:
                for raw_line in process.stdout:
                    line_queue.put(raw_line.decode("utf-8", errors="replace"))
            finally:
                line_queue.put(None)

        stdout_reader = threading.Thread(target=_read_stdout_lines, daemon=True)
        stdout_reader.start()

        try:
            while time.time() - start_time < timeout:
                try:
                    raw_line = line_queue.get(timeout=1.0)
                except queue.Empty:
                    if process.poll() is not None:
                        break
                    continue

                if raw_line is None:
                    break

                if _process_stream_line(raw_line):
                    break

        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stdout.close()
            stdout_reader.join(timeout=1.0)

        return triggered
    finally:
        shutil.rmtree(workspace_dir, ignore_errors=True)


def run_trigger_eval_for_skill(
    skill_name: str,
    model: str,
    workers: int,
    runs_per_query: int,
    timeout: int,
    verbose: bool,
) -> dict:
    """Run trigger evaluation for a single skill."""
    trigger_file = EVALS_DIR / skill_name / "trigger_eval.json"
    skill_path = REPO_ROOT / skill_name

    if not trigger_file.exists():
        return {"skill": skill_name, "error": "No trigger_eval.json found"}
    if not (skill_path / "SKILL.md").exists():
        return {"skill": skill_name, "error": "No SKILL.md at %s" % skill_path}

    eval_set = json.loads(trigger_file.read_text())
    name, description, _ = parse_skill_md(skill_path)

    if verbose:
        print("\n" + "=" * 60, file=sys.stderr)
        print("TRIGGER EVAL: %s" % skill_name, file=sys.stderr)
        print("Description: %s..." % description[:80], file=sys.stderr)
        print("Queries: %d" % len(eval_set), file=sys.stderr)
        print("=" * 60, file=sys.stderr)

    t0 = time.time()

    # Run all queries in parallel
    with ProcessPoolExecutor(max_workers=workers) as executor:
        future_to_info = {}
        for item in eval_set:
            for run_idx in range(runs_per_query):
                future = executor.submit(
                    run_single_trigger_query,
                    item["query"],
                    name,
                    skill_path,
                    timeout,
                    model,
                )
                future_to_info[future] = (item, run_idx)

        query_triggers = {}
        query_items = {}
        for future in as_completed(future_to_info):
            item, _ = future_to_info[future]
            query = item["query"]
            query_items[query] = item
            if query not in query_triggers:
                query_triggers[query] = []
            try:
                query_triggers[query].append(future.result())
            except Exception as e:
                print("Warning: query failed: %s" % e, file=sys.stderr)
                query_triggers[query].append(False)

    results = []
    for query, triggers in query_triggers.items():
        item = query_items[query]
        trigger_rate = sum(triggers) / len(triggers)
        should_trigger = item["should_trigger"]
        did_pass = trigger_rate >= 0.5 if should_trigger else trigger_rate < 0.5
        results.append({
            "query": query,
            "should_trigger": should_trigger,
            "trigger_rate": trigger_rate,
            "triggers": sum(triggers),
            "runs": len(triggers),
            "pass": did_pass,
        })

    elapsed = time.time() - t0
    passed = sum(1 for r in results if r["pass"])
    total = len(results)

    if verbose:
        print("  Result: %d/%d passed (%.1fs)" % (passed, total, elapsed), file=sys.stderr)
        for r in results:
            status = "PASS" if r["pass"] else "FAIL"
            rate = "%d/%d" % (r["triggers"], r["runs"])
            print("  [%s] rate=%s expected=%s: %s" % (status, rate, r["should_trigger"], r["query"][:60]), file=sys.stderr)

    return {
        "skill": skill_name,
        "type": "trigger",
        "summary": {"total": total, "passed": passed, "failed": total - passed},
        "results": results,
        "elapsed_seconds": round(elapsed, 1),
    }


def run_functional_eval_for_skill(
    skill_name: str,
    model: str,
    output_dir: Path,
    timeout: int,
    verbose: bool,
) -> dict:
    """Run functional evals for a single skill using cursor-agent -p."""
    evals_file = EVALS_DIR / skill_name / "evals.json"
    skill_path = REPO_ROOT / skill_name

    if not evals_file.exists():
        return {"skill": skill_name, "error": "No evals.json found"}
    if not (skill_path / "SKILL.md").exists():
        return {"skill": skill_name, "error": f"No SKILL.md at {skill_path}"}

    eval_data = json.loads(evals_file.read_text())
    skill_md = (skill_path / "SKILL.md").read_text()

    skill_output_dir = output_dir / skill_name
    skill_output_dir.mkdir(parents=True, exist_ok=True)

    if verbose:
        print(f"\n{'='*60}", file=sys.stderr)
        print(f"FUNCTIONAL EVAL: {skill_name}", file=sys.stderr)
        print(f"Test cases: {len(eval_data['evals'])}", file=sys.stderr)
        print(f"{'='*60}", file=sys.stderr)

    eval_results = []
    for ev in eval_data["evals"]:
        eval_id = ev["id"]
        prompt = ev["prompt"]
        expectations = ev.get("expectations", [])

        if verbose:
            print(f"  Running eval {eval_id}: {prompt[:60]}...", file=sys.stderr)

        eval_dir = skill_output_dir / f"eval-{eval_id}"
        eval_dir.mkdir(parents=True, exist_ok=True)
        # Files the prompt says already exist in the project.
        for fixture in ev.get("files", []):
            target = eval_dir / fixture["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(fixture["content"])

        # A skill may ship stand-ins for the commands it runs (evals/<skill>/bin), or
        # reuse another skill's by naming that folder in its evals.json `bin`, relative
        # to the file. A path, not a symlink: a linked directory breaks copies of this
        # repo on macOS. Resolved, because the npx stand-in skips its own PATH entry by
        # exact match. Such evals treat the workspace as the user's project, where
        # those commands write.
        fake_bin = (EVALS_DIR / skill_name / eval_data.get("bin", "bin")).resolve()
        where = (
            "This workspace is the user's project, in an isolated eval scratch directory. "
            if fake_bin.is_dir()
            else "This workspace is an isolated eval scratch directory. "
            "Put all new files under ./outputs/ (create it if needed). "
        )
        # Build prompt that includes skill content. Workspace is only eval_dir so the nested
        # agent cannot edit skill packages or other repo files (eval runs must not "fix" skills).
        full_prompt = (
            f"You have access to the following skill for reference. "
            f"Use its guidance to complete the task.\n\n"
            f"<skill>\n{skill_md}\n</skill>\n\n"
            f"Task: {prompt}\n\n"
            f"{where}"
            f"Do not edit, create, or delete anything outside this directory.\n"
        )

        # Run cursor-agent -p with text output for readable response (--force: non-interactive edits).
        # --workspace is eval_dir (not REPO_ROOT) so only outputs/ here are writable, not */SKILL.md.
        m = model or DEFAULT_CURSOR_MODEL
        cmd = [
            CURSOR_AGENT_BIN,
            "-p",
            "--output-format",
            "text",
            "--force",
            "--trust",
            "--workspace",
            str(eval_dir),
            "--model",
            m,
        ]
        # The prompt goes in on stdin: cursor-agent is killed on startup when a
        # single argument is more than about a kilobyte, and a skill is far larger.

        env = dict(os.environ)
        # Keep functional evals deterministic and avoid exposing a real user key to the nested agent.
        env.pop("ELEVENLABS_API_KEY", None)
        # A case may set variables the stand-ins read, so the agent runs the real command
        # and branches on its real output instead of being told what it returned.
        if fake_bin.is_dir():
            env["PATH"] = f"{fake_bin}{os.pathsep}{env.get('PATH', '')}"
            # A login shell re-sorts PATH (macOS path_helper puts /opt/homebrew/bin
            # first), so a real `elevenlabs` would shadow the stand-in. Give zsh its
            # own startup files that put the stand-ins back in front afterwards.
            zdotdir = eval_dir / ".zdotdir"
            zdotdir.mkdir(exist_ok=True)
            for rc in (".zshenv", ".zprofile", ".zshrc"):
                (zdotdir / rc).write_text(f'export PATH="{fake_bin}:$PATH"\n')
            env["ZDOTDIR"] = str(zdotdir)
        # Where the eval folder is, so stand-ins log there wherever the agent runs them from.
        env["EVAL_DIR"] = str(eval_dir)
        env.update(ev.get("env", {}))

        t0 = time.time()
        response_text = ""
        try:
            # Popen + group kill instead of subprocess.run: cursor-agent can leave grandchildren
            # holding the stdout pipe, and subprocess.run's timeout path then blocks forever
            # in communicate(). On POSIX, start_new_session lets us kill the whole process
            # group; on Windows, taskkill /T kills the process tree instead.
            process = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=str(eval_dir),
                env=env,
                start_new_session=(os.name != "nt"),
            )
            try:
                stdout_text, stderr_text = process.communicate(input=full_prompt, timeout=timeout)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                        capture_output=True,
                    )
                else:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        process.kill()
                try:
                    process.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    pass
                raise
            elapsed = time.time() - t0
            success = process.returncode == 0
            if not success and verbose:
                print(
                    f"    cursor-agent exited {process.returncode}: {stderr_text.strip()[-400:]}",
                    file=sys.stderr,
                )

            response_text = stdout_text

            # Save full response
            (eval_dir / "response.md").write_text(response_text)
            if stderr_text:
                (eval_dir / "stderr.txt").write_text(stderr_text)

            # Include output files in grading context
            grading_text = response_text
            outputs_dir = eval_dir / "outputs"
            roots = [outputs_dir]
            if fake_bin.is_dir():
                # The workspace is the user's project: grade the code written in it too,
                # but not its secrets (.env*), skill folders or lockfiles.
                roots.insert(0, eval_dir)
            for root in roots:
                if not root.is_dir():
                    continue
                # Recursive: agents legitimately nest configs (e.g. outputs/agent_configs/*.json)
                # and a top-level-only scan hides them from grading.
                for out_file in sorted(root.rglob("*")):
                    rel = out_file.relative_to(root)
                    # Skip installed dependencies and other hidden trees (.venv,
                    # node_modules): they are not the agent's answer.
                    if any(part.startswith(".") or part == "node_modules" for part in rel.parts[:-1]):
                        continue
                    if root == eval_dir and (
                        rel.parts[0] == "outputs"
                        or rel.name.startswith(".")
                        or rel.name in LOCKFILES
                        or rel.name in RUNNER_FILES
                    ):
                        continue
                    if out_file.is_file() and (
                        out_file.suffix in GRADED_SUFFIXES
                        or out_file.name in GRADED_NAMES
                        or (root == eval_dir and out_file.suffix in PAGE_SUFFIXES)
                    ):
                        try:
                            content = out_file.read_text(errors="replace")
                            grading_text += f"\n\n--- {rel} ---\n{content}"
                        except Exception:
                            pass

            # Grade against expectations
            grades = grade_expectations(grading_text, expectations)

            passed = sum(1 for g in grades if g["passed"])
            total = len(grades)

        except subprocess.TimeoutExpired:
            elapsed = time.time() - t0
            success = False
            response_text = "[TIMED OUT after %ds]" % timeout
            grades = [{"text": exp, "passed": False, "evidence": "Timed out"} for exp in expectations]
            passed = 0
            total = len(expectations)
        except Exception as exc:
            elapsed = time.time() - t0
            success = False
            err_msg = str(exc)
            response_text = "[ERROR: %s]" % err_msg
            grades = [{"text": exp, "passed": False, "evidence": err_msg} for exp in expectations]
            passed = 0
            total = len(expectations)

        eval_result = {
            "eval_id": eval_id,
            "prompt": prompt,
            "success": success,
            "passed": passed,
            "total": total,
            "pass_rate": round(passed / total, 2) if total > 0 else 0,
            "elapsed_seconds": round(elapsed, 1),
            "grades": grades,
            "response": response_text,
        }
        eval_results.append(eval_result)

        # Save grading
        (eval_dir / "grading.json").write_text(json.dumps(eval_result, indent=2))

        if verbose:
            print(f"    Result: {passed}/{total} expectations passed ({elapsed:.1f}s)", file=sys.stderr)
            for g in grades:
                status = "PASS" if g["passed"] else "FAIL"
                print(f"    [{status}] {g['text'][:70]}", file=sys.stderr)

    total_passed = sum(e["passed"] for e in eval_results)
    total_expectations = sum(e["total"] for e in eval_results)
    total_elapsed = sum(e["elapsed_seconds"] for e in eval_results)

    return {
        "skill": skill_name,
        "type": "functional",
        "summary": {
            "evals_run": len(eval_results),
            "total_passed": total_passed,
            "total_expectations": total_expectations,
            "pass_rate": round(total_passed / total_expectations, 2) if total_expectations > 0 else 0,
        },
        "results": eval_results,
        "elapsed_seconds": round(total_elapsed, 1),
    }


def grade_expectations(response_text, expectations):
    """Simple keyword/pattern grading of expectations against response text.

    For more rigorous grading, use the skill-creator's grader agent.
    """
    response_lower = response_text.lower()
    grades = []

    for expectation in expectations:
        passed, evidence = check_expectation(response_lower, response_text, expectation)
        grades.append({
            "text": expectation,
            "passed": passed,
            "evidence": evidence,
        })

    return grades


NEGATIVE_CLAUSE_RE = re.compile(r"\(?\bnot\b[^\"']*([\"'])(.+?)\1\)?")


def extract_negative_terms(expectation: str) -> list[str]:
    """Extract quoted terms from generic NOT clauses like ``(NOT 'elevenlabs')``."""
    return [match[1] for match in re.findall(r"\bnot\b[^\"']*([\"'])(.+?)\1", expectation, flags=re.IGNORECASE)]


ADVISORY_REFERENCE_RE = re.compile(
    r"\b(?:do\W+not|don't|does\W+not|not\W+us(?:e|ing)|avoid|"
    r"deprecated|legacy|old(?:er)?|instead\W+of)\b",
    flags=re.IGNORECASE,
)


ADVISORY_SCOPE_BREAK_RE = re.compile(
    r"(?:[.;]|—|--|\s-\s|\b(?:but|however|instead|rather)\b|"
    r",\s*(?:use|prefer|recommend|try|switch|call)\b)",
    flags=re.IGNORECASE,
)


def is_advisory_reference(response_text: str, match_start: int) -> bool:
    """Return true for negated prose that mentions a forbidden term as a warning."""
    line_start = response_text.rfind("\n", 0, match_start) + 1
    before_match = response_text[line_start:match_start]
    for advisory_match in ADVISORY_REFERENCE_RE.finditer(before_match):
        between = before_match[advisory_match.end():]
        if ADVISORY_SCOPE_BREAK_RE.search(between):
            continue
        if advisory_match.group(0).lower() in {"deprecated", "legacy", "old", "older"}:
            if re.match(r"\s*=", between):
                continue
        return True
    return False


def find_forbidden_reference(response_text: str, term: str, allowed_paths: tuple = ()) -> str | None:
    """Detect exact forbidden package, endpoint, or SDK method references.

    Terms containing a dot (e.g. 'client.dubbing') are method/attribute paths, not
    package names — those are forbidden as literal substrings when used, since
    import-context matching can't catch SDK method usage. So are CLI flags
    ('--env-path'), subcommands and other phrases with spaces, and `KEY=` lines. Terms starting with '/'
    are API paths — forbidden including their child routes, except child routes
    under any of ``allowed_paths`` (quoted paths from the same expectation that
    extend the forbidden path, e.g. NOT '/v1/dubbing' with '/v1/dubbing/project'
    quoted elsewhere as the allowed exception). Negated advisory prose may mention
    either form without counting as usage."""
    escaped = re.escape(term)
    if term.startswith("/"):
        # Each exemption allows the term when continued by an allowed child segment
        # (itself at a segment boundary, so '/project' exempts '/project' and
        # '/project/...' but not '/projects').
        exemptions = "".join(
            rf"(?!{re.escape(p[len(term):])}(?![\w-]))"
            for p in allowed_paths
            if p.startswith(term + "/")
        )
        for match in re.finditer(rf"(?i){escaped}{exemptions}(?![\w-])", response_text):
            if not is_advisory_reference(response_text, match.start()):
                return match.group(0)
        return None
    # CLI flags, subcommands, `KEY=` lines, and phrases are not packages either:
    # forbid them as literal substrings outside advisory prose.
    if "." in term or term.startswith("--") or re.search(r"[\s=]", term):
        for match in re.finditer(rf"(?i){escaped}", response_text):
            if not is_advisory_reference(response_text, match.start()):
                return match.group(0)
        return None
    patterns = [
        rf"(?im)^\s*import\s+(?:[\w*\s{{}},$]+\s+from\s+)?[\"']{escaped}[\"']\s*;?\s*$",
        rf"(?i)\brequire\(\s*[\"']{escaped}[\"']\s*\)",
        rf"(?i)\bimport\(\s*[\"']{escaped}[\"']\s*\)",
        rf"(?i)\b(?:npm\s+install|pnpm\s+add|yarn\s+add|bun\s+add)\s+{escaped}(?:\s|$)",
    ]

    for pattern in patterns:
        match = re.search(pattern, response_text)
        if match:
            return match.group(0)
    return None


GRADED_SUFFIXES = (
    ".py", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx",
    ".sh", ".json", ".yaml", ".yml", ".md", ".txt",
    ".go", ".rb", ".java", ".kt", ".kts", ".xml", ".cs", ".csproj", ".php", ".rs", ".toml", ".swift",
)
# Dependency manifests with no extension.
GRADED_NAMES = {"Gemfile"}
# A project's pages and components, graded only for skills whose workspace is the project.
PAGE_SUFFIXES = (".html", ".vue", ".svelte", ".astro")
LOCKFILES = {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "uv.lock", "poetry.lock"}
# What this runner writes into an eval folder, which is not the agent's answer.
RUNNER_FILES = {"response.md", "stderr.txt", "grading.json"}

SHOWS_RE = re.compile(
    r"^(?P<file>[\w./-]+\.\w+|[\w./-]*Gemfile|response) (?P<never>never )?shows (?P<first>.+?)(?: after (?P<second>.+?))?$"
)


def file_section(response_text, name):
    """The contents of output file `name` as appended to the graded text, or None."""
    marker = f"\n--- {name} ---\n"
    start = response_text.find(marker)
    if start < 0:
        return None
    rest = response_text[start + len(marker):]
    end = rest.find("\n\n--- ")
    return rest if end < 0 else rest[:end]


def check_shows(response_text, file, first, second, never=False):
    """`<file> shows <first> [after <second>]`: literal lines, in order. `response` is the
    agent's final message, matched case-insensitively. `never shows` passes exactly when
    `shows` would fail, and a file that was never written never shows anything."""
    if file == "response":
        reply = response_text.split("\n\n--- ", 1)[0].lower()
        missing = [t for t in (first, second) if t and t.lower() not in reply]
        found, evidence = (False, f"the response doesn't say {missing[0]!r}") if missing else (
            True, f"the response says {first!r}")
    else:
        section = file_section(response_text, file)
        lines = (section or "").splitlines()
        start = 0
        if second:
            at = next((i for i, line in enumerate(lines) if second in line), None)
            start = len(lines) if at is None else at + 1
        found = any(first in line for line in lines[start:])
        evidence = f"{file} {'shows' if found else 'does not show'} {first!r}" + (f" after {second!r}" if second else "")
    return (not found, evidence) if never else (found, evidence)


KEY_TERM_STOP_WORDS = {
    "uses", "with", "that", "this", "from", "have", "should", "must",
    "includes", "contains", "provides", "shows", "calls", "creates",
    "writes", "saves", "outputs", "handles", "defines", "sets",
    "parameter", "appropriate", "correct", "proper", "working", "valid",
    "using", "when", "does", "like", "also", "into", "some", "such",
    "each", "make", "need", "them", "their", "will", "been", "more",
    "very", "just", "only", "than", "other", "about", "over", "most",
    "equivalent", "similar", "least",
}


def mentions_word(text, word):
    """Match ``word`` as prose, not as part of an identifier, path, or URL."""
    return re.search(r"(?<![\w./-])%s(?![\w/-]|\.\w)" % re.escape(word), text) is not None


def check_key_terms(exp_lower, response_lower):
    """Return (passed, evidence) for the relaxed key-term match, or None without key terms."""
    words = (w.strip(".-") for w in re.findall(r"[\w@.-]+", exp_lower))
    key_terms = [w for w in words if len(w) > 3 and w not in KEY_TERM_STOP_WORDS]
    if not key_terms:
        return None
    matched = [t for t in key_terms if t in response_lower]
    # Relaxed: 35% match threshold instead of 50%
    if len(matched) / len(key_terms) >= 0.35:
        return True, "Found %d/%d key terms: %s" % (len(matched), len(key_terms), ", ".join(matched[:5]))
    missing = [t for t in key_terms if t not in response_lower]
    return False, "Missing key terms: %s" % ", ".join(missing[:5])


def check_expectation(response_lower, response_text, expectation):
    """Check a single expectation against the response. Returns (passed, evidence)."""
    exp_lower = expectation.lower()
    negative_terms = extract_negative_terms(expectation)
    # `<file> [never] shows <literal> [after <literal>]` and NOT-only expectations are exact checks.
    positive = re.sub(NEGATIVE_CLAUSE_RE.pattern, "", expectation, flags=re.IGNORECASE).strip()
    shows = SHOWS_RE.match(positive)
    if shows or (not positive and negative_terms):
        # Exact: a forbidden term may not appear anywhere in the graded text.
        for term in negative_terms:
            if term in response_text:
                return False, "Found forbidden reference: %s" % term
        if shows:
            return check_shows(response_text, shows["file"], shows["first"], shows["second"], bool(shows["never"]))
        return True, "No forbidden references"
    # Quoted API paths that are not themselves forbidden act as allowed exceptions
    # for path-based NOT terms (see find_forbidden_reference).
    quoted_strings = [m[1] for m in re.findall(r"([\"'])(.+?)\1", expectation)]
    allowed_paths = tuple(q for q in quoted_strings if q.startswith("/") and q not in negative_terms)

    # Negative deprecation checks must run before generic "from elevenlabs import" pattern
    # matching; otherwise expectations that quote the forbidden import pass incorrectly.
    if "not" in exp_lower and ("deprecated" in exp_lower or "do not use" in exp_lower):
        deprecated_patterns = [
            "from elevenlabs import generate",
            "from elevenlabs import voices",
            'require("elevenlabs")',
            "npm install elevenlabs",
        ]
        found_deprecated = [p for p in deprecated_patterns if p in response_lower]
        if found_deprecated:
            return False, "Found deprecated pattern: %s" % found_deprecated[0]
        for term in negative_terms:
            forbidden_match = find_forbidden_reference(response_text, term, allowed_paths)
            if forbidden_match:
                return False, "Found forbidden reference: %s" % forbidden_match
        return True, "No deprecated patterns found"

    for term in negative_terms:
        forbidden_match = find_forbidden_reference(response_text, term, allowed_paths)
        if forbidden_match:
            return False, "Found forbidden reference: %s" % forbidden_match

    filename_terms = list(dict.fromkeys(AUDIO_FILENAME_RE.findall(exp_lower)))
    if filename_terms:
        missing_filenames = [
            filename for filename in filename_terms if filename not in response_lower
        ]
        if missing_filenames:
            return False, "Missing filename(s): %s" % ", ".join(missing_filenames)

    # Direct pattern checks — look for specific API patterns in the response
    pattern_checks = [
        # SDK imports (specifically `from elevenlabs import ElevenLabs`)
        ("from elevenlabs import elevenlabs", "from elevenlabs import elevenlabs", "elevenlabs import"),
        ("elevenlabs()", "elevenlabs()", "client constructor"),
        ("elevenlabsclient", "elevenlabsclient", "JS client constructor"),
        # API methods
        ("text_to_speech.convert", "text_to_speech.convert", "TTS convert"),
        ("texttospeech.convert", "texttospeech.convert", "JS TTS convert"),
        ("speech_to_text.convert", "speech_to_text.convert", "STT convert"),
        ("speechtotext.convert", "speechtotext.convert", "JS STT convert"),
        ("text_to_sound_effects.convert", "text_to_sound_effects.convert", "SFX convert"),
        ("music.compose", "music.compose", "music compose"),
        ("speech_to_speech.convert", "speech_to_speech.convert", "voice changer convert"),
        ("speechtospeech.convert", "speechtospeech.convert", "JS voice changer convert"),
        ("eleven_multilingual_sts_v2", "eleven_multilingual_sts_v2", "multilingual STS model"),
        ("audio_isolation.convert", "audio_isolation.convert", "audio isolation convert"),
        ("audioisolation.convert", "audioisolation.convert", "JS audio isolation convert"),
        # Parameters
        ("model_id", "model_id", "model_id param"),
        ("modelid", "modelid", "JS modelId param"),
        ("voice_id", "voice_id", "voice_id param"),
        ("scribe_v3", "scribe_v3", "scribe_v3 model"),
        ("scribe_v2", "scribe_v2", "scribe_v2 model"),
        ("multilingual", "multilingual", "multilingual model"),
        ("music_length_ms", "music_length_ms", "music duration"),
        ("diariz", "diariz", "diarization"),
        # JS SDK
        ("@elevenlabs/elevenlabs-js", "@elevenlabs/elevenlabs-js", "JS SDK package"),
        ("@elevenlabs/", "@elevenlabs/", "JS SDK package"),
        # Agents
        ("elevenlabs agents", "elevenlabs agents", "CLI agents command"),
        ("elevenlabs-convai", "elevenlabs-convai", "ConvAI widget"),
        ("agent-id", "agent-id", "agent-id attribute"),
        ("agent_id", "agent_id", "agent_id attribute"),
        ("webhook", "webhook", "webhook tool"),
        # API key
        ("elevenlabs_api_key", "elevenlabs_api_key", "API key env var"),
    ]

    matched_pattern_checks = []
    seen_pattern_labels = set()
    for trigger, search, label in pattern_checks:
        if trigger in exp_lower and label not in seen_pattern_labels:
            matched_pattern_checks.append((search, label))
            seen_pattern_labels.add(label)

    pattern_check_passed = None
    pattern_check_evidence = ""
    if matched_pattern_checks:
        missing_patterns = [label for search, label in matched_pattern_checks if search not in response_lower]
        if missing_patterns:
            pattern_check_passed = False
            pattern_check_evidence = "Missing pattern(s): %s" % ", ".join(missing_patterns)
        else:
            pattern_check_passed = True
            pattern_check_evidence = "Found pattern(s): %s" % ", ".join(label for _, label in matched_pattern_checks)

    # Semantic checks for natural language expectations
    semantic_checks = [
        # Streaming
        (["streaming", "stream"], ["stream", "chunk", "generator", "yield", "async", "iter"], {"generator", "yield", "async", "iter"}),
        # File operations
        (["saves", "output", "file", "writes"], ["open(", "write", "save", ".mp3", ".wav", ".mp4"], {"open(", "save", ".mp3", ".wav", ".mp4"}),
        # Audio processing
        (["audio", "chunk"], ["chunk", "audio", "byte", "stream", "iter"], {"chunk", "byte", "iter"}),
        # Real-time / playback
        (["play", "real-time", "realtime"], ["play", "stream", "chunk", "audio", "realtime", "real-time"], {"realtime", "real-time"}),
        # Dashboard / instructions
        (["dashboard", "instructions"], ["dashboard", "elevenlabs.io", "settings", "profile", "api key", "navigate"], {"elevenlabs.io", "api key"}),
        # Validation / test API
        (["validate", "test", "api call"], ["validate", "verify", "test", "curl", "request", "/v1/user", "api.elevenlabs"], {"curl", "/v1/user", "api.elevenlabs"}),
        # Causes / suggestions / debugging
        (["suggests", "causes", "expired", "debug"], ["expired", "invalid", "wrong", "rotate", "regenerate", "check", "verify", "troubleshoot", "common", "missing", "401", "cause"], {"expired", "invalid", "regenerate", "troubleshoot", "missing"}),
        # Steps / getting new key
        (["steps", "new key", "get a new"], ["step", "new key", "generate", "create", "regenerate", "dashboard", "replace"], {"new key", "regenerate", "replace"}),
        # System prompt
        (["system prompt"], ["system", "prompt", "instruction", "persona", "role"], {"persona", "role"}),
        # Tool / booking / availability
        (["tool", "checking", "booking", "availability"], ["tool", "function", "action", "book", "reserv", "avail", "check"], {"reserv", "avail"}),
        # Speaker labels / diarization
        (["speaker", "speaker label", "who said what", "diariz"], ["speaker", "speaker_id", "speaker:", "speaker label", "speaker_label", "diariz", "segment", "utterance"], {"speaker", "speaker_id", "speaker:", "speaker label", "speaker_label", "diariz"}),
        # Instruments / musical
        (["instrument", "musical"], ["instrument", "piano", "guitar", "drum", "bass", "string", "synth", "musical"], {"piano", "guitar", "drum", "bass", "string", "synth"}),
        # Timestamps / processing
        (["timestamp", "timestamped", "word-level"], ["timestamp", "word", "time", "start", "end", "display", "print", "output", "format"], {"timestamp", "start", "end", "format"}),
        # Lyrics / composition
        (["lyrics", "coding", "programming"], ["lyrics", "lyric", "coding", "code", "program", "develop", "debug"], {"lyrics", "lyric", "coding", "program", "develop", "debug"}),
    ]

    semantic_check_applied = False
    semantic_check_evidence = ""
    semantic_check_passed = False
    for triggers, indicators, strong_indicators in semantic_checks:
        if any(mentions_word(exp_lower, t) for t in triggers):
            semantic_check_applied = True
            found = [ind for ind in indicators if ind in response_lower]
            if len(found) >= 2:
                semantic_check_passed = True
                semantic_check_evidence = "Semantic match: %s" % ", ".join(found[:4])
                break
            if len(found) == 1 and found[0] in strong_indicators:
                semantic_check_passed = True
                semantic_check_evidence = "Strong semantic match: %s" % found[0]
                break
            if not semantic_check_evidence:
                semantic_check_evidence = "Missing semantic indicators: %s" % ", ".join(indicators[:4])

    if matched_pattern_checks and semantic_check_applied:
        if not pattern_check_passed:
            return False, pattern_check_evidence
        if not semantic_check_passed:
            return False, semantic_check_evidence
        return True, "%s; %s" % (pattern_check_evidence, semantic_check_evidence)

    if matched_pattern_checks:
        return pattern_check_passed, pattern_check_evidence

    key_term_check = check_key_terms(exp_lower, response_lower)

    if semantic_check_applied:
        if not semantic_check_passed:
            return False, semantic_check_evidence
        # Semantic indicators are generic words, so the expectation's own terms must also appear.
        if key_term_check and not key_term_check[0]:
            return key_term_check
        return True, semantic_check_evidence

    if key_term_check:
        return key_term_check

    if negative_terms:
        return True, "Forbidden references absent: %s" % ", ".join(negative_terms)

    return False, "Could not verify expectation"


def generate_report(trigger_results, functional_results, output_dir, skills):
    """Generate a markdown summary report."""
    lines = ["# Skills Evaluation Report", ""]
    lines.append(f"**Date:** {time.strftime('%Y-%m-%d %H:%M')}")
    lines.append(f"**Output:** `{output_dir}`")
    lines.append("")

    # Overall summary
    lines.append("## Summary")
    lines.append("")
    lines.append("| Skill | Trigger | Functional |")
    lines.append("|-------|---------|------------|")

    trigger_by_skill = {r["skill"]: r for r in trigger_results}
    func_by_skill = {r["skill"]: r for r in functional_results}

    for skill in skills:
        tr = trigger_by_skill.get(skill, {})
        fr = func_by_skill.get(skill, {})

        if "error" in tr:
            trigger_str = f"error"
        elif "summary" in tr:
            s = tr["summary"]
            trigger_str = f"{s['passed']}/{s['total']}"
        else:
            trigger_str = "-"

        if "error" in fr:
            func_str = "error"
        elif "summary" in fr:
            s = fr["summary"]
            func_str = f"{s['total_passed']}/{s['total_expectations']}"
        else:
            func_str = "-"

        lines.append(f"| {skill} | {trigger_str} | {func_str} |")

    lines.append("")

    # Trigger details
    if trigger_results:
        lines.append("## Trigger Evaluation Details")
        lines.append("")
        for r in trigger_results:
            if "error" in r:
                lines.append(f"### {r['skill']}: ERROR - {r['error']}")
                continue
            s = r["summary"]
            lines.append(f"### {r['skill']} ({s['passed']}/{s['total']} passed, {r['elapsed_seconds']}s)")
            lines.append("")
            failures = [res for res in r["results"] if not res["pass"]]
            if failures:
                lines.append("**Failures:**")
                for f in failures:
                    rate = f"{f['triggers']}/{f['runs']}"
                    expected = "trigger" if f["should_trigger"] else "not trigger"
                    lines.append(f"- rate={rate} (expected {expected}): {f['query'][:80]}")
                lines.append("")
            else:
                lines.append("All queries passed.")
                lines.append("")

    # Functional details
    if functional_results:
        lines.append("## Functional Evaluation Details")
        lines.append("")
        for r in functional_results:
            if "error" in r:
                lines.append(f"### {r['skill']}: ERROR - {r['error']}")
                continue
            s = r["summary"]
            lines.append(f"### {r['skill']} ({s['total_passed']}/{s['total_expectations']} passed, {r['elapsed_seconds']}s)")
            lines.append("")
            for ev in r["results"]:
                lines.append(f"#### Eval {ev['eval_id']} ({ev['passed']}/{ev['total']})")
                lines.append("")
                lines.append(f"**Prompt:** {ev['prompt']}")
                lines.append("")

                # Expectations
                lines.append("**Expectations:**")
                for g in ev["grades"]:
                    status = "PASS" if g["passed"] else "FAIL"
                    lines.append(f"- [{status}] {g['text']} — {g['evidence']}")
                lines.append("")

                # Generated response
                response = ev.get("response", "")
                if response:
                    lines.append("<details>")
                    lines.append(f"<summary>Generated Response ({len(response)} chars)</summary>")
                    lines.append("")
                    lines.append(response)
                    lines.append("")
                    lines.append("</details>")
                    lines.append("")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Run evaluations across all ElevenLabs skills")
    parser.add_argument("--skills", nargs="*", default=ALL_SKILLS, help="Skills to evaluate (default: all)")
    parser.add_argument("--trigger-only", action="store_true", help="Run trigger evals only")
    parser.add_argument("--functional-only", action="store_true", help="Run functional evals only")
    parser.add_argument(
        "--model",
        default=DEFAULT_CURSOR_MODEL,
        help="Model for cursor-agent (default: %(default)s; see `cursor-agent --list-models`)",
    )
    parser.add_argument("--workers", type=int, default=8, help="Parallel workers for trigger evals")
    parser.add_argument("--runs-per-query", type=int, default=3, help="Runs per trigger query")
    parser.add_argument("--timeout", type=int, default=450, help="Timeout per functional eval (seconds)")
    parser.add_argument("--trigger-timeout", type=int, default=45, help="Timeout per trigger query (seconds)")
    parser.add_argument("--output-dir", default=None, help="Output directory (default: evals/results/<timestamp>)")
    parser.add_argument("--verbose", "-v", action="store_true", help="Verbose output")
    args = parser.parse_args()

    if args.trigger_only and args.functional_only:
        parser.error("cannot combine --trigger-only and --functional-only")

    run_trigger = not args.functional_only
    run_functional = not args.trigger_only

    # Set up output directory
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    if args.output_dir:
        # Honor user-specified directory and allow reuse. Resolve to an absolute path:
        # functional evals pass eval_dir as both cwd and --workspace to cursor-agent,
        # and a relative workspace would be re-resolved against that cwd (doubled path).
        output_dir = Path(args.output_dir).resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
    else:
        # Create a unique default directory to avoid mixing results from concurrent runs
        base_results_dir = EVALS_DIR / "results"
        for _ in range(5):
            unique_suffix = uuid.uuid4().hex[:8]
            output_dir = base_results_dir / f"{timestamp}_{unique_suffix}"
            try:
                output_dir.mkdir(parents=True, exist_ok=False)
                break
            except FileExistsError:
                # Extremely unlikely; retry with a new suffix
                continue
        else:
            # If we somehow failed repeatedly, let the exception surface
            output_dir.mkdir(parents=True, exist_ok=False)

    print(f"Skills Evaluation", file=sys.stderr)
    print(f"  Skills: {', '.join(args.skills)}", file=sys.stderr)
    print(f"  Trigger evals: {'yes' if run_trigger else 'no'}", file=sys.stderr)
    print(f"  Functional evals: {'yes' if run_functional else 'no'}", file=sys.stderr)
    print(f"  Output: {output_dir}", file=sys.stderr)
    print(f"  Model: {args.model}", file=sys.stderr)
    print("", file=sys.stderr)

    trigger_results = []
    functional_results = []

    # Run trigger evals
    if run_trigger:
        print("Running trigger evaluations...", file=sys.stderr)
        for skill in args.skills:
            result = run_trigger_eval_for_skill(
                skill_name=skill,
                model=args.model,
                workers=args.workers,
                runs_per_query=args.runs_per_query,
                timeout=args.trigger_timeout,
                verbose=args.verbose,
            )
            trigger_results.append(result)

    # Run functional evals
    if run_functional:
        print("\nRunning functional evaluations...", file=sys.stderr)
        for skill in args.skills:
            result = run_functional_eval_for_skill(
                skill_name=skill,
                model=args.model,
                output_dir=output_dir,
                timeout=args.timeout,
                verbose=args.verbose,
            )
            functional_results.append(result)

    # Generate report
    report = generate_report(trigger_results, functional_results, output_dir, args.skills)
    report_path = output_dir / "report.md"
    report_path.write_text(report)

    # Save raw results
    all_results = {
        "timestamp": timestamp,
        "skills": args.skills,
        "trigger_results": trigger_results,
        "functional_results": functional_results,
    }
    (output_dir / "results.json").write_text(json.dumps(all_results, indent=2))

    # Print report
    print("\n" + report)
    print(f"\nResults saved to: {output_dir}", file=sys.stderr)


if __name__ == "__main__":
    main()
