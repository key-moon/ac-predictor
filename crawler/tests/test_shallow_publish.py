import importlib
import os
from pathlib import Path
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import patch


class ShallowPublishTests(TestCase):
    def git(self, directory, *command):
        return subprocess.check_output(
            ["git", "-C", str(directory), *command], text=True,
            stderr=subprocess.PIPE,
        ).strip()

    def test_shallow_checkout_pushes_without_fetch_and_rejects_conflict(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.git(root, "init", "--bare", "--initial-branch=master", "remote.git")
            self.git(root, "clone", str(root / "remote.git"), "seed")
            seed = root / "seed"
            env = {
                "GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
                "GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
                "REPOSITORY_PATH": str(root / "shallow"), "AC_PREDICTOR_FRESH_CHECKOUT": "1",
            }
            with patch.dict(os.environ, env):
                for i in range(2):
                    (seed / "data").write_text(str(i))
                    self.git(seed, "add", "data")
                    self.git(seed, "commit", "-m", str(i))
                self.git(seed, "push", "-u", "origin", "master")
                self.git(root, "clone", "--depth=1", (root / "remote.git").as_uri(), "shallow")
                shallow = root / "shallow"
                self.assertEqual(self.git(shallow, "rev-parse", "--is-shallow-repository"), "true")
                self.assertEqual(self.git(shallow, "rev-list", "--count", "HEAD"), "1")
                from runner import main
                importlib.reload(main)
                with patch.object(main, "pull") as pull:
                    main.init_repository()
                    pull.assert_not_called()
                (shallow / "new").write_text("crawler output")
                main.commit_and_push()
                self.assertEqual(self.git(root / "remote.git", "show", "master:new"), "crawler output")

                self.git(seed, "pull", "--ff-only")
                (seed / "external").write_text("keep")
                self.git(seed, "add", "external")
                self.git(seed, "commit", "-m", "external writer")
                self.git(seed, "push", "origin", "master")
                (shallow / "new").write_text("stale calculation")
                with self.assertRaises(subprocess.CalledProcessError):
                    main.commit_and_push()
                self.assertEqual(self.git(root / "remote.git", "show", "master:external"), "keep")
                self.assertEqual(self.git(root / "remote.git", "show", "master:new"), "crawler output")
