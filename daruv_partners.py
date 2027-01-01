"""Daruv partner programme. Monetary amounts are integer kopecks, two new views per kopeck."""
import os
import re
import time
from urllib.parse import parse_qs, urlsplit

MINIMUM = 5000  # kopecks
WEEKLY_VIEWS = 40_000
DAILY_LIMIT = 15
DAY = 86_400
WEEK = 7 * DAY
WEEK_OFFSET = 3 * DAY + 3 * 3600  # Thursday UTC epoch → Monday, 00:00 Moscow
PAGE_SIZE = 100


def init(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS promo_clips(
        id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, url TEXT NOT NULL, clip TEXT NOT NULL UNIQUE,
        banner INTEGER NOT NULL CHECK(banner BETWEEN 1 AND 5), submitted INTEGER NOT NULL,
        views INTEGER NOT NULL DEFAULT 0 CHECK(views>=0), state TEXT NOT NULL DEFAULT 'pending',
        reason TEXT NOT NULL DEFAULT '', revision INTEGER NOT NULL DEFAULT 0, handle TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS promo_by_user ON promo_clips(owner,id);
    CREATE TABLE IF NOT EXISTS promo_cash(
        id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, amount INTEGER NOT NULL CHECK(amount>=5000),
        requested INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'pending', reason TEXT NOT NULL DEFAULT '',
        handle TEXT NOT NULL DEFAULT '', resolved INTEGER
    );
    CREATE UNIQUE INDEX IF NOT EXISTS promo_open ON promo_cash(owner) WHERE state='pending';
    CREATE INDEX IF NOT EXISTS promo_cash_user ON promo_cash(owner,id);
    CREATE TABLE IF NOT EXISTS promo_audit(
        id INTEGER PRIMARY KEY, actor INTEGER NOT NULL, event TEXT NOT NULL, item INTEGER NOT NULL,
        amount INTEGER NOT NULL, stamp INTEGER NOT NULL, note TEXT NOT NULL
    );
    """)

    with conn:
        conn.execute("BEGIN IMMEDIATE")
        old=conn.execute("SELECT sql FROM sqlite_master WHERE name='promo_cash'").fetchone()[0]
        if 'amount>=8000' in ''.join(old.lower().split()):
            conn.execute(old.replace('promo_cash','promo_cash_v2',1).replace('8000','5000'))
            conn.execute("INSERT INTO promo_cash_v2 SELECT * FROM promo_cash")
            conn.execute("DROP TABLE promo_cash")
            conn.execute("ALTER TABLE promo_cash_v2 RENAME TO promo_cash")
            conn.execute("CREATE UNIQUE INDEX promo_open ON promo_cash(owner) WHERE state='pending'")
            conn.execute("CREATE INDEX promo_cash_user ON promo_cash(owner,id)")
        conn.execute("CREATE TABLE IF NOT EXISTS promo_authors(owner INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS promo_traffic(visitor INTEGER PRIMARY KEY, owner INTEGER NOT NULL, fresh INTEGER NOT NULL, stamp INTEGER NOT NULL)")
        conn.execute("CREATE INDEX IF NOT EXISTS promo_sources ON promo_traffic(owner)")
        conn.execute("CREATE TABLE IF NOT EXISTS promo_credits(clip INTEGER PRIMARY KEY, legacy INTEGER NOT NULL, counted INTEGER NOT NULL)")
        conn.execute("INSERT OR IGNORE INTO promo_credits SELECT id,views,0 FROM promo_clips")
        conn.execute("CREATE TABLE IF NOT EXISTS promo_weeks(week INTEGER PRIMARY KEY, used INTEGER NOT NULL CHECK(used BETWEEN 0 AND 40000))")

        conn.execute("CREATE INDEX IF NOT EXISTS promo_daily ON promo_audit(actor,stamp) WHERE event IN ('submit','renew')")
        conn.execute("CREATE INDEX IF NOT EXISTS promo_review ON promo_clips(submitted,id) WHERE state='pending'")
        conn.execute("CREATE INDEX IF NOT EXISTS promo_payments ON promo_cash(id) WHERE state='pending'")


def week_key(now):
    return (int(now) + WEEK_OFFSET) // WEEK


def remaining(c, now):
    row = c.execute("SELECT used FROM promo_weeks WHERE week=?", (week_key(now),)).fetchone()
    return WEEKLY_VIEWS - (row[0] if row else 0)


def _submissions(c, uid, now):
    count, oldest = c.execute(
        "SELECT COUNT(*),MIN(stamp) FROM promo_audit "
        "WHERE actor=? AND event IN ('submit','renew') AND stamp>?", (uid, now - DAY),
    ).fetchone()
    return max(0, DAILY_LIMIT - count), oldest + DAY if count >= DAILY_LIMIT else None


def link(c, uid):
    # Only the first visit needs a write. A polling dashboard must not
    # contend with receipt processing or wait behind another author's review.
    row = c.execute("SELECT code FROM promo_authors WHERE owner=?", (uid,)).fetchone()
    if row is None:
        c.execute("INSERT OR IGNORE INTO promo_authors VALUES(?,lower(hex(randomblob(8))))", (uid,))
        row = c.execute("SELECT code FROM promo_authors WHERE owner=?", (uid,)).fetchone()
    username = os.getenv("BOT_USERNAME", "daruv_bot").strip().lstrip("@")
    if not re.fullmatch(r"[a-zA-Z0-9_]{1,32}", username):
        username = "daruv_bot"
    return f"https://t.me/{username}?start=da_" + row[0]


def track(c, uid, arg, first):
    if re.fullmatch('da_[a-f0-9]{16}', arg):
        with c:
            c.execute(
                """INSERT OR IGNORE INTO promo_traffic
                   SELECT ?,owner,?,? FROM promo_authors WHERE code=? AND owner<>?""",
                (uid, int(first), int(time.time()), arg[3:], uid),
            )


def stats(c, owner):
    # Apply the owner filter inside each aggregate. Normal authors should
    # never need a full scan of all creators' traffic and payments.
    args = {} if owner is None else {"owner": owner}
    where = "" if owner is None else " WHERE owner=:owner"
    traffic = "" if owner is None else " WHERE t.owner=:owner"
    clips = "" if owner is None else " WHERE v.owner=:owner"
    return [dict(r) for r in c.execute(f"""
        WITH sales AS (
            SELECT t.owner, count(DISTINCT t.visitor) AS starts,
            count(DISTINCT CASE WHEN t.fresh THEN t.visitor END) AS fresh,
            count(p.user_id) AS purchases, coalesce(sum(p.amount),0) AS stars,
            count(DISTINCT p.user_id) AS buyers
            FROM promo_traffic t LEFT JOIN star_payments p ON t.fresh=1 AND p.user_id=t.visitor
            AND p.processed_at>=t.stamp AND p.currency='XTR' AND (
                substr(p.invoice_payload,1,11)='daruv_plus:' OR substr(p.invoice_payload,1,13)='daruv_return:'
            )
            {traffic} GROUP BY t.owner
        ), videos AS (
            SELECT v.owner,count(*) AS clips,sum(v.views) AS views,
            sum(k.legacy*2+k.counted) AS units FROM promo_clips v JOIN promo_credits k ON k.clip=v.id
            {clips} GROUP BY v.owner
        ), cash AS (
            SELECT owner,sum(CASE WHEN state='paid' THEN amount ELSE 0 END) AS paid,
            sum(CASE WHEN state='pending' THEN amount ELSE 0 END) AS held FROM promo_cash
            {where} GROUP BY owner
        )
        SELECT a.owner, u.username, coalesce(s.starts,0) AS starts, coalesce(s.fresh,0) AS fresh,
            coalesce(s.purchases,0) AS purchases, coalesce(s.stars,0) AS stars,
            coalesce(s.buyers,0) AS buyers, coalesce(v.clips,0) AS clips, coalesce(v.views,0) AS views,
            coalesce(v.units/2,0) AS earned, coalesce(c.paid,0) AS paid, coalesce(c.held,0) AS held
        FROM (SELECT owner FROM promo_authors {where} UNION SELECT owner FROM promo_clips {where}) a
        LEFT JOIN users u ON u.user_id=a.owner LEFT JOIN sales s ON s.owner=a.owner
        LEFT JOIN videos v ON v.owner=a.owner LEFT JOIN cash c ON c.owner=a.owner
        ORDER BY earned DESC,a.owner""", args)]


def video(raw):
    if not isinstance(raw,str) or len(raw)>600 or not raw.strip().isascii():
        raise ValueError("url")
    try:
        p=urlsplit(raw.strip())
        host=p.netloc.lower().removeprefix('www.')
        path=p.path.rstrip('/')
        if p.scheme!='https' or '\\' in raw or any(ord(c)<32 for c in raw):
            raise ValueError
        if host in ('youtube.com','m.youtube.com','youtu.be'):
            v=(parse_qs(p.query).get('v',[''])[0] if path=='/watch' and host!='youtu.be'
               else path[1:] if host=='youtu.be' else path.removeprefix('/shorts/') if path.startswith('/shorts/') else '')
            if re.fullmatch('[A-Za-z0-9_-]{11}',v):
                return 'yt:'+v,'https://youtu.be/'+v
        for domain,pattern,key in [
            ('tiktok.com',r'/@[A-Za-z0-9._]{1,48}/video/([0-9]{10,24})','tt'),
            ('vk.com',r'/(?:clip|video)(-?[0-9]{1,14}_[0-9]{1,18})','vk'),
            ('vkvideo.ru',r'/(?:clip|video)(-?[0-9]{1,14}_[0-9]{1,18})','vk'),
            ('instagram.com',r'/(?:reel|p)/([A-Za-z0-9_-]{5,32})','ig'),
            ('rutube.ru',r'/(?:video|shorts)/([a-fA-F0-9]{32})','rt'),
            ('t.me',r'/([a-zA-Z0-9_]{4,32}/[1-9][0-9]{0,15})','tg')]:
            m=re.fullmatch(pattern,path)
            if domain==host and m:
                code=m[1].lower() if key in ('tg','rt') else m[1]
                return key+':'+code, 'https://'+host+path
    except ValueError:
        pass
    raise ValueError('url')

def account(c, uid, *, now=None):
    # Old credits were one kopeck per view. Keep those untouched and sum
    # today's half-kopeck units across all clips before rounding once.
    views, units, eligible = c.execute(
        """SELECT coalesce(sum(v.views),0),coalesce(sum(k.legacy*2+k.counted),0),
                  coalesce(sum(k.legacy+k.counted),0)
           FROM promo_clips v JOIN promo_credits k ON k.clip=v.id WHERE v.owner=?""", (uid,),
    ).fetchone()
    total = units // 2
    paid, held, revision = c.execute(
        """SELECT coalesce(sum(CASE WHEN state='paid' THEN amount ELSE 0 END),0),
                  coalesce(sum(CASE WHEN state='pending' THEN amount ELSE 0 END),0),
                  coalesce(max(id),0) FROM promo_cash WHERE owner=?""", (uid,),
    ).fetchone()
    return dict(
        views=views, eligible=eligible, odd=units % 2, remaining=remaining(c, time.time() if now is None else now),
        total=total, paid=paid, held=held, available=total-held-paid, minimum=MINIMUM, cash_revision=revision,
    )


def dashboard(c, uid, admin, *, clips_before=None, cash_before=None):
    def records(sql, *args):
        return [dict(row) for row in c.execute(sql, args)]

    def page(query, before):
        if before is not None and (type(before) is not int or not 0 < before < 2**53):
            raise ValueError("page")
        more = " AND v.id<?" if before is not None else ""
        args = (uid, before) if before is not None else (uid,)
        rows = records(query + more + " ORDER BY v.id DESC LIMIT ?", *args, PAGE_SIZE + 1)
        return rows[:PAGE_SIZE], rows[PAGE_SIZE - 1]["id"] if len(rows) > PAGE_SIZE else None

    with c:
        url = link(c, uid)
    with c:
        c.execute("BEGIN")  # one coherent, read-only snapshot
        now = int(time.time())
        result = account(c, uid, now=now)
        slots, next_at = _submissions(c, uid, now)
        result.update(
            url=url, stats=stats(c, uid)[0], server_time=now, submissions_left=slots, next_submission_at=next_at,
            week_end=(week_key(now) + 1) * WEEK - WEEK_OFFSET,
        )
        result["clips"], result["clips_before"] = page(
            "SELECT v.*,k.legacy,k.counted FROM promo_clips v JOIN promo_credits k ON k.clip=v.id "
            "WHERE v.owner=?", clips_before,
        )
        result["cash"], result["cash_before"] = page(
            "SELECT v.* FROM promo_cash v WHERE v.owner=?", cash_before,
        )
        if uid == admin:
            result["authors"] = stats(c, None)
            result["queue"] = records(
                "SELECT v.*,k.legacy,k.counted,a.code FROM promo_clips v "
                "JOIN promo_credits k ON k.clip=v.id LEFT JOIN promo_authors a ON a.owner=v.owner "
                "WHERE state='pending' ORDER BY submitted,id LIMIT 50"
            )
            result["requests"] = records("SELECT * FROM promo_cash WHERE state='pending' ORDER BY id LIMIT 50")
    return result


def _matches(value, expected):
    """JSON booleans and floats must not masquerade as integer revisions/amounts."""
    return type(value) is int and value == expected


def act(c,user,admin,b):
    uid=int(user['id'])
    handle=user.get('username') or ''
    if not isinstance(handle, str) or not re.fullmatch(r'[A-Za-z0-9_]{1,40}', handle):
        handle=''
    op=b.get('op')
    item=b.get('id')
    amount=0
    note=''
    def fail(code='stale'):
        raise ValueError(code)
    with c:
        c.execute('BEGIN IMMEDIATE')
        now=int(time.time())
        if op in ('submit','renew') and not remaining(c,now):
            fail('budget')
        if op=='submit':
            if not _matches(b.get('terms'), 2):
                fail('terms')
            link(c,uid)
            if b.get('rules') is not True:
                fail('rules')
            tag=b.get('banner')
            if type(tag)!=int or not 1<=tag<=5:
                fail('banner')
            clip,url=video(b.get('url'))
            old=c.execute("SELECT * FROM promo_clips WHERE clip=?",(clip,)).fetchone()
            if old and (old['owner']!=uid or old['state']!='rejected' or old['views']):
                fail('duplicate')
            if not _submissions(c, uid, now)[0]:
                fail('limit')
            if old:
                item=old['id']
                c.execute("UPDATE promo_clips SET state='pending',reason='',banner=?,submitted=?,url=?,revision=revision+1,handle=? WHERE id=?",(tag,now,url,handle,item))
            else:
                item=c.execute("INSERT INTO promo_clips(owner,url,clip,banner,submitted,handle) VALUES(?,?,?,?,?,?)",(uid,url,clip,tag,now,handle)).lastrowid
            c.execute('INSERT OR IGNORE INTO promo_credits VALUES(?,0,0)',(item,))
            dest=admin
            msg=f'Новый ролик №{item}. Проверь видео и статистику в /partner.'
        elif op=='withdraw':
            acc = account(c, uid, now=now)
            amount = acc['available']
            if (acc['held'] or amount < MINIMUM or not _matches(b.get('amount'), amount)
                    or not _matches(b.get('version'), acc['total'])):
                fail('balance')
            # Returning a request restores its exact old amount. Replaying
            # that stale form must not put the funds on hold a second time.
            if not _matches(b.get('cash_revision', 0), acc['cash_revision']):
                fail('stale')
            item=c.execute('INSERT INTO promo_cash(owner,amount,requested,handle) VALUES(?,?,?,?)',(uid,amount,now,handle)).lastrowid
            dest=admin
            msg=f'Вывод №{item} на {amount//100},{amount%100:02d} ₽. Открой /partner для проверки.'
        elif op in ('renew','verify','decline','paid','return'):
            if op!='renew' and uid!=admin:
                fail('forbidden')
            if type(item)!=int or not 0<item<2**62:
                fail()
            payout=op in ('paid','return')
            row=c.execute('SELECT * FROM '+('promo_cash' if payout else 'promo_clips')+' WHERE id=?',(item,)).fetchone()
            if (not row or (op == 'renew' and row['owner'] != uid)
                    or (not payout and not _matches(b.get('revision'), row['revision']))):
                fail()
            dest=row['owner']
            if op in ('decline','return'):
                note=b.get('note')
                if not isinstance(note,str) or not 3<=len(note.strip())<=200 or not note.isprintable():
                    fail('note')
                note=note.strip()
            if op=='renew':
                if row['state'] not in ('verified','unchanged') or now-row['submitted'] < DAY:
                    fail('wait')
                if not _submissions(c, uid, now)[0]:
                    fail('limit')
                c.execute("UPDATE promo_clips SET state='pending',submitted=?,reason='',revision=revision+1 WHERE id=?",(now,item))
                dest=admin
                msg=f'Запрошена повторная проверка ролика №{item}. Открой /partner.'
            elif row['state']!='pending':
                fail()
            elif payout:
                amount=row['amount']
                if not _matches(b.get('amount'), amount) or (op=='paid' and b.get('confirmed') is not True):
                    fail()
                state='paid' if op=='paid' else 'returned'
                c.execute("UPDATE promo_cash SET state=?,reason=?,resolved=? WHERE id=?",(state,note,now,item))
                msg=f'Заявка №{item}. '+('Выплата отмечена как отправленная.' if op=='paid' else 'Сумма возвращена на баланс. Причина в /partner.')
            else:
                prev=row['views']
                count=b.get('views') if op=='verify' else prev
                if type(count)!=int or not prev<=count<=10**11 or (op=='verify' and count==0):
                    fail('views')
                before=account(c, dest, now=now)
                delta=count-prev
                credited=min(delta,before['remaining'])
                if delta and not credited:
                    fail('budget')
                if credited:
                    c.execute("INSERT INTO promo_weeks VALUES(?,?) ON CONFLICT(week) DO UPDATE SET used=used+excluded.used",(week_key(now),credited))
                    if c.execute("UPDATE promo_credits SET counted=counted+? WHERE clip=?", (credited, item)).rowcount != 1:
                        fail()
                    amount=(before['odd']+credited)//2
                if credited<delta:
                    note=f'Лимит недели. Учтено {credited} из {delta} новых просмотров. Остальные не оплачиваются.'
                state='verified' if op=='verify' else ('unchanged' if prev else 'rejected')
                c.execute("UPDATE promo_clips SET state=?,views=?,reason=?,revision=revision+1 WHERE id=?",(state,count,note,item))
                msg=f'Ролик №{item}. '+(f'Подтверждено просмотров — {count}. Начислено {amount//100},{amount%100:02d} ₽.' if op=='verify' else 'Проверка отклонена. Причина в /partner.')
                if op=='verify' and note:
                    msg+=' '+note
        else:
            fail('action')
        c.execute('INSERT INTO promo_audit(actor,event,item,amount,stamp,note) VALUES(?,?,?,?,?,?)',(uid,op,item,amount,now,note))
    return dest,msg
