from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check-toolkit.py"


def load_validator():
    spec = importlib.util.spec_from_file_location("check_toolkit", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load toolkit validator")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ToolkitTests(unittest.TestCase):
    def test_public_toolkit_contract(self) -> None:
        load_validator().validate()

    def test_plugin_assets_cannot_escape_the_archive(self) -> None:
        validator = load_validator()

        for path in ("../../README.md", "/tmp/icon.svg"):
            with self.subTest(path=path):
                with self.assertRaises(ValueError):
                    validator.plugin_file(path, "logo")

    def test_skill_links_resolve_within_the_bundle(self) -> None:
        validator = load_validator()
        with TemporaryDirectory() as directory:
            bundle = Path(directory).resolve()
            skills = bundle / "skills"
            skill = skills / "example"
            references = skill / "references"
            references.mkdir(parents=True)
            (references / "Guide (native).md").touch()
            (references / "evidence.md").touch()
            (references / "my_file.md").touch()
            (skill / "assets").mkdir()
            (skill / "assets" / "thumb.png").touch()
            (skill / "SKILL.md").write_text(
                '[Guide](<references/Guide (native).md#setup> "Native setup")\n'
                '[Guide]: references/Guide%20(native).md\n'
                '[Policy](https://example.com/)\n'
                '[CDN](//example.com/resource)\n'
                '[Start](#start)\n'
                r'[Escaped path](references/my\_file.md)' '\n'
                '[![Diagram](assets/thumb.png)](references/evidence.md)\n'
                '[Wrapped\nguide](\n  references/evidence.md)\n'
                '[Something unfinished\n\n](absent.md)\n'
                '[Something unfinished\n> ](absent.md)\n\n'
                '> [Something unfinished\n# ](absent.md)\n\n'
                'Read `references/evidence.md`.\n'
                '`literal [example](absent.md)`\n'
                '````markdown\n```\n> [Example](absent.md)\n````\n\n'
                '10. An example\n\n      ~~~markdown\n    [Example](absent.md)\n    ~~~\n'
                '11. ```markdown\n    [Example](absent.md)\n    ```\n\n'
                '> ```markdown\n> [Example](absent.md)\n> ```\n\n'
                '12. Quoted example\n    > ```markdown\n    > [Example](absent.md)\n    > ```\n',
                encoding="utf-8",
            )
            (references / "overview.md").write_text(
                '[Sibling](evidence.md) and `references/evidence.md`\n',
                encoding="utf-8",
            )

            validator.validate_skill_links(skills, bundle)

    def test_skill_links_reject_missing_paths_and_archive_escapes(self) -> None:
        validator = load_validator()
        for text, error in (
            ("[Guide](missing.md)", "missing bundled path"),
            ("[Guide]: missing.md", "missing bundled path"),
            ("Read `references/missing.md`", "missing bundled path"),
            ("[Wrong case](references/Evidence.md)", "missing bundled path"),
            ("```xcodebuild``` runs tests.\n[Guide](missing.md)", "missing bundled path"),
            ("10. Example\n    ```\n    example\n\n[Guide](missing.md)", "missing bundled path"),
            ("> ```\n> Example\n\n> [Guide](missing.md)", "missing bundled path"),
            ("[![Diagram](assets/thumb.png)](references/missing.md)", "missing bundled path"),
            ("[Guide [iOS]](missing.md)", "missing bundled path"),
            ("[Release\n evidence](references/missing.md)", "missing bundled path"),
            ("- See the [release\nevidence](references/missing.md)", "missing bundled path"),
            ("> See the [release\nevidence](references/missing.md)", "missing bundled path"),
            ("[Guide](\n  missing.md)", "missing bundled path"),
            ("[Guide]:\n  missing.md", "missing bundled path"),
            (r"\\[Guide](missing.md)", "missing bundled path"),
            (r"[Guide](references\missing.md)", "non-portable bundled path"),
            (r"[Guide]: references\missing.md", "non-portable bundled path"),
            (r"Read `references\missing.md`", "non-portable bundled path"),
            (r"[Guide](C:\guide.md)", "non-portable bundled path"),
            ("[Outside](../../../private.md)", "outside the plugin archive"),
            ("[Absolute](/tmp/guide.md)", "outside the plugin archive"),
        ):
            with self.subTest(text=text), TemporaryDirectory() as directory:
                bundle = Path(directory).resolve()
                skills = bundle / "skills"
                skill = skills / "example"
                (skill / "references").mkdir(parents=True)
                (skill / "references" / "evidence.md").touch()
                (skill / "assets").mkdir()
                (skill / "assets" / "thumb.png").touch()
                source = skill / "SKILL.md"
                source.write_text(text, encoding="utf-8")

                with self.assertRaisesRegex(ValueError, rf"skills/example/SKILL.md.*{error}"):
                    validator.validate_skill_links(skills, bundle)

    def test_tag_push_can_create_a_release_without_personal_auth(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(
            encoding="utf-8"
        )

        self.assertIn('tags:\n      - "v*.*.*"', workflow)
        self.assertIn("contents: write", workflow)
        self.assertIn("GH_TOKEN: ${{ github.token }}", workflow)
        self.assertIn('gh release create "${RELEASE_TAG}"', workflow)
        self.assertNotIn("secrets.", workflow)

    def test_node20_action_major_is_rejected(self) -> None:
        validator = load_validator()

        for uses_key in ("uses", '"uses"'):
            with self.subTest(uses_key=uses_key):
                with self.assertRaisesRegex(ValueError, "Node 24 requires at least v6"):
                    validator.validate_node24_action_references(
                        {
                            ".github/workflows/ci.yml": (
                                f"- {uses_key}: actions/setup-python@v5\n"
                            )
                        }
                    )

    def test_unknown_official_action_requires_review(self) -> None:
        validator = load_validator()

        with self.assertRaisesRegex(ValueError, "without a reviewed Node 24 minimum"):
            validator.validate_node24_action_references(
                {".github/workflows/ci.yml": "- uses: actions/setup-node@v4\n"}
            )

    def test_sha_pinned_official_action_requires_review(self) -> None:
        validator = load_validator()

        with self.assertRaisesRegex(ValueError, "explicit Node 24 review"):
            validator.validate_node24_action_references(
                {
                    ".github/workflows/ci.yml": (
                        f"- uses: actions/setup-python@{'a' * 40}\n"
                    )
                }
            )

    def test_commented_action_reference_is_ignored(self) -> None:
        validator = load_validator()

        validator.validate_node24_action_references(
            {
                ".github/workflows/ci.yml": (
                    "- uses: actions/setup-python@v6\n"
                    "  # migrated from uses: actions/setup-python@v5\n"
                    "  run: |\n"
                    "    uses: actions/setup-python@v5\n"
                )
            }
        )


if __name__ == "__main__":
    unittest.main()
