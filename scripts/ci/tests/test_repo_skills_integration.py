"""Exercise the installed Repo Skills handoff and Loom landing recipes."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
REPO_SKILLS = ROOT / ".claude/skills/repo"
REFERENCES = REPO_SKILLS / "references"
NOTE = ".claude/handoff.md"


def bash_block(path, marker):
    blocks = re.findall(r"^```bash\n(.*?)^```$", path.read_text(), re.M | re.S)
    (block,) = (block for block in blocks if marker in block)
    return block


class RepoSkillsIntegrationTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        self.env = {
            key: value for key, value in os.environ.items()
            if not key.startswith(("GIT_", "LOOM_", "REPO_HANDOFF_", "CLAUDE_PROJECT_DIR"))
        }
        self.env.update({
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Integration Test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Integration Test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
            "TMPDIR": scratch.name,
        })
        self.repo = self.scratch / "consumer repo"
        self.repo.mkdir()
        self.git(self.repo, "init", "-q", "-b", "main")

    def run_command(self, *args, cwd, stdin=None, env=None, expected=0):
        result = subprocess.run(
            args, cwd=cwd, input=stdin, env=self.env | (env or {}),
            text=True, capture_output=True, timeout=60,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout

    def git(self, repo, *args):
        return self.run_command("git", *args, cwd=repo).strip()

    def set_up_handoff(self):
        hooks = self.repo / ".claude/skills/repo/hooks"
        hooks.mkdir(parents=True)
        for name in ("guard-agy-bridge.sh", "session-start-handoff.sh"):
            shutil.copy2(REPO_SKILLS / "hooks" / name, hooks)
        self.agents = self.repo / ".agents"
        self.agents.mkdir()
        wiring = ROOT / ".agents/hooks.json"
        shutil.copy2(wiring, self.agents)
        handoff = json.loads(wiring.read_text())["repo-skills-handoff"]
        self.agy_hook = handoff["SessionStart"][0]["command"]
        self.claude_hook = hooks / "session-start-handoff.sh"
        shutil.copy2(ROOT / ".gitignore", self.repo)
        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-qm", "Install hooks")
        self.note = self.repo / NOTE

    def agy_start(self, env=None):
        return json.loads(self.run_command(
            self.agy_hook, cwd=self.agents, env=env,
            stdin=json.dumps({"cwd": str(self.agents), "hookEventName": "SessionStart"}),
        ))

    def claude_start(self, env=None):
        return self.run_command(
            self.claude_hook, cwd=self.agents, env=env,
            stdin=json.dumps({"cwd": str(self.agents), "source": "startup"}),
        )

    def test_local_handoff_preflight_and_runtime_output(self):
        self.set_up_handoff()
        preflight = bash_block(REFERENCES / "handoff-runtimes.md", "AGY_CMDS=")
        self.run_command("bash", "-e", "-c", preflight, cwd=self.repo)
        self.assertEqual(self.agy_start(), {})
        self.note.write_text("# Handoff\nReview the pending design notes.\n")
        output = self.agy_start()
        notice = (
            "A local /repo:handoff note is pending. "
            "The operator can open .claude/handoff.md to review it."
        )
        self.assertEqual(output, {"injectSteps": [{"systemMessage": {"systemMessage": notice}}]})
        self.assertEqual(self.agy_start({"LOOM_ROLE": "doctor"}), {})
        self.assertIn("Review the pending design notes.", self.claude_start())
        self.note.write_text("Another local note.")
        self.assertEqual(self.agy_start(), output)
        self.assertEqual(self.git(self.repo, "status", "--porcelain"), "")

    def test_handoff_ignores_tracked_notes(self):
        self.set_up_handoff()
        self.note.write_text("A checked-in fixture note.\n")
        self.git(self.repo, "add", "-f", NOTE)
        self.assertEqual(self.agy_start(), {})
        self.assertEqual(self.claude_start(), "")
        self.git(self.repo, "commit", "-qm", "Track fixture note")
        self.git(self.repo, "rm", "--cached", NOTE)
        self.assertEqual(self.agy_start(), {})
        self.assertEqual(self.claude_start(), "")

    def test_handoff_ignores_symlinks_and_unignored_notes(self):
        self.set_up_handoff()
        sample = self.scratch / "sample.md"
        sample.write_text("A plain test fixture.\n")
        self.note.symlink_to(sample)
        self.assertEqual(self.agy_start(), {})
        self.assertEqual(self.claude_start(), "")
        self.note.unlink()
        (self.repo / ".gitignore").write_text("")
        self.note.write_text(sample.read_text())
        self.assertEqual(self.agy_start(), {})
        self.assertEqual(self.claude_start(), "")

    def test_sibling_visibility_is_claude_only(self):
        self.set_up_handoff()
        sibling = self.scratch / "sibling"
        (sibling / ".claude").mkdir(parents=True)
        self.git(sibling, "init", "-q", "-b", "main")
        (sibling / ".gitignore").write_text(f"/{NOTE}\n")
        sibling_note = sibling / NOTE
        sibling_note.write_text("Sibling fixture body.\n")
        env = {"REPO_HANDOFF_SIBLING_ROOT": str(self.scratch)}
        self.assertEqual(self.agy_start(env), {})
        context = json.loads(self.claude_start(env))["hookSpecificOutput"]["additionalContext"]
        self.assertIn(str(sibling_note), context)
        self.assertNotIn("Sibling fixture body.", context)

    def test_loom_output_mode_lands_on_selected_tooling_branch(self):
        source = self.scratch / "Loom source"
        (source / "defaults/hooks").mkdir(parents=True)
        self.git(source, "init", "-q", "-b", "main")
        hook = source / "defaults/hooks/example.sh"
        hook.write_text("#!/usr/bin/env bash\necho updated\n")
        (source / "package.json").write_text('{"version":"9.0.1"}\n')
        self.git(source, "add", ".")
        self.git(source, "commit", "-qm", "Update the example hook")
        source_head = self.git(source, "rev-parse", "HEAD")

        for path in ("scripts/resync-installed.sh", "scripts/lib/install-metadata-json.sh",
                     "scripts/lib/source-remote.sh"):
            dest = self.repo / ".loom" / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / ".loom" / path, dest)
        installed_hook = self.repo / ".loom/hooks/example.sh"
        installed_hook.parent.mkdir()
        installed_hook.write_text("#!/usr/bin/env bash\necho original\n")
        metadata = self.repo / ".loom/install-metadata.json"
        metadata.write_text(json.dumps({"loom_version": "9.0.0", "installed_files": []}))
        shutil.copy2(ROOT / ".gitattributes", self.repo)
        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-qm", "chore: install Loom v9.0.0")
        main_head = self.git(self.repo, "rev-parse", "HEAD")
        land = self.scratch / "tooling worktree"
        self.git(self.repo, "worktree", "add", "-q", "-b", "tooling/update-loom-9.0.1", str(land))
        self.git(land, "commit", "--allow-empty", "-qm", "Advance the selected branch")
        land_base = self.git(land, "rev-parse", "HEAD")

        update = REFERENCES / "update-tools-update.md"
        preview = bash_block(update, "LOOM_PREVIEW_RC=0")
        apply = bash_block(update, 'git -C "$LOOM_STAGE" status --short')
        landing = bash_block(REFERENCES / "update-tools-landing.md", "LOOM_COMMIT=")
        checks = '''
test "$LOOM_PREVIEW_RC" = 2
test ! -e "$LOOM_STAGE"
test -z "$(git -C "$LAND" status --porcelain)"
'''
        stage = '''
test "$(git -C "$LOOM_STAGE" rev-parse HEAD)" = "$LOOM_BASE"
test -z "$(git -C "$LAND" status --porcelain)"
grep -Fxq '    git --literal-pathspecs add -- .loom/hooks/example.sh .loom/install-metadata.json' <<< "$APPLY_OUTPUT"
git -C "$LOOM_STAGE" --literal-pathspecs add -- .loom/hooks/example.sh .loom/install-metadata.json
'''
        self.run_command(
            "bash", "-e", "-o", "pipefail", "-c",
            preview + checks + 'APPLY_OUTPUT="$(\n' + apply + '\n)"\n'
            + 'printf "%s\\n" "$APPLY_OUTPUT"\n' + stage + landing,
            cwd=self.repo, env={"LAND": str(land), "LOOM_SOURCE": str(source),
                                "MSG": "chore(loom): resync installed Loom to v9.0.1"},
        )
        self.assertEqual(self.git(land, "rev-parse", "HEAD^"), land_base)
        self.assertEqual(
            set(self.git(land, "diff", "--name-only", land_base, "HEAD").splitlines()),
            {".loom/hooks/example.sh", ".loom/install-metadata.json"},
        )
        self.assertEqual(self.git(land, "branch", "--show-current"), "tooling/update-loom-9.0.1")
        self.assertEqual((land / ".loom/hooks/example.sh").read_text(), hook.read_text())
        updated = json.loads((land / ".loom/install-metadata.json").read_text())
        self.assertEqual((updated["loom_version"], updated["loom_commit"]), ("9.0.1", source_head))
        self.assertEqual(self.git(self.repo, "rev-parse", "HEAD"), main_head)
        self.assertEqual(self.git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(self.git(land, "status", "--porcelain"), "")
        self.assertEqual(self.git(self.repo, "worktree", "list").count("\n"), 1)


if __name__ == "__main__":
    unittest.main()
