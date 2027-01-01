"""One-time onboarding state shared by the Mini App and Telegram."""
TRIAL_DAYS = 7
TRIAL_SECONDS = TRIAL_DAYS * 86400


def access_key(user_id: int) -> str:
    return f"onboarding:access:{user_id}"


def migrate_access(conn) -> None:
    """Import old grants once. A later revocation must survive a restart."""
    prefix = "awards:n_1604:access:"
    start, pattern = len(prefix) + 1, prefix + "[0-9]*"
    marker = "migration:onboarding-access:v1"
    with conn:
        claimed = conn.execute(
            "INSERT OR IGNORE INTO settings(key,value) SELECT ?, '1' "
            "WHERE EXISTS(SELECT 1 FROM settings WHERE key GLOB ? AND substr(key, ?) NOT GLOB '*[^0-9]*')",
            (marker, pattern, start),
        ).rowcount
        if claimed:
            conn.execute(
                "INSERT OR IGNORE INTO settings(key, value) "
                "SELECT 'onboarding:access:' || substr(key, ?), value FROM settings "
                "WHERE key GLOB ? AND substr(key, ?) NOT GLOB '*[^0-9]*'",
                (start, pattern, start),
            )
