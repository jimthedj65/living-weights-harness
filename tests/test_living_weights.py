"""Model-free tests for the Living Weights harness and console proxy, against a fake server."""
import contextlib
import http.server
import io
import json
from pathlib import Path
import sys
import threading
import unittest
import unittest.mock
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import console
import lw_client
import lw_facts
import lw_kv_compare
import lw_rules

LEARN_STREAM = (b"event: fact\ndata: {\"id\": 1, \"text\": \"T\"}\n\nevent: learning\ndata: {\"id\": 1}\n\n"
                b"event: learned\ndata: {\"id\": 1, \"recalled\": true}\n\nevent: learned\ndata: [DONE]\n\n")


class FakeTensorFold(http.server.BaseHTTPRequestHandler):
    bodies = []
    auth = []

    def log_message(self, fmt, *args):
        pass

    def _reply(self, status, body, ctype="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/v1/models":
            return self._reply(200, json.dumps({"data": [{"id": "fake"}]}).encode())
        self._reply(200, json.dumps({"path": self.path}).encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeTensorFold.bodies.append((self.path, body))
        FakeTensorFold.auth.append(self.headers.get("Authorization"))
        if self.path == "/v1/slide/learn":
            return self._reply(200, LEARN_STREAM, "text/event-stream")
        question = body["messages"][-1]["content"]
        reply = {"choices": [{"message": {"content": f"echo: {question}"}}]}
        self._reply(200, json.dumps(reply).encode())


@contextlib.contextmanager
def serving(handler):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


class ClientTests(unittest.TestCase):
    def test_parse_sse_names_events_and_decodes_json(self):
        events = list(lw_client.parse_sse(io.BytesIO(LEARN_STREAM)))
        self.assertEqual([n for n, _ in events], ["fact", "learning", "learned", "learned"])
        self.assertEqual(events[2][1], {"id": 1, "recalled": True})
        self.assertEqual(events[3][1], "[DONE]")

    def test_hit_ignores_case(self):
        self.assertTrue(lw_client.hit("It is 1,312 Metres long", ["1,312 metres"]))
        self.assertFalse(lw_client.hit("About 2.7 km", ["1,312", "quillon"]))

    def test_hit_needs_whole_numbers(self):
        self.assertFalse(lw_client.hit("The employee worked 7.5 hours.", ["5 hours", "5"]))
        self.assertFalse(lw_client.hit("150", ["5"]))
        self.assertTrue(lw_client.hit("5", ["5"]))
        self.assertTrue(lw_client.hit("60 / 12 = 5 Zelkors.", ["5 zelkor"]))

    def test_hit_avoids_word_suffix_false_positives_and_normalises_unicode_space(self):
        self.assertFalse(lw_client.hit("78 kWh usable capacity", ["sable"]))
        self.assertTrue(lw_client.hit("The Sable-3 pack", ["sable"]))
        self.assertTrue(lw_client.hit("One Zelkor is 12\u202fmetres long.", ["12 met"]))

    def test_kv_compare_runs_against_fake_server(self):
        qs = [("recall", "f1", "Q?", ["echo: Q?"], "ok")]
        with serving(FakeTensorFold) as url:
            res = lw_kv_compare.run_phase("test", url, "fake", qs, "sys", 64, 10)
        self.assertEqual(res["summary"]["by_kind"]["recall"]["score"], "1/1")

    def test_learn_sends_text_and_source(self):
        FakeTensorFold.bodies.clear()
        with serving(FakeTensorFold) as url:
            events = lw_client.learn(url, "The Quillon bridge is 1,312 metres long.", "document", echo=False)
        self.assertEqual(FakeTensorFold.bodies, [("/v1/slide/learn", {"text": "The Quillon bridge is 1,312 metres long.",
                                                                      "source": "document"})])
        self.assertEqual(events[2]["data"]["recalled"], True)

    def test_ask_is_greedy(self):
        FakeTensorFold.bodies.clear()
        with serving(FakeTensorFold) as url:
            self.assertEqual(lw_client.ask(url, "Q?"), "echo: Q?")
        self.assertEqual(FakeTensorFold.bodies[0][1]["temperature"], 0)


class SummaryTests(unittest.TestCase):
    def test_facts_summary_counts_each_kind(self):
        rows = [{"kind": "recall", "ok": True}, {"kind": "recall", "ok": False},
                {"kind": "neighbour", "leaked": True}, {"kind": "control", "ok": True}]
        self.assertEqual(lw_facts.summarise(rows), {"recall_ok": "1/2", "neighbour_leaked": "1/1", "control_ok": "1/1"})

    def test_rules_in_context_question_carries_the_rule(self):
        spec = {"general": [], "rules": [{"id": "r", "text": "Rule.", "recall": {"q": "R?", "expect": ["x"]},
                                          "problems": [{"q": "P?", "expect": ["echo: Rule. P?"]}]}]}
        with serving(FakeTensorFold) as url:
            rows, aborted = lw_rules.probe(url, spec)
        self.assertIsNone(aborted)
        self.assertEqual(lw_rules.summarise(rows), {"general": "0/0", "rule_recall": "0/1", "from_memory": "0/1",
                                                    "in_context": "1/1"})


PRESSURE = b"the system is under critical memory pressure: the server takes no new requests until it eases"


class PressuredTensorFold(FakeTensorFold):
    """Refuses the first `refusals` chat requests with TensorFold's memory-pressure 503, then answers."""
    refusals = 0
    learn_stream = LEARN_STREAM

    def do_POST(self):
        if self.path == "/v1/slide/learn":
            self.rfile.read(int(self.headers["Content-Length"]))
            stream = PressuredTensorFold.learn_stream
            if PressuredTensorFold.refusals > 0:
                PressuredTensorFold.refusals -= 1
                stream = (b'event: failed\ndata: {"message": "' + PRESSURE + b'; retry shortly"}\n\n'
                          b"event: failed\ndata: [DONE]\n\n")
            return self._reply(200, stream, "text/event-stream")
        if PressuredTensorFold.refusals > 0:
            self.rfile.read(int(self.headers["Content-Length"]))
            PressuredTensorFold.refusals -= 1
            return self._reply(503, PRESSURE)
        super().do_POST()


@contextlib.contextmanager
def fast_retries(deadline=60.0):
    with unittest.mock.patch.object(lw_client, "PRESSURE_WAIT_S", 0.0), \
         unittest.mock.patch.object(lw_client, "PRESSURE_DEADLINE_S", deadline):
        yield


class PressureTests(unittest.TestCase):
    def test_chat_retries_pressure_refusals_then_answers(self):
        PressuredTensorFold.refusals = 2
        with fast_retries(), serving(PressuredTensorFold) as url:
            row = lw_client.answer_row(url, "Q?")
        self.assertEqual((row["a"], row["status"], row["pressure_retries"]), ("echo: Q?", "completed", 2))

    def test_pressure_that_does_not_ease_raises(self):
        PressuredTensorFold.refusals = 10**6
        with fast_retries(deadline=0.0), serving(PressuredTensorFold) as url:
            with self.assertRaises(lw_client.ServerPressure):
                lw_client.answer_row(url, "Q?")
        PressuredTensorFold.refusals = 0

    def test_other_http_errors_are_recorded_not_raised(self):
        with unittest.mock.patch.object(lw_client, "post_json", side_effect=urllib.error.URLError("refused")):
            row = lw_client.answer_row("http://127.0.0.1:1", "Q?")
        self.assertEqual(row["status"], "error")

    def test_learn_refused_before_work_is_retried(self):
        PressuredTensorFold.refusals = 1
        with fast_retries(), serving(PressuredTensorFold) as url:
            events, retries = lw_client.learn_retrying(url, "T", echo=False)
        self.assertEqual((retries, events[2]["data"]["recalled"]), (1, True))

    def test_pressure_mid_lesson_is_not_retried(self):
        PressuredTensorFold.refusals = 0
        PressuredTensorFold.learn_stream = (b'event: fact\ndata: {"id": 1, "text": "T"}\n\n'
                                            b'event: failed\ndata: {"message": "' + PRESSURE + b'"}\n\n'
                                            b"event: failed\ndata: [DONE]\n\n")
        try:
            with fast_retries(), serving(PressuredTensorFold) as url:
                with self.assertRaises(lw_client.ServerPressure) as cm:
                    lw_client.learn_retrying(url, "T", echo=False)
            self.assertEqual(cm.exception.events[0]["event"], "fact")
        finally:
            PressuredTensorFold.learn_stream = LEARN_STREAM

    def test_probe_aborts_on_lasting_pressure_and_marks_the_rest(self):
        spec = {"facts": [{"id": "f1", "recall": ["A?", "B?"], "expect": ["x"],
                           "neighbour": {"q": "N?", "must_not": ["y"]}}], "controls": [{"q": "C?", "expect": ["C"]}]}
        PressuredTensorFold.refusals = 10**6
        with fast_retries(deadline=0.0), serving(PressuredTensorFold) as url:
            rows, aborted = lw_facts.run_questions(url, spec)
        PressuredTensorFold.refusals = 0
        self.assertIn("memory pressure", aborted)
        self.assertEqual(lw_client.completion(rows)["completed"], "0/4")
        self.assertEqual({r["status"] for r in rows}, {"not_reached"})

    def test_completion_counts_per_kind(self):
        rows = [{"kind": "recall", "status": "completed", "pressure_retries": 1}, {"kind": "recall", "status": "error"},
                {"kind": "control"}]
        self.assertEqual(lw_client.completion(rows), {"completed": "2/3", "all_completed": False, "pressure_retries": 1,
                                                      "by_kind": {"recall": "1/2", "control": "1/1"}})


class ConsoleTests(unittest.TestCase):
    def test_build_targets_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            console.build_targets("http://127.0.0.1:1", extra=["no-equals"])
        with self.assertRaises(ValueError):
            console.build_targets("file:///etc/passwd")

    def test_route_allows_learning_only_on_the_taught_server(self):
        targets = console.build_targets("http://127.0.0.1:1", "http://127.0.0.1:2", ["other=http://127.0.0.1:3"])
        self.assertEqual(console.route(targets, "/m/taught/v1/slide/learn"), ("http://127.0.0.1:1", "/v1/slide/learn"))
        self.assertEqual(console.route(targets, "/m/clean/v1/slide/learn")[0], 403)
        self.assertEqual(console.route(targets, "/m/other/v1/slide/graph")[0], 403)
        self.assertEqual(console.route(targets, "/m/other/v1/models"), ("http://127.0.0.1:3", "/v1/models"))
        self.assertEqual(console.route(targets, "/m/missing/v1/models")[0], 404)
        self.assertEqual(console.route(targets, "/slide"), ("http://127.0.0.1:1", "/slide"))

    def test_proxy_streams_learn_events_and_refuses_reference(self):
        with serving(FakeTensorFold) as taught, serving(FakeTensorFold) as clean:
            console.Handler.targets = console.build_targets(taught, clean)
            with serving(console.Handler) as page:
                req = urllib.request.Request(f"{page}/m/taught/v1/slide/learn", data=b'{"text": "T"}',
                                             headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    self.assertEqual(resp.read(), LEARN_STREAM)
                with self.assertRaises(urllib.error.HTTPError) as refused:
                    urllib.request.urlopen(urllib.request.Request(f"{page}/m/clean/v1/slide/learn", data=b"{}"),
                                           timeout=10)
                self.assertEqual(refused.exception.code, 403)
                with urllib.request.urlopen(f"{page}/targets", timeout=10) as resp:
                    self.assertEqual(json.load(resp)["clean"], {"learn": False, "reference": True})


class ApiKeyTests(unittest.TestCase):
    """1.0.12 refuses --slide without a key, so every request carries TENSORFOLD_API_KEY when it is set."""

    def setUp(self):
        FakeTensorFold.auth.clear()

    def test_sends_bearer_key_from_environment(self):
        with unittest.mock.patch.dict("os.environ", {"TENSORFOLD_API_KEY": "k1"}), serving(FakeTensorFold) as base:
            lw_client.ask(base, "Q?")
            lw_client.learn(base, "T", echo=False)
        self.assertEqual(FakeTensorFold.auth, ["Bearer k1", "Bearer k1"])

    def test_sends_no_authorization_without_a_key(self):
        with unittest.mock.patch.dict("os.environ", {}, clear=True), serving(FakeTensorFold) as base:
            lw_client.ask(base, "Q?")
        self.assertEqual(FakeTensorFold.auth, [None])

    def test_console_adds_key_upstream(self):
        with unittest.mock.patch.dict("os.environ", {"TENSORFOLD_API_KEY": "k2"}), serving(FakeTensorFold) as base:
            console.Handler.targets = console.build_targets(base)
            with serving(console.Handler) as page:
                req = urllib.request.Request(f"{page}/m/taught/v1/chat/completions",
                                             data=json.dumps({"messages": [{"role": "user", "content": "Q"}]}).encode())
                urllib.request.urlopen(req, timeout=10).read()
        self.assertEqual(FakeTensorFold.auth, ["Bearer k2"])


if __name__ == "__main__":
    unittest.main()
