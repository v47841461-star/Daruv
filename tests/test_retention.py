"""Offline return-offer contracts. Every case gets a new on-disk database."""

import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

import daruv_retention as offers

DAY = 86400
NOW = 1_798_761_600  # 2027-01-01 00:00 UTC
RETURN = NOW + 72 * 3600
END = RETURN + 48 * 3600
OWNER = 451
OTHER = 452


class ReturnOffers(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "offers.sqlite"
        self.conn = sqlite3.connect(self.path, timeout=10)
        self.addCleanup(self.conn.close)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.row_factory = sqlite3.Row
        with self.conn:
            # Existing accounts predate the feature. None has a known visit yet.
            self.conn.execute(
                "CREATE TABLE users(user_id INTEGER PRIMARY KEY, plus_until INTEGER, created_at INTEGER)"
            )
            self.conn.executemany(
                "INSERT INTO users VALUES(?,0,?)",
                [(uid, NOW - 365 * DAY) for uid in (OWNER, OTHER)],
            )
        offers.setup(self.conn)

    def enroll(self, uid=OWNER, *, at=NOW):
        self.assertIsNone(offers.touch(self.conn, uid, 50, now=at, create=True))

    def issue(self, uid=OWNER):
        self.enroll(uid)
        return offers.touch(self.conn, uid, 50, now=RETURN)

    def entitlement(self, uid, until):
        with self.conn:
            self.conn.execute(
                "UPDATE users SET plus_until=? WHERE user_id=?", (until, uid)
            )

    def state(self, uid=OWNER):
        return self.conn.execute(
            "SELECT * FROM daruv_return_offer WHERE user_id=?", (uid,)
        ).fetchone()

    def race(self, *actions):
        """Use independent worker connections as in the bot and Mini App."""
        barrier = Barrier(len(actions), timeout=10)

        def run(action):
            with closing(sqlite3.connect(self.path, timeout=10)) as db:
                barrier.wait()
                return action(db)

        with ThreadPoolExecutor(max_workers=len(actions)) as pool:
            return list(pool.map(run, actions))

    def test_existing_users_need_a_real_first_visit_no_backfill_or_phantom_account(
        self,
    ):
        self.assertIsNone(offers.current(self.conn, OWNER, 50, now=NOW))
        self.assertIsNone(offers.visit(self.conn, OWNER, 50, now=NOW))
        self.assertEqual(offers.quote(self.conn, OWNER, "30d", 50, now=NOW), 50)
        self.assertIsNone(self.state())
        self.enroll(999)
        self.assertFalse(offers.opt_in(self.conn, 999, True, now=NOW))
        self.assertIsNone(self.state(999))
        self.enroll()
        offers.setup(self.conn)
        self.assertEqual(self.state()["last_seen"], NOW)
        self.assertEqual(self.state()["issued"], 0)
        self.assertEqual(offers.due(self.conn, now=END), [])
        self.assertEqual(tuple(offers.summary(self.conn)), (0, 0, 0))

    def test_read_only_quote_does_not_preempt_next_explicit_visit(self):
        self.enroll()
        late = NOW + 120 * DAY
        self.assertEqual(offers.quote(self.conn, OWNER, "30d", 50, now=late), 50)
        self.assertIsNone(offers.current(self.conn, OWNER, 50, now=late))
        self.assertEqual(self.state()["last_seen"], NOW)
        offer = offers.visit(self.conn, OWNER, 50, now=late)
        self.assertEqual(offer["issued"], late)
        self.assertEqual(offer["expires"], late + 48 * 3600)
        self.assertFalse(offers.subscribed(self.conn, OWNER))
        self.assertEqual(tuple(offers.summary(self.conn)), (1, 0, 0))

    def test_visit_a_second_early_restarts_wait_and_stale_arrivals_do_not_rewind_it(
        self,
    ):
        self.enroll()
        self.assertIsNone(offers.touch(self.conn, OWNER, 50, now=RETURN - 1))
        changes = self.conn.total_changes
        for stale in (NOW, RETURN - 1, NOW - DAY):
            self.assertIsNone(offers.touch(self.conn, OWNER, 50, now=stale))
        self.assertEqual(self.conn.total_changes, changes)
        self.assertEqual(self.state()["last_seen"], RETURN - 1)
        self.assertIsNone(offers.current(self.conn, OWNER, 50, now=RETURN))
        offer = offers.touch(self.conn, OWNER, 50, now=RETURN - 1 + 3 * DAY)
        self.assertEqual(offer["issued"], RETURN - 1 + 3 * DAY)

    def test_exact_idle_and_expiry_boundaries_no_second_offer_after_expiry(self):
        offer = self.issue()
        self.assertEqual(
            offer, {"base": 50, "price": 40, "issued": RETURN, "expires": END}
        )
        self.assertEqual(offers.deadline(END), "06.01 в 03:00 МСК")
        self.assertIsNone(offers.current(self.conn, OWNER, 50, now=RETURN - 1))
        self.assertEqual(offers.touch(self.conn, OWNER, 50, now=RETURN), offer)
        self.assertEqual(offers.visit(self.conn, OWNER, 50, now=END - 1), offer)
        self.assertIsNone(offers.touch(self.conn, OWNER, 50, now=END))
        self.assertEqual(offers.quote(self.conn, OWNER, "30d", 50, now=END), 50)
        self.assertIsNone(
            offers.visit(self.conn, OWNER, 50, now=END + 90 * DAY, create=True)
        )
        self.assertFalse(offers.opt_in(self.conn, OWNER, True, now=END + 91 * DAY))
        self.assertEqual(self.state()["issued"], RETURN)
        self.assertEqual(tuple(offers.summary(self.conn)), (1, 0, 0))

    def test_trial_paid_and_lifetime_are_excluded_and_expiry_also_requires_72h(self):
        # Both real trials and paid access use plus_until; lifetime is -1.
        for uid, duration in ((OWNER, 7 * DAY), (OTHER, 30 * DAY)):
            with self.subTest(duration=duration):
                until = NOW + duration
                self.entitlement(uid, until)
                self.assertTrue(offers.opt_in(self.conn, uid, True, now=NOW))
                self.assertIsNone(offers.touch(self.conn, uid, 50, now=RETURN))
                self.assertNotIn(uid, offers.due(self.conn, now=until + 3 * DAY - 1))
                self.assertIsNone(
                    offers.claim_notice(self.conn, uid, 50, now=until + 3 * DAY - 1)
                )
                self.assertIn(uid, offers.due(self.conn, now=until + 3 * DAY))
                self.assertEqual(
                    offers.touch(self.conn, uid, 50, now=until + 3 * DAY)["price"], 40
                )
        with self.conn:
            self.conn.execute("INSERT INTO users VALUES(999,-1,?)", (NOW,))
        self.assertFalse(offers.opt_in(self.conn, 999, True, now=NOW))
        self.enroll(999)
        self.assertIsNone(self.state(999))
        self.assertNotIn(999, offers.due(self.conn, now=NOW + 100 * DAY))

    def test_membership_or_deleted_user_rechecked_between_listing_and_claim(self):
        for uid in (OWNER, OTHER):
            self.assertTrue(offers.opt_in(self.conn, uid, True, now=NOW))
        self.assertCountEqual(offers.due(self.conn, now=RETURN), [OWNER, OTHER])
        self.entitlement(OWNER, -1)
        with self.conn:
            self.conn.execute("DELETE FROM users WHERE user_id=?", (OTHER,))
        for uid in (OWNER, OTHER):
            self.assertIsNone(offers.claim_notice(self.conn, uid, 50, now=RETURN))
            self.assertIsNone(offers.visit(self.conn, uid, 50, now=RETURN))
        self.assertEqual(offers.due(self.conn, now=RETURN), [])
        self.assertEqual(tuple(offers.summary(self.conn)), (0, 0, 0))

    def test_opt_out_cancels_pending_delivery_without_forfeiting_in_app_price(self):
        for bad in (0, 1, "false", None):
            with self.assertRaises(ValueError):
                offers.opt_in(self.conn, OWNER, bad, now=NOW)
        self.assertTrue(offers.opt_in(self.conn, OWNER, True, now=NOW))
        self.assertEqual(offers.due(self.conn, now=RETURN - 1), [])
        self.assertEqual(offers.due(self.conn, now=RETURN), [OWNER])
        self.assertFalse(offers.opt_in(self.conn, OWNER, False, now=RETURN))
        self.assertEqual(offers.due(self.conn, now=RETURN), [])
        self.assertIsNone(offers.claim_notice(self.conn, OWNER, 50, now=RETURN))
        self.assertEqual(offers.touch(self.conn, OWNER, 50, now=RETURN)["price"], 40)
        self.assertEqual(tuple(offers.summary(self.conn)), (1, 0, 0))

    def test_no_retry_after_claim_or_later_user_return(self):
        offers.opt_in(self.conn, OWNER, True, now=NOW)
        self.assertIsNone(offers.claim_notice(self.conn, OWNER, 4, now=RETURN))
        self.assertEqual(offers.due(self.conn, now=RETURN), [OWNER])
        offer = offers.claim_notice(self.conn, OWNER, 50, now=RETURN)
        offers.setup(self.conn)
        self.assertFalse(offers.subscribed(self.conn, OWNER))
        self.assertFalse(offers.opt_in(self.conn, OWNER, True, now=RETURN + 1))
        self.assertEqual(offers.visit(self.conn, OWNER, 50, now=RETURN + 2), offer)
        for t in (RETURN, RETURN + 600, END + 7 * DAY):
            self.assertIsNone(offers.claim_notice(self.conn, OWNER, 50, now=t))
            self.assertEqual(offers.due(self.conn, now=t), [])
        self.assertEqual(tuple(offers.summary(self.conn)), (1, 1, 0))

    def test_due_batched_oldest_first_and_small_price_does_not_consume_offer(self):
        with self.conn:
            self.conn.executemany(
                "INSERT INTO users VALUES(?,NULL,?)", [(i, NOW) for i in range(30)]
            )
        for i in range(30):
            offers.opt_in(self.conn, i, True, now=NOW - i)
        for limit, count in ((1, 1), (12, 12), (1000, 24)):
            self.assertEqual(
                offers.due(self.conn, now=RETURN, limit=limit),
                list(range(29, 29 - count, -1)),
            )
        self.assertEqual(len(offers.due(self.conn, now=RETURN)), 12)
        self.assertIsNone(offers.touch(self.conn, 29, 4, now=RETURN))
        self.assertEqual(self.state(29)["issued"], 0)
        self.assertNotIn(29, offers.due(self.conn, now=RETURN))
        self.assertEqual(
            offers.claim_notice(self.conn, 29, 5, now=RETURN + 3 * DAY)["price"], 4
        )

    def test_rejected_reminder_keeps_price_for_a_screen_and_cannot_rearm(self):
        self.assertTrue(offers.opt_in(self.conn, OWNER, True, now=NOW))
        self.assertEqual(offers.reminder_status(self.conn, OWNER, 50), "on")
        self.assertTrue(offers.claim_notice(self.conn, OWNER, 50, now=RETURN))
        self.assertTrue(offers.notice_rejected(self.conn, OWNER, RETURN))
        self.assertFalse(offers.notice_rejected(self.conn, OWNER, RETURN))
        self.assertIsNone(offers.reminder_status(self.conn, OWNER, 50))
        self.assertFalse(offers.opt_in(self.conn, OWNER, True, now=END))
        self.assertFalse(offers.due(self.conn, now=END + DAY))
        self.assertEqual(tuple(offers.summary(self.conn)), (0, 1, 0))
        offer = offers.visit(self.conn, OWNER, 50, now=END + DAY)
        self.assertEqual(offer["expires"], END + 3 * DAY)
        self.assertEqual(tuple(offers.summary(self.conn)), (1, 1, 0))

    def test_message_rejection_must_not_undo_a_concurrent_visit(self):
        self.assertTrue(offers.opt_in(self.conn, OWNER, True, now=NOW))
        claimed = offers.claim_notice(self.conn, OWNER, 50, now=RETURN)
        offers.visit(self.conn, OWNER, 50, now=RETURN+1)
        self.assertFalse(offers.notice_rejected(self.conn, OWNER, RETURN))
        self.assertEqual(offers.current(self.conn, OWNER, 50, now=RETURN+5), claimed)

    def test_completed_offers_and_real_use_inside_the_window(self):
        self.enroll()
        self.enroll(OTHER)
        self.assertIsNone(offers.visit(self.conn, OWNER, 50, now=RETURN, present=False))
        self.assertFalse(offers.used_after_return(self.conn, OWNER, now=RETURN))
        self.assertEqual(self.state()["qualified"], 1)
        self.assertEqual(offers.visit(self.conn, OWNER, 50, now=RETURN)["price"], 40)
        offers.visit(self.conn, OTHER, 50, now=RETURN)
        self.assertTrue(offers.used_after_return(self.conn, OWNER, now=END-1))
        self.assertFalse(offers.used_after_return(self.conn, OWNER, now=END-1))
        self.assertFalse(offers.used_after_return(self.conn, OTHER, now=END))
        self.assertEqual(tuple(offers.outcomes(self.conn, now=END-1)), (0, 0, 0))
        with self.conn:
            self.assertTrue(offers.use_balance(self.conn, OTHER, 40, now=END-1))
        self.assertEqual(tuple(offers.outcomes(self.conn, now=END)), (2, 1, 1))

    def test_unseen_qualification_is_reset_when_plus_user_stays_active(self):
        self.enroll()
        self.assertIsNone(offers.visit(self.conn, OWNER, 50, now=RETURN, present=False))
        self.assertTrue(self.state()["qualified"])
        expiry = RETURN + 7 * DAY
        self.entitlement(OWNER, expiry)
        self.assertIsNone(offers.visit(self.conn, OWNER, 50, now=RETURN + DAY))
        self.assertFalse(self.state()["qualified"])
        self.assertIsNone(offers.visit(self.conn, OWNER, 50, now=expiry + 2*DAY))
        self.assertIsNone(offers.visit(self.conn, OWNER, 50, now=expiry + 3*DAY))
        self.assertEqual(offers.visit(self.conn, OWNER, 50, now=expiry + 6*DAY)["price"], 40)

    def test_checkout_in_open_transaction_does_not_commit_early(self):
        self.enroll()
        self.conn.execute("BEGIN IMMEDIATE")
        self.assertEqual(offers.touch(self.conn, OWNER, 50, now=RETURN)["price"], 40)
        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()
        self.assertEqual(self.state()["issued"], 0)
        self.assertEqual(self.state()["last_seen"], NOW)

    def test_upgrade_preserves_existing_issued_rows(self):
        self.issue()
        with self.conn:
            self.conn.execute("ALTER TABLE daruv_return_offer DROP COLUMN qualified")
            self.conn.execute("ALTER TABLE daruv_return_offer DROP COLUMN acted")
        offers.setup(self.conn)
        offers.setup(self.conn)
        self.assertEqual(self.state()["issued"], RETURN)
        self.assertEqual(self.state()["qualified"], 0)
        self.assertEqual(self.state()["acted"], 0)

    def test_owner_scoped_price_only_for_monthly_plan_and_immediate_repricing(self):
        offer = self.issue()
        self.assertEqual(offers.quote(self.conn, OTHER, "30d", 50, now=RETURN), 50)
        for key in ("7d", "forever", "topup", "unknown", None):
            self.assertEqual(offers.quote(self.conn, OWNER, key, 50, now=RETURN), 50)
        for price, expected in (
            (1, 1),
            (4, 4),
            (5, 4),
            (50, 40),
            (51, 41),
            (99, 80),
            (100, 80),
        ):
            self.assertEqual(
                offers.quote(self.conn, OWNER, "30d", price, now=RETURN), expected
            )
        self.assertEqual(offers.current(self.conn, OWNER, 50, now=RETURN), offer)
        for until in (END + 7 * DAY, END + 30 * DAY, -1):
            self.entitlement(OWNER, until)
            self.assertEqual(offers.quote(self.conn, OWNER, "30d", 50, now=RETURN), 50)
            self.assertFalse(
                offers.reserve(
                    self.conn,
                    OWNER,
                    50,
                    offers.payload(OWNER, offer),
                    40,
                    "a",
                    now=RETURN,
                )
            )

    def test_reservation_rejects_stale_invoice_wrong_owner_amount_period_or_checkout(
        self,
    ):
        offer = self.issue()
        self.issue(OTHER)
        invoice = offers.payload(OWNER, offer)
        for who, price, payload, amount, checkout, at in (
            (OTHER, 50, invoice, 40, "foreign", RETURN),
            (OWNER, 50, "daruv_plus:30d", 40, "unrelated", RETURN),
            (OWNER, 50, invoice + "0", 40, "suffix", RETURN),
            (
                OWNER,
                50,
                offers.payload(OWNER, dict(offer, issued=RETURN - 1)),
                40,
                "stale",
                RETURN,
            ),
            (OWNER, 50, invoice, 40, None, RETURN),
            (OWNER, 50, invoice, 40, "", RETURN),
            (OWNER, 50, invoice, 40, "a" * 513, RETURN),
            (OWNER, 50, invoice, 40.0, "float", RETURN),
            (OWNER, 50, invoice, "40", "string", RETURN),
            (OWNER, 50, invoice, 39, "underpaid", RETURN),
            (OWNER, 50, invoice, 41, "overpaid", RETURN),
            (OWNER, 60, invoice, 40, "repriced", RETURN),
            (OWNER, 60, invoice, 48, "payload", RETURN),
            (OWNER, 50, invoice, 40, "early", RETURN - 1),
            (OWNER, 50, invoice, 40, "late", END),
        ):
            with self.subTest(checkout=checkout):
                self.assertFalse(
                    offers.reserve(
                        self.conn, who, price, payload, amount, checkout, now=at
                    )
                )
        for uid in (OWNER, OTHER):
            self.assertEqual(self.state(uid)["reserved"], 0)
        new_quote = offers.current(self.conn, OWNER, 60, now=RETURN + 1)
        self.assertTrue(
            offers.reserve(
                self.conn,
                OWNER,
                60,
                offers.payload(OWNER, new_quote),
                48,
                "a" * 512,
                now=RETURN + 1,
            )
        )

    def test_retry_same_checkout_does_not_extend_lock_and_balance_is_transactional(
        self,
    ):
        invoice = offers.payload(OWNER, self.issue())
        self.assertTrue(
            offers.reserve(self.conn, OWNER, 50, invoice, 40, "first", now=RETURN)
        )
        self.assertTrue(
            offers.reserve(self.conn, OWNER, 50, invoice, 40, "first", now=RETURN + 800)
        )
        self.assertEqual(self.state()["reserved"], RETURN)
        self.assertFalse(
            offers.reserve(self.conn, OWNER, 50, invoice, 40, "new", now=RETURN + 899)
        )
        with self.conn:
            self.assertFalse(offers.use_balance(self.conn, OWNER, 40, now=RETURN + 899))
        # A failed balance write must not consume the offer.
        with self.assertRaises(RuntimeError), self.conn:
            self.assertTrue(offers.use_balance(self.conn, OWNER, 40, now=RETURN + 900))
            raise RuntimeError("simulate debit failure")
        self.assertEqual(self.state()["redeemed"], 0)
        with self.conn:
            self.assertTrue(offers.use_balance(self.conn, OWNER, 40, now=RETURN + 900))
            self.assertFalse(offers.use_balance(self.conn, OWNER, 40, now=RETURN + 901))
        self.assertFalse(
            offers.reserve(self.conn, OWNER, 50, invoice, 40, "new", now=RETURN + 901)
        )
        self.assertEqual(
            offers.quote(self.conn, OWNER, "30d", 50, now=RETURN + 901), 50
        )
        self.assertEqual(tuple(offers.summary(self.conn)), (1, 0, 1))

    def test_unreserved_or_mismatched_receipts_rejected_paid_receipt_survives_expiry(
        self,
    ):
        invoice = offers.payload(OWNER, self.issue())
        with self.assertRaises(ValueError), self.conn:
            offers.receipt(self.conn, OWNER, invoice, 40, now=RETURN)
        with self.conn:
            self.assertFalse(offers.use_balance(self.conn, OWNER, 40, now=END))
            self.assertFalse(offers.use_balance(self.conn, OWNER, 40, now=RETURN - 1))
        self.assertTrue(
            offers.reserve(self.conn, OWNER, 50, invoice, 40, "accepted", now=END - 1)
        )
        offers.setup(self.conn)
        for uid, payload, price in (
            (OWNER, invoice, 42),
            (OTHER, invoice, 40),
            (OWNER, "bad", 40),
        ):
            with self.assertRaises(ValueError), self.conn:
                offers.receipt(self.conn, uid, payload, price, now=END + 1)
        with self.assertRaises(RuntimeError), self.conn:
            offers.receipt(self.conn, OWNER, invoice, 40, now=END + 1)
            raise RuntimeError("simulate entitlement failure")
        self.assertEqual(self.state()["redeemed"], 0)
        with self.conn:
            offers.receipt(self.conn, OWNER, invoice, 40, now=END + DAY)
        self.assertEqual(tuple(offers.summary(self.conn)), (1, 0, 1))

    def test_simultaneous_visits_and_notice_claims_issue_once(self):
        for uid in (OWNER, OTHER):
            offers.opt_in(self.conn, uid, True, now=NOW)
        visits = self.race(*[lambda db: offers.touch(db, OWNER, 50, now=RETURN)] * 8)
        self.assertTrue(all(result and result["issued"] == RETURN for result in visits))
        self.assertIsNone(offers.claim_notice(self.conn, OWNER, 50, now=RETURN))
        claims = self.race(
            *[lambda db: offers.claim_notice(db, OTHER, 50, now=RETURN)] * 8
        )
        self.assertEqual(sum(r is not None for r in claims), 1)
        self.assertEqual(offers.due(self.conn, now=RETURN), [])
        self.assertEqual(tuple(offers.summary(self.conn)), (2, 1, 0))

    def test_visit_and_reminder_race_never_restarts_a_claimed_window(self):
        offers.opt_in(self.conn, OWNER, True, now=NOW)
        actions = [
            lambda db: offers.touch(db, OWNER, 50, now=RETURN),
            lambda db: offers.claim_notice(db, OWNER, 50, now=RETURN),
        ]
        results = self.race(*(actions * 4))
        notices = [notice for notice in results[1::2] if notice]
        self.assertLessEqual(len(notices), 1)
        expected = offers.current(self.conn, OWNER, 50, now=RETURN)
        self.assertEqual(expected["expires"], END)
        self.assertTrue(all(result == expected for result in results[::2] + notices))
        self.assertEqual(tuple(offers.summary(self.conn)), (1, len(notices), 0))

    def test_stars_reservation_and_balance_have_exactly_one_winner(self):
        invoice = offers.payload(OWNER, self.issue())

        def debit(db):
            with db:
                db.execute("BEGIN IMMEDIATE")
                return offers.use_balance(db, OWNER, 40, now=RETURN)

        def checkout(label):
            return lambda db: offers.reserve(
                db, OWNER, 50, invoice, 40, label, now=RETURN
            )

        outcomes = self.race(
            debit, checkout("a"), debit, checkout("b"), debit, checkout("c")
        )
        self.assertEqual(sum(outcomes), 1)
        state = self.state()
        self.assertEqual(bool(state["redeemed"]), any(outcomes[::2]))
        self.assertEqual(bool(state["reserved"]), any(outcomes[1::2]))

    def test_failed_migration_does_not_break_menu_or_log_personal_data(self):
        with self.conn:
            self.conn.execute("DROP TABLE daruv_return_offer")
            self.conn.execute(
                "CREATE TABLE daruv_return_offer(user_id INTEGER PRIMARY KEY)"
            )
        with self.assertLogs("daruv_retention", level="WARNING") as logs:
            self.assertIsNone(offers.visit(self.conn, OWNER, 50, now=NOW, create=True))
        self.assertIn("OperationalError", logs.output[0])
        self.assertNotIn(str(OWNER), logs.output[0])
        self.assertFalse(self.conn.in_transaction)

    def test_paid_receipt_remains_recognized_after_different_priced_checkout(self):
        early = offers.payload(OWNER, self.issue())
        self.assertTrue(
            offers.reserve(self.conn, OWNER, 50, early, 40, "initial", now=RETURN)
        )
        late = offers.payload(
            OWNER, offers.current(self.conn, OWNER, 60, now=RETURN + 900)
        )
        self.assertTrue(
            offers.reserve(self.conn, OWNER, 60, late, 48, "retry", now=RETURN + 900)
        )
        self.assertNotEqual(early, late)
        with self.assertRaises(ValueError), self.conn:
            offers.receipt(self.conn, OWNER, early, 48, now=RETURN + 901)
        # Each successful payment is deduplicated by charge ID upstream. This
        # table tracks people redeeming an offer, not the number of transfers.
        with self.conn:
            offers.receipt(self.conn, OWNER, late, 48, now=RETURN + 902)
        with closing(sqlite3.connect(self.path)) as db, db:
            offers.setup(db)
            offers.receipt(db, OWNER, early, 40, now=END + DAY)
        self.assertEqual(self.state()["redeemed"], RETURN + 902)
        self.assertEqual(tuple(offers.summary(self.conn)), (1, 0, 1))

    def test_late_paid_receipt_after_balance_success_never_reopens_checkout(self):
        invoice = offers.payload(OWNER, self.issue())
        self.assertTrue(
            offers.reserve(self.conn, OWNER, 50, invoice, 40, "approved", now=RETURN)
        )
        with self.conn:
            self.assertTrue(offers.use_balance(self.conn, OWNER, 48, now=RETURN + 901))
        with self.conn:
            offers.receipt(self.conn, OWNER, invoice, 40, now=END + DAY)
        self.assertEqual(self.state()["redeemed"], RETURN + 901)
        self.assertEqual(tuple(offers.summary(self.conn)), (1, 0, 1))
        self.assertEqual(offers.quote(self.conn, OWNER, "30d", 50, now=END + DAY), 50)
