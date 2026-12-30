import unittest
from dataclasses import replace

from bench.sides import GITHUB, Side, image_tag, parse_side

LATEST = {"@uipath/maestro-builder-sdk@latest": "6.141.13", "@anthropic-ai/claude-code@latest": "2.1.358"}


def npm(spec, field, registry=None):
    return LATEST.get(spec, spec.rsplit("@", 1)[-1])


class SideTests(unittest.TestCase):
    def test_a_version_npm_does_not_have_is_refused(self):
        with self.assertRaisesRegex(ValueError, "@uipath/cli@9.9.9 is not published"):
            parse_side({"cli": "9.9.9"}, npm=lambda spec, field, **_: None)

    def test_a_version_with_shell_characters_is_refused(self):
        with self.assertRaisesRegex(ValueError, "not a valid version"):
            parse_side({"cli": "1.0.0; rm -rf /"}, npm=npm)

    def test_a_missing_cli_version_is_refused(self):
        with self.assertRaisesRegex(ValueError, "CLI version"):
            parse_side({}, npm=npm)

    def test_defaults_fill_sdk_and_claude_and_leave_skills_to_the_cli(self):
        side = parse_side({"cli": "1.208.0-preview.461"}, npm=npm)
        self.assertEqual(side, Side("1.208.0-preview.461", None, "6.141.13", "2.1.358"))

    def test_a_typed_skills_version_must_be_published(self):
        with self.assertRaisesRegex(ValueError, "@uipath/skills@1.0.0 is not published"):
            parse_side({"cli": "1.2.3", "skills": "1.0.0"}, npm=lambda s, f, **_: None if "skills" in s else "x")

    def test_the_image_tag_changes_when_any_pin_changes(self):
        a = Side("1.208.0", None, "6.141.13", "2.1.358")
        self.assertNotEqual(image_tag(a), image_tag(replace(a, skills="1.208.0")))
        self.assertRegex(image_tag(a), r"^agent-bench:[0-9a-f]{12}$")
        self.assertEqual(image_tag(a), image_tag(Side("1.208.0", None, "6.141.13", "2.1.358")))


class TagTests(unittest.TestCase):
    def test_a_tag_resolves_to_the_version_npm_reports(self):
        resolved = {"@uipath/cli@latest": "1.208.1"}
        side = parse_side({"cli": "latest"}, npm=lambda s, f, **_: resolved.get(s) or npm(s, f))
        self.assertEqual(side.cli, "1.208.1")

    def test_a_failed_version_lookup_raises_instead_of_returning_nothing(self):
        from bench.sides import cli_versions

        with self.assertRaises(RuntimeError):
            cli_versions(npm=lambda s, f, **_: None)


class GithubBuildTests(unittest.TestCase):
    def test_a_dev_build_npm_does_not_have_is_found_on_github(self):
        def fake(spec, field, registry=None):
            if spec == "@uipath/cli@dev":
                return "1.211.0-dev.11104" if registry == GITHUB else None
            return npm(spec, field)

        self.assertEqual(parse_side({"cli": "dev"}, npm=fake).cli, "1.211.0-dev.11104")

    def test_a_dev_build_defaults_to_the_newest_skills_preview(self):
        resolved = {"@uipath/skills@preview": "1.209.0-preview.2711"}
        side = parse_side({"cli": "1.211.0-dev.1"}, npm=lambda s, f, **_: resolved.get(s) or npm(s, f))
        self.assertEqual(side.skills, "1.209.0-preview.2711")

    def test_the_cli_list_adds_github_builds_by_publish_time_and_keeps_npm_tags(self):
        from bench.sides import all_versions

        def fake(spec, field, registry=None):
            if field == "dist-tags":
                return {"latest": "1.211.0-dev.2", "dev": "1.211.0-dev.2"} if registry else {"latest": "1.208.1"}
            if field == "time":
                return ({"created": "x", "1.0.0": "2026-12-01T00:00:00Z", "1.211.0-dev.1": "2026-12-02T00:00:00Z",
                         "1.211.0-dev.2": "2026-12-04T00:00:00Z"} if registry else
                        {"created": "x", "1.208.1": "2026-12-03T00:00:00.000Z"})
            return ["1.0.0"] if registry else ["1.208.1"]

        cli = all_versions(npm=fake)["cli"]
        self.assertEqual(cli["versions"], ["1.211.0-dev.2", "1.208.1", "1.211.0-dev.1"])
        self.assertEqual(cli["tags"], {"latest": "1.208.1", "dev": "1.211.0-dev.2"})
        self.assertEqual(cli["times"]["1.208.1"], "2026-12-03T00:00:00.000Z")


class AllVersionsTests(unittest.TestCase):
    def test_every_package_lists_its_tags_and_all_versions_newest_first(self):
        from bench.sides import all_versions

        def fake(spec, field, registry=None):
            if field == "time":
                return None
            return {"latest": "2.0.0"} if field == "dist-tags" else [f"1.{i}.0" for i in range(100)]

        data = all_versions(npm=fake)
        self.assertEqual(sorted(data), ["claude", "cli", "sdk", "skills"])
        self.assertEqual(data["cli"]["tags"], {"latest": "2.0.0"})
        self.assertEqual(len(data["cli"]["versions"]), 100)
        self.assertEqual(data["skills"]["versions"][0], "1.99.0")
