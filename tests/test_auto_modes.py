"""Offline tests for persistent inactivity and unanswered-message modes."""
import sqlite3
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import daruv_ai as a

class AutoModesTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE afk_status(owner_id INTEGER PRIMARY KEY, reason TEXT, since_ts INTEGER)")
        a.init_schema(self.db)

    def test_persistent_configuration_and_distinct_timers(self):
        a.save_auto_settings(self.db,1,dict(section="home",manual=False,inactive=True,delayed=True,text="Позже"))
        cfg=a.auto_mode(self.db,1)
        self.assertEqual(cfg["text"],"Позже")
        self.assertFalse(a.auto_is_inactive(self.db,1,cfg,cfg["since_ts"]+599))
        self.assertTrue(a.auto_is_inactive(self.db,1,cfg,cfg["since_ts"]+600))
        a.auto_owner_activity(self.db,1,2,cfg["since_ts"]+601)
        self.assertFalse(a.auto_is_inactive(self.db,1,cfg,cfg["since_ts"]+602))

    def test_delay_first_message_and_cancel_on_reply(self):
        a.auto_queue(self.db,1,2,"bc",1000)
        a.auto_queue(self.db,1,2,"bc",1100)
        self.assertEqual(a.auto_due(self.db,1299),[])
        self.assertEqual(a.auto_due(self.db,1300),[(1,2,"bc",1300)])
        a.auto_owner_activity(self.db,1,2,1300)
        self.assertEqual(a.auto_due(self.db,1301),[])

    def test_one_reply_until_owner_responds(self):
        a.auto_queue(self.db,1,2,"bc",1000)
        self.assertTrue(a.auto_claim(self.db,1,2,1300))
        self.assertFalse(a.auto_claim(self.db,1,2,1300))
        a.auto_queue(self.db,1,2,"bc",1400)
        self.assertEqual(a.auto_due(self.db,2000),[])
        a.auto_owner_activity(self.db,1,2,2000)
        self.assertTrue(a.auto_queue(self.db,1,2,"bc",2100,immediate=True))
        self.assertFalse(a.auto_queue(self.db,1,2,"bc",2101,immediate=True))

    def test_retry_after_rejection_preserves_owner_cancellation_and_expiry(self):
        a.auto_queue(self.db, 1, 2, "bc", 1000)
        self.assertTrue(a.auto_claim(self.db, 1, 2, 1300))
        a.auto_retry(self.db, 1, 2, 1300, 1320)
        self.assertEqual(a.auto_due(self.db, 1319), [])
        self.assertEqual(a.auto_due(self.db, 1320), [(1, 2, "bc", 1300)])
        a.auto_owner_activity(self.db, 1, 2, 1320)
        self.assertFalse(a.auto_claim(self.db, 1, 2, 1300))

    def test_disable_cancels_pending(self):
        a.save_auto_settings(self.db,1,dict(section="home",delayed=True,text="Later"))
        a.auto_queue(self.db,1,2,"bc",1000)
        a.save_auto_settings(self.db,1,dict(section="home",delayed=False,text="Later"))
        self.assertEqual(a.auto_due(self.db,1300),[])

    def test_minimal_home_switches_to_five_minute_text_and_blank_disables(self):
        a.save_auto_settings(self.db,1,dict(section="home",manual=True,inactive=True,delayed=True,text="Old",delay_minutes=10))
        a.save_auto_settings(self.db,1,dict(section="home",manual=False,inactive=False,delayed=True,text="Привет",delay_minutes=5))
        cfg=a.auto_mode(self.db,1)
        self.assertEqual(cfg["text"],"Привет")
        self.assertFalse(cfg["inactive"])
        self.assertTrue(cfg["delayed"])
        self.assertEqual(cfg["delay_minutes"],5)
        self.assertIsNone(self.db.execute("SELECT reason FROM afk_status WHERE owner_id=1").fetchone())
        a.auto_queue(self.db,1,2,"bc",1000)
        self.assertEqual(a.auto_due(self.db,1299),[])
        self.assertEqual(a.auto_due(self.db,1300),[(1,2,"bc",1300)])
        a.save_auto_settings(self.db,1,dict(section="home",manual=False,inactive=False,delayed=False,text="",delay_minutes=5))
        self.assertFalse(a.auto_mode(self.db,1)["delayed"])
        self.assertEqual(a.auto_due(self.db,1300),[])

    def test_configurable_delay_is_persisted_and_used(self):
        a.save_auto_settings(self.db,1,dict(section="home",delayed=True,text="Later",delay_minutes=10))
        self.assertEqual(a.auto_mode(self.db,1)["delay_minutes"],10)
        a.auto_queue(self.db,1,2,"bc",1000)
        self.assertEqual(a.auto_due(self.db,1599),[])
        self.assertEqual(a.auto_due(self.db,1600),[(1,2,"bc",1600)])
        a.save_auto_settings(self.db,1,dict(section="home",delayed=True,text="Later",delay_minutes=1))
        self.assertEqual(a.auto_due(self.db,1600),[])
        a.auto_queue(self.db,1,3,"bc",2000)
        self.assertEqual(a.auto_due(self.db,2060),[(1,3,"bc",2060)])
        a.save_auto_settings(self.db,1,dict(section="home",delayed=True,text="Updated"))
        self.assertEqual(a.auto_mode(self.db,1)["delay_minutes"],1)
        with self.assertRaises(ValueError):
            a.save_auto_settings(self.db,1,dict(section="home",delayed=True,text="Invalid",delay_minutes=0))
        self.assertEqual(a.auto_mode(self.db,1)["delay_minutes"],1)

if __name__=="__main__":
    unittest.main()
