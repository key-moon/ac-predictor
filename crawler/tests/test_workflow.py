import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase


class WorkflowTests(TestCase):
    def test_healthcheck_under_errexit(self):
        folder = Path(__file__).resolve().parents[2] / ".github/workflows"
        workflow = (folder / "run-crawler.yaml").read_text()
        shell = workflow.split("id: crawl", 1)[1].split("run: |", 1)[1].split("      - name:", 1)[0]
        self.assertIn("queue: max", workflow)
        self.assertIn("fetch-depth: 1", workflow)
        self.assertIn("fetch-tags: false", workflow)
        self.assertNotIn("unshallow", workflow)
        # Run the real step with both external commands replaced by functions.
        fake = """
ac-predictor-crawler-runner() { echo "args=$*"; return "$RC"; }
curl() { echo "ping=${!#}" >&2; return 1; }
"""
        for operation, contest, rc in [
            ("update-aperfs", "abc488,ahc074", 0), ("update-aperfs", "abc488", 1), ("update-aperfs", "abc488", 75),
            ("crawl-results", "", 0), ("refresh-results", "", 0), ("refresh-results", "", 1), ("refresh-results", "", 75),
        ]:
            result = subprocess.run(["bash", "-e", "-c", fake + shell], capture_output=True,
                text=True, env=dict(os.environ, HEALTHCHECK_UUID="test", OPERATION=operation,
                                    REFRESH_HEALTHCHECK_UUID="weekly" if operation == "refresh-results" else "",
                                    CONTEST=contest, RC=str(rc)))
            self.assertEqual(result.returncode, 0 if rc == 75 else rc)
            self.assertIn(f"args={operation}" + (f" --contest {contest}" if contest else ""), result.stdout)
            if rc == 75:
                self.assertNotIn("ping=", result.stderr)
            else:
                self.assertIn(f"ping=https://hc-ping.com/test/{rc}", result.stderr)
                self.assertEqual(result.stderr.count("ping="), 2 if operation == "refresh-results" else 1)
                if operation == "refresh-results":
                    self.assertIn(f"ping=https://hc-ping.com/weekly/{rc}", result.stderr)

    def test_plan_contract(self):
        folder = Path(__file__).resolve().parents[2] / ".github/workflows"
        workflow = (folder / "crawler.yaml").read_text()
        self.assertIn("use_cached_results:", workflow)
        shell = workflow.split("id: plan", 1)[1].split("run: |", 1)[1].split("  probe:", 1)[0]
        for plan, use_cached, operation, healthcheck in [
            ("prepare-contests", "true", "update-aperfs", "aperfs"),
            ("sync-results", "true", "crawl-results", "results"),
            ("sync-results", "false", "refresh-results", "refresh"),
        ]:
            with TemporaryDirectory() as folder:
                output = Path(folder) / "output"
                env = dict(os.environ, PLAN=plan, USE_CACHED_RESULTS=use_cached,
                           CONTEST="abc488,ahc074" if plan == "prepare-contests" else "",
                           GITHUB_OUTPUT=str(output))
                subprocess.run(["bash", "-e", "-c", shell], env=env, check=True)
                self.assertEqual(output.read_text().splitlines(),
                                 [f"operation={operation}", f"healthcheck={healthcheck}"])
