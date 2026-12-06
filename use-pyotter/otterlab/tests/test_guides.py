"""The guides cover every file type, and the commands and code in them still work."""

import json
import re
import shlex
import unittest
from pathlib import Path

from otterlab import otter

GUIDES = Path(__file__).resolve().parents[2] / "guides"
TYPES = ("forecast", "spawns", "route", "scenario", "run")
COMMAND = re.compile(r"uv run otter (.+?)(?:\s+#.*)?$")


def otter_commands(text: str) -> list[str]:
    """Every `uv run otter ...` command in a guide, without its comment."""
    commands = []
    for line in text.splitlines():
        match = COMMAND.search(line.strip().strip("`"))
        if match:
            commands.append(match.group(1).strip().strip("`"))
    return commands


class Guides(unittest.TestCase):
    def test_every_type_has_a_page_and_a_notebook(self):
        for name in TYPES:
            self.assertTrue((GUIDES / f"{name}.md").is_file(), name)
            self.assertTrue((GUIDES / f"{name}.ipynb").is_file(), name)

    def test_every_otter_command_in_the_guides_parses(self):
        parser = otter.parser()
        pages = sorted(GUIDES.glob("*.md"))
        for page in pages:
            for command in otter_commands(page.read_text()):
                if "TYPE" in command or command.endswith("--help"):
                    continue
                with self.subTest(page=page.name, command=command):
                    try:
                        parser.parse_args(shlex.split(command))
                    except SystemExit:
                        self.fail(f"{page.name}: `otter {command}` does not parse")

    def test_every_notebook_cell_compiles(self):
        for notebook in sorted(GUIDES.glob("*.ipynb")):
            cells = json.loads(notebook.read_text())["cells"]
            for index, cell in enumerate(cells):
                if cell["cell_type"] != "code":
                    continue
                source = "".join(line for line in cell["source"] if not line.startswith("%"))
                with self.subTest(notebook=notebook.name, cell=index):
                    compile(source, f"{notebook.name}[{index}]", "exec")

    def test_notebooks_are_saved_without_outputs(self):
        for notebook in sorted(GUIDES.glob("*.ipynb")):
            for cell in json.loads(notebook.read_text())["cells"]:
                self.assertEqual(cell.get("outputs", []), [], notebook.name)
