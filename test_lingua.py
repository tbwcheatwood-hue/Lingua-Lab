import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from engines import TutorError, models, origin, chat, instruction
from lessons import LANGUAGES, TOPICS, deck
from lingua_lab import LinguaLab, arrange_deck, read_profile, review_record, store_profile

class FakeModelServer(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def reply(self, payload):
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        self.server.requests.append((self.path, self.headers.get("Authorization"), None))
        if self.path == "/v1/models":
            self.reply({"data":[{"id":"local-spanish"}]})
        elif self.path == "/api/tags":
            self.reply({"models":[{"model":"local-multilingual:4b"},{"name":"nope:cloud"}]})
        else:
            self.send_error(404)
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append((self.path, self.headers.get("Authorization"), body))
        message = {"content":"¡Hola! ¿Cómo te llamas?"}
        if self.path == "/v1/chat/completions":
            self.reply({"choices":[{"message":message}]})
        elif self.path == "/api/chat":
            self.reply({"message":message})
        else:
            self.send_error(404)

class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeModelServer)
        cls.server.requests = []
        cls.worker = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.worker.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.worker.join()

    def test_both_protocols(self):
        for provider, tag, endpoint in (
            ("LM Studio", "local-spanish", "/v1/chat/completions"),
            ("Ollama", "local-multilingual:4b", "/api/chat"),
        ):
            self.assertEqual(models(provider, self.base, "test-token"), [tag])
            system = instruction("Spanish (Latin America)", "A1", "Role-play", "Order at a café")
            self.assertIn("Order at a café", system)
            self.assertIn("¿Cómo", chat(provider, self.base, "test-token", tag, system, [("user", "¡Hola!")]))
            path, auth, body = self.server.requests[-1]
            self.assertEqual(path, endpoint)
            self.assertEqual(auth, "Bearer test-token")
            self.assertFalse(body["stream"])
            self.assertEqual(body["messages"][-1]["content"], "¡Hola!")
            with self.assertRaises(TutorError):
                chat(provider, self.base, "", "qwen:cloud", system, [("user", "Hola")])

    @unittest.skipUnless(os.environ.get("DISPLAY") or os.environ.get("LINGUA_GUI_TEST"), "No graphical session")
    def test_native_window_workflow(self):
        import tkinter as tk

        # The pytest window tests keep one hidden Tk root for the whole run.
        # A second root would make StringVar use the first interpreter, so use
        # a Toplevel there. A standalone unittest run gets its own root.
        root = tk.Toplevel(tk._default_root) if tk._default_root is not None else tk.Tk()

        def cleanup():
            try:
                root.destroy()
            except tk.TclError:
                pass

        self.addCleanup(cleanup)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "progress.json"
            app = LinguaLab(root, path)
            root.update()
            self.assertTrue(root.winfo_ismapped())
            app.tabs.select(app.practice_panel)
            app.actions.winfo_children()[0].invoke()
            self.assertEqual(app.back.cget("text"), "Hola")
            good = next(w for w in app.actions.winfo_children() if "Good" in w.cget("text"))
            good.invoke()
            self.assertIn("1 cards in review", app.progress_label.cget("text"))
            app.quiz_button.invoke()
            for card in app.quiz:
                options = app.actions.winfo_children()
                next(w for w in options if w.cget("text") == card.back).invoke()
                app.actions.winfo_children()[0].invoke()
            self.assertIn("6 out of 6", app.front.cget("text"))
            app.tabs.select(app.connect_panel)
            for provider in ("LM Studio", "Ollama"):
                if app.engine.get() != provider:
                    app.engine_box.set(provider)
                    app.engine_box.event_generate("<<ComboboxSelected>>")
                    root.update()
                app.endpoint.set(self.base)
                app.token.set("secret-local-token")
                app.scan_button.invoke()
                self.wait(root, app)
                self.assertEqual(app.link_status, "Server reached")
                self.assertTrue(app.model.get().startswith("local-"))
                app.tabs.select(app.tutor_panel)
                app.start_button.invoke()
                self.wait(root, app)
                self.assertIn("¡Hola!", app.transcript.get("1.0", "end"))
                app.tabs.select(app.connect_panel)
            app.lang_box.set("Japanese")
            app.lang_box.event_generate("<<ComboboxSelected>>")
            root.update()
            app.tabs.select(app.practice_panel)
            app.actions.winfo_children()[0].invoke()
            self.assertEqual(app.back.cget("text"), "こんにちは")
            raw = path.with_suffix(".db").read_bytes().decode("utf-8", "ignore")
            self.assertNotIn("secret-local-token", raw)
            self.assertEqual(app.store.counter("ai_replies:Spanish (Latin America)"), 2)
            self.assertEqual(app.store.quiz_best("Spanish (Latin America)", "First words"), 6)
            # Close the window and database before TemporaryDirectory removes
            # the file; Windows keeps a lock until the connection is closed.
            app.close()

    def wait(self, root, app):
        deadline = time.monotonic() + 5
        while app.busy and time.monotonic() < deadline:
            root.update()
            time.sleep(0.02)
        self.assertFalse(app.busy)

class OfflineTests(unittest.TestCase):
    def test_decks_and_ratings(self):
        self.assertEqual(len(LANGUAGES), 12)
        for lang in LANGUAGES:
            for topic in TOPICS:
                cards = deck(lang, topic)
                self.assertEqual(len(set(v for _, v in cards)), 6)
        cards = deck("Spanish (Latin America)", "First words")
        known = review_record({}, True, 200)
        missed = review_record({"step":3}, False, 200)
        self.assertEqual(missed, {"step":0, "due":800})
        self.assertEqual(known, {"step":1,"due":86600})
        self.assertEqual(arrange_deck(cards, {"Hello":known}, 200)[-1][0], "Hello")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "progress.json"
            store_profile(path, {"word":"こんにちは"})
            self.assertEqual(read_profile(path), {"word":"こんにちは"})

    def test_reject_public_addresses(self):
        self.assertEqual(origin("http://localhost:1234/v1/"), "http://127.0.0.1:1234")
        self.assertEqual(origin("http://[::1]:11434"), "http://[::1]:11434")
        self.assertEqual(origin("http://192.168.1.9:1234"), "http://192.168.1.9:1234")
        for addr in ("https://example.com:1234", "http://1.1.1.1:1234", "http://127.0.0.1:1234/path", "http://a:b@127.0.0.1:1234"):
            with self.assertRaises(TutorError):
                origin(addr)

if __name__ == "__main__":
    unittest.main()
