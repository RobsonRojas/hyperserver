"""Monthly site report e-mail (openspec: add-monthly-site-report, group 3). A throwaway SMTP server records what
the edge sends. python3 -m unittest tests.test_site_report"""

from __future__ import annotations

import calendar
import datetime
import email
import os
import re
import shutil
import socketserver
import sqlite3
import sys
import tempfile
import threading
import unittest
import uuid
import http.client

sys.path.insert(0, os.path.dirname(__file__))
from test_plans import BINARY, OUTPUT, call, start_edge, stop_edge, ADMIN_USER, ADMIN_PASS  # noqa: E402

PORT = int(os.environ.get("TEST_REPORT_PORT", "18306"))
SMTP_PORT = int(os.environ.get("TEST_REPORT_SMTP_PORT", "18308"))


class Smtp:
    mails: list = []
    fail = False


class SmtpHandler(socketserver.StreamRequestHandler):
    def reply(self, text):
        self.wfile.write((text + "\r\n").encode())

    def handle(self):
        self.reply("220 stub")
        data_mode, lines, rcpt = False, [], ""
        for raw in self.rfile:
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if data_mode:
                if line == ".":
                    data_mode = False
                    Smtp.mails.append((rcpt, email.message_from_string("\n".join(lines))))
                    self.reply("250 ok")
                else:
                    lines.append(line[1:] if line.startswith("..") else line)
                continue
            cmd = line.upper()
            if Smtp.fail and cmd.startswith("MAIL"):
                self.reply("421 service unavailable")
                return
            if cmd.startswith("EHLO") or cmd.startswith("HELO"):
                self.reply("250 stub")
            elif cmd.startswith("RCPT"):
                rcpt = re.search(r"<(.*)>", line).group(1)
                self.reply("250 ok")
            elif cmd.startswith("DATA"):
                data_mode, lines = True, []
                self.reply("354 go")
            elif cmd.startswith("QUIT"):
                self.reply("221 bye")
                return
            else:
                self.reply("250 ok")


def months(now=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    y, m = now.year, now.month - 1
    if m < 1:
        y, m = y - 1, 12
    py, pm = (y, m - 1) if m > 1 else (y - 1, 12)
    return (y, m), (py, pm)


def day_number(y, m, d):
    return calendar.timegm((y, m, d, 0, 0, 0)) // 86400


class ReportTests(unittest.TestCase):
    domains: list[str] = []

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(BINARY):
            raise unittest.SkipTest("edge_host binary not found; build it first")
        socketserver.TCPServer.allow_reuse_address = True
        cls.smtp = socketserver.ThreadingTCPServer(("127.0.0.1", SMTP_PORT), SmtpHandler)
        threading.Thread(target=cls.smtp.serve_forever, daemon=True).start()
        cls.workdir = tempfile.mkdtemp(prefix="report-")
        cls.proc = start_edge(PORT, cls.workdir, {"SITE_REPORT_ENABLED": "true", "PLATFORM_URL": "https://plataforma.test",
                                                   "SMTP_HOST": "127.0.0.1", "SMTP_PORT": str(SMTP_PORT), "SMTP_TLS": "none",
                                                   "SMTP_FROM_EMAIL": "no-reply@plataforma.test"})
        status, login = call("POST", "/api/login", {"username": ADMIN_USER, "password": ADMIN_PASS}, port=PORT)
        cls.admin = login["token"]
        cls.off_dir = tempfile.mkdtemp(prefix="report-off-")
        cls.off = start_edge(PORT + 1, cls.off_dir, {})

    @classmethod
    def tearDownClass(cls):
        stop_edge(cls.proc)
        stop_edge(cls.off)
        cls.smtp.shutdown()
        for d in cls.domains:
            shutil.rmtree(os.path.join(OUTPUT, d), ignore_errors=True)
        shutil.rmtree(cls.workdir, ignore_errors=True)
        shutil.rmtree(cls.off_dir, ignore_errors=True)

    def setUp(self):
        Smtp.fail = False

    def db(self):
        return sqlite3.connect(os.path.join(self.workdir, "hosting_admin.sqlite"), timeout=10)

    def owner_with_site(self):
        name = "rp" + uuid.uuid4().hex[:10]
        address = f"{name}@{name}.test"
        call("POST", "/api/register", {"username": name, "password": "senha12345", "email": address, "consent": True,
                                       "privacy_accepted": True}, port=PORT)
        token = call("POST", "/api/login", {"username": name, "password": "senha12345"}, port=PORT)[1]["token"]
        status, data = call("POST", "/api/sites", {"name": "Relatório " + name, "template": "salon"}, token, port=PORT)
        self.assertEqual(status, 201, data)
        self.domains.append(data["site"]["domain"])
        return token, address, data["site"]["domain"]

    def seed(self, domain, views, visitors, before_views=0, contacts=0):
        (y, m), (py, pm) = months()
        db = self.db()
        db.execute("INSERT OR REPLACE INTO analytics_daily VALUES (?, ?, '/index.html', 'search', 'mobile', ?, ?)",
                   (domain, day_number(y, m, 5), views, visitors))
        if before_views:
            db.execute("INSERT OR REPLACE INTO analytics_daily VALUES (?, ?, '/index.html', 'search', 'mobile', ?, ?)",
                       (domain, day_number(py, pm, 5), before_views, before_views))
        for _ in range(contacts):
            db.execute("INSERT INTO leads (site_domain, consent_text, consent_version, source_page, created_at, expires_at)"
                       " VALUES (?, 'c', '1', '/', ?, 9999999999)", (domain, f"{y:04d}-{m:02d}-10 12:00:00"))
        db.commit()
        db.close()

    def run_job(self):
        status, data = call("POST", "/api/admin/reports/run", {}, self.admin, port=PORT)
        self.assertEqual(status, 200, data)
        return data

    def mails_for(self, address):
        return [m for r, m in Smtp.mails if r == address]

    def body(self, message):
        payload = message.get_payload(decode=True)
        if payload is None:
            payload = message.get_payload()[0].get_payload(decode=True)
        return payload.decode("utf-8")

    def test_01_active_site_gets_one_report_with_figures_and_a_comparison(self):
        token, address, domain = self.owner_with_site()
        self.seed(domain, 150, 90, before_views=100, contacts=3)
        self.run_job()
        mails = self.mails_for(address)
        self.assertEqual(len(mails), 1)
        text = self.body(mails[0])
        self.assertIn("Visualizações: 150", text)
        self.assertIn("(+50% em relação ao mês anterior)", text)
        self.assertIn("Contatos recebidos pelo formulário: 3", text)
        self.assertIn("/index.html: 150", text)
        self.assertIn(f"https://plataforma.test/api/reports/unsubscribe/{domain}/", text)
        self.run_job()
        self.assertEqual(len(self.mails_for(address)), 1)  # running again sends nothing more

    def test_02_unsubscribe_link_stops_reports_without_login_and_bad_tokens_do_nothing(self):
        token, address, domain = self.owner_with_site()
        self.seed(domain, 10, 5)
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=20)
        conn.request("GET", f"/api/reports/unsubscribe/{domain}/deadbeef")
        self.assertEqual(conn.getresponse().status, 400)
        status, data = call("GET", f"/api/sites/{domain}/report", token=token, port=PORT)
        self.assertEqual((status, data["enabled"]), (200, True))
        from_mail_token = None
        # The link a report would carry: sent once to learn the real token.
        self.run_job()
        link = re.search(r"/api/reports/unsubscribe/\S+", self.body(self.mails_for(address)[0])).group(0)
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=20)
        conn.request("GET", link)
        response = conn.getresponse()
        self.assertEqual(response.status, 200)
        self.assertIn("não receberá mais", response.read().decode())
        self.assertFalse(call("GET", f"/api/sites/{domain}/report", token=token, port=PORT)[1]["enabled"])

    def test_03_owner_switch_prevents_the_report(self):
        token, address, domain = self.owner_with_site()
        self.seed(domain, 40, 20)
        status, data = call("POST", f"/api/sites/{domain}/report", {"enabled": False}, token, port=PORT)
        self.assertEqual((status, data["enabled"]), (200, False))
        self.run_job()
        self.assertEqual(self.mails_for(address), [])
        self.assertEqual(call("POST", f"/api/sites/{domain}/report", {"enabled": "no"}, token, port=PORT)[0], 400)
        other, _, _ = self.owner_with_site()
        self.assertEqual(call("POST", f"/api/sites/{domain}/report", {"enabled": True}, other, port=PORT)[0], 404)

    def test_04_inactive_site_gets_a_short_message_at_most_every_three_months(self):
        token, address, domain = self.owner_with_site()
        self.run_job()
        mails = self.mails_for(address)
        self.assertEqual(len(mails), 1)
        self.assertIn("não teve visitas nem contatos", self.body(mails[0]))
        token2, address2, domain2 = self.owner_with_site()
        db = self.db()
        db.execute("INSERT INTO report_sends (site_domain, month, status, kind, attempts, sent_at, created_at)"
                   " VALUES (?, '2000-01', 'sent', 'short', 1, datetime('now', '-30 days'), datetime('now'))", (domain2,))
        db.commit()
        db.close()
        self.run_job()
        self.assertEqual(self.mails_for(address2), [])

    def test_05_delivery_failure_is_retried_without_duplicates(self):
        token, address, domain = self.owner_with_site()
        self.seed(domain, 70, 30)
        Smtp.fail = True
        data = self.run_job()
        self.assertGreaterEqual(data["failed"], 1)
        self.assertEqual(self.mails_for(address), [])
        Smtp.fail = False
        self.run_job()
        self.run_job()
        self.assertEqual(len(self.mails_for(address)), 1)

    def test_06_only_administrators_run_the_job_and_it_is_off_by_default(self):
        token, _, _ = self.owner_with_site()
        self.assertEqual(call("POST", "/api/admin/reports/run", {}, token, port=PORT)[0], 403)
        status, login = call("POST", "/api/login", {"username": ADMIN_USER, "password": ADMIN_PASS}, port=PORT + 1)
        self.assertEqual(call("POST", "/api/admin/reports/run", {}, login["token"], port=PORT + 1)[0], 409)


if __name__ == "__main__":
    unittest.main()
