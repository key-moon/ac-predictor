import os
from pathlib import Path
import subprocess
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
        for rc in (0, 1, 75):
            result = subprocess.run(["bash", "-e", "-c", fake + shell], capture_output=True,
                text=True, env=dict(os.environ, HEALTHCHECK_UUID="test", OPERATION="update-aperfs",
                                    CONTEST="abc488", RC=str(rc)))
            self.assertEqual(result.returncode, 0 if rc == 75 else rc)
            self.assertIn("args=update-aperfs --contest abc488", result.stdout)
            if rc == 75:
                self.assertNotIn("ping=", result.stderr)
            else:
                self.assertIn(f"ping=https://hc-ping.com/test/{rc}", result.stderr)

    def test_plan_contract(self):
        folder = Path(__file__).resolve().parents[2] / ".github/workflows"
        workflow = (folder / "crawler.yaml").read_text()
        self.assertIn("inputs.ratings_only", workflow)
        self.assertNotIn("refresh-results", workflow)
        self.assertNotIn("full_refresh", workflow)
