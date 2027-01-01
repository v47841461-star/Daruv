"""Partner programme checks with isolated SQLite data, no external transfers."""
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import daruv_partners as programme

AUTHOR = 105
OTHER = 218
ADMIN = 999
MONDAY = int(datetime(2026, 12, 27, 21, tzinfo=UTC).timestamp())


def fixture_database(path):
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    c.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS users(user_id INTEGER PRIMARY KEY, username TEXT);
        CREATE TABLE IF NOT EXISTS star_payments(
            user_id INTEGER, processed_at INTEGER, currency TEXT, amount INTEGER, invoice_payload TEXT);
        CREATE INDEX IF NOT EXISTS test_payment ON star_payments(user_id, processed_at DESC);
        INSERT OR IGNORE INTO users VALUES(105,'first'),(218,'second'),(999,'moderator');
    """)
    programme.init(c)
    return c


def publication(number):
    return dict(op="submit", banner=2, terms=2, rules=True, url=f"https://youtu.be/{number:011d}")


def withdrawal(account):
    return dict(op="withdraw", amount=account["available"], version=account["total"],
                cash_revision=account["cash_revision"])


class Partners(unittest.TestCase):
    def setUp(self):
        self.now = MONDAY
        clock = patch.object(programme, "time", SimpleNamespace(time=lambda: self.now))
        clock.start()
        self.addCleanup(clock.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.sqlite"
        self.c = fixture_database(self.path)
        self.addCleanup(self.c.close)

    def overview(self, user=AUTHOR, **cursors):
        return programme.dashboard(self.c, user, ADMIN, **cursors)

    def act(self, user, **action):
        return programme.act(self.c, {"id": user, "username": f"author_{user}"}, ADMIN, action)

    def publish(self, number=1, user=AUTHOR):
        self.act(user, **publication(number))
        return self.c.execute("SELECT * FROM promo_clips WHERE owner=? ORDER BY id DESC LIMIT 1", (user,)).fetchone()

    def verify(self, row, views):
        return self.act(ADMIN, op="verify", id=row["id"], revision=row["revision"], views=views)

    def test_moscow_week_starts_monday(self):
        self.assertEqual(programme.week_key(MONDAY - 1) + 1, programme.week_key(MONDAY))
        self.assertEqual(self.overview()["week_end"], MONDAY + programme.WEEK)
        self.assertEqual(self.overview()["remaining"], 40_000)

    def test_publication_identity_and_owner_history(self):
        youtube = "00000000001"
        self.publish(1)
        self.publish(2, OTHER)
        for url in (f"https://youtube.com/watch?v={youtube}", f"https://www.youtube.com/shorts/{youtube}"):
            with self.assertRaisesRegex(ValueError, "duplicate"):
                self.act(OTHER, **(publication(1) | {"url": url}))
        self.assertEqual(programme.video("https://vk.com/video-123_4")[0],
                         programme.video("https://vkvideo.ru/clip-123_4")[0])
        self.assertEqual(programme.video("https://t.me/Example/44")[0],
                         programme.video("https://t.me/example/44")[0])
        self.assertEqual({x["owner"] for x in self.overview()["clips"]}, {AUTHOR})
        self.assertEqual({x["owner"] for x in self.overview(ADMIN)["queue"]}, {AUTHOR, OTHER})
        self.assertTrue({"queue", "authors", "requests"}.isdisjoint(self.overview()))

    def test_roles_and_precise_json_types(self):
        row = self.publish()
        for op in ("verify", "decline", "return", "paid"):
            with self.assertRaisesRegex(ValueError, "forbidden"):
                self.act(OTHER, op=op, id=row["id"], revision=0, views=50, confirmed=True)
        with self.assertRaisesRegex(ValueError, "stale"):
            self.act(ADMIN, op="verify", id=row["id"], revision=False, views=50)
        for value in (0, -1, True, 100.0, "1500"):
            with self.assertRaisesRegex(ValueError, "views"):
                self.verify(row, value)
        for field, value in (("terms", 2.0), ("rules", 1), ("banner", True), ("banner", 6)):
            with self.assertRaisesRegex(ValueError, field):
                self.act(AUTHOR, **(publication(2) | {field: value}))
        self.assertEqual(self.overview()["total"], 0)
        self.verify(row, 50)
        with self.assertRaisesRegex(ValueError, "stale"):
            self.verify(row, 100)

    def test_two_views_per_kopeck_across_clips(self):
        self.verify(self.publish(1), 5001)
        self.assertEqual(self.overview()["odd"], 1)
        self.assertEqual(self.overview()["available"], 2500)
        with self.assertRaisesRegex(ValueError, "balance"):
            self.act(AUTHOR, **withdrawal(self.overview()))
        self.verify(self.publish(2), 4999)
        result = self.overview()
        self.assertEqual((result["odd"], result["available"], result["minimum"]), (0, 5000, 5000))
        self.assertEqual(result["stats"]["earned"], 5000)
        audited = self.c.execute("SELECT SUM(amount) FROM promo_audit WHERE event='verify'").fetchone()[0]
        self.assertEqual(audited, result["total"])

    def test_withdrawal_reserved_once_and_stale_form_after_return(self):
        self.verify(self.publish(), 10_000)
        form = withdrawal(self.overview())
        self.act(AUTHOR, **form)
        request = self.overview(ADMIN)["requests"][0]
        self.assertEqual((self.overview()["available"], self.overview()["held"]), (0, 5000))
        with self.assertRaisesRegex(ValueError, "balance"):
            self.act(AUTHOR, **form)
        with self.assertRaisesRegex(ValueError, "note"):
            self.act(ADMIN, op="return", id=request["id"], amount=5000, note="x")
        self.act(ADMIN, op="return", id=request["id"], amount=5000, note="Уточни данные")
        self.assertEqual(self.overview()["available"], 5000)
        with self.assertRaisesRegex(ValueError, "stale"):
            self.act(AUTHOR, **form)
        self.act(AUTHOR, **withdrawal(self.overview()))
        request = self.overview(ADMIN)["requests"][0]
        self.assertEqual(request["amount"], 5000)
        self.verify(self.publish(2), 2500)
        self.assertEqual(self.overview()["available"], 1250)
        data = dict(op="paid", id=request["id"], amount=5000)
        for edit in ({"confirmed": 1}, {"confirmed": True, "amount": 5000.0}, {"confirmed": True, "amount": 5001}):
            with self.assertRaisesRegex(ValueError, "stale"):
                self.act(ADMIN, **(data | edit))
        # This changes only the local fixture's manual record.
        self.act(ADMIN, **data, confirmed=True)
        with self.assertRaisesRegex(ValueError, "stale"):
            self.act(ADMIN, **data, confirmed=True)
        result = self.overview()
        self.assertEqual((result["paid"], result["held"], result["available"]), (5000, 0, 1250))

    def test_weekly_cap_no_recredit_and_reverification_delay(self):
        one = self.publish(1)
        two = self.publish(2, OTHER)
        self.verify(one, 39_400)
        self.verify(two, 1_000)
        other = self.overview(OTHER)
        self.assertEqual((other["views"], other["eligible"], other["available"]), (1000, 600, 300))
        self.assertEqual(other["remaining"], 0)
        for action in [publication(3), dict(op="renew", id=two["id"], revision=1)]:
            with self.assertRaisesRegex(ValueError, "budget"):
                self.act(OTHER, **action)
        self.act(AUTHOR, **withdrawal(self.overview()))
        self.assertEqual(self.overview()["held"], 19_700)
        self.now += programme.WEEK
        self.act(OTHER, op="renew", id=two["id"], revision=1)
        pending = self.overview(OTHER)["clips"][0]
        self.verify(pending, 1100)
        other = self.overview(OTHER)
        self.assertEqual((other["views"], other["eligible"], other["total"]), (1100, 700, 350))
        self.assertEqual(other["remaining"], 39_900)
        with self.assertRaisesRegex(ValueError, "stale"):
            self.act(AUTHOR, op="renew", id=two["id"], revision=3)
        with self.assertRaisesRegex(ValueError, "wait"):
            self.act(OTHER, op="renew", id=two["id"], revision=3)
        self.now += programme.DAY
        self.act(OTHER, op="renew", id=two["id"], revision=3)

    def test_daily_limit_combines_new_and_renewed(self):
        row = self.publish()
        self.verify(row, 2)
        self.now += programme.DAY
        self.act(AUTHOR, op="renew", id=row["id"], revision=1)
        self.now += 1
        for i in range(2, 16):
            self.publish(i)
        info = self.overview()
        self.assertEqual(info["submissions_left"], 0)
        self.assertEqual(info["next_submission_at"], self.now - 1 + programme.DAY)
        with self.assertRaisesRegex(ValueError, "limit"):
            self.publish(16)
        self.now = info["next_submission_at"]
        self.assertEqual(self.overview()["submissions_left"], 1)
        self.publish(16)

    def test_attribution_only_direct_plus_sales_from_new_customers(self):
        first = self.overview()["url"].split("=")[1]
        other = self.overview(OTHER)["url"].split("=")[1]
        for visitor, fresh in ((AUTHOR, True), (601, True), (602, False), (603, True)):
            programme.track(self.c, visitor, first, fresh)
        programme.track(self.c, 601, other, True)
        with self.c:
            self.c.executemany("INSERT INTO star_payments VALUES(?,?,?,?,?)", [
                (601, self.now-1, "XTR", 20, "daruv_plus:7d"),
                (601, self.now, "XTR", 20, "daruv_plus:7d"),
                (601, self.now+1, "XTR", 50, "daruv_plus:30d"),
                (602, self.now+2, "XTR", 20, "daruv_plus:7d"),
                (603, self.now+3, "XTR", 25, "daruv_topup:25"),
            ])
        info = self.overview()["stats"]
        keys = ("starts", "fresh", "buyers", "purchases", "stars")
        self.assertEqual(tuple(info[k] for k in keys), (3, 2, 1, 2, 70))
        self.assertEqual(self.overview(OTHER)["stats"]["starts"], 0)
        self.assertEqual(info, next(a for a in self.overview(ADMIN)["authors"] if a["owner"] == AUTHOR))

    def test_concurrent_reviews_cannot_exceed_weekly_budget(self):
        rows = [self.publish(1), self.publish(2, OTHER)]

        def review(row):
            with closing(sqlite3.connect(self.path)) as writer:
                writer.row_factory = sqlite3.Row
                programme.act(writer, {"id": ADMIN}, ADMIN,
                              dict(op="verify", revision=row["revision"], id=row["id"], views=30_000))

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(review, rows))
        self.assertEqual(self.overview()["remaining"], 0)
        self.assertEqual(sum(self.overview(user)["total"] for user in (AUTHOR, OTHER)), 20_000)

    def test_read_only_dashboard_while_another_writer_is_busy(self):
        self.overview()
        self.c.execute("PRAGMA busy_timeout=0")
        with closing(sqlite3.connect(self.path)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            self.assertEqual(self.overview()["available"], 0)

    def test_author_history_cursors_and_revoked_roles(self):
        with self.c:
            for i in range(1, 204):
                uid = OTHER if i == 100 else AUTHOR
                self.c.execute("INSERT INTO promo_clips(id,owner,url,clip,banner,submitted) VALUES (?,?,?,?,1,?)",
                               (i, uid, "https://youtu.be/00000000001", f"clip-{i}", self.now))
                self.c.execute("INSERT INTO promo_credits VALUES(?,0,0)", (i,))
                self.c.execute("INSERT INTO promo_cash(owner,amount,requested,state) VALUES(?,5000,?,'returned')",
                               (uid, self.now))
        for key in ("clips", "cash"):
            cursor = f"{key}_before"
            page = self.overview()
            ids = [row["id"] for row in page[key]]
            self.assertEqual(len(ids), programme.PAGE_SIZE)
            while page[cursor]:
                page = self.overview(**{cursor: page[cursor]})
                ids.extend(row["id"] for row in page[key])
            self.assertEqual(len(set(ids)), 202)
            self.assertNotIn(100, ids)
            self.assertEqual(ids, sorted(ids, reverse=True))
            with self.assertRaisesRegex(ValueError, "page"):
                self.overview(**{cursor: True})
        self.assertEqual(len(self.overview(ADMIN)["queue"]), 50)
        self.assertNotIn("authors", programme.dashboard(self.c, ADMIN, OTHER))

    def test_legacy_credit_conversion_is_idempotent(self):
        self.c.executescript("""
            DROP TABLE promo_cash;
            CREATE TABLE promo_cash(id INTEGER PRIMARY KEY, owner INTEGER NOT NULL,
                amount INTEGER NOT NULL CHECK(amount>=8000), requested INTEGER NOT NULL,
                state TEXT NOT NULL DEFAULT 'pending', reason TEXT NOT NULL DEFAULT '',
                handle TEXT NOT NULL DEFAULT '', resolved INTEGER);
            INSERT INTO promo_cash(owner,amount,requested,state) VALUES(105,8000,0,'paid');
            INSERT INTO promo_clips(owner,url,clip,banner,submitted,views,state)
                VALUES(105,'https://youtu.be/00000000001','yt:00000000001',1,0,13000,'verified');
        """)
        for _ in range(2):
            programme.init(self.c)
            info = self.overview()
            self.assertEqual((info["total"], info["paid"], info["available"]), (13000, 8000, 5000))
        self.act(AUTHOR, **withdrawal(info))
        self.assertEqual(self.overview()["held"], 5000)

    def test_failed_audit_rolls_back_credits_and_budget_together(self):
        row = self.publish()
        self.c.execute("CREATE TRIGGER stop BEFORE INSERT ON promo_audit BEGIN SELECT RAISE(ABORT,'stop'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.verify(row, 12_000)
        result = self.overview()
        self.assertEqual((result["remaining"], result["total"]), (40_000, 0))
        self.assertEqual(result["clips"][0]["state"], "pending")


if __name__ == "__main__":
    unittest.main()
