"""Access to Daruv during the Open Awards campaign."""

VOTE_URL = "https://t.me/TheOpenAwardsBot/app?startapp=n_1604"


def access_key(user_id: int) -> str:
    return f"awards:n_1604:access:{user_id}"


def click_key(user_id: int) -> str:
    return f"awards:n_1604:opened:{user_id}"


def record_click(conn, user_id: int, now: float) -> None:
    with conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO NOTHING",
            (click_key(user_id), str(now)),
        )


def click_delay_elapsed(opened_at: str | None, now: float) -> bool:
    return opened_at is not None and now - float(opened_at) >= 3
