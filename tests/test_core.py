import json
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from kintrace import build, gedcom, model, runner, score, yamlite

DEMO = Path(__file__).resolve().parent.parent / "examples" / "demo-family"


class YamliteTest(unittest.TestCase):
    def test_roundtrip_list_of_maps(self):
        data = [{"id": "L001", "goal": "Find: the 'parents'", "p_success": 0.5, "after": ["L002"], "x": None},
                {"id": "L002", "status": "done", "flag": True}]
        self.assertEqual(yamlite.loads(yamlite.dumps(data)), data)

    def test_frontmatter_and_block_list(self):
        meta, body = yamlite.split_frontmatter("---\nid: a\nspouses:\n  - b\n  - c\nyear: 1900 # note\n---\nHello\n")
        self.assertEqual(meta, {"id": "a", "spouses": ["b", "c"], "year": 1900})
        self.assertEqual(body.strip(), "Hello")

    def test_cyrillic_unquoted(self):
        self.assertEqual(yamlite.loads("name: Коваль Іван"), {"name": "Коваль Іван"})


class ProjectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copytree(DEMO, self.tmp / "p", ignore=shutil.ignore_patterns("site", ".kintrace"))
        self.proj = model.load(self.tmp / "p")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_generations(self):
        g = model.generation_map(self.proj.people, "koval-anna-1992")
        self.assertEqual(g["koval-stepan-1875"], 4)

    def test_ranking_prefers_cheap_likely_leads(self):
        self.proj.leads = [
            {"id": "L1", "person": "koval-ivan-1902", "status": "open", "p_success": 0.3, "value": 5, "cost": 5},
            {"id": "L2", "person": "koval-ivan-1902", "status": "open", "p_success": 0.6, "value": 2, "cost": 1},
            {"id": "L3", "person": "koval-ivan-1902", "status": "open", "p_success": 0.6, "value": 2, "cost": 1,
             "attempts": 3},
        ]
        self.assertEqual([l["id"] for l in score.ranked(self.proj)], ["L2", "L3", "L1"])

    def test_alternative_facts_grouped(self):
        data = build.project_data(self.proj)
        died = next(g for g in data["people"]["koval-ivan-1902"]["facts"] if g["fact"] == "Died")
        self.assertTrue(died["disputed"])
        self.assertEqual([o["grade"] for o in died["options"]], ["P", "F"])
        self.assertEqual(died["options"][0]["sources"], ["S003"])

    def test_dependencies_block(self):
        self.proj.leads = [l for l in self.proj.leads if l["id"] != "L004"] + [
            {"id": "L004", "person": "shevchuk-oksana-1905", "status": "open"}]
        self.assertNotIn("L005", [l["id"] for l in score.ranked(self.proj)])

    def test_gaps_skip_living(self):
        people = {g["person"] for g in score.gaps(self.proj)}
        self.assertNotIn("koval-anna-1992", people)
        self.assertIn("koval-stepan-1875", people)

    def test_build_and_public_hides_living(self):
        out = build.build(self.proj, public=True)
        html = out.read_text(encoding="utf-8")
        self.assertIn("Living person", html)
        self.assertNotIn("Anna Koval", html)
        self.assertIn("Коваль Микола", html)
        data = build.project_data(self.proj, public=True)
        self.assertEqual(data["leads"], [])
        self.assertEqual(data["logs"], [])
        self.assertEqual(data["nights"], {})
        self.assertEqual(data["needs_you"], "")

    def test_gedcom(self):
        out = gedcom.export(self.proj, self.tmp / "nested" / "site" / "f.ged")
        text = out.read_text(encoding="utf-8")
        self.assertIn("2 DATE 14 FEB 1931", text)
        self.assertIn("Living /Person/", text)
        self.assertTrue(text.strip().endswith("0 TRLR"))

    def test_gedcom_dedups_spouses_without_sex(self):
        self.proj.people = {
            "a": {"id": "a", "name": "Alex One", "spouses": ["b"]},
            "b": {"id": "b", "name": "Sam Two", "spouses": ["a"]},
        }
        out = gedcom.export(self.proj, self.tmp / "site" / "spouses.ged")
        text = out.read_text(encoding="utf-8")
        self.assertEqual(text.count(" FAM\n"), 1)

    def test_init_and_empty_project_exports(self):
        from types import SimpleNamespace
        from kintrace import cli
        dest = self.tmp / "fresh-family"
        cli.cmd_init(SimpleNamespace(folder=str(dest), name="Test Family"))
        self.assertTrue((dest / ".claude" / "settings.json").is_file())
        self.assertIn("timeline-context.yaml", (dest / ".claude" / "settings.json").read_text(encoding="utf-8"))
        self.assertTrue((dest / ".gitignore").is_file())
        fresh = model.load(dest)
        self.assertEqual(fresh.config["project"], "Test Family")
        self.assertTrue(gedcom.export(fresh, dest / "site" / "family.ged").is_file())
        self.assertTrue(build.build(fresh).is_file())
        self.assertTrue(build.build(fresh, public=True).is_file())

    def test_merge_result_dedups_and_records_needs(self):
        lead = next(l for l in self.proj.leads if l["id"] == "L003")
        res = {"status": "done", "summary": "found", "needs_human": ["solve captcha"],
               "new_leads": [{"person": "x", "kind": "birth", "goal": "g"}, {"person": "x", "kind": "birth", "goal": "g2"}]}
        n = len(self.proj.leads)
        runner.merge_result(self.proj, lead, res)
        self.assertEqual(len(self.proj.leads), n + 1)
        self.assertEqual(lead["status"], "done")
        self.assertIn("solve captcha", (self.proj.root / "needs-you.md").read_text(encoding="utf-8"))


class RateLimitTest(unittest.TestCase):
    def test_epoch(self):
        self.assertEqual(runner.parse_reset("Claude AI usage limit reached|1767225600"),
                         datetime.fromtimestamp(1767225600))

    def test_clock_time(self):
        now = datetime(2026, 1, 1, 22, 0)
        self.assertEqual(runner.parse_reset("5-hour limit reached ∙ resets 3am", now), datetime(2026, 1, 2, 3, 0))

    def test_detect(self):
        self.assertTrue(runner.is_rate_limited({"is_error": True, "result": "You've hit your limit"}, ""))
        self.assertFalse(runner.is_rate_limited({"is_error": False, "result": "found the rate limit memo"}, ""))
        self.assertTrue(runner.is_rate_limited({"api_error_status": 429}, ""))


class LanguageTest(unittest.TestCase):
    def test_every_dashboard_phrase_is_translated(self):
        import re
        html = build.TEMPLATE.read_text(encoding="utf-8") + (build.TEMPLATE.parent / "progress.html").read_text(encoding="utf-8")
        keys = set(re.findall(r'\bt\("((?:[^"\\]|\\.)*)"', html))
        keys |= {k.strip() for k in re.findall(r'data-t>([^<]+)<', html)}
        keys |= set(re.findall(r'data-tp="([^"]+)"', html))
        keys |= {g[0] for g in [("Documented",), ("Probable",), ("Family memory",), ("Possible",)]}
        for lang, d in build.translations().items():
            missing = sorted(k for k in keys if k not in d)
            self.assertEqual(missing, [], f"{lang}.json is missing translations")
            for k, v in d.items():  # placeholders must survive translation
                self.assertEqual(sorted(re.findall(r"\{\w+\}", k)), sorted(re.findall(r"\{\w+\}", v)), f"{lang}: {k}")

    def test_build_embeds_language(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            shutil.copytree(DEMO, tmp / "p", ignore=shutil.ignore_patterns("site", ".kintrace"))
            proj = model.load(tmp / "p")
            proj.config["language"] = "uk"
            html = build.build(proj).read_text(encoding="utf-8")
            self.assertIn('"language": "uk"', html)
            self.assertIn("Родовід", html)  # the Ukrainian dictionary is inside the file
        finally:
            shutil.rmtree(tmp)

    def test_language_rule_reaches_agents(self):
        self.assertEqual(model.language_rule({"language": "en"}), "")
        rule = model.language_rule({"language": "uk"})
        self.assertIn("Ukrainian", rule)
        self.assertIn("Fact names", rule)
        proj = model.Project(root=DEMO, config={"language": "pl"}, people={}, sources={}, leads=[], logs=[], history="", needs_you="")
        self.assertIn("Polish", runner.worker_brief({"id": "L9", "person": "x", "goal": "g"}, proj))


STREAM = "\n".join([
    '{"type":"system","subtype":"init","session_id":"sess-1"}',
    '{"type":"rate_limit_event","rate_limit_info":{"unifiedWindows":{"five_hour":{"utilization":0.48,"resetsAt":1796373600},'
    '"seven_day":{"utilization":0.61,"resetsAt":1796698800}}},"session_id":"sess-1"}',
    '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"WebFetch","input":{"url":"https://example.org/a"}}]},"session_id":"sess-1"}',
    '{"type":"result","subtype":"success","is_error":false,"result":"ok","session_id":"sess-1","total_cost_usd":0.5,'
    '"usage":{"input_tokens":100,"output_tokens":50}}',
])


class BudgetAndTimeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copytree(DEMO, self.tmp / "p", ignore=shutil.ignore_patterns("site", ".kintrace"))
        self.proj = model.load(self.tmp / "p")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_parse_stream(self):
        res, limits, activity, session = runner.parse_output(STREAM)
        self.assertEqual(res["result"], "ok")
        self.assertEqual(limits["seven_day"]["used"], 61.0)
        self.assertEqual(limits["five_hour"]["resets_at"], 1796373600)
        self.assertEqual(activity, "WebFetch: https://example.org/a")
        self.assertEqual(session, "sess-1")
        self.assertEqual(runner._usage(res), (150, 0.5))
        # output from older runs (one JSON object) still works
        self.assertEqual(runner.parse_output('{"result": "x", "session_id": "s"}')[0]["result"], "x")

    def test_weekly_limits_stop_new_work(self):
        r = runner.Runner(self.proj, dry_run=True)
        self.assertIsNone(r._budget_block())
        self.proj.config["stop_at_weekly_percent"] = 60
        r._note_limits(runner.parse_output(STREAM)[1])
        self.assertIn("weekly plan limit", r._budget_block())
        self.proj.config["stop_at_weekly_percent"] = None
        self.proj.config["weekly_percent_per_run"] = 5
        self.assertIsNone(r._budget_block())  # starts at 61, nothing used yet
        r._note_limits({"seven_day": {"used": 67.0, "resets_at": None}})
        self.assertIn("points of the weekly limit", r._budget_block())

    def test_run_budgets(self):
        r = runner.Runner(self.proj, dry_run=True)
        self.proj.config["run_token_budget"] = 1000
        r.run_stats["tokens"] = 1200
        self.assertIn("token budget", r._budget_block())
        self.proj.config["run_token_budget"] = None
        self.proj.config["budget_usd"] = 2
        r.run_stats["cost"] = 2.5
        self.assertIn("budget $2", r._budget_block())

    def test_finish_by_stops_starting_early(self):
        from datetime import timedelta
        now = datetime.now()
        r = runner.Runner(self.proj, dry_run=True, finish_by=now + timedelta(minutes=20), reserve_minutes=10)
        # 20 min left, 10 reserved for the story, a typical lead takes 15: too late to start one
        self.assertEqual(r._budget_block(), "finish time is near")
        r2 = runner.Runner(self.proj, dry_run=True, finish_by=now + timedelta(hours=3), reserve_minutes=10)
        self.assertIsNone(r2._budget_block())

    def test_duration_parsing(self):
        from datetime import timedelta
        from kintrace import cli
        self.assertEqual(cli._parse_duration("2h30m"), timedelta(hours=2, minutes=30))
        self.assertEqual(cli._parse_duration("90m"), timedelta(minutes=90))
        self.assertEqual(cli._parse_duration("1.5h"), timedelta(hours=1.5))
        self.assertEqual(cli._parse_until(420).strftime("%H:%M"), "07:00")  # PyYAML reads 07:00 as 420

    def test_progress_status(self):
        from kintrace import watch
        s = watch.status(self.proj.root)
        self.assertEqual(s["state"], "idle")
        self.assertIn("open", s["counts"])
        self.assertTrue(s["next"])


if __name__ == "__main__":
    unittest.main()
