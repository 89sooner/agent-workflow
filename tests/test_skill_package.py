"""Check the shared skill as a portable package and as a linked install."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import re
import tempfile
import unittest

from install import install


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/agent-workflow"
UPSTREAM = "https://github.com/89sooner/agent-workflow/blob/main/"


class SkillPackageTests(unittest.TestCase):
    def test_manual_links_resolve_across_checkout_and_standalone_copy(self):
        manuals = set()
        for file in SKILL.rglob("*.md"):
            for href in re.findall(r"\]\(([^)]+)\)", file.read_text(encoding="utf-8")):
                with self.subTest(file=file, href=href):
                    path, _, fragment = href.partition("#")
                    if path.startswith(UPSTREAM):
                        doc = path.removeprefix(UPSTREAM)
                        manuals.add(doc)
                        target = ROOT / doc
                        self.assertTrue(target.resolve().is_relative_to(ROOT))
                    elif path.startswith("https://") or not path:
                        continue
                    else:
                        target = (file.parent / path).resolve()
                        self.assertTrue(target.is_relative_to(SKILL))
                    self.assertTrue(target.is_file())
                    if fragment:
                        self.assertIn(f'id="{fragment}"', target.read_text(encoding="utf-8"))
        self.assertTrue({"docs/USER_GUIDE.ko.md", "profiles/README.md"} <= manuals)

    def test_install_exposes_metadata_and_launcher_from_the_same_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for profile in (".codex", ".claude", ".config/opencode"):
                (home / profile).mkdir(parents=True)
            with redirect_stdout(StringIO()):
                install(home, ROOT)
            for profile in (".codex", ".claude", ".config/opencode"):
                resolved = (home / profile / "skills/agent-workflow").resolve(strict=True)
                self.assertEqual(resolved, SKILL)
                self.assertEqual((resolved / "../../bin/agent-workflow").resolve(strict=True),
                                 (home / ".local/bin/agent-workflow").resolve(strict=True))
                metadata = (resolved / "agents/openai.yaml").read_text(encoding="utf-8")
                self.assertIn("$agent-workflow", metadata)
