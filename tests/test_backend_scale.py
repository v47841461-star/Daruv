"""Optional offline load check. Run with python tests/test_backend_scale.py.

Generates one thousand accounts, with thirty peers and three hundred stored
messages each. Exercises 250 eligible returns, 250 active profiles and
500 chat reads from 16 local clients, including the SQLite pricing writes.
Does not measure Telegram, downloads, real user activity or Internet latency.
"""

import statistics
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from test_backend_http import BackendHTTPTest, access_key, load_test_server

    count = 1000
    clients = 16
    accounts = range(3000, 3000 + count)
    with tempfile.TemporaryDirectory() as temp:
        app = load_test_server(Path(temp))
        now = int(time.time())
        with closing(app.db_connect()) as db:
            with db:
                db.executemany(
                    "INSERT INTO users(user_id,username,plus_until,is_connected,business_connection_id,created_at) "
                    "VALUES(?,'fixture',-1,1,'test',?)",
                    ((uid, now) for uid in accounts),
                )
                db.executemany(
                    "INSERT INTO settings VALUES (?,'1')", ((access_key(uid),) for uid in accounts)
                )
                db.executemany(
                    "INSERT INTO chat_peers VALUES(?,?,'test','Test',?)",
                    ((uid, peer, now) for uid in accounts for peer in range(1, 31)),
                )
                db.executemany(
                    "INSERT INTO chat_log VALUES(?,?,?,0,'text','пример',NULL,?,?,0)",
                    (
                        (uid, peer, m, now + m, int(m == 1))
                        for uid in accounts
                        for peer in range(1, 31)
                        for m in range(1, 11)
                    ),
                )
                db.execute("CREATE INDEX idx_chat_log_chat ON chat_log(owner_id,chat_id,ts DESC)")
                # Only the users requesting profiles have a recorded activity clock.
                # All other clients have lifetime access to the chat history.
                db.execute("UPDATE users SET plus_until=0 WHERE user_id>=3000 AND user_id%4 IN (0,3)")
                db.executemany(
                    "INSERT INTO daruv_return_offer(user_id,last_seen) VALUES(?,?)",
                    ((uid, now - (4*86400 if uid % 4 == 0 else 3600))
                     for uid in accounts if uid % 4 in (0, 3)),
                )

                # Exercise signed first-day Mini App opens and older returning accounts together.
                db.executemany(
                    "INSERT INTO daruv_acquisition(user_id,source,started_at) VALUES(?,'chat',?)",
                    ((uid, now - (4*86400 if uid % 4 == 0 else 3600))
                     for uid in accounts if uid % 4 in (0, 3)),
                )

            def fetch(uid):
                then = time.perf_counter()
                route = ("/api/me", "/api/chats", "/api/chat?id=2", "/api/me")[uid % 4]
                code, _, data = BackendHTTPTest.request(route, uid=uid)
                if code != 200:
                    raise RuntimeError(f"HTTP {code} on {route}")
                if route == "/api/me":
                    returning = uid % 4 == 0
                    correct = (
                        data["id"] == uid and data["chats"] == 30
                        and bool(data["return_offer"]) == returning
                        and data["prices"]["30d"] == (40 if returning else 50)
                    )
                elif route == "/api/chats":
                    correct = len(data["chats"]) == 30 and all(chat["del"] == 1 for chat in data["chats"])
                else:
                    correct = len(data["messages"]) == 10
                if not correct:
                    raise RuntimeError(f"Unexpected API result on {route}")
                return (time.perf_counter() - then) * 1000

            with patch.object(app, "urlopen", side_effect=AssertionError("Network disabled")) as remote:
                server = app.start_background_server("127.0.0.1", 0)
                try:
                    BackendHTTPTest.server = server
                    start = time.perf_counter()
                    with ThreadPoolExecutor(max_workers=clients) as pool:
                        durations = sorted(pool.map(fetch, accounts))
                    elapsed = time.perf_counter() - start
                finally:
                    server.shutdown()
                    server.server_close()
                remote.assert_not_called()
            counters = db.execute(
                "SELECT COUNT(*),COUNT(CASE WHEN issued>0 THEN 1 END),SUM(noticed),SUM(redeemed) "
                "FROM daruv_return_offer WHERE user_id>=3000"
            ).fetchone()
            if tuple(counters) != (500, 250, 0, 0):
                raise AssertionError("Unexpected return eligibility or notification")
            visits = db.execute(
                "SELECT SUM(mini), SUM(mini * (user_id % 4 = 3)), SUM(configured), SUM(real) "
                "FROM daruv_acquisition WHERE user_id>=3000"
            ).fetchone()
            if tuple(visits) != (250, 250, 0, 0):
                raise AssertionError("Unexpected Mini App, settings or actual usage counters")
        print("250 first-day opens, 250 personal prices, 250 ordinary prices, 0 notices, 0 purchases")
        print(f"Passed {count} HTTP requests, {clients} concurrent clients, 300,000 stored messages")
        print(
            f"{elapsed:.2f}s total, {count / elapsed:.1f} requests/s, "
            f"median {statistics.median(durations):.1f}ms, p95 {durations[int(count * 0.95) - 1]:.1f}ms"
        )


if __name__ == "__main__":
    main()
