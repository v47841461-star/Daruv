"""
Daruv — Telegram Mini App сервер на стандартной библиотеке Python.

Вкладки: Команды · Чаты · Профиль (стиль логотипа Daruv), оплата Stars и админ-панель.
API использует общее хранилище daruv_storage.py и проверяет подпись Telegram initData.
Нужен BOT_TOKEN в переменных окружения (тот же, что у бота). Порт: PORT (по умолчанию 3000).
"""

import base64
import hashlib
import hmac
import html
import json
import logging
import math
import os
import re
import secrets
import signal
import socket
import sqlite3
import daruv_ai
import daruv_preferences as prefs
from daruv_rules import RULES_VERSION, RULES_TEXT, acceptance_key
import shutil
import daruv_downloads
import sys
import threading
import time
from contextlib import closing
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse
from urllib.request import Request, urlopen

from daruv_storage import (
    commit_music_upload,
    connect_database,
    create_backup,
    delete_music_upload,
    is_backup_filename,
    list_backups,
    music_metadata,
    prepare_storage,
    resolve_storage_paths,
    storage_lock,
    storage_status,
)

HOST: str = os.getenv("HOST", "0.0.0.0")
PORT: int = int(os.getenv("PORT", "3000"))
BOT_TOKEN: str = os.getenv("BOT_TOKEN", "").strip()
BOT_USERNAME: str = os.getenv("BOT_USERNAME", "daruv_bot").strip().lstrip("@")
MINIAPP_URL: str = os.getenv("MINIAPP_URL", os.getenv("PUBLIC_BASE_URL", "")).strip()
STORAGE = resolve_storage_paths(project_dir=Path(__file__).resolve().parent)
DB_PATH: str = str(STORAGE.db_path)
BACKUP_DIR: str = str(STORAGE.backup_dir)
ADMIN_ID: int = 8716189150

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | daruv_miniapp | %(message)s")
logger = logging.getLogger("daruv_miniapp")
prepare_storage(STORAGE, allow_create=False)


MINI_APP_HTML: str = r"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="theme-color" content="#111418"><title>Daruv</title><script src="https://telegram.org/js/telegram-web-app.js"></script><style>

:root{--pink:#ff2478;--pink2:#ff6fa8;--t:#fff;--t2:rgba(235,235,245,.64);--t3:rgba(235,235,245,.38);--st:env(safe-area-inset-top,0px);--sb:env(safe-area-inset-bottom,0px);--f:-apple-system,BlinkMacSystemFont,"SF Pro Display","SF Pro Text","Segoe UI",Roboto,sans-serif;--m:ui-monospace,"SF Mono",Menlo,Consolas,monospace}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;background:#0a0e12;color:var(--t);font-family:var(--f);-webkit-font-smoothing:antialiased;overflow-x:hidden;touch-action:manipulation}
button,input{font-family:inherit;touch-action:manipulation;cursor:pointer;color:inherit}
input{cursor:text}
.aurora{position:fixed;inset:0;z-index:0;overflow:hidden;pointer-events:none;background:radial-gradient(120% 70% at 50% 0%,#1d2a33 0%,#10171d 45%,#080b0e 100%)}
.aurora i{position:absolute;border-radius:50%}
.aurora i:nth-child(1){width:520px;height:520px;background:radial-gradient(circle,rgba(255,36,120,.26),rgba(255,36,120,0) 68%);left:calc(50% - 260px);top:-240px}
.aurora i:nth-child(2){width:560px;height:560px;background:radial-gradient(circle,rgba(53,80,95,.42),rgba(53,80,95,0) 68%);right:-280px;bottom:-240px}
/* глянцевое тёмное стекло, как сфера на логотипе */
.glass{background:linear-gradient(165deg,rgba(60,80,92,.78),rgba(28,40,48,.9) 40%,rgba(14,20,25,.95));border:1px solid rgba(190,212,225,.17);box-shadow:inset 0 1.5px 0 rgba(255,255,255,.2),0 6px 14px rgba(0,0,0,.3)}
.shell{position:relative;z-index:1;max-width:560px;margin:0 auto;padding:calc(16px + var(--st)) 16px calc(110px + var(--sb))}
.hidden{display:none!important}
h1{margin:0;font-size:32px;font-weight:800;letter-spacing:-.03em}
.sub{margin:4px 0 16px;font-size:14px;color:var(--t2)}
.search{position:relative;margin-bottom:12px}
.search input{width:100%;height:46px;border-radius:23px;border:1px solid rgba(255,255,255,.14);background:rgba(255,255,255,.09);padding:0 16px 0 42px;font-size:16px;outline:none}
.search input::placeholder{color:var(--t3)}
.search svg{position:absolute;z-index:1;pointer-events:none;left:15px;top:14px;color:var(--t3)}
.seg{display:grid;grid-template-columns:1fr 1fr;gap:4px;padding:4px;border-radius:22px;margin-bottom:18px}
.seg button{border:0;background:transparent;height:36px;border-radius:18px;font-size:13.5px;font-weight:600;color:var(--t2);transition:.25s}
.seg button.on{background:linear-gradient(180deg,#fff,#d9dde1);color:#12171c;box-shadow:0 4px 14px rgba(0,0,0,.35),inset 0 -2px 4px rgba(0,0,0,.12)}
.seg button.on.pl{background:linear-gradient(135deg,#ff3d8b,#ff7ab3);color:#fff}
.gt{margin:20px 6px 9px;font-size:12px;font-weight:700;letter-spacing:.07em;text-transform:uppercase;color:var(--t2);display:flex;justify-content:space-between}
.gt b{font-weight:600;color:var(--t3)}
.card{border-radius:26px;margin-bottom:9px;overflow:hidden;transition:border-color .25s}
.card.open{border-color:rgba(255,61,139,.5)}
.ch{display:flex;align-items:center;gap:12px;padding:13px 14px}
.ic{width:42px;height:42px;border-radius:15px;flex:none;display:grid;place-items:center;font-size:19px;background:rgba(255,255,255,.1);border:1px solid rgba(255,255,255,.14)}
.ic.pl{background:linear-gradient(135deg,rgba(255,61,139,.5),rgba(255,122,179,.2))}
.ci{flex:1;min-width:0}
.cn{font-family:var(--m);font-weight:700;font-size:15px;display:flex;gap:7px;align-items:center;flex-wrap:wrap}
.cs{font-size:12.5px;color:var(--t2);margin-top:3px;line-height:1.35}
.tag{font-family:var(--f);font-size:10px;font-weight:700;padding:2px 8px;border-radius:99px;background:rgba(255,255,255,.1);color:var(--t2)}
.tag.pl{background:rgba(255,61,139,.25);color:#ffd0e3}
.cp{width:38px;height:38px;border-radius:50%;border:1px solid rgba(255,255,255,.16);background:rgba(255,255,255,.1);display:grid;place-items:center;flex:none;transition:.2s}
.cp:active{transform:scale(.88)}
.cp.ok{background:#30d158;border-color:#30d158}
.cb{padding:0 14px 14px;display:none}
.card.open .cb{display:block}
.chips{display:flex;flex-wrap:wrap;gap:7px;margin-top:10px}
.chip{border:1px solid rgba(255,255,255,.15);background:rgba(255,255,255,.09);border-radius:14px;padding:8px 12px;font-family:var(--m);font-size:12.5px}
.chip:active{background:rgba(255,61,139,.35)}
.al{margin-top:10px;font-size:11.5px;color:var(--t3)}
.row{display:flex;align-items:center;gap:13px;padding:12px 14px;border-radius:26px;margin-bottom:9px;width:100%;text-align:left}
.row:active{transform:scale(.98)}
.av{width:52px;height:52px;border-radius:50%;flex:none;position:relative;overflow:hidden;display:grid;place-items:center;font-weight:700;font-size:21px;box-shadow:inset 0 0 0 1.5px rgba(255,255,255,.3)}
.av img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.rm{flex:1;min-width:0}
.rt{display:flex;justify-content:space-between;gap:8px;align-items:baseline}
.rn{font-weight:700;font-size:16px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rd{font-size:12px;color:var(--t3);flex:none}
.rl{font-size:13.5px;color:var(--t2);margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;display:flex;gap:6px;align-items:center}
.rl.del{color:#ff8a80;font-style:italic}
.bdg{margin-left:auto;flex:none;min-width:20px;height:20px;padding:0 6px;border-radius:10px;background:#ff453a;font-size:11.5px;font-weight:700;display:grid;place-items:center}
.empty{text-align:center;padding:42px 22px;border-radius:30px;margin-top:6px}
.empty .big{font-size:42px}
.empty h3{margin:10px 0 6px;font-size:18px}
.empty p{margin:0;font-size:14px;color:var(--t2);line-height:1.45}
.btn{border:0;height:50px;padding:0 26px;border-radius:25px;background:linear-gradient(135deg,#ff3d8b,#ff7ab3);color:#fff;font-weight:700;font-size:16px;box-shadow:0 10px 28px rgba(255,61,139,.45),inset 0 1.5px 0 rgba(255,255,255,.45);transition:.15s}
.btn:active{transform:scale(.96)}
.btn.w{width:100%}
.btn.ghost{background:rgba(255,255,255,.12);box-shadow:inset 0 1px 0 rgba(255,255,255,.3);color:#fff}
.pf{border-radius:34px;padding:26px 20px 22px;text-align:center}
.pf .av{width:104px;height:104px;font-size:42px;margin:0 auto 14px;box-shadow:0 0 0 3px rgba(255,255,255,.22),0 0 40px rgba(255,61,139,.45)}
.pf h2{margin:0;font-size:24px;letter-spacing:-.02em}
.pf .nk{margin-top:4px;color:var(--t2);font-size:15px}
.sb{margin-top:16px;border-radius:28px;padding:18px}
.sbt{display:flex;justify-content:space-between;align-items:center}
.pill{padding:6px 13px;border-radius:99px;font-size:13px;font-weight:700;background:rgba(255,255,255,.12)}
.pill.on{background:rgba(48,209,88,.25);color:#7dffa3}
.pill.pk{background:rgba(255,61,139,.28);color:#ffd0e3}
.big2{font-size:30px;font-weight:800;margin:14px 0 4px;letter-spacing:-.03em}
.mut{color:var(--t2);font-size:13.5px}
.bar{height:9px;border-radius:5px;background:rgba(255,255,255,.12);margin:14px 0 18px;overflow:hidden}
.bar i{display:block;height:100%;border-radius:5px;background:linear-gradient(90deg,#ff3d8b,#ffb3d1);box-shadow:0 0 14px rgba(255,61,139,.7);transition:width .8s}
.stats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-top:12px}
.stat{border-radius:24px;padding:14px 16px}
.stat b{display:block;font-size:22px;margin-top:3px}
.tabs{position:fixed;z-index:20;left:max(18px,calc(50% - 250px));right:max(18px,calc(50% - 250px));bottom:calc(14px + var(--sb));height:68px;border-radius:34px;padding:6px;display:grid;grid-template-columns:repeat(3,1fr);transition:transform .35s cubic-bezier(.3,1.2,.4,1)}
.tabs.hide{transform:translateY(130px)}
.tabs .ind{position:absolute;top:6px;bottom:6px;left:6px;width:calc((100% - 12px)/3);border-radius:28px;background:linear-gradient(135deg,rgba(255,61,139,.55),rgba(255,122,179,.25));box-shadow:inset 0 1.5px 0 rgba(255,255,255,.45),0 6px 20px rgba(255,61,139,.35);transition:transform .4s cubic-bezier(.3,1.25,.4,1)}
.tabs button{position:relative;border:0;background:transparent;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;font-size:11px;font-weight:600;color:var(--t2);transition:.25s}
.tabs button.on{color:#fff}
.view{position:fixed;inset:0;z-index:30;display:flex;flex-direction:column;background:rgba(8,12,16,.97);transform:translateX(105%);will-change:transform;transition:transform .4s cubic-bezier(.3,1,.3,1)}
.view.on{transform:none}
.vh{display:flex;align-items:center;gap:11px;padding:calc(10px + var(--st)) 12px 10px;margin:0 10px;margin-top:6px;border-radius:30px}
.back{width:40px;height:40px;border-radius:50%;border:1px solid rgba(255,255,255,.18);background:rgba(255,255,255,.12);display:grid;place-items:center;flex:none}
.vh .av{width:42px;height:42px;font-size:17px}
.vh b{display:block;font-size:16px}
.vh span{font-size:12px;color:var(--t2)}
.msgs{flex:1;overflow-y:auto;padding:14px 14px calc(24px + var(--sb));display:flex;flex-direction:column;gap:5px;-webkit-overflow-scrolling:touch}
.day{align-self:center;margin:10px 0 6px;padding:4px 13px;border-radius:99px;font-size:12px;font-weight:600;color:var(--t2);background:rgba(255,255,255,.1)}
.b{max-width:80%;padding:9px 13px 7px;border-radius:22px;font-size:15.5px;line-height:1.38;word-wrap:break-word;overflow-wrap:anywhere;white-space:pre-wrap;position:relative}
.b.in{align-self:flex-start;border-bottom-left-radius:7px;background:rgba(255,255,255,.13);border:1px solid rgba(255,255,255,.14)}
.b.out{align-self:flex-end;border-bottom-right-radius:7px;background:linear-gradient(135deg,rgba(255,61,139,.7),rgba(255,122,179,.45));border:1px solid rgba(255,255,255,.22);box-shadow:inset 0 1px 0 rgba(255,255,255,.35)}
.b.dl{background:rgba(255,69,58,.14);border:1.5px dashed rgba(255,120,110,.65)}
.dh{font-size:11.5px;font-weight:700;color:#ff8a80;margin-bottom:4px;white-space:normal}
.dl .tx{opacity:.82}
.mt{display:block;text-align:right;font-size:11px;color:rgba(255,255,255,.5);margin-top:3px;white-space:normal}
.b img,.b video{display:block;max-width:100%;border-radius:16px;margin:2px 0 6px}
.b audio{width:220px;max-width:100%;margin:2px 0 4px}
.b img.stk{width:150px;background:none}
.fl{display:inline-block;padding:6px 11px;border-radius:14px;background:rgba(255,255,255,.12);font-size:13px;margin-bottom:5px}
.toast{position:fixed;z-index:99;left:50%;bottom:calc(96px + var(--sb));transform:translate(-50%,14px) scale(.96);opacity:0;pointer-events:none;padding:10px 18px;border-radius:99px;font-size:14px;font-weight:600;background:rgba(22,28,36,.96);border:1px solid rgba(255,255,255,.14);box-shadow:0 6px 18px rgba(0,0,0,.35);transition:opacity .2s,transform .2s;white-space:nowrap;max-width:88vw;overflow:hidden;text-overflow:ellipsis}
.toast.on{opacity:1;transform:translate(-50%,0) scale(1)}
.toast.low{bottom:calc(28px + var(--sb))}
/* неоново-розовые кнопки, как буква d */
.btn,.seg button.on.pl,.b.out{background:linear-gradient(180deg,#ff5598,#e8155f 60%,#c70f52);border:1px solid rgba(255,170,205,.55);box-shadow:0 0 22px rgba(255,36,120,.42),inset 0 1.5px 0 rgba(255,255,255,.45)}
.btn.ghost{background:linear-gradient(180deg,rgba(255,255,255,.14),rgba(255,255,255,.05));border:1px solid rgba(190,212,225,.2);box-shadow:inset 0 1px 0 rgba(255,255,255,.25)}
.btn.white{background:linear-gradient(180deg,#fff,#d6dade);color:#12171c;border:0;box-shadow:0 8px 22px rgba(0,0,0,.35),inset 0 -2px 5px rgba(0,0,0,.12)}
.btn.sm{height:42px;font-size:14px;padding:0 12px}
.ic{color:#e9eef2}
.ic.pl{background:radial-gradient(circle at 35% 25%,rgba(255,130,180,.55),rgba(200,15,82,.28));border-color:rgba(255,90,150,.6);box-shadow:0 0 14px rgba(255,36,120,.35)}
.tabs .ind{background:linear-gradient(180deg,rgba(255,60,135,.55),rgba(200,15,82,.3));box-shadow:inset 0 1.5px 0 rgba(255,255,255,.4),0 0 18px rgba(255,36,120,.38)}
.pf .logo{display:block}
.brand{display:flex;align-items:center;gap:12px;margin-bottom:2px}
.brand img{width:48px;height:48px;flex:none;}
.pf .av{box-shadow:0 0 0 3px rgba(255,255,255,.18),0 0 34px rgba(255,36,120,.5)}
.ch,.b{cursor:pointer}
.b,.manual textarea{-webkit-user-select:text;user-select:text}
.view{background:rgba(10,14,18,.93)}
.body{flex:1;overflow-y:auto;padding:14px 16px calc(30px + var(--sb));-webkit-overflow-scrolling:touch;width:100%;max-width:560px;margin:0 auto}
.ov{position:fixed;inset:0;z-index:60;background:rgba(3,5,7,.62);display:flex;align-items:flex-end;justify-content:center}
.sheet{width:100%;max-width:560px;max-height:88vh;overflow-y:auto;border-radius:34px 34px 0 0;padding:18px 16px calc(22px + var(--sb));background:linear-gradient(170deg,#202c35,#0c1014 55%)!important}
.sheet h3{margin:0 0 4px;text-align:center;font-size:20px}
.sheet>.mut{text-align:center;margin-bottom:14px}
.plan{width:100%;display:grid;grid-template-columns:minmax(0,1fr) max-content;align-items:center;column-gap:12px;min-height:72px;margin:0;padding:14px 16px;border-radius:24px;text-align:left}
.plan>span:first-child{min-width:0;overflow-wrap:anywhere}.plan .mut{display:block;line-height:1.35}
.plan b{display:block;font-size:16px}
.plan .pr{text-align:right;font-size:18px;font-weight:800;white-space:nowrap}
.plan-stack,.plan-actions{display:grid;gap:10px}.plan-actions{margin-top:12px}
.plan-actions .btn,.profile-actions .btn{width:100%;max-width:100%;padding-inline:16px;line-height:1.28;text-align:center;white-space:normal}
.profile-actions{display:grid;gap:10px;margin-top:12px}
.plan.hit{border-color:rgba(255,60,135,.75);box-shadow:0 0 20px rgba(255,36,120,.3),inset 0 1.5px 0 rgba(255,255,255,.26)}
.manual textarea{width:100%;height:90px;border-radius:18px;padding:12px;font-size:16px;background:#05070a;border:1px solid rgba(255,255,255,.2);color:#fff;margin-bottom:12px}
.inp{width:100%;height:46px;border-radius:23px;border:1px solid rgba(255,255,255,.14);background:rgba(255,255,255,.08);padding:0 16px;font-size:16px;outline:none;margin-bottom:10px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:8px}

/* Small compatibility additions: current functionality, original layout. */
button{appearance:none;-webkit-appearance:none}button:disabled{opacity:.55;cursor:wait}button svg{pointer-events:none}svg{vertical-align:middle;flex-shrink:0}button,a,input,textarea,select{touch-action:manipulation}button:focus-visible,a:focus-visible,input:focus-visible,textarea:focus-visible,select:focus-visible,[tabindex]:focus-visible{outline:2px solid #ffc1dc;outline-offset:3px}input,textarea{font:inherit;color:inherit}input:focus-visible{outline:2px solid #ffc1dc}.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
.brand{padding-right:44px}.brand img{object-fit:contain}.search input{padding-right:48px}.search>svg{top:14px}.search-clear{position:absolute;right:5px;top:3px;width:40px;height:40px;border-radius:50%;border:0;background:transparent;color:var(--t2);display:grid;place-items:center;padding:0}.search-clear svg{position:static;color:inherit}
.command-open{display:flex;align-items:center;gap:12px;flex:1;min-width:0;padding:0;border:0;border-radius:16px;background:transparent;text-align:left;color:inherit;font:inherit}.card,.row{border-radius:28px}.cp{padding:0}.cn{overflow-wrap:anywhere}.detail-label{margin:0 0 7px;font:12px var(--m);color:var(--t2)}.chip{max-width:100%;overflow-wrap:anywhere;white-space:normal;text-align:left;line-height:1.4}.al{line-height:1.5}.al code{font-family:var(--m)}
.mus{position:fixed;z-index:26;right:16px;top:calc(14px + var(--st));width:42px;height:42px;border-radius:50%;display:grid;place-items:center;padding:0;border:1px solid rgba(255,255,255,.2)}.mus:not(.play)::after{content:"";position:absolute;width:24px;height:2px;border-radius:2px;background:#fff;transform:rotate(-45deg);box-shadow:0 0 0 1.5px rgba(0,0,0,.4)}.mus.play{box-shadow:0 0 18px rgba(255,36,120,.35),inset 0 1.5px 0 rgba(255,255,255,.3)}.file{position:absolute;width:1px;height:1px;opacity:0;pointer-events:none}
.tabs button{border-radius:28px}.tabs button svg{width:23px;height:23px;stroke-width:2}.tabs.hide{transform:translateY(calc(130px + var(--sb)))}.view{visibility:hidden}.view.on{visibility:visible}.vh b,.vh span{overflow-wrap:anywhere}.pf h2{overflow-wrap:anywhere}.pf .nk{overflow-wrap:anywhere}.pf .av{border-radius:50%}.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;min-height:50px;height:auto;padding-top:10px;padding-bottom:10px}.btn.sm{height:auto;min-height:42px;padding-top:8px;padding-bottom:8px}.sbt{gap:8px}.sbt>b{display:inline-flex;align-items:center;gap:7px}.stat b svg{margin-left:5px;width:18px;height:18px}.empty .big{display:flex;align-items:center;justify-content:center;min-height:48px}.empty .big svg{width:42px;height:42px}.empty .btn{margin-top:22px}.empty p{line-height:1.55}.dh{display:flex;align-items:center;gap:5px}.fl{display:inline-flex;align-items:center;gap:5px}.b audio{max-width:100%}.sheet{outline:none}.sheet .plan{font:inherit;color:inherit}.sheet .plan:last-of-type{margin-bottom:14px}
.storage-metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:17px 0}.storage-metrics>div{padding-right:7px;border-right:1px solid rgba(255,255,255,.13)}.storage-metrics>div:last-child{border:0}.storage-metrics b{display:block;font-size:22px;font-weight:700}.storage-metrics span{display:block;color:var(--t2);font-size:11px;margin-top:4px}.storage-meta{display:flex;align-items:center;gap:6px;color:var(--t2);font-size:12px;line-height:1.5;margin:12px 0 16px}.storage-state{color:#7dffa3}.storage-error{color:#ffaaa1}.notice{font-size:12px;line-height:1.5;border:1px solid rgba(224,176,93,.25);border-radius:18px;padding:12px;background:rgba(190,141,55,.08);color:#e8c995;margin:12px 0}.link-button{border:0;background:transparent;padding:10px;color:#ffb5d3;font-size:13px;border-radius:18px}.backup-row .rn{font:11px var(--m);overflow-wrap:anywhere;white-space:normal}.backup-row .rl{font-size:11px}.admin-section-title{display:flex;align-items:center;gap:7px;font-size:12px;font-weight:600;color:var(--t2);margin:22px 4px 12px}.skeleton{height:80px;margin-bottom:9px;border-radius:28px;background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.08)}

.auto-panel{border-radius:26px;padding:14px;margin:12px 0}
.auto-panel h4{margin:0 0 8px;font-size:16px}
.auto-panel label{display:block;color:var(--t2);font-size:13px;margin:9px 0 6px}
.auto-panel label.auto-toggle{display:flex;align-items:center;gap:10px;font-size:15px;color:var(--t)}
.auto-toggle input{width:20px;height:20px;accent-color:var(--pink);flex:none}
.auto-panel .inp,.auto-panel textarea,.auto-panel select{width:100%;font:inherit;font-size:16px;color:#fff;border-radius:22px;border:1px solid rgba(255,255,255,.17);background:#111c25;padding:10px 14px;min-height:44px}
.auto-panel textarea{min-height:75px;resize:vertical}
.auto-panel select{color-scheme:dark}
.auto-panel .btn{margin-top:8px}
.auto-result{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.55;padding:12px;border-radius:20px;background:rgba(255,255,255,.07);font-size:14px}
.auto-rule{border-radius:23px;background:rgba(255,255,255,.05);padding:10px;margin:8px 0}
.auto-rule .inp{margin-bottom:5px}

.msgs,.shell{overscroll-behavior:contain}.glass{background-color:#17212a}.mut{line-height:1.5}.toast{line-height:1.4}.grid2{grid-template-columns:repeat(2,minmax(0,1fr))}
@media(max-width:360px){.shell{padding-left:12px;padding-right:12px}.ch{gap:9px;padding-left:12px;padding-right:12px}.command-open{gap:9px}.cn{font-size:14px}.ic{width:38px;height:38px}.cs{font-size:12px}.tag{padding-left:6px;padding-right:6px}.storage-metrics span{font-size:10px}.sbt{flex-wrap:wrap}}
@media(prefers-reduced-motion:reduce){*,*:before,*:after{animation:none!important;transition:none!important;scroll-behavior:auto!important}}html.lite *{animation:none!important;transition:none!important}html.paused *{animation-play-state:paused!important}@media(prefers-contrast:more){:root{--t2:#d4dfe8;--t3:#afc0cd}.glass{border-color:rgba(225,243,255,.32)}}



/* Daruv original rounded, glossy surfaces, sampled from the embedded avatar. */
:root{--pink:#cb2865;--pink2:#ee88b2;--t:#f3f5f7;--t2:#b0b5b9;--t3:#85898e;
 --st:max(env(safe-area-inset-top,0px),calc(var(--tg-safe-area-inset-top,0px) + var(--tg-content-safe-area-inset-top,0px)));
 --sb:max(env(safe-area-inset-bottom,0px),calc(var(--tg-safe-area-inset-bottom,0px) + var(--tg-content-safe-area-inset-bottom,0px)));
 --sl:max(env(safe-area-inset-left,0px),var(--tg-safe-area-inset-left,0px),var(--tg-content-safe-area-inset-left,0px));
 --sr:max(env(safe-area-inset-right,0px),var(--tg-safe-area-inset-right,0px),var(--tg-content-safe-area-inset-right,0px))}
html,body{background:#111418;min-height:100%;overscroll-behavior-x:none}
.aurora{background:radial-gradient(ellipse at 42% 0%,#39454c 0%,#19242b 32%,#111418 74%);overflow:hidden}
.aurora i:nth-child(1){background:radial-gradient(circle,#cb286533,transparent 68%)}
.aurora i:nth-child(2){background:radial-gradient(circle,#59646b55,transparent 68%)}
.shell{max-width:560px;padding:calc(16px + var(--st)) max(16px,calc(var(--sr) + 10px)) calc(108px + var(--sb)) max(16px,calc(var(--sl) + 10px));touch-action:pan-y}
.glass{background:linear-gradient(160deg,#525b6270,#25292ec7 40%,#151c22d9);border:1px solid #d4d8dc30;box-shadow:inset 0 1.5px 1px #f3f5f730,inset 0 -1px 1px #d4d8dc12,0 6px 18px #0005}
.card,.row{border-radius:26px}
.ic,.ic.pl{border-radius:16px}
.ic.pl{background:linear-gradient(150deg,#cb28655c,#491a2d70);border-color:#ee88b248;box-shadow:none}
.btn,.btn.sm{border-radius:999px;background:linear-gradient(155deg,#ea5892,#cb2865 64%,#af2857);border:1px solid #ee88b27a;box-shadow:inset 0 1.5px 1px #f3f5f766,0 5px 18px #cb286533;color:#fff}
.btn.ghost,.sheet-done{border:1px solid #d4d8dc36;background:linear-gradient(155deg,#d4d8dc20,#59646b18);color:#f3f5f7;box-shadow:inset 0 1px 1px #f3f5f72d}
.btn.white{background:linear-gradient(180deg,#f3f5f7,#d4d8dc);color:#111418;border-color:#f3f5f744;box-shadow:0 6px 18px #0003}
.btn:disabled{opacity:.55}
.seg{border-radius:999px}.seg button{border-radius:999px}
.seg button.on.pl{background:linear-gradient(155deg,#ea5892,#cb2865);color:white}
.tabs{grid-template-columns:repeat(3,minmax(0,1fr));height:64px;left:max(calc(var(--sl) + 12px),calc(50% - 250px));right:max(calc(var(--sr) + 12px),calc(50% - 250px));bottom:calc(10px + var(--sb));border-radius:999px;padding:5px;border-color:#d4d8dc50;background:linear-gradient(155deg,#d4d8dc31,#333b4390 48%,#151c22a0);backdrop-filter:blur(24px) saturate(145%);-webkit-backdrop-filter:blur(24px) saturate(145%);box-shadow:inset 0 1.5px 2px #f3f5f750,inset 0 -1px 1px #d4d8dc2a,0 10px 24px #0006}
.tabs .ind{left:5px;top:5px;bottom:5px;width:calc((100% - 10px)/3);border-radius:999px;background:linear-gradient(155deg,#f3f5f735,#d4d8dc12);border:1px solid #d4d8dc40;box-shadow:inset 0 1px 1px #f3f5f73d,0 3px 8px #0003;transition:none}
.tabs button{min-width:0;min-height:44px;padding:3px 0;white-space:nowrap;font-size:10px;border-radius:999px}
.tabs button svg{width:22px;height:22px}
.tabs button.on{color:#ee88b2}.tabs button:active{transform:scale(.94)}
.home-brand{gap:12px;padding:0;margin:6px 0 20px;min-height:54px}
.home-mark{padding:0;border:0;background:none;border-radius:50%;flex:none;display:grid;place-items:center;touch-action:manipulation}.home-brand img{width:56px;height:56px;border-radius:50%;object-fit:contain;filter:drop-shadow(0 3px 6px #0005)}
.home-identity{flex:1;min-width:0}.home-brand h1{font-size:30px;font-weight:750;line-height:1.05;letter-spacing:-.04em}.home-kicker{display:none}
.mus{position:relative;inset:auto;width:44px;height:44px;flex:none;border-radius:50%}
#home-auto{padding:18px;margin:0 0 12px;border-radius:30px;overflow:hidden}
#home-auto h4{font-size:20px;letter-spacing:-.035em;font-weight:700;margin:0 0 14px}
#home-auto textarea{display:block;width:100%;height:100px;min-height:80px;max-height:220px;border-radius:23px;background:#11141880;border:1px solid #d4d8dc30;box-shadow:inset 0 1px 4px #0004;color:#f3f5f7;line-height:1.45;font-size:16px;padding:13px 15px;resize:vertical;outline:none}
#home-auto textarea:focus{border-color:#ee88b280}
#home-auto textarea::placeholder{color:#85898e}
.home-hint{margin:8px 3px 11px;font-size:11.5px;line-height:1.4;color:#b0b5b9}
#home-save{width:100%;margin:0;min-height:48px;font-size:15px}
.home-more{border-radius:28px;overflow:hidden;padding:0;margin:0}
.profile-tools{margin-top:16px}
.quick-row{display:flex;align-items:center;gap:12px;text-align:left;width:100%;padding:12px 15px;min-height:62px;background:transparent;border:0;color:#f3f5f7}
.quick-row+.quick-row{border-top:1px solid #d4d8dc18}
.quick-row:active{background:#d4d8dc10}
.quick-icon{flex:none;display:grid;place-items:center;width:37px;height:37px;border-radius:14px;background:linear-gradient(150deg,#d4d8dc22,#59646b12);border:1px solid #d4d8dc25;color:#ee88b2}
.quick-text{flex:1;min-width:0}.quick-text b{display:block;font-size:15px;font-weight:650}.quick-text small{display:block;font-size:12px;color:#b0b5b9;margin-top:3px}.quick-chevron{flex:none;color:#85898e}
.ov{background:#0008;backdrop-filter:blur(7px);-webkit-backdrop-filter:blur(7px)}
.sheet{max-height:calc(100vh - var(--st) - 12px);max-height:calc(100dvh - var(--st) - 12px);border-radius:34px 34px 0 0;background:linear-gradient(155deg,#333b43,#19242b 45%,#111418)!important;padding:13px max(16px,calc(var(--sr) + 10px)) calc(18px + var(--sb)) max(16px,calc(var(--sl) + 10px));overscroll-behavior:contain}
.sheet:before{content:"";display:block;width:34px;height:4px;border-radius:99px;background:#d4d8dc55;margin:0 auto 13px}
.sheet h3{font-size:21px;font-weight:700;letter-spacing:-.03em}
.sheet>.mut{font-size:12px;line-height:1.45}
.auto-panel textarea,.auto-panel select,.auto-panel .inp{background:#11141880;border-color:#d4d8dc2c;border-radius:20px}
.auto-panel label.auto-toggle{display:flex;flex-direction:row-reverse;justify-content:space-between;font-size:14px;line-height:1.45}
.auto-toggle input{appearance:none;-webkit-appearance:none;width:48px;height:29px;border-radius:999px;background:#111418;border:1px solid #d4d8dc30;position:relative;flex:none;transition:background .2s}
.auto-toggle input:after{content:"";position:absolute;width:23px;height:23px;left:2px;top:2px;border-radius:50%;background:linear-gradient(150deg,#f3f5f7,#d4d8dc);box-shadow:0 2px 6px #0005;transition:transform .23s}
.auto-toggle input:checked{background:#cb2865;border-color:#ee88b2}
.auto-toggle input:checked:after{transform:translateX(19px)}
.ai-details{border-top:1px solid #d4d8dc24;margin:14px 0 0;padding-top:12px}
.ai-details summary{cursor:pointer;color:#d4d8dc;font-size:13px;line-height:1.5;padding:4px 0 8px}
.ai-details summary:focus-visible{outline:2px solid #ee88b2;outline-offset:3px}
.style-sheet-title{display:flex;gap:8px;align-items:center;margin-bottom:8px}.style-sheet-title h3{flex:1;margin:0;text-align:left}.sheet-done{border-radius:999px;min-height:42px;padding:0 12px;font-size:13px;font-weight:650}.style-close{width:42px;padding:0;font-size:23px}
.style-heading-note{font-size:12px;color:var(--t2);line-height:1.45;margin:0 0 13px}
.style-result{margin:8px 0 0;padding:10px 12px;border-radius:16px;background:#11141880;font-size:13px;white-space:pre-wrap;overflow-wrap:anywhere;max-height:120px;overflow:auto}
.style-result[hidden]{display:none}
.style-choices{display:flex;flex-direction:column;gap:8px;margin:13px 0 0}
.style-choice{display:flex;align-items:center;gap:10px;min-height:80px;width:100%;text-align:left;padding:11px 12px;border:1px solid #d4d8dc28;border-radius:29px;background:linear-gradient(155deg,#525b624a,#25292e85);color:var(--t);box-shadow:inset 0 1px 1px #f3f5f722;transition:transform .18s,border-color .2s}
.style-choice[aria-pressed=true]{border-color:#ee88b288;background:linear-gradient(155deg,#cb28654a,#491a2d80)}
.style-choice:active{transform:scale(.98)}
.style-emoji{width:39px;height:39px;display:grid;place-items:center;border-radius:50%;background:#d4d8dc16;border:1px solid #d4d8dc22;font-size:20px;flex:none}
.style-card-copy{flex:1;min-width:0}.style-card-head{display:block;font-size:14px;font-weight:680;line-height:1.25}
.style-bubble{display:block;color:#d4d8dc;font-size:12px;line-height:1.4;white-space:pre-wrap;overflow-wrap:anywhere;margin-top:3px}
.style-select-label{flex:none;font-size:11px;font-weight:650;color:var(--pink2);min-width:58px;text-align:center}
.style-choice[aria-pressed=true] .style-select-label{color:#f3f5f7}
.cmd-preview{position:relative;overflow:hidden;border-radius:23px;border:1px solid #d4d8dc22;background:radial-gradient(ellipse at 85% 50%,#cb286515,transparent 65%),#111418b0;padding:11px 12px 12px;margin:0 0 11px}
.cmd-preview-head{display:flex;align-items:center;justify-content:space-between;color:#b0b5b9;font-size:10px;font-weight:600;letter-spacing:.02em;margin-bottom:10px}
.cmd-preview-head span:last-child{display:inline-flex;align-items:center;gap:5px}
.cmd-preview-head i{width:5px;height:5px;border-radius:50%;background:#ee88b2}
.demo-flow{display:flex;flex-direction:column;gap:7px;min-height:66px;justify-content:center}
.demo-request,.demo-result{max-width:96%;min-width:0;padding:7px 11px;border-radius:17px;font-size:12px;line-height:1.3;overflow-wrap:anywhere}
.demo-request{align-self:flex-end;background:linear-gradient(155deg,#cb286570,#491a2d90);border:1px solid #ee88b23e;border-bottom-right-radius:5px;font-family:var(--m);color:#fff;animation:demo-in .28s ease both}
.demo-result{align-self:flex-start;display:flex;align-items:center;gap:8px;border:1px solid #d4d8dc28;background:#333b43b0;border-bottom-left-radius:5px;color:#f3f5f7;animation:demo-in .35s .65s cubic-bezier(.2,.8,.2,1) both}
.demo-result svg{color:#ee88b2;flex:none}.demo-result span{min-width:0}
@keyframes demo-in{from{opacity:0;transform:translateY(7px) scale(.96)}to{opacity:1;transform:none}}
@media(max-width:360px){.shell{padding-left:max(11px,calc(var(--sl) + 8px));padding-right:max(11px,calc(var(--sr) + 8px))}.tabs button{font-size:9.5px}.tabs button svg{width:20px;height:20px}#home-auto{padding:15px}.style-choice{padding:9px;gap:7px}.style-emoji{width:34px;height:34px;font-size:18px}.style-card-head{font-size:13px}.style-select-label{font-size:10px;min-width:51px}}
@media(prefers-reduced-motion:reduce){*,*:before,*:after{animation:none!important;transition:none!important}}
@media(prefers-reduced-transparency:reduce){.tabs{backdrop-filter:none;-webkit-backdrop-filter:none;background:#25292e}.ov{backdrop-filter:none;-webkit-backdrop-filter:none}}

.seg,.seg button{touch-action:pan-y}.seg .finger-target{box-shadow:inset 0 0 0 1px #eccce38c;background:linear-gradient(115deg,#abdfeb3b,#e6aaca45)}
.tabs,.tabs button{touch-action:none;user-select:none;-webkit-user-select:none}
.tabs.tracking .ind{transition:none}
.tabs .ind{pointer-events:none;background:radial-gradient(ellipse at var(--glint,25%) 0%,#ffe4f26b,transparent 58%),linear-gradient(125deg,#c1edf329,#c7b5f020 46%,#f293bf36);border-color:#e4e6f24f}
@supports (backdrop-filter:blur(1px)) or (-webkit-backdrop-filter:blur(1px)){.tabs,.home-more{background-color:#242a30a8;background-image:linear-gradient(130deg,#e1f4ff1b,#100e1618 55%,#edbbdf12);-webkit-backdrop-filter:blur(22px) saturate(135%);backdrop-filter:blur(22px) saturate(135%)}}
.reply-close{float:right;display:grid;place-items:center;position:relative;width:44px;height:44px;border:0;border-radius:50%;background:transparent;color:var(--t2)}.home-catalog-title{margin:24px 4px 12px;font-size:21px;letter-spacing:-.03em}.sheet #home-auto{margin:0;padding:5px 0 0}.home-brand img{width:72px;height:72px}
@media(prefers-reduced-motion:reduce){.tabs .ind{transition:none}}
@media(prefers-reduced-transparency:reduce){.tabs,.home-more{background:#242a30;backdrop-filter:none;-webkit-backdrop-filter:none}}
.profile-tools .quick-row{min-height:78px;padding:14px 18px;gap:15px}
.profile-tools .quick-text b{font-size:17px;font-weight:750}.profile-tools .quick-icon{width:44px;height:44px}
.reply-sheet{position:relative;min-height:min(52vh,390px);padding:16px 21px calc(22px + var(--sb))}
.reply-sheet .reply-close,.style-sheet-title .style-close{display:grid;place-items:center;min-width:48px;width:48px;height:48px;padding:0;border:1px solid #e8ecf34a;border-radius:50%;background:#c9d1dc17;color:#fff;font:400 30px/1 var(--f)}
.reply-sheet .reply-close{position:absolute;float:none;right:18px;top:22px}
.reply-sheet #home-auto{padding:9px 0 0}.reply-sheet #home-auto h4{display:flex;align-items:center;min-height:48px;margin:0 56px 18px 0;font-size:24px}
.reply-sheet #home-auto textarea{height:clamp(132px,22vh,210px);font-size:17px;line-height:1.5;padding:16px}
.reply-sheet .home-hint{margin:12px 3px 16px;font-size:13px}.reply-sheet #home-save{min-height:54px;font-weight:740;font-size:17px}
.tabs.tracking .ind{box-shadow:inset 0 2px 2px #fff9,inset 0 -2px 2px #e6b1db65,0 3px 9px #08080b66}
.tabs .ind:before{content:"";position:absolute;inset:0;border-radius:inherit;pointer-events:none;opacity:0;background:radial-gradient(ellipse at var(--glint,50%) 4%,#e0ffff7d,transparent 58%),linear-gradient(112deg,#9fddeb2b,#b3a5df21 44%,#ffb9cf35);transition:opacity .15s}
.tabs.tracking .ind:before{opacity:1}.tabs.tracking .ind{scale:1.025 1.035}
@media(prefers-reduced-motion:reduce){.tabs.tracking .ind{scale:1}}

.profile-tools{display:grid;gap:10px;background:none;border:0;box-shadow:none;padding:0;overflow:visible}
.profile-tools .quick-row{border:1px solid var(--line);border-radius:26px;background:linear-gradient(145deg,#343a40,#22272c);min-height:62px;padding:10px 16px}
#peer-open{border:0;background:transparent;color:inherit;padding:0 6px 0 0;border-radius:22px;cursor:pointer;min-height:44px;min-width:0;flex:1;display:flex;align-items:center;gap:10px;text-align:left}#vav{display:block;flex:none}.peer-header-copy{min-width:0;flex:1}#vn,#vs{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}#peer-open .peer-header-next{flex:none;color:var(--t2)}
.peer-details{display:grid;gap:12px;margin-bottom:12px}
.peer-identity{display:flex;align-items:center;gap:12px;padding:12px 14px;border:1px solid var(--line);border-radius:24px;background:#d4d8dc0a}
.peer-identity .av{width:53px;height:53px;font-size:23px;margin:0;flex:none}
.peer-identity-text{flex:1;min-width:0;overflow-wrap:anywhere}
.peer-identity h3{margin:0;text-align:left;font-size:17px}
.peer-handle{display:block;margin-top:3px;color:var(--t2);font-size:13px}
.peer-bio{padding:10px 14px;border-left:2px solid #ee88b26e;border-radius:3px 14px 14px 3px;background:#d4d8dc08}
.peer-bio h4{margin:0 0 4px;color:var(--t2);font-size:11px;font-weight:650}
.peer-bio p{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;font-size:14px;line-height:1.45}
.peer-actions{display:grid;gap:8px}.peer-actions .btn{min-height:44px}
.peer-actions button[hidden]{display:none}
.msgs{max-width:620px;width:100%;margin:auto;box-sizing:border-box;gap:7px}.msgs .b{max-width:85%;overflow-wrap:anywhere;box-shadow:none}
.msgs .in{border-radius:18px 18px 18px 7px}.msgs .out{border-radius:18px 18px 7px 18px}
.shell{touch-action:pan-y}

/* ============================================================================
   ПРЕМИУМ-МИНИМАЛИЗМ: чистые плоскости + аккуратная глубина вместо неона.
   Один акцент, мягкий свет вместо цветных пятен, настоящие тени вместо глянца.
   Переопределяет только цвет/тень/фон — разметка, классы и JS не меняются.
   ============================================================================ */
:root{
  --line:rgba(244,247,249,.08);--line2:rgba(244,247,249,.14);
  --surf:rgba(255,255,255,.045);--surf2:rgba(255,255,255,.075);
  --pink:#ff5e86;--pink-deep:#c2185b;--pink2:#ff8aa8;
  --e1:0 1px 1px rgba(0,0,0,.3),0 10px 24px -10px rgba(0,0,0,.55);
  --e2:0 2px 2px rgba(0,0,0,.35),0 18px 40px -16px rgba(0,0,0,.65);
  --glow:0 10px 26px -8px rgba(194,24,91,.55)
}
html,body{background:#0a0b0e}
.aurora{background:radial-gradient(90% 55% at 50% -8%,#1c2128 0%,#0e1114 48%,#0a0b0e 100%);overflow:hidden}
.aurora i{filter:blur(2px)}
.aurora i:nth-child(1){width:460px;height:460px;background:radial-gradient(circle,rgba(255,94,134,.1),rgba(255,94,134,0) 70%);left:calc(50% - 230px);top:-200px}
.aurora i:nth-child(2){width:420px;height:420px;background:radial-gradient(circle,rgba(255,255,255,.035),transparent 70%);right:-220px;bottom:-200px}
.glass{background:linear-gradient(175deg,var(--surf2),var(--surf) 60%);border:1px solid var(--line);box-shadow:var(--e1);backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px)}
.seg{background:rgba(0,0,0,.22);border:1px solid var(--line)}
.seg button.on{background:#fff;color:#14171b;box-shadow:0 6px 16px -6px rgba(0,0,0,.5)}
.seg button.on.pl{background:linear-gradient(180deg,var(--pink),var(--pink-deep));color:#fff;box-shadow:var(--glow)}
.seg .finger-target{background:var(--line2);box-shadow:none}
.ic{background:var(--surf2);border:1px solid var(--line)}
.ic.pl{background:linear-gradient(160deg,var(--pink),var(--pink-deep));border-color:transparent;box-shadow:0 6px 16px -6px rgba(194,24,91,.55)}
.av{box-shadow:inset 0 0 0 1px var(--line2),0 4px 10px -4px rgba(0,0,0,.5)}
.btn,.btn.sm{background:linear-gradient(170deg,var(--pink),var(--pink-deep));border:1px solid rgba(255,255,255,.14);box-shadow:var(--glow);color:#fff}
.btn:active{box-shadow:0 6px 16px -8px rgba(194,24,91,.5)}
.btn.ghost,.sheet-done{background:var(--surf2);border:1px solid var(--line2);box-shadow:none;color:var(--t)}
.btn.white{background:linear-gradient(180deg,#fff,#eef0f2);color:#14171b;border:none;box-shadow:var(--e1)}
.pf .av{box-shadow:0 0 0 3px rgba(255,255,255,.08),var(--e2)}
.bar{background:rgba(0,0,0,.3)}
.bar i{background:linear-gradient(90deg,var(--pink-deep),var(--pink));box-shadow:0 0 14px -2px rgba(255,94,134,.55)}
.tabs{background:linear-gradient(175deg,rgba(22,25,30,.92),rgba(14,16,20,.92));border:1px solid var(--line);box-shadow:0 20px 48px -16px rgba(0,0,0,.7);backdrop-filter:blur(26px) saturate(150%);-webkit-backdrop-filter:blur(26px) saturate(150%)}
.tabs .ind{background:linear-gradient(170deg,var(--pink),var(--pink-deep));box-shadow:0 8px 20px -8px rgba(194,24,91,.65)}
.tabs .ind:before{display:none}
.tabs.tracking .ind{box-shadow:0 8px 20px -8px rgba(194,24,91,.65);scale:1.015}
.b.out{background:linear-gradient(165deg,var(--pink),var(--pink-deep));border:1px solid rgba(255,255,255,.14);box-shadow:0 6px 16px -8px rgba(194,24,91,.4)}
.b.in{background:var(--surf2);border:1px solid var(--line)}
.toast{background:rgba(20,23,27,.92);border:1px solid var(--line2);box-shadow:var(--e2);backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px)}
.sheet{background:linear-gradient(185deg,#1a1d22,#101216)!important;border-top:1px solid var(--line2);box-shadow:0 -20px 50px -14px rgba(0,0,0,.7)}
.plan.hit{border-color:var(--pink);box-shadow:0 0 0 1px rgba(255,94,134,.3),var(--e1)}
.mus{background:var(--surf2);border:1px solid var(--line);box-shadow:var(--e1)}
.quick-icon{background:var(--surf2);border:1px solid var(--line);color:var(--pink2)}
#home-auto textarea{background:rgba(0,0,0,.25);border:1px solid var(--line);box-shadow:inset 0 2px 6px rgba(0,0,0,.3)}
.auto-panel .inp,.auto-panel textarea,.auto-panel select{background:rgba(0,0,0,.25);border-color:var(--line)}
.auto-toggle input{background:rgba(0,0,0,.3);border:1px solid var(--line2)}
.auto-toggle input:after{background:linear-gradient(180deg,#fff,#eef0f2);box-shadow:0 2px 6px rgba(0,0,0,.4)}
.auto-toggle input:checked{background:linear-gradient(170deg,var(--pink),var(--pink-deep));border-color:transparent}
.auto-result,.style-result{background:rgba(0,0,0,.22)}
.style-choice{background:var(--surf);border:1px solid var(--line);box-shadow:var(--e1)}
.style-choice[aria-pressed=true]{border-color:var(--pink);background:linear-gradient(165deg,rgba(255,94,134,.14),rgba(194,24,91,.06))}
.style-select-label{color:var(--pink2)}
.cmd-preview{background:var(--surf);border:1px solid var(--line)}
.demo-request{background:linear-gradient(165deg,var(--pink),var(--pink-deep));border:1px solid rgba(255,255,255,.14)}
.demo-result{background:var(--surf2);border:1px solid var(--line)}
.demo-result svg{color:var(--pink2)}
.profile-tools .quick-row{background:var(--surf);border:1px solid var(--line)}
.peer-identity{background:var(--surf);border:1px solid var(--line)}
.peer-bio{background:var(--surf);border-left:2px solid var(--pink)}
h1,.pf h2{text-shadow:0 2px 12px rgba(0,0,0,.3)}
</style></head>
<body>
<div class="aurora" aria-hidden="true"><i></i><i></i></div>
<audio id="bgm" loop preload="none"></audio>
<main class="shell" id="shell">
  <section id="p-home" aria-labelledby="home-title">
    <header class="brand home-brand"><button type="button" class="home-mark" id="home-mark" aria-label="Логотип Daruv"><img class="lg" alt="" width="49" height="49"></button><div class="home-identity"><h1 id="home-title">Daruv</h1><p class="home-kicker">Личный помощник</p></div><button class="mus glass hidden" id="mus" aria-label="Включить музыку" aria-pressed="false"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg></button></header>
    <div class="glass home-more"><button class="quick-row" type="button" id="open-reply" aria-haspopup="dialog"><span class="quick-icon" data-icon="chat" aria-hidden="true"></span><span class="quick-text"><b>Автоответчик</b></span><span class="quick-chevron" data-icon="next" aria-hidden="true"></span></button></div>
    <h2 class="home-catalog-title">Команды</h2>
    <div class="search"><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg><label class="sr-only" for="q">Поиск команды</label><input id="q" type="search" placeholder="Поиск команды" autocomplete="off" autocapitalize="off" spellcheck="false"><button class="search-clear hidden" id="clear-search" aria-label="Очистить поиск"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6"/></svg></button></div>
    <div class="seg glass" id="seg" role="group" aria-label="Доступность команд"><button data-f="base" class="on" aria-pressed="true">Бесплатные</button><button data-f="plus" aria-pressed="false">Plus команды ✦</button></div>
    <div id="list"></div>
  </section>
  <section id="p-chats" class="hidden" aria-labelledby="chats-title"><h1 id="chats-title">Чаты</h1><p class="sub">Сохранённая переписка подключённых чатов</p><div id="chats"></div></section>
  <section id="p-me" class="hidden" aria-label="Профиль"><div id="me"></div><section class="glass home-more profile-tools" aria-label="Настройки"><button class="quick-row" id="home-style-open" data-style-open="1"><span class="quick-icon" data-icon="type" aria-hidden="true"></span><span class="quick-text"><b>Стиль сообщения</b><small id="home-style-label">Выбрать стиль без ИИ</small></span><span class="quick-chevron" data-icon="next" aria-hidden="true"></span></button><button class="quick-row" id="ui-sound" type="button" aria-pressed="false"><span class="quick-icon" data-icon="music" aria-hidden="true"></span><span class="quick-text"><b>Звуки интерфейса</b><small id="ui-sound-label">Выключены</small></span><span class="quick-chevron" aria-hidden="true">♪</span></button></section></section>
</main>
<nav class="tabs glass" id="tabs" aria-label="Основные разделы"><div class="ind" id="ind" aria-hidden="true"></div>
  <button data-t="home" class="on" aria-current="page"><svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 11 12 3l9 8v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1Z"/></svg>Главная</button>
  <button data-t="chats"><svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12Z"/></svg>Чаты</button>
  <button data-t="me"><svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/></svg>Профиль</button>
</nav>
<section class="view" id="view" aria-hidden="true" aria-label="Переписка"><header class="vh glass"><button class="back" id="back" aria-label="Вернуться к чатам" data-icon="back"></button><button id="peer-open" type="button" aria-haspopup="dialog" aria-label="Профиль собеседника"><span id="vav"></span><span class="peer-header-copy"><b id="vn"></b><span id="vs"></span></span><span class="peer-header-next" data-icon="next" aria-hidden="true"></span></button></header><div class="msgs" id="msgs" role="log" aria-label="Сообщения"></div></section>
<section class="view" id="adm" aria-hidden="true" aria-label="Админ-панель"><header class="vh glass"><button class="back" id="aback" aria-label="Вернуться в профиль" data-icon="back"></button><div><b>Админ-панель</b><span>пользователи и подписки</span></div></header><div class="body">
  <section class="sb glass" id="amusic" style="margin-top:0;margin-bottom:12px"></section><input type="file" class="file" id="mfile" accept="audio/*,.mp3,.m4a,.ogg,.wav">
  <div class="stats" id="astats"></div>
  <section class="sb glass" id="storage-card"><div class="sbt"><b><span data-icon="storage" aria-hidden="true"></span>Хранилище</b></div><p class="mut">Загружаю состояние…</p></section>
  <div id="abackuplist" class="hidden" style="margin-top:12px"></div>
  <div class="admin-section-title"><span data-icon="users" aria-hidden="true"></span>Пользователи</div><label class="sr-only" for="aq">Поиск пользователя по ID, имени или username</label><input class="inp" id="aq" placeholder="ID, @username или имя" autocomplete="off"><div id="alist"></div>
</div></section>
<div id="ov"></div><div class="toast" id="toast" role="status" aria-live="polite"></div>
<script>

var LOGO='data:image/png;base64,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';
var tg=window.Telegram&&window.Telegram.WebApp,INIT=(tg&&tg.initData)||'',ME=null,TAB='home',FILT='base',OPEN=null,CHATS=null;
/* Catalog entries: category, syntax, aliases, description, complete examples, Plus. */
var G={mod:'Управление чатом',dl:'Загрузки',auto:'Автоответы',privacy:'История и приватность',tools:'Инструменты',txt:'Текст',fun:'Для общения',fx:'Пранки'};
var GI={mod:'chat',dl:'download',auto:'bolt',privacy:'shield',tools:'sliders',txt:'type',fun:'heart',fx:'sparkles'};
var C=[
['mod','.mute [время]','.мут','Удаляет входящие сообщения собеседника',['.mute 10m','.mute 2h','.mute']],
['mod','.unmute','.размут','Снимает мут в этом чате',['.unmute']],
['mod','.stop','.стоп','Останавливает текущий эффект',['.stop']],
['mod','.clear [количество]','.очистить','Удаляет последние сообщения',['.clear 10'],1],
['mod','.react эмодзи','.реакция','Добавляет реакцию на новые сообщения',['.react 🔥','.react off'],1],
['dl','.dl ссылка','.скачать','TikTok, Instagram, YouTube и Pinterest. YouTube до 500 МБ — крупные файлы по временной ссылке',['.dl https://youtu.be/…','.dl https://vm.tiktok.com/…','.dl https://instagram.com/reel/…','.dl https://pin.it/…']],
['privacy','.save','.сейв','Сохраняет выбранное сообщение или медиа в боте',['.save'],1],
['privacy','.antimute','.антимут','Одна попытка восстановления быстро удалённого сообщения',['.antimute'],1],
['privacy','.export','.экспорт','Выгружает сохранённую переписку в файл',['.export'],1],
['privacy','.photo','.фото','Запрашивает фото с подтверждением отправки',['.photo'],1],
['privacy','.geo','.гео','Запрашивает геопозицию с согласия собеседника',['.geo'],1],
['tools','.tr [язык] [текст]','.перевод','Переводит текст или сообщение в ответе',['.tr en','.tr en Привет'],1],
['tools','.tts текст','.голос','Превращает текст в голосовое сообщение',['.tts Привет!'],1],
['tools','.stt','.расшифровка','Расшифровывает голосовое или кружок в ответе',['.stt','.stt en','.stt ru'],1],
['tools','.time [город]','.время','Показывает время и дату в городе',['.time','.time токио','.time +5']],
['tools','.pass [длина]','.пароль','Присылает новый пароль только тебе в личку',['.pass','.pass 24']],
['fx','.fake [режим]','.фейк','Показывает статус набора, голосового или кружка',['.fake typing','.fake voice','.fake video']],
['fx','.dox [имя]','.докс','Имитация поиска данных — только шутка',['.dox','.dox Саша']],
['fx','.snos [причина]','.снос','Имитация жалоб — только шутка',['.snos']],
['fx','.spam [текст]','.спам','Анимация одного сообщения без рассылки',['.spam Привет!']],
['fx','.haha','.хаха','Серия «ХАХА» с реакцией на сообщение',['.haha']],
['fx','.troll','.тролль','Серия шуточных подколов',['.troll']]
];
var ICONS={
chat:'<path d="M21 11.5a8.6 8.6 0 0 1-12.5 7.6L3 21l1.9-5.5A8.6 8.6 0 1 1 21 11.5Z"/><path d="M8 10h8M8 14h5"/>',
download:'<path d="M12 3v11m-4-4 4 4 4-4M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>',
bolt:'<path d="m13 2-9 12h7l-1 8 10-13h-7l1-7Z"/>',
shield:'<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6l8-3Z"/><path d="m8.5 12 2.5 2.5 4.5-5"/>',
sliders:'<path d="M4 6h7m4 0h5M4 12h3m4 0h9M4 18h10m4 0h2"/><circle cx="13" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="16" cy="18" r="2"/>',
type:'<path d="M4 5V3h16v2M12 3v18M8 21h8"/>',
heart:'<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1.1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21l8.8-8.6a5.5 5.5 0 0 0 0-7.8Z"/>',
sparkles:'<path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5L12 3ZM20 2v4m-2-2h4"/>',
copy:'<rect x="8" y="8" width="12" height="12" rx="3"/><path d="M4 15V6a2 2 0 0 1 2-2h9"/>',
grid:'<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
lock:'<rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 15v2"/>',
back:'<path d="m14 6-6 6 6 6"/>',next:'<path d="m9 6 6 6-6 6"/>',
search:'<circle cx="10.8" cy="10.8" r="7.3"/><path d="m16.1 16.1 4.5 4.5"/>',
music:'<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
storage:'<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01M11 7.5h6M11 16.5h6"/>',
users:'<circle cx="9" cy="7" r="3"/><path d="M3 21v-2a6 6 0 0 1 12 0v2M16 4a3 3 0 0 1 0 6M18 15a5 5 0 0 1 3 4v2"/>',
check:'<path d="m5 12 4 4L19 6"/>',
support:'<path d="M4 13v-2a8 8 0 0 1 16 0v2M4 12H3v7h4v-7H4Zm16 0h1v7h-4v-7h3ZM17 19v1a2 2 0 0 1-2 2h-3"/>',
external:'<path d="M14 3h7v7m0-7L10 14M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-5"/>',
trash:'<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7"/>',
signal:'<path d="M3 7a14 14 0 0 1 18 0M6 11a9 9 0 0 1 12 0M9 15a4.5 4.5 0 0 1 6 0"/><circle cx="12" cy="19" r=".7"/>',
star:'<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-3-5.6 3 1.1-6.2L3 9.6l6.2-.9L12 3Z"/>',
link:'<path d="m10 13 4-4M8 16l-1 1a4 4 0 0 1-6-6l4-4a4 4 0 0 1 6 0m2 10a4 4 0 0 0 6 0l4-4a4 4 0 0 0-6-6l-1 1"/>',
clock:'<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>'
};
function icon(name,size){return '<svg width="'+(size||18)+'" height="'+(size||18)+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+(ICONS[name]||ICONS.grid)+'</svg>'}

function $(i){return document.getElementById(i)}
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})}
function hap(t){try{tg.HapticFeedback.impactOccurred(t||'light')}catch(e){}}
function toast(m){var t=$('toast');t.textContent=m;t.classList.toggle('low',$('view').classList.contains('on')||$('adm').classList.contains('on'));t.classList.add('on');clearTimeout(toast.h);toast.h=setTimeout(function(){t.classList.remove('on')},2200)}
function execCopy(text){var done=false,s=document.createElement('span');function onCopy(ev){if(ev.clipboardData){ev.clipboardData.setData('text/plain',text);ev.preventDefault();done=true}}s.textContent=text;s.style.cssText='position:fixed;left:0;top:0;opacity:.01;white-space:pre;-webkit-user-select:text;user-select:text';document.body.appendChild(s);document.addEventListener('copy',onCopy);try{var r=document.createRange();r.selectNodeContents(s);var sel=getSelection();sel.removeAllRanges();sel.addRange(r);document.execCommand('copy');sel.removeAllRanges()}catch(x){}document.removeEventListener('copy',onCopy);s.remove();return done}
function copy(text,btn){function good(){if(btn){btn.classList.add('ok');setTimeout(function(){btn.classList.remove('ok')},1100)}try{tg.HapticFeedback.notificationOccurred('success')}catch(x){}toast('Скопировано')}if(execCopy(text)){good();return}if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(text).then(good,function(){manualCopy(text)})}else manualCopy(text)}
function manualCopy(text){sheet('<h3>Скопируй команду</h3><div class="mut">Зажми текст и выбери «Скопировать»</div><div class="manual"><label class="sr-only" for="mtx">Текст для копирования</label><textarea id="mtx" readonly>'+esc(text)+'</textarea></div><button class="btn w ghost" data-close="1">Закрыть</button>')}
var SHEET_FOCUS=null;
function sheet(h){if(!$('ov').firstChild)SHEET_FOCUS=document.activeElement;$('ov').innerHTML='<div class="ov" data-bg="1"><section class="sheet glass" role="dialog" aria-modal="true" aria-label="Daruv" tabindex="-1">'+h+'</section></div>';['shell','tabs','view','adm','mus'].forEach(function(k){$(k).inert=true});document.body.style.overflow='hidden';$('ov').querySelector('.sheet').focus()}
function closeSheet(){$('ov').innerHTML='';['shell','tabs','view','adm','mus'].forEach(function(k){$(k).inert=false});$('shell').inert=$('view').classList.contains('on')||$('adm').classList.contains('on');$('tabs').inert=$('shell').inert;$('mus').inert=$('shell').inert;document.body.style.overflow='';if(SHEET_FOCUS&&SHEET_FOCUS.isConnected)SHEET_FOCUS.focus();SHEET_FOCUS=null}
function post(path,body){return fetch(path,{method:'POST',headers:{'X-Init':INIT,'Content-Type':'application/json'},body:JSON.stringify(body)}).then(function(r){return r.json().then(function(j){if(!r.ok)throw j;return j})})}
function api(path){return fetch(path,{headers:{'X-Init':INIT}}).then(function(r){if(!r.ok)throw r.status;return r.json()})}
function au(){return '&a='+encodeURIComponent(INIT)}
function hue(s){var h=0;s=String(s);for(var i=0;i<s.length;i++)h=(h*31+s.charCodeAt(i))%360;return h}
function avatar(name,id,src){var h=hue(id||name),l=(String(name).replace(/[@]/g,'').trim()[0]||'?').toUpperCase();return '<div class="av" style="background:linear-gradient(145deg,hsl('+h+',24%,40%),hsl('+(h+28)%360+',28%,22%))"><span>'+esc(l)+'</span>'+(src?'<img src="'+esc(src)+'" alt="" onerror="this.remove()">':'')+'</div>'}
function countText(n){var a=n%10,b=n%100;return n+' '+(a===1&&b!==11?'команда':a>=2&&a<=4&&(b<12||b>14)?'команды':'команд')}
function daysText(n){var a=n%10,b=n%100;return n+' '+(a===1&&b!==11?'день':a>=2&&a<=4&&(b<12||b>14)?'дня':'дней')}
function empty(ic,title,text,extra){return '<div class="empty glass"><div class="big">'+icon(ic,26)+'</div><h3>'+esc(title)+'</h3><p>'+esc(text)+'</p>'+(extra||'')+'</div>'}

/* Availability filtering also applies while searching; categories stay meaningful. */
function commandPreview(c){
 var cmd=c[1].split(' ')[0],specific={
 '.tr':['.tr en Привет','Hello!','type'],
 '.tts':['.tts Привет!','▂▅▆▃▇▂  0:02','chat'],'.stt':['.stt','Голосовое, на которое ты ответил, появится в чате текстом','type'],
 '.time':['.time токио','Местные дата и время в Токио','clock'],
 '.pass':['.pass','Пароль в личном чате','lock'],





 '.dl':['.dl https://youtu.be/…','Бот отправляет скачанное видео или ссылку на большой файл','download'],





 '.mute':['.mute 10m','На 10 минут новые сообщения собеседника удаляются','clock'],
 '.unmute':['.unmute','Мут снят. Собеседник снова может писать','chat'],
 '.stop':['.stop','Текущая анимация остановлена','check'],
 '.clear':['.clear 10','Удаляет до 10 последних доступных сообщений','trash'],
 '.react':['.react 🔥','На новое сообщение ставится 🔥','heart'],
 '.save':['.save','Сообщение, на которое ты ответил, приходит тебе в личку с ботом','download'],


 '.antimute':['.antimute','Если твоё сообщение быстро удалят, бот попробует вернуть его один раз','shield'],
 '.export':['.export','В личку приходит файл с историей этого чата','download'],

 '.photo':['.photo','В чате появится ссылка, по которой собеседник может отправить селфи','chat'],
 '.geo':['.geo','В чате появится ссылка, по которой собеседник может поделиться геопозицией','chat'],
 '.fake':['.fake typing','Собеседник видит статус «печатает…»','chat'],
 '.dox':['.dox Саша','Появится шуточная анимация вымышленного поиска','sparkles'],
 '.snos':['.snos','Появится шуточная анимация вымышленной жалобы','sparkles'],
 '.spam':['.spam Привет!','Daruv меняет одно сообщение. Остановка: .stop','sparkles'],
 '.haha':['.haha','Запускается серия «ХАХА»','chat'],
 '.troll':['.troll','В чате появятся шуточные подколы','chat']
 };
 var v=specific[cmd]||[c[4][0],c[3],GI[c[0]]];
 return '<div class="cmd-preview" aria-label="Иллюстрация команды: '+esc(v[1])+'"><div class="cmd-preview-head"><span>Пример</span><span><i></i> Daruv</span></div><div class="demo-flow" aria-hidden="true"><div class="demo-request">'+esc(v[0])+'</div><div class="demo-result">'+icon(v[2],16)+'<span>'+esc(v[1])+'</span></div></div></div>';
}
function homeAutoPayload(raw){
 var t=String(raw==null?'':raw).trim();
 return {section:'home',manual:false,inactive:false,delayed:!!t,text:t,delay_minutes:5};
}
function homeAutoText(d){
 var m=d.mode||{};
 return d.afk?String(d.afk_text||m.text||''):m.inactive||m.delayed?String(m.text||''):'';
}
function homeAutoMarkup(d){
 return '<h4>Автоответчик</h4><form id="home-auto-form"><label class="sr-only" for="home-text">Текст автоответа</label><textarea id="home-text" maxlength="500" aria-describedby="home-hint" placeholder="Напиши автоответ…">'+esc(homeAutoText(d))+'</textarea><p class="home-hint" id="home-hint">Через 5 минут без ответа. Пустое поле — выключить.</p><button class="btn w" id="home-save" type="submit">Сохранить</button></form>';
}
function renderCmds(){
  var q=$('q').value.trim().toLowerCase(),out='';
  $('clear-search').classList.toggle('hidden',!q);
  Object.keys(G).forEach(function(g){
    var items=C.filter(function(c){return c[0]===g&&(FILT==='plus')===!!c[5]&&(!q||(c[1]+' '+c[2]+' '+c[3]+' '+c[4].join(' ')).toLowerCase().indexOf(q)>-1)});
    if(!items.length)return;
    out+='<div class="gt"><span>'+esc(G[g])+'</span><b>'+items.length+'</b></div>';
    items.forEach(function(c){var pl=!!c[5],id=c[1],cmd=id.split(' ')[0],open=OPEN===id,domid='detail-'+cmd.slice(1);
      out+='<article class="card glass'+(open?' open':'')+'"><div class="ch"><button class="command-open" data-o="'+esc(id)+'" aria-expanded="'+open+'" aria-controls="'+domid+'"><span class="ic'+(pl?' pl':'')+'" aria-hidden="true">'+icon(({mod:'shield',dl:'download',auto:'clock',privacy:'lock',tools:'sliders',txt:'type',fun:'heart',fx:'sparkles'})[g]||'grid',18)+'</span><span class="ci"><span class="cn">'+esc(id)+'<span class="tag'+(pl?' pl':'')+'">'+(pl?'PLUS':esc(c[2]))+'</span></span><span class="cs" style="display:block">'+esc(c[3])+'</span></span></button><button class="cp" data-c="'+esc(cmd)+'" aria-label="Скопировать '+esc(cmd)+'">'+icon('copy',17)+'</button></div><div class="cb" id="'+domid+'">'+(open?commandPreview(c):'')+'<div class="chips">'+c[4].map(function(e){return '<button class="chip" data-c="'+esc(e)+'" aria-label="Скопировать пример: '+esc(e)+'">'+esc(e)+'</button>'}).join('')+'</div><div class="al">Также: <code>'+esc(c[2])+'</code>'+(pl?' · доступно с Daruv Plus':' · бесплатно')+'</div></div></article>';
    });
  });
  $('list').innerHTML=out||empty('search','Ничего не найдено','Попробуй другое слово или переключи доступность команд.');
}

/* Background music retains the user's saved preference. */
var BGM=null,MPREF='1';try{MPREF=localStorage.getItem('daruv_mus')||'1'}catch(e){}
function musUI(){var on=!!BGM&&!BGM.paused;$('mus').classList.toggle('play',on);$('mus').setAttribute('aria-pressed',String(on));$('mus').setAttribute('aria-label',on?'Выключить музыку':'Включить музыку')}
function musPlay(){if(!BGM||!BGM.getAttribute('src'))return;var p=BGM.play();if(p&&p.catch)p.catch(function(){})}
function musSetup(m){BGM=BGM||$('bgm');if(!m){try{BGM.pause()}catch(e){}BGM.removeAttribute('src');BGM.removeAttribute('data-v');$('mus').classList.add('hidden');musUI();return}if(BGM.getAttribute('data-v')!==String(m.v)){BGM.src='/api/music?v='+encodeURIComponent(m.v)+au();BGM.setAttribute('data-v',m.v);BGM.volume=.6}$('mus').classList.remove('hidden');musUI()}
function musToggle(){if(!BGM)return;if(BGM.paused){MPREF='1';musPlay()}else{MPREF='0';BGM.pause()}try{localStorage.setItem('daruv_mus',MPREF)}catch(e){}}
function firstTap(e){var t=e.target;if(MPREF==='1'&&BGM&&BGM.paused&&BGM.getAttribute('src')&&!(t.closest&&t.closest('#mus')))musPlay()}
function renderAdminCards(){var m=ME&&ME.music;$('amusic').innerHTML='<div class="sbt"><b>'+icon('music',17)+'Музыка</b><span class="pill'+(m?' on':'')+'">'+(m?'Добавлена':'Нет трека')+'</span></div><div class="mut" style="margin-top:10px">'+(m?esc(m.name):'Фоновый трек для приложения. MP3, M4A, OGG или WAV до 12 МБ.')+'</div><div class="grid2" style="margin:15px 0 0"><button class="btn sm white" data-mus="add">'+(m?'Заменить трек':'Добавить трек')+'</button>'+(m?'<button class="btn sm ghost" data-mus="del">Удалить</button>':'')+'</div>'}
function refreshMe(){return api('/api/me').then(function(d){ME=d;musSetup(d.music);if(TAB==='me')renderMe();renderAdminCards()})}
function musUpload(f){if(!f)return;if(f.size>12*1048576){toast('Файл больше 12 МБ');return}toast('Загружаю музыку…');fetch('/api/admin/music?name='+encodeURIComponent(f.name.slice(0,80)),{method:'POST',headers:{'X-Init':INIT,'Content-Type':'application/octet-stream'},body:f}).then(function(r){return r.json().then(function(j){if(!r.ok)throw j;return j})}).then(function(){toast('Музыка добавлена');loadStorage();return refreshMe()}).catch(function(e){toast(e&&e.error==='format'?'Нужен MP3, M4A, OGG или WAV':e&&e.error==='too_big'?'Файл больше 12 МБ':'Не удалось загрузить музыку')})}
function musRemove(){function go(){post('/api/admin/music/delete',{}).then(function(){toast('Музыка удалена');loadStorage();return refreshMe()}).catch(function(){toast('Не получилось удалить музыку')})}if(tg&&tg.showConfirm){try{tg.showConfirm('Убрать музыку из приложения?',function(y){if(y)go()});return}catch(e){}}go()}

/* Admin storage and backups. These controls are only opened by an admin. */
var MAKING_BACKUP=false;
function loadStorage(){return api('/api/admin/storage').then(function(d){
  var good=d.configured_for_persistence&&d.database_exists&&d.integrity==='ok',state=d.configured_for_persistence?'Папка хранилища настроена':'Папка хранилища не настроена',last=d.latest_backup?new Date(d.latest_backup*1000).toLocaleString('ru',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}):'Пока нет';
  $('storage-card').innerHTML='<div class="sbt"><b>'+icon('storage',17)+'Хранилище</b><span class="pill'+(good?' on':'')+'">'+(d.integrity==='ok'?'База проверена':'Нужна проверка')+'</span></div><div class="storage-meta '+(good?'storage-state':'storage-error')+'">'+icon(good?'check':'shield',14)+state+'</div><div class="storage-metrics"><div><b>'+esc(d.users)+'</b><span>Пользователей</span></div><div><b>'+esc(d.active_subscriptions)+'</b><span>Подписок</span></div><div><b>'+esc(d.custom_photos)+'</b><span>Своих фото</span></div></div>'+(d.warning?'<div class="notice">'+esc(d.warning)+'</div>':'')+'<p class="mut">Резервная копия включает базу данных и загруженную музыку.</p><div class="storage-meta">'+icon('clock',13)+'Последняя копия: '+esc(last)+'</div>'+(d.needs_backup?'<div class="notice">Создай свежую копию, чтобы сохранить текущее состояние.</div>':'')+'<button class="btn white w sm" data-backup-create="1"'+(MAKING_BACKUP?' disabled':'')+'>'+icon('download',16)+(MAKING_BACKUP?'Создаю копию…':'Скачать свежую копию')+'</button><button class="link-button" style="width:100%;margin-top:5px" data-backups="1">Все резервные копии · '+esc(d.backup_count||0)+'</button>';
}).catch(function(){$('storage-card').innerHTML='<div class="sbt"><b>'+icon('storage',17)+'Хранилище</b></div><p class="mut">Не удалось получить состояние хранилища.</p><button class="btn sm ghost w" data-storage-retry="1">Повторить</button>'})}
function createBackup(btn){if(MAKING_BACKUP)return;MAKING_BACKUP=true;if(btn){btn.disabled=true;btn.textContent='Создаю копию…'}post('/api/admin/backup/create',{}).then(function(d){return downloadBackup(d.name)}).catch(function(){toast('Не удалось создать резервную копию')}).finally(function(){MAKING_BACKUP=false;loadStorage();if(!$('abackuplist').classList.contains('hidden'))loadBackups()})}
function loadBackups(){var box=$('abackuplist');box.classList.remove('hidden');box.innerHTML='<div class="mut">Загружаю список…</div>';api('/api/admin/backups').then(function(d){var files=d.files||[];box.innerHTML=files.length?files.map(function(f){return '<div class="row glass backup-row"><div class="rm"><div class="rn">'+esc(f.name)+'</div><div class="rl">'+esc(f.created)+' · '+esc(f.size_mb)+' МБ</div></div><button class="btn sm ghost" data-backup-download="'+esc(f.name)+'" aria-label="Скачать '+esc(f.name)+'">'+icon('download',17)+'</button></div>'}).join(''):'<p class="mut">Резервных копий пока нет. Создай первую кнопкой выше.</p>'}).catch(function(){box.innerHTML='<p class="mut">Не удалось загрузить список копий.</p>'})}
function downloadBackup(name){return fetch('/api/admin/backup?name='+encodeURIComponent(name),{headers:{'X-Init':INIT}}).then(function(r){if(!r.ok)throw r.status;return r.blob()}).then(function(blob){var url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;document.body.appendChild(a);a.click();a.remove();setTimeout(function(){URL.revokeObjectURL(url)},1500);toast('Скачивание началось')}).catch(function(){toast('Не удалось скачать резервную копию')})}
var AT=null,ADMIN_REQUEST=0;
function openAdmin(){if(!ME||!ME.admin)return;renderAdminCards();$('adm').classList.add('on');$('adm').setAttribute('aria-hidden','false');$('tabs').classList.add('hide');$('tabs').inert=true;$('shell').inert=true;$('mus').inert=true;$('aback').focus();try{tg.BackButton.show()}catch(e){}loadAdmin();loadStorage()}
function uname(u){return u.name||(u.username?'@'+u.username:'ID '+u.id)}
function loadAdmin(){var req=++ADMIN_REQUEST;api('/api/admin/users?q='+encodeURIComponent($('aq').value.trim())).then(function(d){if(req!==ADMIN_REQUEST)return;var s=d.stats;$('astats').innerHTML=[['Пользователи',s.users],['Подключили бота',s.connected],['С Daruv Plus',s.plus],['Оплачено',s.stars+' ★']].map(function(x){return '<div class="stat glass"><span class="mut">'+x[0]+'</span><b>'+esc(x[1])+'</b></div>'}).join('');AT=d.users;$('alist').innerHTML=d.users.map(function(u){return '<button class="row glass" data-user="'+u.id+'">'+avatar(uname(u),u.id,'')+'<span class="rm"><span class="rt"><span class="rn">'+esc(uname(u))+'</span><span class="rd">'+(u.plus.state==='none'?'':'Plus')+'</span></span><span class="rl">'+(u.username?'@'+esc(u.username)+' · ':'')+'ID '+u.id+' · '+u.balance+' ★</span></span></button>'}).join('')||empty('users','Никого не нашли','Попробуй поиск по ID или имени.')}).catch(function(){if(req===ADMIN_REQUEST)$('alist').innerHTML=empty('signal','Не удалось загрузить','Проверь соединение и попробуй ещё раз.')})}
function userSheet(id){var u=(AT||[]).filter(function(x){return x.id==id})[0];if(!u)return;var st=u.plus.state==='forever'?'Безлимит':u.plus.state==='active'?'Plus до '+new Date(u.plus.until*1000).toLocaleDateString('ru'):'Plus выключен';function b(a,t,c,v){return '<button class="btn sm '+(c||'ghost')+'" data-act="'+a+'" data-id="'+u.id+'"'+(v?' data-v="'+v+'"':'')+'>'+t+'</button>'}sheet('<h3>'+esc(uname(u))+'</h3><div class="mut">ID '+u.id+(u.username?' · @'+esc(u.username):'')+'<br>'+st+' · баланс '+u.balance+' ★ · потрачено '+u.spent+' ★</div><div class="grid2">'+b('grant','+7 дней','ghost','7')+b('grant','+30 дней','ghost','30')+b('grant','Безлимит','white','-1')+b('revoke','Снять Plus')+'</div><label class="sr-only" for="amt">Сумма звёзд для баланса</label><input class="inp" id="amt" inputmode="numeric" placeholder="Сумма звёзд для баланса"><div class="grid2">'+b('add','Начислить','white')+b('sub','Списать')+'</div><button class="btn w ghost" data-close="1">Закрыть</button>')}
function adminAct(el){var a=el.getAttribute('data-act'),id=+el.getAttribute('data-id'),v=+(el.getAttribute('data-v')||0);if(a==='add'||a==='sub'){v=parseInt($('amt').value,10);if(!(v>0)){toast('Введи сумму');return}}function go(){el.disabled=true;post('/api/admin/action',{action:a,user_id:id,value:v}).then(function(d){AT=(AT||[]).map(function(x){return x.id===id?d.user:x});userSheet(id);toast('Готово');loadAdmin();loadStorage()}).catch(function(){el.disabled=false;toast('Не получилось выполнить действие')})}if((a==='revoke'||a==='sub')&&tg&&tg.showConfirm){try{tg.showConfirm(a==='revoke'?'Снять Plus?':'Списать '+v+' ★?',function(y){if(y)go()});return}catch(e){}}go()}

/* Chats and saved messages. */
function fmtT(ts){var d=new Date(ts*1000),n=new Date();if(d.toDateString()===n.toDateString())return d.toLocaleTimeString('ru',{hour:'2-digit',minute:'2-digit'});return d.toLocaleDateString('ru',{day:'numeric',month:'short'})}
var TL={photo:'Фото',video:'Видео',voice:'Голосовое',video_note:'Кружок',audio:'Аудио',document:'Файл',sticker:'Стикер',animation:'GIF',other:'Сообщение'};
function lastText(m){return m.t?m.t:(TL[m.k]||'Сообщение')}
function locked(){return empty('lock','Сохрани важное с Plus','Переписка, удалённые и изменённые сообщения из подключённых чатов — в одном месте.','<button class="btn" data-pay="1">Купить Daruv Plus</button>')}
var CHAT_FETCH=null,CHAT_LOADED=0,CHAT_EPOCH=0;
var recentThreads=new Map();
function rememberThread(id,html,chat){
  recentThreads.delete(id);
  recentThreads.set(id,{html:html,ts:Date.now(),deleted:chat.del||0,last:chat.last&&chat.last.ts});
  if(recentThreads.size>3)recentThreads.delete(recentThreads.keys().next().value);
}
function loadChats(force){if(CHAT_FETCH&&!force)return CHAT_FETCH;if(!force&&Date.now()-CHAT_LOADED<12000)return;var epoch=++CHAT_EPOCH;if(!CHAT_LOADED)$('chats').innerHTML='<div class="skeleton" aria-label="Загрузка чатов"></div><div class="skeleton" aria-hidden="true"></div><div class="skeleton" aria-hidden="true"></div>';CHAT_FETCH=api('/api/chats').then(function(d){if(epoch!==CHAT_EPOCH)return;CHAT_LOADED=Date.now();CHATS=d.chats||[];if(d.locked){recentThreads.clear();$('chats').innerHTML=locked();return}if(!CHATS.length){$('chats').innerHTML=empty('chat','Здесь будут твои чаты','Сообщения из подключённых чатов появятся здесь, когда Daruv их сохранит.');return}$('chats').innerHTML=CHATS.map(function(c){var m=c.last||{},nm=c.name||(c.username?'@'+c.username:'ID '+c.id);return '<button class="row glass" data-chat="'+c.id+'">'+avatar(nm,c.id,'/api/avatar?id='+c.id+au())+'<span class="rm"><span class="rt"><span class="rn">'+esc(nm)+'</span><span class="rd">'+(m.ts?fmtT(m.ts):'')+'</span></span><span class="rl'+(m.d?' del':'')+'">'+(m.d?icon('trash',12)+'Сообщение удалено':(m.o?'<span style="color:var(--pink2)">Ты:</span>':'')+esc(lastText(m)))+(newDel(c)?'<span class="bdg" aria-label="Новых удалённых сообщений: '+newDel(c)+'">'+newDel(c)+'</span>':'')+'</span></span></button>'}).join('')}).catch(function(){if(epoch!==CHAT_EPOCH||CHAT_LOADED)return;$('chats').innerHTML=empty('signal',INIT?'Не удалось загрузить':'Открой через Telegram',INIT?'Проверь соединение и попробуй снова.':'Чаты доступны в Mini App внутри бота.','<button class="btn ghost" data-reload-chats="1">Повторить</button>')}).finally(function(){if(epoch===CHAT_EPOCH)CHAT_FETCH=null});return CHAT_FETCH}
var SEEN={},CHAT_REQUEST=0;try{SEEN=JSON.parse(localStorage.getItem('daruv_seen')||'{}')||{}}catch(e){SEEN={}}
function newDel(c){return Math.max(0,(c.del||0)-(SEEN[c.id]||0))}
function markSeen(id){var c=(CHATS||[]).filter(function(x){return x.id==id})[0];if(!c)return;SEEN[c.id]=c.del||0;try{localStorage.setItem('daruv_seen',JSON.stringify(SEEN))}catch(e){}var b=document.querySelector('[data-chat="'+id+'"] .bdg');if(b)b.remove()}
function openChat(id){var req=++CHAT_REQUEST,c=(CHATS||[]).filter(function(x){return x.id==id})[0]||{id:id},nm=c.name||(c.username?'@'+c.username:'ID '+id);$('vav').innerHTML=avatar(nm,id,'/api/avatar?id='+id+au());$('vn').textContent=nm;$('vs').textContent=c.username?'@'+c.username:'Сохранённая переписка';$('peer-open').dataset.peer=id;var cached=recentThreads.get(id),eligible=ME&&ME.plus&&ME.plus.state!=='none'&&(!ME.plus.until||ME.plus.until<0||ME.plus.until*1000>Date.now());if(!eligible||!cached||Date.now()-cached.ts>12000||cached.deleted!==(c.del||0)||cached.last!==(c.last&&c.last.ts))cached=null;$('msgs').innerHTML=cached?cached.html:'<div class="day">Загружаю сообщения…</div>';$('view').classList.add('on');$('view').setAttribute('aria-hidden','false');$('tabs').classList.add('hide');$('tabs').inert=true;$('shell').inert=true;$('mus').inert=true;$('back').focus();hap();try{tg.BackButton.show()}catch(e){}if(cached){$('msgs').scrollTop=1e9;return}api('/api/chat?id='+id).then(function(d){if(req!==CHAT_REQUEST)return;markSeen(id);var h='',day='';(d.messages||[]).forEach(function(m){var dd=new Date(m.ts*1000).toLocaleDateString('ru',{day:'numeric',month:'long'});if(dd!==day){day=dd;h+='<div class="day">'+dd+'</div>'}var src='/api/file?c='+id+'&m='+m.id+au(),media='';if(m.f){if(m.k==='photo'||m.k==='sticker')media='<img class="'+(m.k==='sticker'?'stk':'')+'" src="'+src+'" alt="'+(TL[m.k]||'Изображение')+'" onerror="this.outerHTML=\'<span class=fl>Изображение недоступно</span>\'">';else if(m.k==='video'||m.k==='animation'||m.k==='video_note')media='<video src="'+src+'" controls playsinline preload="metadata"></video>';else if(m.k==='voice'||m.k==='audio')media='<audio src="'+src+'" controls preload="none"></audio>';else media='<a class="fl" download href="'+esc(src)+'">Скачать файл</a>'}else if(m.k!=='text')media='<span class="fl">'+(TL[m.k]||'')+'</span>';var tm=new Date(m.ts*1000).toLocaleTimeString('ru',{hour:'2-digit',minute:'2-digit'});h+='<div class="b '+(m.o?'out':'in')+(m.d?' dl':'')+'"'+(m.t?' data-msg="'+esc(m.t)+'"':'')+'>'+(m.d?'<div class="dh">'+icon('trash',12)+'Сообщение удалено</div>':'')+'<div class="tx">'+media+(m.k==='sticker'&&m.f?'':esc(m.t))+'</div><span class="mt">'+(m.e?'изм. · ':'')+tm+'</span></div>'});$('msgs').innerHTML=h||'<div class="day">Сообщений пока нет</div>';rememberThread(id,$('msgs').innerHTML,c);$('msgs').scrollTop=1e9}).catch(function(e){if(req!==CHAT_REQUEST)return;$('msgs').innerHTML=e===403?locked():empty('signal','Не удалось загрузить','Вернись в список чатов и попробуй ещё раз.')})}
async function openPeer(id){
 var c=(CHATS||[]).find(x=>x.id==id);if(!c)return;
 sheet('<h3>Собеседник</h3><section aria-label="Карточка собеседника" class="peer-details" id="peer-card"></section><div class="peer-actions"><button type="button" class="btn ghost w" id="peer-telegram" hidden>Открыть в Telegram</button><button type="button" class="btn ghost w" data-close="1">К переписке</button></div>');
 var node=$('peer-card'),telegram=$('peer-telegram'),panel=node.closest('.sheet');
 panel.classList.add('peer-sheet');panel.setAttribute('aria-label','Профиль собеседника');
 function draw(d){
   var username=String(d.username||'').trim().replace(/^@/,'');
   if(!/^[a-zA-Z0-9_]{3,32}$/.test(username))username='';
   var name=String(d.name||'').trim()||(username?'@'+username:'Собеседник');
   var bio=String(d.bio||'').trim();
   node.innerHTML='<header class="peer-identity">'+avatar(name,id,'/api/avatar?id='+id+au())+
    '<div class="peer-identity-text"><h3>'+esc(name)+'</h3>'+
    (username&&name.toLowerCase()!==('@'+username).toLowerCase()?'<span class="peer-handle">@'+esc(username)+'</span>':'')+'</div></header>'+
    (bio?'<section class="peer-bio"><h4>О себе</h4><p>'+esc(bio)+'</p></section>':'');
   telegram.hidden=!username||!tg||!tg.openTelegramLink;
   telegram.onclick=telegram.hidden?null:function(){tg.openTelegramLink('https://t.me/'+username)};
 }
 draw(c);
 try{var d=await api('/api/peer?id='+encodeURIComponent(id));if(node.isConnected)draw(d)}
 catch(e){/* Keep the compact chat data if the optional bio is unavailable. */}
}
function closeChat(){CHAT_REQUEST++;$('view').classList.remove('on');$('adm').classList.remove('on');$('view').setAttribute('aria-hidden','true');$('adm').setAttribute('aria-hidden','true');$('tabs').classList.remove('hide');$('tabs').inert=false;$('shell').inert=false;$('mus').inert=false;try{tg.BackButton.hide()}catch(e){}var b=document.querySelector('#tabs button.on');if(b)b.focus()}

/* Profile, plans and Telegram Stars payment. */
function loadMe(){return api('/api/me').then(function(d){if(d.rules_accepted===false){location.replace('/rules?entry=app'+location.hash);return}if(ME&&ME.plus&&d.plus&&ME.plus.state!==d.plus.state){CHAT_EPOCH++;CHAT_FETCH=null;CHAT_LOADED=0;CHATS=null;recentThreads.clear();$('chats').innerHTML=''}ME=d;musSetup(d.music);renderMe();syncPrefs();if(!CHAT_FETCH&&!CHAT_LOADED&&d.plus&&d.plus.state!=='none')loadChats()}).catch(function(){var u=tg&&tg.initDataUnsafe&&tg.initDataUnsafe.user;ME=u?{name:u.first_name,username:u.username,photo:u.photo_url,id:u.id,plus:{state:'none'},offline:true}:null;renderMe()})}
function renderMe(){
  var d=ME;if(!d){$('me').innerHTML=empty('signal','Открой через Telegram','Твой профиль и подписка доступны в Mini App внутри бота.');return}
  var p=d.plus||{state:'none'},nm=d.name||'Пользователь',pill,big,mut,pc=0,btn;
  if(p.state==='forever'){pill='<span class="pill pk">✦ Навсегда</span>';big='Твой безлимит';mut='Подписка не заканчивается';pc=100;btn=''}
  else if(p.state==='active'){pill='<span class="pill on">Активна</span>';big='Ещё '+(p.until*1000-Date.now()<86400000?Math.max(1,Math.ceil((p.until*1000-Date.now())/60000))+' мин':daysText(p.days));mut='до '+new Date(p.until*1000).toLocaleDateString('ru',{day:'numeric',month:'long',year:'numeric'});pc=Math.max(4,Math.min(100,p.days/30*100));btn='Продлить Plus'}
  else{pill='<span class="pill">Не активна</span>';big='Plus выключен';mut='Открой удалёнки, чаты и все команды';btn='Купить Daruv Plus'}
  $('me').innerHTML='<div class="pf glass">'+avatar(nm,d.id,d.photo)+'<h2>'+esc(nm)+'</h2><div class="nk">'+(d.username?'@'+esc(d.username):'ID '+esc(d.id))+'</div></div>'+
  (d.offline?'<div class="notice">Не удалось обновить профиль и подписку. Попробуй ещё раз.</div><button class="btn ghost w" data-reload-me="1">Обновить профиль</button>':'<div class="sb glass"><div class="sbt"><b style="font-size:17px">Daruv Plus</b>'+pill+'</div><div class="big2">'+big+'</div><div class="mut">'+mut+'</div><div class="bar" aria-hidden="true"><i style="width:'+pc+'%"></i></div>'+(btn?'<button class="btn w" data-pay="1">'+btn+'</button>':'')+'</div><div class="stats"><div class="stat glass"><span class="mut">Баланс</span><b>'+(d.balance||0)+' ★</b></div><div class="stat glass"><span class="mut">Сохранено чатов</span><b>'+(d.chats||0)+'</b></div></div>')+
  '<div class="profile-actions">'+(!d.offline&&d.bot?'<button class="btn ghost w" data-invite="1">Пригласить друга · +1 день Plus</button>':'')+
  (d.admin?'<button class="btn white w" data-admin="1">'+icon('shield',18)+'Админ-панель</button>':'')+'</div>';
}
var PAYING=false;
function showPlans(){var p=ME&&ME.prices;if(!p){api('/api/me').then(function(d){ME=d;showPlans()}).catch(function(){toast('Открой приложение через Telegram')});return}if(INIT)post('/api/shop/open',{}).catch(()=>{});var save=Math.round((1-(p['30d']/30)/(p['7d']/7))*100);function row(k,t,s,hit){return '<button class="plan glass'+(hit?' hit':'')+'" data-buy="'+k+'"><span><b>'+t+'</b><span class="mut">'+s+'</span></span><span class="pr">'+esc(p[k])+' ★</span></button>'}sheet('<h3>Daruv Plus</h3><div class="mut">Выбери удобный срок.<br>Оплата звёздами Telegram.</div><div class="plan-stack">'+row('unlimited','Безлимит навсегда','Один платёж. Все возможности Plus.',1)+row('30d','30 дней',save>0?'На '+save+'% выгоднее за день, чем 7 дней':'Plus на месяц')+row('7d','7 дней','Познакомиться с Plus')+'</div><div class="plan-actions"><button class="btn w ghost" data-feedback-open>Что помешало выбрать Plus?</button><button class="btn w ghost" data-close="1">Вернуться</button></div>')}
function buy(plan){if(PAYING)return;if(!tg||!tg.openInvoice){toast('Обнови Telegram, чтобы оплатить');return}PAYING=true;toast('Открываю оплату…');post('/api/invoice',{plan:plan}).then(function(d){try{tg.openInvoice(d.link,function(st){PAYING=false;if(st==='paid'){closeSheet();toast('Оплачено. Обновляю Plus…');var n=0,old=JSON.stringify(ME&&ME.plus);(function poll(){setTimeout(function(){api('/api/me').then(function(m){ME=m;if(TAB==='me')renderMe();if(JSON.stringify(m.plus)!==old){CHAT_LOADED=0;loadChats(true)}else if(++n<6)poll()}).catch(function(){})},1500)})()}else if(st==='failed')toast('Оплата не прошла')})}catch(e){PAYING=false;toast('Не удалось открыть оплату')}}).catch(function(){PAYING=false;toast('Не удалось создать счёт')})}

/* Navigation and accessible interactions. */
function setTab(t){if(['home','chats','me'].indexOf(t)<0||t===TAB)return;TAB=t;['home','chats','me'].forEach(function(k,i){$('p-'+k).classList.toggle('hidden',k!==t);var b=document.querySelectorAll('#tabs button')[i];b.classList.toggle('on',k===t);if(k===t){b.setAttribute('aria-current','page');$('ind').style.transform='translateX('+i*100+'%)'}else b.removeAttribute('aria-current')});window.scrollTo(0,0);hap();if(t==='chats')loadChats();if(t==='me')loadMe();}

function messageStyleCatalog(){
 return {natural:['Без стиля','◯'],funny:['Смешной','🤣'],cute:['Милый','💕'],confident:['Уверенный','😎'],cold:['Холодный','🧊'],kind:['Добрый','🫶'],smart:['Умный','🧠'],beautiful:['Красивый','✨'],bold:['Дерзкий','🔥'],lazy:['Ленивый','💤'],gentle:['Нежный','🌸'],bold_raw:['Дерзкий с матом','🤬']};
}
var STYLE_DEMOS=/* DARUV_STYLE_PREVIEW */{};
function messageStyleChoices(){var c=messageStyleCatalog(),r={};Object.keys(c).forEach(function(k){r[k]=c[k][0]});return r}
function savedMessageStyle(){
 var key=ME&&ME.preferences&&ME.preferences.outgoing_style;
 return messageStyleChoices()[key]?key:'natural';
}
function syncStyleLabel(){var el=$('home-style-label');if(el)el.textContent=messageStyleChoices()[savedMessageStyle()]+' · без ИИ'}
function styleRow(k,style){
 var c=messageStyleCatalog()[k],on=k===style;
 if(!c)return '';
 return '<button type="button" class="style-choice" data-style-choice="'+esc(k)+'" aria-pressed="'+on+'"><span class="style-emoji" aria-hidden="true">'+esc(c[1])+'</span><span class="style-card-copy"><span class="style-card-head">'+esc(c[0])+'</span><span class="style-bubble">'+esc(STYLE_DEMOS[k]||STYLE_DEMOS.natural||"")+'</span></span><span class="style-select-label">'+(on?'✓ Выбран':'Выбрать')+'</span></button>';
}
function openMessageStyle(){
 var choices=messageStyleCatalog(),style=savedMessageStyle();
 sheet('<div class="style-sheet-title"><h3>Стиль сообщения</h3><button type="button" class="sheet-done style-reset" id="style-reset"'+(style==='natural'?' disabled':'')+'>Убрать</button><button type="button" class="sheet-done style-close" data-close="1" aria-label="Закрыть">×</button></div><p class="style-heading-note">Стиль оформляет твои исходящие, не заменяя слова. Мат добавляется только в стиле «Дерзкий с матом».</p><div class="style-choices" id="style-choices">'+Object.keys(choices).map(function(k){return styleRow(k,style)}).join('')+'</div>');
 var panel=$('ov').querySelector('.sheet');panel.classList.add('daruv-style-sheet');
 var reset=$('style-reset'),list=$('style-choices'),busy=false;
 var buttons=Array.prototype.slice.call(list.querySelectorAll('button[data-style-choice]'));
 function update(){
   reset.disabled=busy||style==='natural';
   buttons.forEach(function(b){var on=b.dataset.styleChoice===style,action=b.querySelector('.style-select-label');b.disabled=busy;b.setAttribute('aria-pressed',String(on));if(action)action.textContent=on?'✓ Выбран':'Выбрать'});
 }
 async function choose(k){
   if(busy||!choices[k]||k===style)return;
   if(!INIT||!ME||ME.offline){toast('Открой Mini App через Telegram');return}
   busy=true;update();
   try{
     var d=await post('/api/preferences',{key:'outgoing_style',value:k});
     if(ME)ME.preferences=Object.assign({},ME.preferences,{outgoing_style:d.outgoing_style});
     style=d.outgoing_style;syncStyleLabel();
     toast(style==='natural'?'Стиль выключен':'Стиль включён для исходящих');
   }catch(e){toast('Не удалось сохранить стиль')}
   finally{busy=false;if(panel.isConnected)update()}
 }
 buttons.forEach(function(b){b.onclick=function(){choose(b.dataset.styleChoice)}});
 reset.onclick=function(){choose('natural')};
 update();
}

document.addEventListener('click',function(e){var n=e.target.nodeType===1?e.target:e.target.parentElement;if(!n||!n.closest)return;var el;
  if(n.closest('[data-invite]')){var link='https://t.me/'+ME.bot+'?start=ref_'+ME.id;var share='https://t.me/share/url?url='+encodeURIComponent(link)+'&text='+encodeURIComponent('Подключай Daruv и попробуй Plus на час');if(tg&&tg.openTelegramLink)tg.openTelegramLink(share);else copy(link);return}
  if(el=n.closest('#peer-open')){openPeer(el.dataset.peer);return}
  if(n.closest('[data-style-open]')){openMessageStyle();return}
  if(n.closest('#open-reply')){openReply();return}
  if(n.closest('[data-close]')||n.getAttribute('data-bg')){closeSheet();return}
  if(el=n.closest('[data-mus]')){if(el.dataset.mus==='add')$('mfile').click();else musRemove();return}
  if(el=n.closest('[data-backup-create]')){createBackup(el);return}
  if(n.closest('[data-storage-retry]')){loadStorage();return}
  if(n.closest('[data-backups]')){loadBackups();return}
  if(n.closest('[data-feedback-open]')){
    var reasons=ME.feedback_reasons||{};
    sheet('<h3>Что помешало?</h3>'+Object.entries(reasons).map(([k,v])=>'<button class="btn w ghost" data-feedback="'+esc(k)+'">'+esc(v)+'</button>').join('')+'<button class="btn w" data-close="1">Закрыть</button>');return
  }
  if(el=n.closest('[data-feedback]')){
    el.disabled=true;post('/api/feedback',{reason:el.dataset.feedback}).then(()=>{closeSheet();toast('Спасибо. Ответ учтён.')}).catch(()=>{el.disabled=false;toast('Не удалось отправить ответ')});return
  }
  if(el=n.closest('[data-backup-download]')){downloadBackup(el.dataset.backupDownload);return}
  if(el=n.closest('[data-buy]')){hap('medium');buy(el.dataset.buy);return}
  if(el=n.closest('[data-act]')){hap('medium');adminAct(el);return}
  if(el=n.closest('[data-user]')){userSheet(el.dataset.user);return}
  if(n.closest('[data-admin]')){openAdmin();return}
  if(n.closest('#aback')||n.closest('#back')){closeChat();return}
  if(!n.closest('video,audio,img,a')&&(el=n.closest('[data-msg]'))){if(!String(getSelection()))copy(el.dataset.msg);return}
  if(el=n.closest('[data-c]')){copy(el.dataset.c,el);return}
  if(el=n.closest('[data-o]')){var id=el.dataset.o;OPEN=OPEN===id?null:id;hap();renderCmds();var updated=Array.prototype.find.call(document.querySelectorAll('[data-o]'),function(b){return b.dataset.o===id});if(updated)updated.focus({preventScroll:true});return}
  if(n.closest('[data-pay]')){hap('medium');showPlans();return}
  if(el=n.closest('[data-chat]')){openChat(el.dataset.chat);return}
  if(el=n.closest('#tabs button')){setTab(el.dataset.t);return}
  if(el=n.closest('#seg button')){FILT=el.dataset.f;document.querySelectorAll('#seg button').forEach(function(b){var on=b===el;b.classList.toggle('on',on);b.classList.toggle('pl',on&&FILT==='plus');b.setAttribute('aria-pressed',String(on))});hap();renderCmds();return}
  if(n.closest('#clear-search')){$('q').value='';renderCmds();$('q').focus();return}
  if(n.closest('[data-reload-chats]')){loadChats(true);return}
  if(n.closest('[data-reload-me]')){loadMe();return}
});
document.addEventListener('keydown',function(e){var s=$('ov').querySelector('.sheet');if(e.key==='Escape'){if(s)closeSheet();else if($('view').classList.contains('on')||$('adm').classList.contains('on'))closeChat()}if(s&&e.key==='Tab'){var f=Array.prototype.filter.call(s.querySelectorAll('button:not(:disabled),a[href],input,textarea,[tabindex="0"]'),function(x){return x.offsetParent!==null});if(!f.length){e.preventDefault();s.focus();return}var a=f[0],z=f[f.length-1];if(e.shiftKey&&(document.activeElement===a||document.activeElement===s)){e.preventDefault();z.focus()}else if(!e.shiftKey&&(document.activeElement===z||document.activeElement===s)){e.preventDefault();a.focus()}}});
$('q').addEventListener('input',renderCmds);
BGM=$('bgm');BGM.addEventListener('play',musUI);BGM.addEventListener('pause',musUI);
$('mus').addEventListener('click',musToggle);
$('mfile').addEventListener('change',function(){var f=this.files&&this.files[0];this.value='';musUpload(f)});
['click','touchend'].forEach(function(ev){document.addEventListener(ev,firstTap,true)});
document.addEventListener('visibilitychange',function(){document.documentElement.classList.toggle('paused',document.hidden);if(document.hidden){if(BGM&&!BGM.paused){BGM._was=1;BGM.pause()}}else if(BGM&&BGM._was){BGM._was=0;musPlay()}});
$('aq').addEventListener('input',function(){clearTimeout(this.h);this.h=setTimeout(loadAdmin,300)});
document.querySelectorAll('img.lg').forEach(function(i){i.src=LOGO});
document.querySelectorAll('[data-icon]').forEach(function(i){i.innerHTML=icon(i.dataset.icon,18)});
try{if((navigator.deviceMemory&&navigator.deviceMemory<=2)||(navigator.hardwareConcurrency&&navigator.hardwareConcurrency<=2))document.documentElement.classList.add('lite')}catch(e){}
try{tg.ready();tg.expand();tg.setHeaderColor('#111418');tg.setBackgroundColor('#111418');if(tg.setBottomBarColor)tg.setBottomBarColor('#111418');tg.disableVerticalSwipes&&tg.disableVerticalSwipes();tg.BackButton.onClick(function(){if($('ov').firstChild)closeSheet();else closeChat()})}catch(e){}
var replySave = null;
renderCmds();loadMe();syncStyleLabel();initUiGestures();

async function openReply(){
 sheet('<button class="reply-close" type="button" data-close aria-label="Закрыть">×</button><section id="home-auto"><h4>Автоответчик</h4><p role="status">Загрузка…</p></section>');
 var panel=$('home-auto');panel.closest('.sheet').classList.add('reply-sheet');
 try{
   if(replySave)await replySave.catch(function(){});
   var data=await api('/api/auto');
   if(!panel.isConnected)return;
   panel.innerHTML=homeAutoMarkup(data);
   var form=$('home-auto-form'),input=$('home-text'),button=$('home-save');
   form.onsubmit=async function(event){
     event.preventDefault();
     if(button.disabled)return;
     var payload=homeAutoPayload(input.value);
     button.disabled=input.disabled=true;
     replySave=post('/api/auto',payload);
     try{
       await replySave;
       if(panel.isConnected){closeSheet();toast(payload.delayed?'Автоответ сохранён':'Автоответ выключен')}
     }catch(e){if(panel.isConnected){button.disabled=input.disabled=false;toast('Не удалось сохранить. Попробуй ещё раз.')}}
     finally{replySave=null}
   };
 }catch(e){
   if(!panel.isConnected)return;
   panel.innerHTML='<h4>Автоответчик</h4><p>Не удалось загрузить текст.</p><button class="btn w" id="reply-retry">Повторить</button>';
   $('reply-retry').onclick=openReply;
 }
}
var preferenceQueue=Promise.resolve(),prefRevision=0;
function persistPreference(key,value){
 if(!INIT||!ME)return;
 var snapshot=Object.assign({},ME.preferences),rev=++prefRevision;
 ME.preferences=Object.assign({},snapshot,{[key]:value});
 preferenceQueue=preferenceQueue.then(()=>post('/api/preferences',{key:key,value:value})).catch(function(){
   if(rev===prefRevision){ME.preferences=snapshot;syncPrefs()}
   toast('Не удалось сохранить настройку');
 });
}
function syncPrefs(){syncStyleLabel();var b=$('ui-sound'),l=$('ui-sound-label');if(b&&l){b.setAttribute('aria-pressed',String(uiSoundEnabled()));l.textContent=uiSoundEnabled()?'Включены':'Выключены'}}
function uiSoundEnabled(){if(ME&&ME.preferences)return !!ME.preferences.sound;try{return localStorage.getItem('daruv_ui_sound')==='1'}catch(e){return false}}
function playUiSound(){
 if(!uiSoundEnabled())return;
 try{
   var Audio=window.AudioContext||window.webkitAudioContext;if(!Audio)return;
   var ctx=playUiSound.ctx||(playUiSound.ctx=new Audio());if(ctx.state==='suspended'||ctx.state==='interrupted')ctx.resume().catch(function(){});
   var osc=ctx.createOscillator(),gain=ctx.createGain(),t=ctx.currentTime;
   osc.type='sine';osc.frequency.setValueAtTime(490,t);osc.frequency.exponentialRampToValueAtTime(360,t+.08);
   gain.gain.setValueAtTime(.0001,t);gain.gain.exponentialRampToValueAtTime(.055,t+.012);gain.gain.exponentialRampToValueAtTime(.0001,t+.11);
   osc.connect(gain);gain.connect(ctx.destination);osc.start(t);osc.stop(t+.12);osc.onended=function(){osc.disconnect();gain.disconnect()};
 }catch(e){}
}
function initBrandBonus(){
 var taps=0,last=0,pending=false,finished=false;
 $('home-mark').addEventListener('click',function(){
   if(!INIT||pending||finished)return;
   var now=Date.now();
   taps=now-last>1800?1:taps+1;
   last=now;
   if(taps!==7)return;
   taps=0;pending=true;
   post('/api/bonus/redeem',{}).then(function(d){
     finished=true;
     if(d.status==='granted'){
       toast('Пасхалка найдена! +1 день Daruv Plus');
       loadMe();
     }else if(d.status==='already'){toast('Этот бонус уже получен')}
     else if(d.status==='forever'){toast('Пасхалка найдена. У тебя уже Plus навсегда')}
   }).catch(function(e){toast(e&&e.error==='start_required'?'Сначала открой бота через /start':'Не удалось получить бонус. Попробуй ещё раз')})
     .finally(function(){pending=false});
 });
}

function initUiGestures(){
 initBrandBonus();
 document.addEventListener('click',function(e){
   var button=e.target.closest&&e.target.closest('button');
   if(button&&!button.disabled&&button.id!=='ui-sound')playUiSound();
 },true);
 var sound=$('ui-sound'),label=$('ui-sound-label');function syncSound(){var on=uiSoundEnabled();sound.setAttribute('aria-pressed',String(on));label.textContent=on?'Включены':'Выключены'}syncSound();
 sound.onclick=function(){var on=!uiSoundEnabled();persistPreference('sound',on);try{localStorage.setItem('daruv_ui_sound',on?'1':'0')}catch(e){}syncSound();hap();playUiSound()};
 var dock=$('tabs'),indicator=$('ind'),tabs=Array.from(dock.querySelectorAll('button')),drag=null;
 function restoreDock(){
   dock.classList.remove('tracking');dock.style.removeProperty('--glint');
   indicator.style.transform='translateX('+tabs.findIndex(b=>b.dataset.t===TAB)*100+'%)';
 }
 dock.addEventListener('pointerdown',function(e){
   if(!e.isPrimary||e.button!==0||!e.target.closest('button'))return;
   drag={id:e.pointerId,x:e.clientX,active:false};
 });
 function track(e){
   var x=Math.max(0,Math.min(dock.clientWidth-10,e.clientX-dock.getBoundingClientRect().left-5));
   var width=(dock.clientWidth-10)/tabs.length;
   indicator.style.transform='translateX('+Math.max(0,Math.min(width*(tabs.length-1),x-width/2))+'px)';
   dock.style.setProperty('--glint',(100*x/(width*tabs.length))+'%');
   return Math.min(tabs.length-1,Math.floor(x/width));
 }
 dock.addEventListener('pointermove',function(e){
   if(!drag||drag.id!==e.pointerId)return;
   if(!drag.active&&Math.abs(e.clientX-drag.x)<5)return;
   if(!drag.active){drag.active=true;dock.setPointerCapture(e.pointerId);dock.classList.add('tracking')}
   track(e);
 });
 dock.addEventListener('pointerup',function(e){
   if(!drag||drag.id!==e.pointerId)return;
   if(drag.active){playUiSound();setTab(tabs[track(e)].dataset.t);restoreDock()}
   drag=null;
 });
 function cancelDrag(){drag=null;restoreDock()}
 dock.addEventListener('pointercancel',cancelDrag);
 dock.addEventListener('lostpointercapture',function(e){if(e.target===dock&&drag&&drag.id===e.pointerId)cancelDrag()});
 var segment=$('seg'),segmentDrag=null;
 function clearSegment(){
   segmentDrag=null;
   segment.querySelectorAll('.finger-target').forEach(b=>b.classList.remove('finger-target'));
 }
 segment.addEventListener('pointerdown',function(e){
   if(e.isPrimary&&e.button===0)segmentDrag={id:e.pointerId,x:e.clientX,active:false};
 });
 segment.addEventListener('pointermove',function(e){
   if(!segmentDrag||segmentDrag.id!==e.pointerId||Math.abs(e.clientX-segmentDrag.x)<5&&!segmentDrag.active)return;
   if(!segmentDrag.active){segmentDrag.active=true;segment.setPointerCapture(e.pointerId)}
   var target=document.elementFromPoint(e.clientX,e.clientY);
   segment.querySelectorAll('button').forEach(b=>b.classList.toggle('finger-target',b.contains(target)));
 });
 segment.addEventListener('pointerup',function(e){
   if(!segmentDrag||segmentDrag.id!==e.pointerId)return;
   var target=document.elementFromPoint(e.clientX,e.clientY);
   var choice=target&&target.closest('#seg button');
   if(segmentDrag.active&&choice)choice.click();
   clearSegment();
 });
 segment.addEventListener('pointercancel',clearSegment);
 segment.addEventListener('lostpointercapture',function(e){if(e.target===segment&&segmentDrag&&segmentDrag.id===e.pointerId)clearSegment()});
 var suppressTap=0;document.addEventListener('click',function(e){if(Date.now()<suppressTap){e.preventDefault();e.stopImmediatePropagation()}},true);
 var start=null,order=['home','chats','me'],shell=$('shell');
 shell.addEventListener('touchstart',function(e){start=null;if(e.touches.length!==1||shell.inert||e.target.closest('input,textarea,select,a,label,video,audio,[contenteditable]')||$('ov').firstChild)return;var p=e.touches[0];if(p.clientX<22||p.clientX>window.innerWidth-22)return;start={x:p.clientX,y:p.clientY,t:Date.now()}},{passive:true});
 function resetSwipe(){start=null}
 shell.addEventListener('touchmove',function(e){
   if(!start)return;
   if(e.touches.length!==1){resetSwipe();return}
   var p=e.touches[0],dx=p.clientX-start.x,dy=p.clientY-start.y;
   if(Math.abs(dy)>12&&Math.abs(dy)>Math.abs(dx))resetSwipe();
 },{passive:true});
 shell.addEventListener('touchend',function(e){
   if(!start)return;
   var p=e.changedTouches[0],dx=p.clientX-start.x,dy=p.clientY-start.y;
   var index=order.indexOf(TAB)+(dx<0?1:-1);
   resetSwipe();
   if(Math.abs(dx)>=44&&Math.abs(dx)>=Math.abs(dy)*1.4&&order[index]){suppressTap=Date.now()+320;playUiSound();setTab(order[index])}
 },{passive:true});
 shell.addEventListener('touchcancel',function(){if(start)resetSwipe()},{passive:true});
 var sheetStart=null,overlay=$('ov');
 overlay.addEventListener('touchstart',function(e){sheetStart=null;var panel=e.target.closest('.sheet');if(!panel||panel.scrollTop>0||e.touches.length!==1||e.target.closest('button,input,textarea,select,a'))return;var p=e.touches[0];if(p.clientY-panel.getBoundingClientRect().top>62)return;sheetStart={x:p.clientX,y:p.clientY,t:Date.now()}},{passive:true});
 overlay.addEventListener('touchend',function(e){if(!sheetStart)return;var p=e.changedTouches[0],dy=p.clientY-sheetStart.y,dx=p.clientX-sheetStart.x,dt=Date.now()-sheetStart.t;sheetStart=null;if(dt<750&&dy>75&&dy>Math.abs(dx)*1.6)closeSheet()},{passive:true});
 overlay.addEventListener('touchcancel',function(){sheetStart=null},{passive:true});
}

</script></body></html>
"""

HTML_BYTES: bytes = prefs.render_style_examples(MINI_APP_HTML).encode("utf-8")

RULES_PAGE_HTML = r"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#111418"><title>Daruv · Правила</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
:root{color-scheme:dark;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:#0b0f13;color:#f6f7fa}
*{box-sizing:border-box}body{margin:0;min-height:100vh;min-height:100dvh;background:radial-gradient(ellipse at 50% 0%,#483041 0%,#1b252e 37%,#0b0f13 80%);padding:calc(24px + env(safe-area-inset-top,0px)) 18px calc(24px + env(safe-area-inset-bottom,0px));display:flex;align-items:center;justify-content:center}
main{width:100%;max-width:440px;padding:24px;border-radius:32px;background:linear-gradient(150deg,#ffffff18,#ffffff06);border:1px solid #ffffff20;box-shadow:inset 0 1px 0 #ffffff26,0 24px 70px #0005;-webkit-backdrop-filter:blur(20px);backdrop-filter:blur(20px)}
.brand{font-size:13px;font-weight:700;letter-spacing:.18em;color:#ff9bc3;text-align:center;margin:4px 0 24px}.mark{width:68px;height:68px;border:1px solid #ffffff26;border-radius:24px;display:grid;place-items:center;margin:auto;background:linear-gradient(150deg,#ff7caa36,#ffffff0a);box-shadow:inset 0 1px 0 #fff3;color:#ff9bc3}
h1{font-size:25px;line-height:1.15;letter-spacing:-.7px;margin:20px 0 10px;text-align:center}.lead{font-size:14px;line-height:1.5;color:#bac2ca;text-align:center;margin:0 0 22px}
details{border:1px solid #ffffff20;border-radius:20px;background:#ffffff09;overflow:hidden;margin-bottom:12px}summary{cursor:pointer;list-style:none;padding:17px 18px;font-size:15px;font-weight:650;display:flex;align-items:center;justify-content:space-between}summary::-webkit-details-marker{display:none}summary::after{content:'+';font-size:20px;color:#ff9bc3}details[open] summary::after{content:'−'}.terms{font-size:13px;line-height:1.65;color:#d4d8df;padding:0 17px 17px;overflow-wrap:anywhere;white-space:pre-line}.terms b{color:#fff}.terms i{color:#b4bdc5}
button{appearance:none;display:block;width:100%;min-height:50px;border-radius:19px;border:1px solid #ffffff19;font:600 15px/1.2 inherit;font-family:inherit;font-size:15px;font-weight:650;cursor:pointer;margin-top:10px;padding:13px;background:#ffffff0b;color:#f6f7fa;transition:opacity .15s,transform .15s}button:active{transform:scale(.985)}button:disabled{opacity:.42;cursor:default}#agree{background:linear-gradient(135deg,#ed3980,#c7256b);border-color:#ff8cb755;box-shadow:inset 0 1px 0 #ffffff32;color:#fff}.status{min-height:20px;margin:13px 0 0;font-size:12px;line-height:1.5;color:#bcc5cd;text-align:center}button[hidden]{display:none}
@media(prefers-reduced-motion:reduce){button{transition:none}}
</style></head>
<body><main><div class="brand">DARUV</div><div class="mark" aria-hidden="true"><svg width="35" height="35" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-11V5l-8-3-8 3v6c0 7 8 11 8 11Z"/><path d="m9 12 2 2 4-4"/></svg></div>
<h1>Правила и<br>конфиденциальность</h1><p class="lead">Ознакомьтесь с условиями перед использованием Daruv. Подтверждение требуется один раз.</p>
<details id="read"><summary>Прочитать</summary><div class="terms">__RULES_BODY__</div></details>
<button id="agree" type="button" disabled>Согласен</button><button id="decline" type="button" disabled>Не согласен</button>
<p class="status" id="status" role="status" aria-live="polite"></p></main>
<script>
(function(){
const tg=window.Telegram&&window.Telegram.WebApp,init=tg&&tg.initData||'',read=document.getElementById('read'),agree=document.getElementById('agree'),decline=document.getElementById('decline'),status=document.getElementById('status');
const raw=new URLSearchParams(location.search).get('entry'),entry=raw==='shop'||raw==='app'?raw:'home',version=__RULES_VERSION__;
let loaded=false,reviewed=false,accepted=false,busy=false;
try{tg.ready();tg.expand();tg.setHeaderColor('#111418');tg.setBackgroundColor('#111418')}catch(e){}
function sync(){agree.disabled=busy||!loaded||(!reviewed&&!accepted);decline.disabled=busy||!loaded;decline.hidden=accepted;agree.textContent=accepted?'Продолжить':'Согласен'}
function finish(){if(entry==='app'){location.replace('/'+location.hash);return}if(tg&&tg.close){tg.close();return}status.textContent='Вернитесь в чат Daruv.'}
read.addEventListener('toggle',function(){if(read.open)reviewed=true;sync()});
if(!init){status.textContent='Откройте эту страницу из чата Daruv в Telegram.';return}
fetch('/api/rules',{headers:{'X-Init':init},cache:'no-store'}).then(function(r){if(!r.ok)throw Error();return r.json()}).then(function(d){if(d.version!==version)throw Error();accepted=!!d.accepted;loaded=true;status.textContent=accepted?'Правила уже приняты.':'Откройте текст правил, чтобы продолжить.';sync()}).catch(function(){status.textContent='Не удалось загрузить статус. Закройте и откройте страницу снова.'});
agree.addEventListener('click',function(){if(accepted){finish();return}submit('accept')});
decline.addEventListener('click',function(){submit('decline')});
async function submit(decision){
 if(busy||!loaded||(decision==='accept'&&!reviewed))return;
 busy=true;sync();status.textContent='Сохранение…';
 try{
  const r=await fetch('/api/rules',{method:'POST',headers:{'X-Init':init,'Content-Type':'application/json'},body:JSON.stringify({version:version,decision:decision,entry:entry})});
  if(!r.ok)throw Error();
  const data=await r.json();accepted=!!data.accepted;
  if(accepted){status.textContent=entry==='app'?'Правила приняты.':'Правила приняты. Вернитесь в чат и нажмите «Продолжить после принятия».';finish()}
  else{status.textContent='Правила не приняты. Daruv не будет обрабатывать сообщения до подтверждения.';if(tg&&tg.close)tg.close()}
 }catch(e){status.textContent='Не удалось сохранить выбор. Попробуйте ещё раз.'}
 finally{busy=false;sync()}
}
})();
</script></body></html>"""


def rules_page() -> bytes:
    text = RULES_TEXT.split("\n\n", 1)[-1].replace("«Принимаю правила»", "«Согласен»")
    return (RULES_PAGE_HTML.replace("__RULES_BODY__", text)
            .replace("__RULES_VERSION__", str(RULES_VERSION)).encode("utf-8"))


SHARE_PAGE_HTML: str = r"""<!doctype html>
<html lang="ru"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#090e12"><meta name="color-scheme" content="dark">
<meta property="og:site_name" content="daruv"><meta property="og:title" content="__OG_TITLE__"><meta property="og:description" content="__OG_DESC__"><meta property="og:image" content="__OG_IMAGE__">
<title>Daruv · Поделиться</title>
<style>
:root{color-scheme:dark;--bg:#090e12;--t:#f4f7f9;--mut:#a7bac7;--pink:#ff8bbc;--line:rgba(207,227,239,.16);--st:env(safe-area-inset-top,0px);--sb:env(safe-area-inset-bottom,0px);font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","Segoe UI",sans-serif}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}html,body{margin:0;min-height:100%;background:var(--bg);color:var(--t);-webkit-font-smoothing:antialiased}body{background:radial-gradient(ellipse at 85% 0,rgba(52,85,101,.33),transparent 58%),radial-gradient(ellipse at 0 75%,rgba(173,32,97,.06),transparent 48%),var(--bg)}button,a{touch-action:manipulation}button{font:inherit;cursor:pointer}button:disabled{opacity:.5;cursor:wait}button:focus-visible,a:focus-visible{outline:2px solid #ffc4df;outline-offset:4px}.hidden{display:none!important}.shell{max-width:480px;margin:auto;padding:calc(25px + var(--st)) 22px calc(30px + var(--sb))}.brand{display:flex;align-items:center;justify-content:space-between;margin-bottom:32px}.wordmark{display:flex;align-items:center;gap:8px;font-size:23px;font-weight:650;letter-spacing:-.8px}.wordmark:before{content:"";width:8px;height:8px;border-radius:50%;background:#ff4794;box-shadow:inset 0 1px 2px #ffd6e8,0 0 16px #ff2f874f}.brand img{width:63px;height:63px;object-fit:contain;filter:drop-shadow(0 6px 12px #0006)}.eyebrow{font-size:10px;font-weight:700;letter-spacing:.17em;text-transform:uppercase;color:#92a7b5;margin-bottom:11px}h1{font-size:34px;line-height:1.13;font-weight:650;letter-spacing:-1.1px;margin:0 0 24px}.card{padding:24px;border-radius:29px;border:1px solid var(--line);background:linear-gradient(145deg,#24323c,#121f28 70%);box-shadow:inset 0 1px 0 #f4fbff26,inset 0 -1px 0 #0003,0 15px 40px #0003}.icon{width:48px;height:48px;display:grid;place-items:center;border-radius:17px;border:1px solid #d5ecfa26;background:linear-gradient(135deg,#d2e8f124,#596c770c);color:#ccdae3;margin-bottom:20px;box-shadow:inset 0 1px 0 #fff2}svg{vertical-align:middle;flex-shrink:0}.intro{font-size:15px;line-height:1.6;margin:0 0 15px;color:#e0e9ef}.intro strong{font-weight:600;color:#fff}.privacy{display:flex;align-items:flex-start;gap:8px;padding:13px;border:1px solid rgba(140,193,177,.15);border-radius:15px;background:rgba(84,135,118,.05);color:#acbdc8;font-size:12px;line-height:1.55}.privacy svg{margin-top:2px;color:#9ebdaf}.status{font-size:12px;line-height:1.6;color:var(--mut);margin:18px 0;min-height:19px}.status.ok{color:#9ed6c0}.status.error{color:#efb0c5}.btn{display:flex;align-items:center;justify-content:center;gap:8px;width:100%;min-height:50px;padding:12px 15px;border:1px solid #ffa7ce61;border-radius:17px;color:#fff;font-size:14px;font-weight:600;background:linear-gradient(155deg,#f35699,#d82775 52%,#af185b);box-shadow:inset 0 1px 0 #ffffff4a,0 7px 18px #d119672b;margin-top:10px}.btn:active{transform:scale(.985)}.btn.ghost{color:#d7e1e8;border-color:#cfe4f324;background:linear-gradient(145deg,#a4c5db1a,#536f820d);box-shadow:inset 0 1px 0 #ffffff1a}.btn.plain{background:transparent;box-shadow:none;border-color:transparent;color:#9dafbc;min-height:43px}.preview{width:100%;aspect-ratio:3/4;max-height:420px;object-fit:contain;border-radius:20px;border:1px solid var(--line);background:#080e13;margin:0 0 12px;display:block}.feed{object-fit:cover;transform:scaleX(-1)}.coords{padding:18px;border:1px solid var(--line);border-radius:19px;margin-bottom:15px;background:#a0c8e20a}.coords b{display:block;font:500 17px ui-monospace,"SF Mono",Menlo,monospace;letter-spacing:-.2px;color:#e5eff5;margin:6px 0}.coords span{color:#97aebb;font-size:11px;line-height:1.6}.map{display:inline-flex;align-items:center;gap:5px;color:#d4a0ba;font-size:12px;text-decoration:none;padding:7px 0;margin-top:7px}.caption{font-size:11px;line-height:1.5;color:#94a9b8;margin:0 0 15px}.foot{padding:25px 0 0;text-align:center;color:#647b89;font-size:9px;letter-spacing:.13em}.actions .row{display:grid;grid-template-columns:1fr 1fr;gap:8px}.actions .row .btn{font-size:12px;min-height:45px;padding:9px}.success{border-color:rgba(116,213,175,.22)}
@supports ((backdrop-filter:blur(1px)) or (-webkit-backdrop-filter:blur(1px))){.card{background:linear-gradient(145deg,rgba(110,135,149,.17),rgba(35,51,61,.19) 50%,rgba(19,31,39,.33));-webkit-backdrop-filter:blur(24px) saturate(145%);backdrop-filter:blur(24px) saturate(145%)}}
@media(max-width:360px){.shell{padding-left:16px;padding-right:16px}.card{padding:20px}h1{font-size:30px}}@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}@media(prefers-contrast:more){:root{--mut:#d2e0e9;--line:#d0e8fa66}.card{background:#19262f!important}.caption,.privacy,.status{color:#d2e0e9}}
/* Премиум-минимализм: единый акцент и мягкая глубина вместо неонового свечения. */
:root{--surf:rgba(255,255,255,.045);--surf2:rgba(255,255,255,.075);--pink:#ff5e86;--pink-deep:#c2185b}
body{background:radial-gradient(90% 55% at 50% -10%,#1c2128,#0a0b0e 60%)}
.wordmark:before{background:linear-gradient(170deg,var(--pink),var(--pink-deep));box-shadow:0 0 12px -2px rgba(255,94,134,.6)}
.card{background:linear-gradient(175deg,var(--surf2),var(--surf) 65%);box-shadow:0 2px 2px rgba(0,0,0,.35),0 18px 40px -16px rgba(0,0,0,.65)}
@supports ((backdrop-filter:blur(1px)) or (-webkit-backdrop-filter:blur(1px))){.card{background:linear-gradient(175deg,var(--surf2),var(--surf) 65%);backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px)}}
.icon{background:var(--surf2);border-color:var(--line);box-shadow:none}
.btn{background:linear-gradient(170deg,var(--pink),var(--pink-deep));border:1px solid rgba(255,255,255,.14);box-shadow:0 10px 26px -8px rgba(194,24,91,.55)}
.btn.ghost{background:var(--surf2);border:1px solid var(--line);box-shadow:none}
.preview,.coords{background:rgba(0,0,0,.22)}
</style></head>
<body><main class="shell">
  <header class="brand"><div class="wordmark">daruv</div><img src="__DARUV_LOGO__" alt="Персонаж Daruv"></header>
  <div class="eyebrow">Только с твоего согласия</div><h1 id="title">Поделиться фото</h1>
  <section class="card" id="card" aria-labelledby="title">
    <div class="icon" id="ico" aria-hidden="true"></div>
    <p class="intro" id="intro"></p><p class="caption">Получатель в Telegram: <strong>__RECIPIENT__</strong></p>
    <div class="privacy" id="privacy"><svg width="15" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 15v2"/></svg><span id="privacy-text"></span></div>
    <p class="status" id="status" role="status" aria-live="polite">Ничего не отправлено.</p>
    <video id="feed" class="preview feed hidden" autoplay playsinline muted aria-label="Предпросмотр камеры"></video>
    <img id="photo" class="preview hidden" alt="Твой снимок перед отправкой">
    <div id="geo-preview" class="coords hidden"><span>Твоя геопозиция</span><b id="coordinates"></b><span id="accuracy"></span><br><a id="map" class="map" target="_blank" rel="noopener noreferrer">Открыть в Google Картах <span aria-hidden="true">↗</span></a></div>
    <p id="preview-caption" class="caption hidden">Проверь данные перед отправкой.</p>
    <div class="actions" id="actions">
      <button class="btn" id="start" type="button">Открыть камеру</button>
      <button class="btn hidden" id="capture" type="button">Сделать и отправить фото</button>
      <button class="btn hidden" id="send" type="button">Отправить фото</button>
      <div class="row"><button class="btn ghost hidden" id="retry" type="button">Снять заново</button><button class="btn plain hidden" id="cancel" type="button">Отмена</button></div>
    </div>
  </section><div class="foot">DARUV · ТВОЁ ПРОСТРАНСТВО</div>
</main>
<script>
(function(){
'use strict';
const TOKEN='__TOKEN__',KIND='__KIND__',IS_GEO=KIND==='geo';
const $=id=>document.getElementById(id);
let stream=null,photoBlob=null,photoUrl=null,geo=null,stage='initial',generation=0;
const icon=body=>'<svg width="25" height="25" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">'+body+'</svg>';
function show(id,on){$(id).classList.toggle('hidden',!on)}
function setStatus(text,kind){$('status').textContent=text;$('status').className='status'+(kind?' '+kind:'')}
function stopCamera(){if(stream){stream.getTracks().forEach(t=>t.stop());stream=null}$('feed').srcObject=null;show('feed',false)}
function clearPreview(){photoBlob=null;geo=null;if(photoUrl)URL.revokeObjectURL(photoUrl);photoUrl=null;$('photo').removeAttribute('src');show('photo',false);show('geo-preview',false);show('preview-caption',false)}
function state(next){stage=next;show('start',next==='initial');show('capture',next==='live');show('send',next==='preview'||next==='sending');show('retry',next==='preview');show('cancel',['opening','live','preview'].includes(next));$('send').disabled=next==='sending';$('send').textContent=next==='sending'?'Отправляю…':IS_GEO?'Отправить геопозицию':'Отправить фото';$('capture').disabled=false}
function reset(){generation++;stopCamera();clearPreview();state('initial');setStatus('Ничего не отправлено.');$('start').focus()}
function errText(e){if(e&&e.code===1)return 'Доступ к геопозиции отклонён. Ничего не отправлено.';if(e&&e.code===2)return 'Не удалось определить геопозицию.';if(e&&e.code===3)return 'Не удалось получить геопозицию вовремя.';if(e&&e.name==='NotAllowedError')return 'Доступ к камере отклонён. Ничего не отправлено.';if(e&&e.name==='NotFoundError')return 'Камера не найдена.';if(e&&e.name==='NotReadableError')return 'Камера занята другим приложением.';return e&&e.message?e.message:'Не удалось получить данные. Попробуй ещё раз.'}
function apiErr(d){return d.error==='expired'?'Срок действия ссылки закончился.':d.error==='used'?'Ссылка уже использована.':d.error==='plus'?'Ссылка больше не активна.':'Не удалось подтвердить отправку. Попробуй ещё раз.'}
async function startPhoto(){
 if(!['initial','preview'].includes(stage))return;
 const run=++generation;stopCamera();clearPreview();state('opening');setStatus('Разреши доступ к камере, чтобы увидеть предпросмотр.');
 try{
  if(!window.isSecureContext||!navigator.mediaDevices||!navigator.mediaDevices.getUserMedia)throw new Error('Камера недоступна. Открой ссылку в браузере с поддержкой камеры.');
  const acquired=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'user'},width:{ideal:960},height:{ideal:1280}},audio:false});
  if(run!==generation){acquired.getTracks().forEach(t=>t.stop());return}
  stream=acquired;const v=$('feed');v.srcObject=stream;show('feed',true);await v.play();
  if(v.readyState<2||!v.videoWidth)await new Promise((resolve,reject)=>{const done=()=>{clearTimeout(timer);v.removeEventListener('loadeddata',done);resolve()};const timer=setTimeout(()=>{v.removeEventListener('loadeddata',done);reject(new Error('Камера не подготовила кадр. Попробуй ещё раз.'))},10000);v.addEventListener('loadeddata',done,{once:true})});
  if(run!==generation)return;
  state('live');setStatus('Выбери кадр и нажми «Сделать и отправить фото».');
 }catch(e){if(run!==generation)return;stopCamera();state('initial');setStatus(errText(e),'error')}
}
async function capture(){
 if(stage!=='live')return;const run=generation;$('capture').disabled=true;
 try{
  const v=$('feed');if(!v.videoWidth||!v.videoHeight)throw new Error('Кадр ещё не готов.');
  const k=Math.min(1,1280/Math.max(v.videoWidth,v.videoHeight)),c=document.createElement('canvas');c.width=Math.max(1,Math.round(v.videoWidth*k));c.height=Math.max(1,Math.round(v.videoHeight*k));const x=c.getContext('2d');if(!x)throw new Error('Не удалось подготовить снимок.');x.translate(c.width,0);x.scale(-1,1);x.drawImage(v,0,0,c.width,c.height);
  const blob=await new Promise(resolve=>c.toBlob(resolve,'image/jpeg',.88));if(run!==generation)return;if(!blob)throw new Error('Не удалось создать снимок.');
  photoBlob=blob;photoUrl=URL.createObjectURL(blob);$('photo').src=photoUrl;stopCamera();show('photo',true);show('preview-caption',true);$('preview-caption').textContent='Снимок для указанного получателя.';state('preview');await send();
 }catch(e){if(run!==generation)return;$('capture').disabled=false;setStatus(errText(e),'error')}
}
function startGeo(){
 if(!['initial','preview'].includes(stage))return;const run=++generation;clearPreview();state('opening');setStatus('Определяю координаты для отправки указанному получателю.');
 if(!navigator.geolocation){state('initial');setStatus('Геолокация не поддерживается этим браузером.','error');return}
 navigator.geolocation.getCurrentPosition(pos=>{if(run!==generation)return;geo={lat:pos.coords.latitude,lon:pos.coords.longitude,accuracy:pos.coords.accuracy};$('coordinates').textContent=geo.lat.toFixed(5)+', '+geo.lon.toFixed(5);$('accuracy').textContent='Точность: около '+Math.round(geo.accuracy)+' м';$('map').href='https://maps.google.com/?q='+encodeURIComponent(geo.lat+','+geo.lon);show('geo-preview',true);show('preview-caption',true);$('preview-caption').textContent='Координаты для указанного получателя.';state('preview');void send()},e=>{if(run!==generation)return;state('initial');setStatus(errText(e),'error')},{enableHighAccuracy:true,timeout:20000,maximumAge:0});
}
async function send(){
 if(stage!=='preview'||(IS_GEO?!geo:!photoBlob))return;
 state('sending');setStatus('Отправляю указанному получателю…');
 try{
  const options={method:'POST',headers:{'Content-Type':IS_GEO?'application/json':'image/jpeg'},body:IS_GEO?JSON.stringify(geo):photoBlob,cache:'no-store',credentials:'omit'};
  const r=await fetch('/api/share/'+(IS_GEO?'geo/':'photo/')+encodeURIComponent(TOKEN),options),d=await r.json().catch(()=>({}));if(!r.ok||!d.ok)throw new Error(apiErr(d));
  state('success');$('card').classList.add('success');$('title').textContent='Готово';$('intro').textContent=IS_GEO?'Геопозиция отправлена.':'Фото отправлено.';$('privacy-text').textContent='Данные отправлены получателю, указанному выше.';$('preview-caption').textContent=IS_GEO?'Отправленные координаты':'Отправленный снимок';setStatus('Отправлено по твоему подтверждению.','ok');
 }catch(e){state('preview');setStatus(e.message||'Не удалось подтвердить отправку. Попробуй ещё раз.','error')}
}
function start(){if(IS_GEO)startGeo();else startPhoto()}
$('start').addEventListener('click',start);$('capture').addEventListener('click',capture);$('send').addEventListener('click',send);$('retry').addEventListener('click',start);$('cancel').addEventListener('click',reset);
if(IS_GEO){$('title').textContent='Поделиться геопозицией';$('intro').innerHTML='Твои координаты получит <strong>получатель, указанный ниже</strong>.';$('privacy-text').textContent='Нажимая «Отправить геопозицию», ты соглашаешься передать свои точные координаты указанному получателю. После разрешения доступа отправка произойдёт автоматически. Можно отменить запрос до отправки.';$('ico').innerHTML=icon('<path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/>');$('start').textContent='Отправить геопозицию';$('retry').textContent='Определить и отправить заново';document.title='Daruv · Геопозиция'}
else{$('intro').innerHTML='Один снимок получит <strong>получатель, указанный ниже</strong>.';$('privacy-text').textContent='Открой камеру и выбери кадр в предпросмотре. Нажатие «Сделать и отправить фото» создаст один снимок и отправит его указанному получателю. Без этого нажатия фото не отправится.';$('ico').innerHTML=icon('<path d="M3 7h4l2-3h6l2 3h4v13H3V7Z"/><circle cx="12" cy="13" r="4"/>');document.title='Daruv · Фото'}
state('initial');
window.addEventListener('pagehide',()=>{generation++;stopCamera();if(stage!=='success')clearPreview()});
window.addEventListener('pageshow',e=>{if(e.persisted&&!['success','sending'].includes(stage)){state('initial');setStatus('Ничего не отправлено.')}});
})();
</script></body></html>
"""

PRANK_CLOSED_HTML: bytes = ("""<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="theme-color" content="#090e12"><title>Daruv · Ссылка недоступна</title><style>:root{color-scheme:dark;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}*{box-sizing:border-box}body{margin:0;min-height:100vh;min-height:100dvh;color:#f1f6fa;background:radial-gradient(ellipse at 90% 0%,#263d4a,#0d171e 57%,#090e12);display:grid;place-items:center;padding:25px}main{max-width:380px;padding:31px 25px;border:1px solid #d5ecfa26;border-radius:30px;background:linear-gradient(145deg,#8da8b81f,#182c3817);box-shadow:inset 0 1px 0 #f4fbff26,0 20px 50px #0003;text-align:center;-webkit-backdrop-filter:blur(24px);backdrop-filter:blur(24px)}.brand{font-size:21px;letter-spacing:-.7px;font-weight:650;margin-bottom:32px}.brand i{display:inline-block;width:7px;height:7px;border-radius:50%;background:#ff4794;margin-right:8px;vertical-align:middle;box-shadow:0 0 12px #ff479455}svg{color:#c4d6e1;background:#a4c5db12;border:1px solid #d5ecfa26;padding:14px;width:62px;height:62px;border-radius:21px}h1{font-size:27px;font-weight:600;line-height:1.15;letter-spacing:-.7px;margin:21px 0 13px}p{color:#a7bac7;font-size:14px;line-height:1.6;margin:0}a{display:block;margin-top:27px;padding:16px;border:1px solid #ffa7ce61;border-radius:17px;background:linear-gradient(155deg,#f35699,#d82775 52%,#af185b);color:white;text-decoration:none;font-size:14px;font-weight:600;box-shadow:inset 0 1px 0 #ffffff4a}a:focus-visible{outline:2px solid #ffd1e7;outline-offset:4px}</style></head><body><main><div class="brand"><i></i>daruv</div><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 15v2"/></svg><h1>Ссылка больше<br>не активна</h1><p>Она уже использована, истекла или стала недоступна.</p><a href="https://t.me/__BOT_USERNAME__">Открыть Daruv в Telegram</a></main></body></html>""").encode("utf-8")



# ============================================================================
# АВТОРИЗАЦИЯ TELEGRAM, БАЗА И ПРОКСИ ФАЙЛОВ
# ============================================================================

def validate_init_data(init_data: str, max_age: int = 7 * 86400):
    """Проверяет подпись Telegram WebApp initData. Возвращает dict пользователя или None."""
    if not init_data or not BOT_TOKEN:
        return None
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
        got_hash = pairs.pop("hash", "")
        check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, got_hash):
            return None
        if time.time() - int(pairs.get("auth_date", "0")) > max_age:
            return None
        return json.loads(pairs.get("user", "{}")) or None
    except Exception:
        return None


def db_connect() -> sqlite3.Connection:
    return connect_database(STORAGE, allow_create=False)


def ensure_prank_schema() -> None:
    conn = db_connect()
    try:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS pk_prank_links (
                token TEXT PRIMARY KEY,
                owner_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                created_at INTEGER NOT NULL,
                used_at INTEGER NOT NULL DEFAULT 0
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_pk_prank_owner ON pk_prank_links(owner_id, created_at)")
        conn.commit()
    finally:
        conn.close()


def get_prank_link(token: str):
    conn = db_connect()
    try:
        return conn.execute(
            "SELECT token, owner_id, created_at, used_at FROM pk_prank_links WHERE token = ?", (token,)
        ).fetchone()
    finally:
        conn.close()


def set_prank_link_used(token: str, value: int) -> None:
    conn = db_connect()
    try:
        conn.execute("UPDATE pk_prank_links SET used_at = ? WHERE token = ?", (value, token))
        conn.commit()
    finally:
        conn.close()


def tg_send_photo_bytes(chat_id: int, data: bytes, caption: str) -> None:
    """Отправляет JPEG в ЛС владельца, не сохраняя фотографию на сервере."""
    boundary = "----DaruvPrank" + secrets.token_hex(16)
    parts = []
    def field(name: str, value: str) -> bytes:
        return (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n"
        ).encode("utf-8")
    parts.append(field("chat_id", str(chat_id)))
    parts.append(field("caption", caption[:900]))
    parts.append(
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="photo"; filename="daruv-prank.jpg"\r\n'
        "Content-Type: image/jpeg\r\n\r\n".encode("utf-8")
        + data + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("ascii"))
    body = b"".join(parts)
    req = Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urlopen(req, timeout=45) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError("Telegram sendPhoto failed")


ensure_prank_schema()


def ensure_share_schema() -> None:
    conn = db_connect()
    try:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS pk_share_links (
                token TEXT PRIMARY KEY,
                owner_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('photo','geo')),
                created_at INTEGER NOT NULL,
                used_at INTEGER NOT NULL DEFAULT 0
            )"""
        )
        prefs.ensure(conn)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_pk_share_owner ON pk_share_links(owner_id, created_at)")
        conn.commit()
    finally:
        conn.close()


def get_share_link(token: str):
    conn = db_connect()
    try:
        return conn.execute(
            "SELECT token, owner_id, chat_id, kind, created_at, used_at FROM pk_share_links WHERE token = ?",
            (token,),
        ).fetchone()
    finally:
        conn.close()


def set_share_link_used(token: str, value: int) -> None:
    conn = db_connect()
    try:
        conn.execute("UPDATE pk_share_links SET used_at = ? WHERE token = ?", (value, token))
        conn.commit()
    finally:
        conn.close()


def claim_share_link(token: str, kind: str) -> tuple[int | None, str | None]:
    """Atomically claims one unexpired, Plus-backed, single-use share link."""
    conn = db_connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT owner_id, kind, created_at, used_at FROM pk_share_links WHERE token = ?", (token,)
        ).fetchone()
        now = int(time.time())
        if not row or row["kind"] != kind or now - int(row["created_at"]) > 24 * 3600:
            conn.rollback()
            return None, "expired"
        if int(row["used_at"] or 0) != 0:
            conn.rollback()
            return None, "used"
        owner_id = int(row["owner_id"])
        if not has_plus(owner_id):
            conn.rollback()
            return None, "plus"
        cur = conn.execute(
            "UPDATE pk_share_links SET used_at = -1 WHERE token = ? AND kind = ? AND used_at = 0",
            (token, kind),
        )
        if cur.rowcount != 1:
            conn.rollback()
            return None, "used"
        conn.commit()
        return owner_id, None
    finally:
        conn.close()


def tg_send_message(chat_id: int, text: str, silent: bool = False, preview: bool = True) -> None:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is not configured")
    fields = {"chat_id": str(chat_id), "text": text, "parse_mode": "HTML",
              "disable_web_page_preview": "false" if preview else "true"}
    if silent:
        fields["disable_notification"] = "true"
    payload = urlencode(fields).encode("utf-8")
    req = Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
    )
    with urlopen(req, timeout=30) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError("Telegram sendMessage failed")


_PHOTON_LOCK = threading.Lock()
_PHOTON_NEXT_REQUEST = 0.0


def photon_reverse_city_country(lat: float, lon: float) -> dict:
    """Resolve only approximate city/region/country labels via Photon/OSM.

    Coordinates are rounded to 3 decimals (~100 m) before leaving this server.
    The public Photon demo is best-effort, so failures are deliberately non-fatal.
    """
    global _PHOTON_NEXT_REQUEST
    approx_lat = round(lat, 3)
    approx_lon = round(lon, 3)
    params = urlencode({"lat": f"{approx_lat:.3f}", "lon": f"{approx_lon:.3f}", "lang": "ru", "limit": "1"})
    url = f"https://photon.komoot.io/reverse?{params}"
    with _PHOTON_LOCK:
        delay = _PHOTON_NEXT_REQUEST - time.monotonic()
        if delay > 0:
            time.sleep(min(delay, 1.25))
        _PHOTON_NEXT_REQUEST = time.monotonic() + 1.0
    req = Request(
        url,
        headers={"User-Agent": "DaruvTelegramBot/1.0 (reverse geocoding; OpenStreetMap attribution)", "Accept": "application/json"},
    )
    with urlopen(req, timeout=6) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    features = payload.get("features") or []
    if not features or not isinstance(features[0], dict):
        return {}
    props = features[0].get("properties") or {}
    if not isinstance(props, dict):
        return {}
    city = props.get("city") or props.get("town") or props.get("village") or props.get("municipality") or props.get("locality")
    region = props.get("state") or props.get("county")
    country = props.get("country")
    return {
        "city": str(city).strip()[:120] if city else "",
        "region": str(region).strip()[:120] if region else "",
        "country": str(country).strip()[:120] if country else "",
    }


def tg_send_location(chat_id: int, lat: float, lon: float, accuracy: float) -> None:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is not configured")
    data = {"chat_id": str(chat_id), "latitude": f"{lat:.6f}", "longitude": f"{lon:.6f}"}
    if 0 < accuracy <= 1500:
        data["horizontal_accuracy"] = f"{accuracy:.1f}"
    req = Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendLocation",
        data=urlencode(data).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
    )
    with urlopen(req, timeout=30) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError("Telegram sendLocation failed")


ensure_share_schema()

def plus_state(row, uid: int) -> dict:
    if uid == ADMIN_ID:
        return {"state": "forever"}
    until = int(row["plus_until"]) if row else 0
    if until == -1:
        return {"state": "forever"}
    left = until - int(time.time())
    if left > 0:
        return {"state": "active", "until": until, "days": max(1, -(-left // 86400))}
    return {"state": "none"}


_CACHE: dict = {}
_CACHE_LOCK = threading.Lock()


def _cache_get(key):
    with _CACHE_LOCK:
        item = _CACHE.get(key)
        if item and item[0] > time.time():
            return item[1]
    return None


def _cache_put(key, value, ttl: int, size: int = 0):
    if size > 4_000_000:
        return
    with _CACHE_LOCK:
        if len(_CACHE) > 120:
            for k in sorted(_CACHE, key=lambda x: _CACHE[x][0])[:40]:
                _CACHE.pop(k, None)
        _CACHE[key] = (time.time() + ttl, value)


def tg_call(method: str, params: dict) -> dict:
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}?{urlencode(params)}"
    with urlopen(url, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def tg_download(file_id: str):
    """Возвращает (bytes, content_type) для file_id или None."""
    cached = _cache_get(("f", file_id))
    if cached:
        return cached
    try:
        info = tg_call("getFile", {"file_id": file_id})
        path = info["result"]["file_path"]
        with urlopen(f"https://api.telegram.org/file/bot{BOT_TOKEN}/{path}", timeout=30) as resp:
            data = resp.read()
        ext = path.rsplit(".", 1)[-1].lower()
        ctype = {
            "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp",
            "mp4": "video/mp4", "mov": "video/quicktime", "webm": "video/webm",
            "oga": "audio/ogg", "ogg": "audio/ogg", "mp3": "audio/mpeg", "m4a": "audio/mp4",
            "gif": "image/gif", "tgs": "application/x-tgsticker",
        }.get(ext, "application/octet-stream")
        result = (data, ctype)
        _cache_put(("f", file_id), result, 3600, len(data))
        return result
    except Exception as exc:
        logger.info("Файл недоступен: %s", exc)
        return None


def avatar_for(user_id: int):
    key = ("av", user_id)
    cached = _cache_get(key)
    if cached is not None:
        return cached or None
    try:
        res = tg_call("getUserProfilePhotos", {"user_id": user_id, "limit": 1})
        photos = res["result"]["photos"]
        if not photos:
            raise LookupError("нет фото")
        sizes = photos[0]
        file_id = (sizes[1] if len(sizes) > 1 else sizes[0])["file_id"]
        got = tg_download(file_id)
        if got:
            _cache_put(key, got, 6 * 3600)
            return got
    except Exception:
        pass
    _cache_put(key, b"", 900)
    return None


PLANS = {  # те же тарифы и цены по умолчанию, что в боте
    "unlimited": {"title": "Безлимит · Навсегда", "short": "Безлимит", "stars": 200},
    "30d": {"title": "Plus на 30 дней", "short": "30 дней", "stars": 50},
    "7d": {"title": "Plus на 7 дней", "short": "7 дней", "stars": 20},
}


def plan_prices() -> dict:
    """Цены из админки бота (таблица settings), иначе значения по умолчанию."""
    prices = {k: v["stars"] for k, v in PLANS.items()}
    conn = db_connect()
    try:
        for key in prices:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (f"price_{key}",)).fetchone()
            if row and str(row["value"]).isdigit() and int(row["value"]) > 0:
                prices[key] = int(row["value"])
    finally:
        conn.close()
    return prices


def tg_post(method: str, payload: dict) -> dict:
    req = Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
        data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"},
    )
    with urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def api_invoice(plan_key: str) -> dict:
    """Счёт в Telegram Stars. Оплату принимает сам бот (тот же payload, что у кнопок в боте)."""
    plan = PLANS[plan_key]
    price = plan_prices()[plan_key]
    res = tg_post("createInvoiceLink", {
        "title": f"Daruv Plus · {plan['short']}",
        "description": f"Подписка Daruv Plus ({plan['title']}).",
        "payload": f"daruv_plus:{plan_key}",
        "provider_token": "", "currency": "XTR",
        "prices": [{"label": plan["title"], "amount": price}],
    })
    return {"link": res["result"]}


def user_dict(row) -> dict:
    return {
        "id": row["user_id"], "name": row["full_name"], "username": row["username"],
        "balance": row["balance"], "spent": row["stars_spent"], "plus": plus_state(row, row["user_id"]),
    }


def api_admin_backups() -> dict:
    return {"files": list_backups(STORAGE, limit=30), "interval_hours": 24}


def api_admin_users(query: str) -> dict:
    q = query.strip().lstrip("@")[:60]
    conn = db_connect()
    try:
        if q:
            like = "%" + q.replace("\\", "").replace("%", "").replace("_", "\\_") + "%"
            rows = conn.execute(
                "SELECT * FROM users WHERE CAST(user_id AS TEXT) = ? OR username LIKE ? ESCAPE '\\' "
                "OR full_name LIKE ? ESCAPE '\\' ORDER BY created_at DESC LIMIT 50", (q, like, like)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM users ORDER BY created_at DESC LIMIT 50").fetchall()
        one = lambda sql, *a: conn.execute(sql, a).fetchone()[0]  # noqa: E731
        stats = {
            "users": one("SELECT COUNT(*) FROM users"),
            "connected": one("SELECT COUNT(*) FROM users WHERE is_connected = 1"),
            "plus": one("SELECT COUNT(*) FROM users WHERE plus_until = -1 OR plus_until > ?", int(time.time())),
            "stars": one("SELECT COALESCE(SUM(stars_spent), 0) FROM users"),
        }
    finally:
        conn.close()
    return {"users": [user_dict(r) for r in rows], "stats": stats}


def api_admin_action(action: str, uid: int, value: int) -> dict:
    conn = db_connect()
    try:
        with conn:  # транзакция
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()
            if not row:
                raise ValueError("no user")
            if action == "grant" and value in (7, 30, -1):
                cur = int(row["plus_until"])
                new = -1 if (value == -1 or cur == -1) else max(cur, int(time.time())) + value * 86400
                conn.execute("UPDATE users SET plus_until = ? WHERE user_id = ?", (new, uid))
            elif action == "revoke":
                conn.execute("UPDATE users SET plus_until = 0 WHERE user_id = ?", (uid,))
            elif action in ("add", "sub") and 0 < value <= 1_000_000:
                delta = value if action == "add" else -value
                conn.execute("UPDATE users SET balance = MAX(0, balance + ?) WHERE user_id = ?", (delta, uid))
            else:
                raise ValueError("bad action")
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()
    finally:
        conn.close()
    logger.info("Админ: %s user=%s value=%s", action, uid, value)
    return {"user": user_dict(row)}


MUSIC_MAX = 12 * 1024 * 1024
MUSIC_DIR = str(STORAGE.music_dir)


def setting_get(key: str):
    conn = db_connect()
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    return row["value"] if row else None


def setting_set(key: str, value) -> None:
    conn = db_connect()
    try:
        with conn:
            if value is None:
                conn.execute("DELETE FROM settings WHERE key = ?", (key,))
            else:
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, str(value)))
    finally:
        conn.close()


def sniff_audio(data: bytes):
    """Тип аудио по содержимому файла, а не по тому, что прислал браузер."""
    if data[:3] == b"ID3" or (len(data) > 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return "audio/mpeg"
    if data[4:8] == b"ftyp":
        return "audio/mp4"
    if data[:4] == b"OggS":
        return "audio/ogg"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    if data[:4] == b"fLaC":
        return "audio/flac"
    return None


def music_info():
    return music_metadata(STORAGE)


def music_save(data: bytes, name: str) -> dict:
    ctype = sniff_audio(data)
    if not ctype:
        raise ValueError("format")
    clean = re.sub(r"[\x00-\x1f\x7f<>]", "", name).strip()[:80] or "track"
    result = commit_music_upload(STORAGE, data, ctype, clean, int(time.time() * 1000))
    logger.info("Музыка загружена (%s, %d байт)", ctype, len(data))
    return {"name": result["name"], "v": result["v"]}


def music_delete() -> None:
    delete_music_upload(STORAGE)
    logger.info("Музыка удалена")


def home_settings(conn, uid):
    afk = conn.execute("SELECT reason FROM afk_status WHERE owner_id=?", (uid,)).fetchone()
    return {"afk": bool(afk), "afk_text": afk[0] if afk else "", "mode": daruv_ai.auto_mode(conn, uid)}


def api_me(user: dict) -> dict:
    uid = int(user["id"])
    name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x) or "Пользователь"
    with closing(db_connect()) as conn:
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()
        preferences = prefs.settings(conn, uid)
        referrals = conn.execute("SELECT COUNT(*) FROM users WHERE referrer_id=? AND ref_verified=1", (uid,)).fetchone()[0]
        try:
            chats = conn.execute("SELECT COUNT(*) FROM chat_peers WHERE owner_id = ?", (uid,)).fetchone()[0]
        except sqlite3.Error:
            chats = 0
    return {
        "id": uid, "name": name, "username": user.get("username") or (row["username"] if row else ""),
        "preferences": preferences, "referrals": referrals, "feedback_reasons": prefs.FEEDBACK_REASONS,
        "connected": bool(row and row["is_connected"] and row["business_connection_id"]),
        "photo": user.get("photo_url") or "", "plus": plus_state(row, uid),
        "balance": int(row["balance"]) if row else 0, "chats": chats, "bot": BOT_USERNAME,
        "prices": plan_prices(), "admin": uid == ADMIN_ID,
        "music": (lambda m: {"name": m["name"], "v": m["v"]} if m else None)(music_info()),
    }


def has_plus(uid: int) -> bool:
    with closing(db_connect()) as conn:
        row = conn.execute("SELECT plus_until FROM users WHERE user_id = ?", (uid,)).fetchone()
    return plus_state(row, uid)["state"] != "none"


def api_chats(uid: int) -> dict:
    if not has_plus(uid):
        return {"locked": True, "chats": []}
    out = []
    with closing(db_connect()) as conn:
        rows = conn.execute("""
            WITH peers AS (
                SELECT chat_id,name,username,last_ts FROM chat_peers WHERE owner_id=? ORDER BY last_ts DESC LIMIT 100
            )
            SELECT p.chat_id,p.name,p.username,l.text_content,l.content_type,l.ts,l.deleted,l.is_out,
                   (SELECT COUNT(*) FROM chat_log d WHERE d.owner_id=? AND d.chat_id=p.chat_id AND d.deleted=1) AS dels
            FROM peers p JOIN chat_log l ON l.rowid=(
                SELECT m.rowid FROM chat_log m WHERE m.owner_id=? AND m.chat_id=p.chat_id
                ORDER BY m.ts DESC,m.message_id DESC LIMIT 1
            ) ORDER BY p.last_ts DESC
        """,(uid,uid,uid)).fetchall()
        for row in rows:
            out.append({"id":row["chat_id"],"name":row["name"],"username":row["username"],"del":row["dels"],
                        "last":{"t":(row["text_content"] or "")[:120],"k":row["content_type"],"ts":row["ts"],
                                "d":row["deleted"],"o":row["is_out"]}})
    return {"locked": False, "chats": out}


def api_chat(uid: int, chat_id: int) -> dict:
    if not has_plus(uid):
        raise PermissionError
    with closing(db_connect()) as conn:
        rows = conn.execute(
            "SELECT message_id, is_out, content_type, text_content, (deleted=1 AND file_id IS NOT NULL) AS hf, ts, deleted, edited "
            "FROM chat_log WHERE owner_id = ? AND chat_id = ? ORDER BY ts DESC, message_id DESC LIMIT 300",
            (uid, chat_id),
        ).fetchall()
    msgs = [
        {"id": r["message_id"], "o": r["is_out"], "k": r["content_type"], "t": r["text_content"] or "",
         "f": r["hf"], "ts": r["ts"], "d": r["deleted"], "e": r["edited"]}
        for r in reversed(rows)
    ]
    return {"messages": msgs}


# ============================================================================
# HTTP-СЕРВЕР
# ============================================================================

class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def server_bind(self) -> None:
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        super().server_bind()


def _public_https_base(headers) -> str:
    """Returns a trusted HTTPS base URL for generated prank links."""
    configured = MINIAPP_URL.strip().rstrip('/')
    if configured:
        parsed = urlparse(configured)
        if parsed.scheme == 'https' and parsed.netloc and not parsed.username and not parsed.password:
            return configured
        return ''
    host = (headers.get('X-Forwarded-Host') or headers.get('Host') or '').split(',')[0].strip()
    proto = (headers.get('X-Forwarded-Proto') or 'https').split(',')[0].strip().lower()
    if proto != 'https' or not re.fullmatch(r'[A-Za-z0-9.-]+(?::[0-9]{1,5})?', host):
        return ''
    return 'https://' + host


def _log_route(raw_path: str) -> str:
    """Never include Telegram initData or one-time sharing tokens in logs."""
    path = urlparse(raw_path).path
    return re.sub(r"(/(?:api/share/)?(?:photo|geo|prank|dl-file)/)[^/]+", r"\1<token>", path)


class DaruvMiniAppHandler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None, cache: str = "no-store") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("Accept-Ranges", "bytes")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _binary(self, data: bytes, ctype: str, cache: str) -> None:
        rng = self.headers.get("Range")
        m = re.match(r"bytes=(\d*)-(\d*)", rng or "")
        if m and (m.group(1) or m.group(2)):
            size = len(data)
            start = int(m.group(1)) if m.group(1) else max(0, size - int(m.group(2)))
            end = int(m.group(2)) if (m.group(1) and m.group(2)) else size - 1
            end = min(end, size - 1)
            if start > end:
                self._send(416, b"", ctype, {"Content-Range": f"bytes */{size}"})
                return
            self._send(206, data[start:end + 1], ctype, {"Content-Range": f"bytes {start}-{end}/{size}"}, cache)
            return
        self._send(200, data, ctype, None, cache)

    def _archive(self,name):
        if not is_backup_filename(name):
            return self._json({"error":"bad_name"},400)
        path = Path(BACKUP_DIR) / name
        if not path.is_file() or path.is_symlink():
            return self._json({"error":"not_found"},404)
        with path.open("rb") as source:
            self.send_response(200)
            self.send_header("Content-Type","application/zip" if name.endswith(".zip") else "application/octet-stream")
            self.send_header("Content-Length",str(os.fstat(source.fileno()).st_size))
            self.send_header("Content-Disposition",f'attachment; filename="{name}"')
            self.send_header("Cache-Control","private, no-store")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Access-Control-Allow-Origin","https://web.telegram.org")
            self.send_header("X-Content-Type-Options","nosniff")
            self.end_headers()
            if self.command != "HEAD":
                shutil.copyfileobj(source,self.wfile,128*1024)

    def _auth(self, query: dict):
        return validate_init_data(self.headers.get("X-Init") or query.get("a", ""))

    def _handle(self) -> None:
        try:
            url = urlparse(self.path)
            path = url.path
            query = dict(parse_qsl(url.query))

            if path == "/backup-file":
                return self._json({"error":"not_found"},404)
            if path in ("/health", "/healthz", "/ping"):
                return self._json({"status": "ok", "app": "daruv"})
            dl_match = re.fullmatch(r"/dl-file/([A-Za-z0-9_-]{43})", path)
            if dl_match:
                return daruv_downloads.serve(self, dl_match.group(1))
            if path == "/rules":
                return self._send(200, rules_page(), "text/html; charset=utf-8", {
                    "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
                    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
                })
            if path == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")

            if path == "/logo.png":
                # Настоящая картинка (не data:URI) нужна для og:image — чтобы в превью
                # ссылки Telegram показывал логотип и название "daruv" вместо голого домена.
                logo_match = re.search(r"var LOGO='data:image/png;base64,([^']+)'", MINI_APP_HTML)
                if not logo_match:
                    return self._send(404, b"", "text/plain")
                return self._binary(base64.b64decode(logo_match.group(1)), "image/png", "public, max-age=86400")

            # Страницы .photo и .geo доступны только по одноразовому непредсказуемому токену.
            share_match = re.fullmatch(r"/(photo|geo)/([A-Za-z0-9_-]{10,64})", path)
            if share_match:
                kind, token = share_match.group(1), share_match.group(2)
                share = get_share_link(token)
                now = int(time.time())
                active = bool(
                    share and share["kind"] == kind
                    and int(share["used_at"] or 0) == 0
                    and now - int(share["created_at"]) <= 24 * 3600
                    and has_plus(int(share["owner_id"]))
                )
                if not active:
                    closed = PRANK_CLOSED_HTML.replace(b"__BOT_USERNAME__", BOT_USERNAME.encode("ascii", "ignore"))
                    return self._send(410, closed, "text/html; charset=utf-8")
                logo_match = re.search(r"var LOGO='(data:image/png;base64,[^']+)'", MINI_APP_HTML)
                logo_data_uri = logo_match.group(1) if logo_match else ""
                og_base = _public_https_base(self.headers) or MINIAPP_URL.rstrip("/")
                og_title = "Геопозиция · daruv" if kind == "geo" else "Фото · daruv"
                og_desc = (
                    "Открой, чтобы посмотреть запрос на геопозицию"
                    if kind == "geo" else
                    "Открой, чтобы посмотреть запрос на фото"
                )
                with closing(db_connect()) as conn:
                    owner = conn.execute("SELECT username,full_name FROM users WHERE user_id=?", (share["owner_id"],)).fetchone()
                recipient = ("@"+owner["username"] if owner and owner["username"] else
                             (owner["full_name"] if owner and owner["full_name"] else "ID "+str(share["owner_id"])))
                page = (SHARE_PAGE_HTML.replace("__TOKEN__", token)
                        .replace("__KIND__", kind)
                        .replace("__BOT_USERNAME__", html.escape(BOT_USERNAME))
                        .replace("__DARUV_LOGO__", logo_data_uri)
                        .replace("__OG_TITLE__", html.escape(og_title, quote=True))
                        .replace("__OG_DESC__", html.escape(og_desc, quote=True))
                        .replace("__OG_IMAGE__", html.escape(og_base + "/logo.png", quote=True))
                        .replace("__RECIPIENT__",html.escape(recipient)))
                policy = "camera=(self), geolocation=(self), microphone=()"
                return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8", {
                    "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff", "Permissions-Policy": policy,
                })

            # Старые ссылки .prank закрыты: актуальные ссылки имеют тип /photo/ или /geo/.
            if path.startswith("/prank"):
                closed = PRANK_CLOSED_HTML.replace(b"__BOT_USERNAME__", BOT_USERNAME.encode("ascii", "ignore"))
                return self._send(410, closed, "text/html; charset=utf-8")

            if path.startswith("/api/"):
                user = self._auth(query)
                if not user:
                    return self._json({"error": "unauthorized"}, 401)
                uid = int(user["id"])
                accepted = setting_get(acceptance_key(uid)) is not None
                if path == "/api/rules":
                    return self._json({"version": RULES_VERSION, "accepted": accepted})
                if not accepted:
                    if path == "/api/me":
                        return self._json({"rules_accepted": False})
                    return self._json({"error": "rules_required"}, 403)
                if path.startswith("/api/admin/"):
                    if uid != ADMIN_ID:
                        return self._json({"error": "forbidden"}, 403)
                    if path == "/api/admin/users":
                        return self._json(api_admin_users(query.get("q", "")))
                    if path == "/api/admin/backups":
                        return self._json(api_admin_backups())
                    if path == "/api/admin/storage":
                        return self._json(storage_status(STORAGE))
                    if path == "/api/admin/backup":
                        return self._archive(query.get("name",""))
                    return self._json({"error": "not_found"}, 404)
                if path == "/api/auto":
                    with closing(db_connect()) as conn:
                        return self._json(home_settings(conn, uid))
                if path == "/api/me":
                    return self._json(api_me(user))
                if path == "/api/peer":
                    cid = int(query.get("id","0"))
                    if not has_plus(uid):
                        return self._json({"error":"plus"},403)
                    with closing(db_connect()) as conn:
                        peer = conn.execute("SELECT username,name FROM chat_peers WHERE owner_id=? AND chat_id=?",(uid,cid)).fetchone()
                    if not peer:
                        return self._json({"error":"not_found"},404)
                    result = {"name":peer["name"],"username":peer["username"],"bio":""}
                    details = _cache_get(("peer-info",uid,cid))
                    if details is None:
                        try:
                            info = tg_call("getChat",{"chat_id":cid}).get("result",{})
                            details = {"bio":info.get("bio",""), "username":info.get("username") or peer["username"]}
                            _cache_put(("peer-info",uid,cid),details,300)
                        except Exception:
                            details = {}
                    return self._json({**result,**details})
                if path == "/api/chats":
                    return self._json(api_chats(uid))
                if path == "/api/chat":
                    try:
                        return self._json(api_chat(uid, int(query.get("id", "0"))))
                    except PermissionError:
                        return self._json({"error": "plus"}, 403)
                if path == "/api/music":
                    with storage_lock(STORAGE):
                        info = music_info()
                        if not info:
                            return self._send(404, b"", "text/plain")
                        try:
                            data = info["path"].read_bytes()
                        except FileNotFoundError:
                            return self._send(404, b"", "text/plain")
                    return self._binary(data, info["type"], "private, max-age=86400")
                if path == "/api/avatar":
                    cid = int(query.get("id", "0"))
                    with closing(db_connect()) as conn:
                        own = conn.execute(
                            "SELECT 1 FROM chat_peers WHERE owner_id = ? AND chat_id = ?", (uid, cid)
                        ).fetchone()
                    got = avatar_for(cid) if own else None
                    if not got:
                        return self._send(404, b"", "image/jpeg")
                    return self._binary(got[0], got[1], "private, max-age=3600")
                if path == "/api/file":
                    if not has_plus(uid):
                        return self._send(403, b"", "text/plain")
                    with closing(db_connect()) as conn:
                        row = conn.execute(
                            "SELECT file_id FROM chat_log WHERE owner_id = ? AND chat_id = ? AND message_id = ? AND deleted=1",
                            (uid, int(query.get("c", "0")), int(query.get("m", "0"))),
                        ).fetchone()
                    got = tg_download(row["file_id"]) if row and row["file_id"] else None
                    if not got:
                        return self._send(404, b"", "text/plain")
                    return self._binary(got[0], got[1], "private, max-age=3600")
                return self._json({"error": "not_found"}, 404)

            self._send(200, HTML_BYTES, "text/html; charset=utf-8")
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            logger.error("Ошибка GET %s: %s", _log_route(self.path), type(exc).__name__)
            try:
                self._json({"error": "server"}, 500)
            except Exception:
                pass

    def do_POST(self) -> None:
        try:
            path = urlparse(self.path).path
            photo_match = re.fullmatch(r"/api/share/photo/([A-Za-z0-9_-]{10,64})", path)
            if photo_match:
                token = photo_match.group(1)
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    size = 0
                if size <= 0 or size > 3 * 1024 * 1024:
                    return self._json({"error": "size"}, 413 if size > 3 * 1024 * 1024 else 400)
                if self.headers.get_content_type() != "image/jpeg":
                    return self._json({"error": "format"}, 415)
                data = self.rfile.read(size)
                if len(data) != size or not data.startswith(b"\xff\xd8\xff"):
                    return self._json({"error": "format"}, 400)
                if not BOT_TOKEN:
                    return self._json({"error": "server"}, 503)
                owner_id, error = claim_share_link(token, "photo")
                if error:
                    code = 403 if error == "plus" else 410
                    return self._json({"error": error}, code)
                try:
                    tg_send_photo_bytes(owner_id, data, "📸 Фото получено")
                except Exception as exc:
                    logger.warning("Не удалось доставить фото .photo владельцу %s: %s", owner_id, exc)
                    set_share_link_used(token, 0)
                    return self._json({"error": "delivery"}, 502)
                set_share_link_used(token, int(time.time()))
                return self._json({"ok": True})

            geo_match = re.fullmatch(r"/api/share/geo/([A-Za-z0-9_-]{10,64})", path)
            if geo_match:
                token = geo_match.group(1)
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if size <= 0 or size > 4096:
                        raise ValueError
                    payload = json.loads(self.rfile.read(size))
                    lat = float(payload.get("lat"))
                    lon = float(payload.get("lon"))
                    accuracy = float(payload.get("accuracy", 0) or 0)
                    if not (math.isfinite(lat) and math.isfinite(lon) and math.isfinite(accuracy)):
                        raise ValueError
                    if not (-90 <= lat <= 90 and -180 <= lon <= 180 and 0 <= accuracy <= 100000):
                        raise ValueError
                except (ValueError, TypeError, json.JSONDecodeError):
                    return self._json({"error": "bad_location"}, 400)
                if not BOT_TOKEN:
                    return self._json({"error": "server"}, 503)
                owner_id, error = claim_share_link(token, "geo")
                if error:
                    code = 403 if error == "plus" else 410
                    return self._json({"error": error}, code)
                try:
                    # Основная геометка уходит в Telegram независимо от внешнего геокодера.
                    tg_send_location(owner_id, lat, lon, accuracy)
                    maps_url = f"https://maps.google.com/?q={lat:.6f},{lon:.6f}"
                    acc = f" · ±{round(accuracy)} м" if accuracy else ""
                    # Метка уже в чате; короткая подпись без звука и без превью.
                    try:
                        tg_send_message(
                            owner_id,
                            f"📍 <b>Геолокация найдена</b>{acc}\n"
                            f"<a href=\"{maps_url}\">Открыть на карте</a>",
                            silent=True, preview=False,
                        )
                    except Exception as msg_exc:
                        logger.warning("Метка отправлена, но подпись не доставлена: %s", msg_exc)
                    response_place = {}
                except Exception as exc:
                    logger.warning("Не удалось доставить геопозицию владельцу %s: %s", owner_id, exc)
                    set_share_link_used(token, 0)
                    return self._json({"error": "delivery"}, 502)
                set_share_link_used(token, int(time.time()))
                return self._json({"ok": True, **response_place})

            prank_match = re.fullmatch(r"/api/prank/submit/([A-Za-z0-9_-]{10,64})", path)
            if prank_match:
                token = prank_match.group(1)
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    size = 0
                if size <= 0 or size > 3 * 1024 * 1024:
                    return self._json({"error": "size"}, 413 if size > 3 * 1024 * 1024 else 400)
                if self.headers.get_content_type() != "image/jpeg":
                    return self._json({"error": "format"}, 415)
                data = self.rfile.read(size)
                if len(data) != size or not data.startswith(b"\xff\xd8\xff"):
                    return self._json({"error": "format"}, 400)
                if not BOT_TOKEN:
                    return self._json({"error": "server"}, 503)

                conn = db_connect()
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    prank = conn.execute(
                        "SELECT owner_id, created_at, used_at FROM pk_prank_links WHERE token = ?", (token,)
                    ).fetchone()
                    now = int(time.time())
                    if not prank or now - int(prank["created_at"]) > 24 * 3600:
                        conn.rollback()
                        return self._json({"error": "expired"}, 410)
                    if int(prank["used_at"] or 0) != 0:
                        conn.rollback()
                        return self._json({"error": "used"}, 410)
                    owner_id = int(prank["owner_id"])
                    if not has_plus(owner_id):
                        conn.rollback()
                        return self._json({"error": "plus"}, 403)
                    cur = conn.execute(
                        "UPDATE pk_prank_links SET used_at = -1 WHERE token = ? AND used_at = 0", (token,)
                    )
                    if cur.rowcount != 1:
                        conn.rollback()
                        return self._json({"error": "used"}, 410)
                    conn.commit()
                finally:
                    conn.close()

                try:
                    tg_send_photo_bytes(
                        owner_id, data,
                        f"🎭 Фото из пранка .prank · @{BOT_USERNAME}"
                    )
                except Exception as exc:
                    logger.warning("Не удалось доставить фото .prank владельцу %s: %s", owner_id, exc)
                    set_prank_link_used(token, 0)
                    return self._json({"error": "delivery"}, 502)
                set_prank_link_used(token, int(time.time()))
                return self._json({"ok": True})

            # Для действий Mini App принимаем подпись только из Telegram initData.
            user = validate_init_data(self.headers.get("X-Init", ""), max_age=86400)
            if not user:
                return self._json({"error": "unauthorized"}, 401)
            uid = int(user["id"])
            if path != "/api/rules" and setting_get(acceptance_key(uid)) is None:
                return self._json({"error": "rules_required"}, 403)
            if path == "/api/admin/music":  # загрузка файла: тело — сам файл, не JSON
                if uid != ADMIN_ID:
                    return self._json({"error": "forbidden"}, 403)
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    size = 0
                if size <= 0:
                    return self._json({"error": "bad_request"}, 400)
                if size > MUSIC_MAX:
                    self.close_connection = True
                    return self._json({"error": "too_big"}, 413)
                self.connection.settimeout(120)
                data = self.rfile.read(size)
                if len(data) != size:
                    return self._json({"error": "bad_request"}, 400)
                try:
                    name = dict(parse_qsl(urlparse(self.path).query)).get("name", "")
                    return self._json(music_save(data, name))
                except ValueError:
                    return self._json({"error": "format"}, 400)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 4096:
                    raise ValueError
                self.connection.settimeout(15)
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self._json({"error": "bad_request"}, 400)
            if path == "/api/rules":
                decision = body.get("decision")
                if body.get("version") != RULES_VERSION or decision not in ("accept", "decline"):
                    return self._json({"error": "invalid_rules_choice"}, 400)
                if decision == "accept":
                    with closing(db_connect()) as conn, conn:
                        conn.execute(
                            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO NOTHING",
                            (acceptance_key(uid), str(int(time.time()))),
                        )
                return self._json({"version": RULES_VERSION,
                                   "accepted": setting_get(acceptance_key(uid)) is not None})
            if path == "/api/admin/backup/create":
                if uid != ADMIN_ID:
                    return self._json({"error": "forbidden"}, 403)
                backup_path = create_backup(STORAGE, force=True)
                if backup_path is None:
                    return self._json({"error": "backup_failed"}, 500)
                return self._json({"name": backup_path.name})
            if path == "/api/share/create":
                if not has_plus(uid):
                    return self._json({"error": "plus"}, 403)
                kind = body.get("kind")
                if kind not in ("photo", "geo"):
                    return self._json({"error": "kind"}, 400)
                base_url = _public_https_base(self.headers)
                if not base_url:
                    return self._json({"error": "url"}, 503)
                now = int(time.time())
                token = secrets.token_urlsafe(9)
                conn = db_connect()
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    count = conn.execute(
                        "SELECT COUNT(*) FROM pk_share_links WHERE owner_id = ? AND created_at >= ?",
                        (uid, now - 600),
                    ).fetchone()[0]
                    if int(count) >= 20:
                        conn.rollback()
                        return self._json({"error": "rate_limit"}, 429)
                    conn.execute(
                        "INSERT INTO pk_share_links (token, owner_id, chat_id, kind, created_at, used_at) VALUES (?, ?, ?, ?, ?, 0)",
                        (token, uid, uid, kind, now),
                    )
                    conn.execute("DELETE FROM pk_share_links WHERE created_at < ?", (now - 30 * 86400,))
                    conn.commit()
                finally:
                    conn.close()
                return self._json({"ok": True, "url": base_url + f"/{kind}/" + token, "expires_in": 86400})

            if path == "/api/prank/create":
                if not has_plus(uid):
                    return self._json({"error": "plus"}, 403)
                base_url = _public_https_base(self.headers)
                if not base_url:
                    return self._json({"error": "url"}, 503)
                now = int(time.time())
                token = secrets.token_urlsafe(9)
                conn = db_connect()
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    # Сдерживаем случайный/автоматический спам ссылками: не более 20 за 10 минут.
                    count = conn.execute(
                        "SELECT COUNT(*) FROM pk_prank_links WHERE owner_id = ? AND created_at >= ?",
                        (uid, now - 600),
                    ).fetchone()[0]
                    if int(count) >= 20:
                        conn.rollback()
                        return self._json({"error": "rate_limit"}, 429)
                    conn.execute(
                        "INSERT INTO pk_prank_links (token, owner_id, chat_id, created_at, used_at) VALUES (?, ?, ?, ?, 0)",
                        (token, uid, uid, now),
                    )
                    conn.execute("DELETE FROM pk_prank_links WHERE created_at < ?", (now - 30 * 86400,))
                    conn.commit()
                finally:
                    conn.close()
                return self._json({"ok": True, "url": base_url + "/prank/" + token, "expires_in": 86400})
            if path == "/api/auto":
                if body.get("section") != "home" or not isinstance(body.get("text"), str):
                    return self._json({"error":"bad_request"},400)
                with closing(db_connect()) as conn:
                    try:
                        text = daruv_ai.clean_text(body["text"], 500)
                        daruv_ai.save_auto_settings(conn, uid, {"section":"home", "text":text,
                            "delayed":bool(text), "delay_minutes":5})
                        return self._json(home_settings(conn, uid))
                    except ValueError:
                        return self._json({"error":"bad_request"},400)
            if path == "/api/bonus/redeem":
                if body:
                    return self._json({"error":"bad_request"},400)
                with closing(db_connect()) as conn:
                    status = prefs.redeem_discovery_day(conn, uid, int(time.time()))
                if status == "start_required":
                    return self._json({"error":status},404)
                return self._json({"status":status})
            if path == "/api/preferences":
                key, value = body.get("key"), body.get("value")
                if key not in ("style", "outgoing_style", "sound") or (key in ("style", "outgoing_style") and not isinstance(value,str)):
                    return self._json({"error":"bad_request"},400)
                with closing(db_connect()) as conn:
                    try:
                        return self._json(prefs.save(conn,uid,key,value))
                    except ValueError:
                        return self._json({"error":"bad_request"},400)
            if path == "/api/feedback":
                try:
                    with closing(db_connect()) as conn:
                        prefs.save_feedback(conn, uid, body.get("reason"))
                except ValueError:
                    return self._json({"error": "reason"}, 400)
                return self._json({"ok": True})
            if path == "/api/shop/open":
                with closing(db_connect()) as conn:
                    prefs.record(conn,uid,"shop")
                return self._json({"ok":True})
            if path == "/api/invoice":
                plan = body.get("plan")
                if not isinstance(plan, str) or plan not in PLANS:
                    return self._json({"error": "plan"}, 400)
                with closing(db_connect()) as conn:
                    prefs.record(conn,uid,"invoice")
                return self._json(api_invoice(plan))
            if path == "/api/admin/action":
                if uid != ADMIN_ID:
                    return self._json({"error": "forbidden"}, 403)
                try:
                    return self._json(api_admin_action(
                        str(body.get("action")), int(body.get("user_id", 0)), int(body.get("value", 0))))
                except (ValueError, TypeError):
                    return self._json({"error": "bad_request"}, 400)
            if path == "/api/admin/music/delete":
                if uid != ADMIN_ID:
                    return self._json({"error": "forbidden"}, 403)
                music_delete()
                return self._json({"ok": True})
            return self._json({"error": "not_found"}, 404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            logger.error("Ошибка POST %s: %s", _log_route(self.path), type(exc).__name__)
            with_error = {"error": "server"}
            try:
                self._json(with_error, 500)
            except Exception:
                pass

    def do_GET(self) -> None:
        self._handle()

    def do_HEAD(self) -> None:
        self._handle()

    def log_message(self, fmt: str, *args) -> None:
        pass


def _bind_server_with_retry(host: str, port: int, attempts: int = 8) -> ReusableThreadingHTTPServer:
    last_err: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return ReusableThreadingHTTPServer((host, port), DaruvMiniAppHandler)
        except OSError as exc:
            last_err = exc
            logger.warning("Порт %s занят (попытка %s/%s), жду...", port, attempt, attempts)
            time.sleep(0.6)
    assert last_err is not None
    raise last_err


def start_background_server(host: str = HOST, port: int = PORT) -> ReusableThreadingHTTPServer:
    """Запускает Mini App сервер в фоновом потоке рядом с ботом."""
    server = _bind_server_with_retry(host, port)
    threading.Thread(target=server.serve_forever, name="daruv-miniapp-http", daemon=True).start()
    if not BOT_TOKEN:
        logger.warning("BOT_TOKEN не задан: чаты и профиль в Mini App работать не будут.")
    logger.info("daruv 💕 Mini App запущен на http://%s:%s", host, port)
    return server


def run_server() -> None:
    server = _bind_server_with_retry(HOST, PORT)

    def _stop(signum, _frame) -> None:
        sys.exit(0)

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    logger.info("daruv 💕 Mini App запущен на http://%s:%s", HOST, PORT)
    try:
        server.serve_forever()
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    run_server()
