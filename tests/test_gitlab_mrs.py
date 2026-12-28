import json
import os
import tempfile
import unittest
from unittest import mock

from loader import load

gl = load("omacchiato-gitlab-mrs")


def mr(n, ci="SUCCESS", state="opened", approved=False, reviews=(), threads=(), base="main",
       project="a/b", jobs=(), draft=False, conflicts=False):
    """One merge request, shaped as GitLab's GraphQL API returns it."""
    return {"iid": str(n), "title": "t" * 80, "state": state, "draft": draft, "conflicts": conflicts,
            "webUrl": "https://gitlab.com/%s/-/merge_requests/%d" % (project, n),
            "sourceBranch": "branch-%d" % n, "targetBranch": base, "project": {"fullPath": project},
            "approved": approved, "approvedBy": {"nodes": [{"username": "x"}] if approved else []},
            "reviewers": {"nodes": [{"mergeRequestInteraction": {"reviewState": r}} for r in reviews]},
            "headPipeline": ci and {"status": ci, "jobs": {"nodes": [
                {"status": status, "allowFailure": allowed} for status, allowed in jobs]}},
            "discussions": {"nodes": [
                {"resolvable": True, "resolved": False, "notes": {"nodes": [{"author": {"username": who}}]}}
                for who in threads]}}


TODO = "gid://gitlab/Todo/%d"


def numbers(payload):
    return sorted(m["number"] for m in payload["panel"]["prs"])


def texts(payload):
    return [r.get("text", "") for r in payload["rows"]]


class Arguments(unittest.TestCase):
    def test_gitlab_com_is_the_default_host(self):
        self.assertEqual(gl.parse_args([])["host"], "gitlab.com")

    def test_a_self_hosted_instance(self):
        self.assertEqual(gl.parse_args(["--host", "git.example.org:8443"])["host"], "git.example.org:8443")

    def test_filters(self):
        args = gl.parse_args(["project:acme", "-project:acme/bots", "label:ready", "-label:wip"])
        self.assertEqual((args["projects"], args["not_projects"]), (["acme"], ["acme/bots"]))
        self.assertEqual((args["labels"], args["not_labels"]), (["ready"], ["wip"]))

    def test_a_bad_argument_is_refused(self):
        for bad in (["--host"], ["--host", "../x"], ["repo:a/b"]):
            with self.assertRaises(ValueError):
                gl.parse_args(bad)

    def test_a_project_filter_takes_a_whole_group_but_not_a_name_prefix(self):
        args = gl.parse_args(["project:acme", "-project:acme/bots"])
        wanted = [p for p in ("acme/web", "acme/team/api", "acme/bots", "acmecorp/web") if gl.wanted(p, args)]
        self.assertEqual(wanted, ["acme/web", "acme/team/api"])

    def test_labels_go_into_the_query(self):
        query = gl.list_query(gl.parse_args(["label:ready", 'label:a "b"', "-label:wip"]))
        self.assertIn('labels: ["ready", "a \\"b\\""]', query)
        self.assertIn('not: {labels: ["wip"]}', query)
        self.assertNotIn("labels:", gl.list_query(gl.parse_args([])))

    def test_closed_ones_are_asked_for_with_both_ends_of_the_week(self):
        # GitLab refuses closedAfter on its own
        query = gl.list_query(gl.parse_args([]), gl.datetime(2026, 12, 28, 12, tzinfo=gl.timezone.utc))
        self.assertIn('closedAfter: "2026-12-21T12:00:00Z", closedBefore: "2026-12-29T12:00:00Z"', query)


class Marks(unittest.TestCase):
    def test_approved_is_green_with_no_sentence(self):
        approved = mr(1, approved=True)
        self.assertEqual(gl.icon(approved, "me")[1], "green")
        self.assertEqual(gl.status(approved, "me"), "")

    def test_an_approval_no_one_gave_is_still_waiting(self):
        # a project with no approval rules calls every merge request approved
        unreviewed = dict(mr(1), approved=True)
        self.assertEqual(gl.icon(unreviewed, "me")[1], "muted")

    def test_requested_changes(self):
        changes = mr(1, approved=True, reviews=("REQUESTED_CHANGES",))
        self.assertEqual(gl.status(changes, "me"), "Changes requested.")
        self.assertEqual(gl.icon(changes, "me")[1], "yellow")

    def test_threads_of_others_only(self):
        self.assertEqual(gl.status(mr(1, threads=("them", "them")), "me"), "2 threads to resolve.")
        self.assertEqual(gl.icon(mr(1, threads=("me",)), "me"), gl.icon(mr(2), "me"))

    def test_conflicts_read_as_failed(self):
        self.assertEqual(gl.icon(mr(1, conflicts=True), "me"), gl.icon(mr(2, ci="FAILED"), "me"))

    def test_pipeline_states(self):
        states = {s: gl.ci_state(mr(1, ci=s)) for s in ("SUCCESS", "SKIPPED", "MANUAL", "FAILED", "CANCELED",
                                                       "RUNNING", "PENDING", "CREATED")}
        self.assertEqual(states, {"SUCCESS": "passed", "SKIPPED": "passed", "MANUAL": "passed",
                                  "FAILED": "failed", "CANCELED": "failed", "RUNNING": "running",
                                  "PENDING": "running", "CREATED": "running"})
        self.assertIsNone(gl.ci_state(mr(1, ci=None)))

    def test_a_failed_job_shows_while_the_pipeline_still_runs(self):
        running = mr(1, ci="RUNNING", jobs=[("FAILED", False), ("RUNNING", False), ("FAILED", True),
                                            ("SUCCESS", False)])
        self.assertEqual(gl.ci_state(running), "failed")
        self.assertEqual(gl.check_counts(running), {"failed": 1, "running": 1, "passed": 2},
                         "a job that may fail does not count against the pipeline")


class Render(unittest.TestCase):
    def test_list_groups_by_project_with_the_busiest_first(self):
        p = gl.render([mr(1, project="a/one"), mr(2, project="a/two"), mr(3, project="a/two", ci="FAILED")], "me")
        self.assertEqual((p["label"], p["color"]), ("3", "red"))
        t = texts(p)
        self.assertEqual((t[0], p["rows"][0]["detail"]), ("a/two", "2"))
        self.assertTrue(t[1].startswith("!3 "))
        self.assertEqual(len(t[1]), len("!3 ") + gl.TITLE_MAX)
        self.assertEqual(t[2].strip(), "Pipeline failed.")
        self.assertIn("a/one", t)

    def test_stack(self):
        stacked = texts(gl.render([mr(11), mr(12, base="branch-11"), mr(13, base="branch-12")], "me"))
        self.assertTrue(stacked[1].startswith("!11 "))
        self.assertTrue(stacked[2].startswith("  ↳ !12 "))
        self.assertTrue(stacked[3].startswith("    ↳ !13 "))

    def test_stack_loop_lists_both_once(self):
        loop = texts(gl.render([mr(14, base="branch-15"), mr(15, base="branch-14")], "me"))
        self.assertEqual([sum("!%d " % n in x for x in loop) for n in (14, 15)], [1, 1])

    def test_no_open_merge_requests_shows_a_green_check(self):
        p = gl.render([], "me", "git.example.org")
        self.assertEqual(p["label"], "")
        self.assertEqual(p["parts"], [{"icon": "\U000F0791", "icon_color": "green"}])
        self.assertEqual(p["rows"][-1]["url"], "https://git.example.org/dashboard/merge_requests")


class Panel(unittest.TestCase):
    def test_carries_what_the_swift_panel_reads(self):
        base = dict(mr(1, approved=True), updatedAt="2026-09-18T06:14:31Z",
                    diffStatsSummary={"additions": 12, "deletions": 3})
        top = mr(2, base="branch-1", ci="FAILED", jobs=[("FAILED", False), ("SUCCESS", False)], threads=("them",))
        panel = gl.render([base, top], "me", "git.example.org")["panel"]
        self.assertEqual((panel["kind"], panel["host"]), ("gitlab-mrs", "git.example.org"))
        first, second = panel["prs"]
        self.assertEqual(first, {"repo": "a/b", "number": 1, "title": "t" * 80,
                                 "url": "https://gitlab.com/a/b/-/merge_requests/1", "state": "open",
                                 "draft": False, "checks": "passed", "check_counts": {}, "conflicts": False,
                                 "review": "approved", "threads": 0, "depth": 0, "additions": 12,
                                 "deletions": 3, "updated": "2026-09-18T06:14:31Z", "unread": False,
                                 "mark_read": first["mark_read"]})
        self.assertEqual((second["number"], second["depth"], second["checks"], second["threads"]),
                         (2, 1, "failed", 1))
        self.assertEqual(second["check_counts"], {"failed": 1, "passed": 1})


class Unread(unittest.TestCase):
    def test_a_pending_todo_marks_the_merge_request_new(self):
        p = gl.render([mr(1), mr(2)], "me", unread={"a/b!2": [TODO % 5]})
        self.assertEqual((p["label"], p["color"]), ("2 !", "accent"))
        row = next(r for r in p["rows"] if r.get("text", "").startswith("!2 "))
        self.assertEqual((row["detail"], row["color"]), ("new", "accent"))
        self.assertEqual([m["unread"] for m in p["panel"]["prs"]], [True, False])

    def test_merged_and_closed_show_only_while_unread(self):
        done = [mr(3, state="merged"), mr(4, state="closed")]
        p = gl.render([mr(1)], "me", done=done, unread={"a/b!3": [TODO % 1]})
        self.assertEqual(numbers(p), [1, 3])
        self.assertEqual(p["label"], "1 !", "the pill counts open ones")

    def test_marked_read_hides_until_gitlab_updates_it(self):
        one = dict(mr(1), updatedAt="t1")
        read = {"a/b!1": "t1"}
        self.assertEqual(numbers(gl.render([one, mr(2)], "me", read=read)), [2])
        self.assertEqual(numbers(gl.render([dict(one, updatedAt="t2"), mr(2)], "me", read=read)), [1, 2])

    def test_unsubscribed_is_hidden(self):
        self.assertEqual(numbers(gl.render([mr(1), dict(mr(5), subscribed=False)], "me")), [1])

    def test_the_mark_read_command_names_the_host_and_every_todo(self):
        one = dict(mr(1), updatedAt="t1")
        p = gl.render([one, mr(2)], "me", "git.example.org", unread={"a/b!1": [TODO % 5, TODO % 6]})
        second, first = p["panel"]["prs"]
        self.assertTrue(first["mark_read"].endswith(
            " --host git.example.org --mark-read 'a/b!1' t1 gid://gitlab/Todo/5,gid://gitlab/Todo/6"))
        self.assertTrue(second["mark_read"].endswith(" --mark-read 'a/b!2' ''"), "nothing to mark done")

    def test_todos_group_by_merge_request(self):
        target = {"iid": "7", "project": {"fullPath": "a/b"}}
        todos = [{"id": TODO % 1, "targetEntity": target}, {"id": TODO % 2, "targetEntity": target},
                 {"id": TODO % 3, "targetEntity": {}}, {"id": TODO % 4, "targetEntity": None}]
        self.assertEqual(gl.unread_todos(todos), {"a/b!7": [TODO % 1, TODO % 2]})


class Cache(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        patch = mock.patch.object(gl, "CONFIG", directory.name)
        patch.start()
        self.addCleanup(patch.stop)

    def test_each_host_has_its_own_answer(self):
        gl.save_cache("gitlab.com", "", {"label": "2"}, 1000)
        self.assertEqual(gl.fresh("gitlab.com", "", 1001), {"label": "2"})
        self.assertIsNone(gl.fresh("git.example.org", "", 1001))

    def test_serves_a_young_answer_for_the_same_filters_only(self):
        gl.save_cache("gitlab.com", "label:x", {"label": "2"}, 1000)
        self.assertEqual(gl.fresh("gitlab.com", "label:x", 1000 + gl.FRESH_S - 1), {"label": "2"})
        self.assertIsNone(gl.fresh("gitlab.com", "label:x", 1000 + gl.FRESH_S))
        self.assertIsNone(gl.fresh("gitlab.com", "", 1001))
        self.assertIsNone(gl.fresh("gitlab.com", "label:x", 1000 + gl.REFRESH_FLOOR_S, gl.REFRESH_FLOOR_S))


class Program(unittest.TestCase):
    """The script as the bar runs it, with a stand-in for glab."""

    def run_pill(self, glab, *args, parse=True):
        import subprocess, sys
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        home = os.path.join(directory.name, "home")
        fake = os.path.join(directory.name, "glab")
        with open(fake, "w") as f:
            f.write("#!%s\nimport sys\n%s" % (sys.executable, glab))
        os.chmod(fake, 0o755)
        env = {"HOME": home, "PATH": directory.name + ":/usr/bin:/bin"}
        done = subprocess.run([sys.executable, gl.__file__, *args], env=env, capture_output=True,
                              text=True, timeout=60, check=True)
        return json.loads(done.stdout) if parse else home

    def test_asks_the_chosen_host_and_drops_filtered_projects(self):
        answer = {"data": {"currentUser": {
            "username": "me", "open": {"nodes": [mr(1, project="acme/web"), mr(2, project="acme/bots")]},
            "merged": {"nodes": []}, "closed": {"nodes": []}, "todos": {"nodes": []}}}}
        glab = ("assert sys.argv[1:5] == ['api', 'graphql', '--hostname', 'git.example.org'], sys.argv\n"
                "print(%r)" % json.dumps(answer))
        payload = self.run_pill(glab, "--host", "git.example.org", "-project:acme/bots")
        self.assertEqual(payload["label"], "1")

    def test_mark_read_hides_it_and_marks_its_todos_done(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        calls = os.path.join(directory.name, "calls")
        glab = ("open(%r, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
                "print('{\"data\": {\"todoMarkDone\": {\"errors\": []}}}')" % calls)
        home = self.run_pill(glab, "--host", "git.example.org", "--mark-read", "a/b!1", "t1",
                             "gid://gitlab/Todo/5,gid://gitlab/Todo/6", parse=False)
        with open(os.path.join(home, ".config/omacchiato/gitlab-mrs-read-git.example.org.json")) as f:
            self.assertEqual(json.load(f), {"a/b!1": "t1"})
        with open(calls) as f:
            made = f.read().splitlines()
        self.assertEqual(len(made), 2)
        self.assertIn("--hostname git.example.org", made[0])
        self.assertIn('todoMarkDone(input: {id: "gid://gitlab/Todo/5"})', made[0])

    def test_gitlab_out_of_reach_says_why(self):
        payload = self.run_pill("sys.exit('glab: 401 Unauthorized (HTTP 401)')")
        self.assertEqual((payload["label"], payload["color"]), ("--", "muted"))
        self.assertIn("401", payload["rows"][1]["text"])

    def test_the_last_list_stays_when_gitlab_stops_answering(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        with mock.patch.object(gl, "CONFIG", directory.name):
            gl.save_cache("gitlab.com", "", gl.render([mr(1)], "me"), 1000)
            with self.assertRaises(SystemExit), mock.patch("builtins.print") as printed:
                gl.fallback("gitlab.com", "GitLab did not answer")
        payload = json.loads(printed.call_args[0][0])
        self.assertTrue(payload["rows"][0]["text"].startswith("Not updated since "))
        self.assertEqual(payload["panel"]["problem"], "GitLab did not answer")

    def test_a_graphql_error_is_not_an_empty_list(self):
        payload = self.run_pill("print('{\"errors\": [{\"message\": \"Query too complex\"}]}')")
        self.assertEqual(payload["rows"][1]["text"], "Query too complex")


if __name__ == "__main__":
    unittest.main()
