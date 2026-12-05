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
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="theme-color" content="#10161b"><title>Daruv</title><script src="https://telegram.org/js/telegram-web-app.js"></script><style>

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
.stats{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:12px}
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
.plan{width:100%;display:flex;justify-content:space-between;align-items:center;gap:10px;padding:15px 18px;border-radius:24px;margin-bottom:9px;text-align:left}
.plan b{display:block;font-size:16px}
.plan .pr{font-size:18px;font-weight:800;white-space:nowrap}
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


/* Mobile-first Daruv: silver graphite materials, raspberry accents.
   Reserve the optical glass effect for navigation and controls. */
:root{
 --pink:#ef397c;--pink2:#ff8db7;--t:#f5f7fa;--t2:#b5bec8;--t3:#85919e;
 --st:max(env(safe-area-inset-top,0px),calc(var(--tg-safe-area-inset-top,0px) + var(--tg-content-safe-area-inset-top,0px)));
 --sb:max(env(safe-area-inset-bottom,0px),calc(var(--tg-safe-area-inset-bottom,0px) + var(--tg-content-safe-area-inset-bottom,0px)));
 --sl:max(env(safe-area-inset-left,0px),var(--tg-safe-area-inset-left,0px),var(--tg-content-safe-area-inset-left,0px));
 --sr:max(env(safe-area-inset-right,0px),var(--tg-safe-area-inset-right,0px),var(--tg-content-safe-area-inset-right,0px));
 --page:#10161b;--surface:#202931;--line:rgba(207,223,236,.12);--nav-h:64px;
}
html,body{background:var(--page);min-height:100%;width:100%;overscroll-behavior-x:none}
.aurora{background:radial-gradient(ellipse at 18% 0%,#34424e 0%,transparent 53%),radial-gradient(ellipse at 100% 32%,#482b3d 0%,transparent 37%),linear-gradient(160deg,#1c252d,#10161b 65%);}
.aurora i{display:none}
.shell{width:100%;max-width:480px;padding:calc(var(--st) + 10px) max(16px,calc(var(--sr) + 12px)) calc(var(--sb) + var(--nav-h) + 28px) max(16px,calc(var(--sl) + 12px));}
.shell section{min-width:0}
#p-cmd>h1,#p-chats>h1{font-size:30px;font-weight:720;letter-spacing:-.045em;margin:12px 0 4px}
.sub{font-size:13px;margin:0 0 18px;line-height:1.45}
.glass{background:linear-gradient(150deg,rgba(51,64,76,.77),rgba(29,38,47,.88));border:1px solid var(--line);box-shadow:inset 0 1px 0 rgba(255,255,255,.075),0 5px 16px #00000014;backdrop-filter:none;-webkit-backdrop-filter:none}
.home-brand{display:flex;align-items:center;gap:12px;margin:4px 0 18px;padding:0;min-height:54px}
.home-brand img{width:49px;height:49px;object-fit:contain;filter:drop-shadow(0 3px 8px #0005)}
.home-identity{flex:1;min-width:0}
.home-brand h1{font-size:29px;font-weight:760;letter-spacing:-.052em;line-height:1.05;margin:0 0 3px}
.home-kicker{font-size:12px;color:var(--t2);margin:0;line-height:1.25}
.mus{position:relative;inset:auto;width:44px;height:44px;flex:none;box-shadow:inset 0 1px 1px #fff3,0 3px 10px #0002;background:linear-gradient(160deg,#f3f8ff20,#cad8e008);border:1px solid #e8f4ff24;backdrop-filter:blur(16px);-webkit-backdrop-filter:blur(16px)}
.mus.play{color:var(--pink2);box-shadow:inset 0 1px 1px #fff3}
.mus:not(.play)::after{width:19px;height:1.5px}
.home-caption{font-size:11px;font-weight:650;letter-spacing:.085em;text-transform:uppercase;color:var(--t2);margin:20px 4px 8px}
#home-auto{padding:0;margin:0;border-radius:25px;overflow:hidden}
.home-head{display:flex;justify-content:space-between;align-items:center;gap:8px;margin:0;padding:16px 15px 13px}
.home-head h4{font-size:18px;font-weight:690;letter-spacing:-.025em;margin:0}
.home-state{display:inline-flex;align-items:center;gap:6px;flex:none;font-size:11px;font-weight:600;color:var(--t2);white-space:nowrap}
.home-state i{width:7px;height:7px;border-radius:50%;background:#7d8893}
.home-state.on{color:#8fe0aa}
.home-state.on i{background:#77d59b;box-shadow:0 0 8px #77d59b55}
.home-rows{padding:0 14px}
#home-auto .auto-toggle{display:flex;flex-direction:row;justify-content:space-between;align-items:center;gap:10px;min-height:54px;margin:0;padding:8px 0;border-top:1px solid var(--line);border-bottom:0;font-size:14px;cursor:pointer}
.home-row-text{flex:1;min-width:0;line-height:1.25}
.home-row-text strong{display:block;font-weight:560}
.home-row-text small{display:block;color:var(--t2);font-size:11.5px;margin:3px 0 0;line-height:1.35}
.auto-toggle{justify-content:space-between;flex-direction:row-reverse}
.auto-toggle input{appearance:none;-webkit-appearance:none;display:block;width:48px;height:29px;border:1px solid #edf5ff20;border-radius:17px;background:#11171e;position:relative;flex:none;box-shadow:inset 0 1px 3px #0005;transition:background .22s ease,border-color .22s ease;cursor:pointer;margin:0}
.auto-toggle input:after{content:"";position:absolute;top:2px;left:2px;width:23px;height:23px;border-radius:50%;background:linear-gradient(150deg,#fff,#e1e6ed);box-shadow:0 2px 6px #0005,inset 0 1px 1px #fff;transition:transform .28s cubic-bezier(.22,.85,.25,1)}
.auto-toggle input:checked{background:linear-gradient(160deg,#fc70a5,#d82465);border-color:#ffb6d05c;box-shadow:inset 0 1px 2px #ffd5e66b}
.auto-toggle input:checked:after{transform:translateX(19px)}
.auto-toggle input:focus-visible{outline:2px solid #ffb6d0;outline-offset:3px}
.home-editor{padding:11px 14px 14px;border-top:1px solid var(--line)}
.home-editor label{font-size:12px;font-weight:560;color:var(--t2);margin:0 0 7px}
.auto-panel textarea,.auto-panel select,.auto-panel .inp{background:rgba(8,13,18,.28);border:1px solid #dfeaf51d;border-radius:13px;color:var(--t);font-size:16px}
#home-auto textarea{display:block;min-height:62px;height:66px;resize:vertical;max-height:180px;padding:10px 11px;font-size:16px;line-height:1.35;margin:0}
.home-actions{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:8px}
.home-save-status{flex:1;min-width:0;font-size:11px;color:var(--t2);line-height:1.4}
.btn{height:auto;min-height:46px;border-radius:17px;font-size:14px;font-weight:650;padding:11px 15px;background:linear-gradient(160deg,#f45d94,#d72b6b);border:1px solid #ffb2ce45;box-shadow:inset 0 1px 0 #ffdae64d,0 3px 10px #be22552b;transition:transform .18s ease,background .18s ease}
.btn:active{transform:scale(.97)}
.btn.ghost{color:var(--t);background:#dcecff0b;border:1px solid #dcecff1f;box-shadow:inset 0 1px 0 #ffffff0f;backdrop-filter:none;-webkit-backdrop-filter:none}
.btn:disabled{opacity:.55;cursor:default}
.btn.sm,#home-save{min-height:44px;height:auto;font-size:13px;padding:8px 15px}
#home-save{width:auto;margin:0;border-radius:14px;flex:none}
.home-loading,.home-error{padding:16px}
.home-loading h4,.home-error h4{font-size:18px;margin:0 0 6px}
.home-error p{margin:0 0 9px}
.home-more{border-radius:24px;padding:0;margin:0;overflow:hidden}
.quick-row{display:flex;align-items:center;gap:11px;width:100%;text-align:left;background:none;border:0;padding:12px 13px;min-height:59px;font:inherit;color:var(--t)}
.quick-row+.quick-row{border-top:1px solid var(--line)}
.quick-row:active{background:#e2edfa0c}
.quick-icon{flex:none;display:grid;place-items:center;width:34px;height:34px;border-radius:11px;color:var(--pink2);background:linear-gradient(150deg,#ff87b323,#a8265c1a);border:1px solid #ff9ec125}
.quick-row:nth-child(2) .quick-icon{color:#dbe5ed;background:linear-gradient(150deg,#ecf5ff1c,#b3c2d108);border-color:#dbe5ef1f}
.quick-text{flex:1;min-width:0}
.quick-text b{display:block;font-size:14px;font-weight:610;line-height:1.2}
.quick-text small{display:block;color:var(--t2);font-size:11.5px;line-height:1.3;margin-top:3px}
.quick-chevron{color:var(--t3);display:grid;place-items:center;width:20px;flex:none}
.tabs{position:fixed;left:max(calc(var(--sl) + 12px),calc(50% - 224px));right:max(calc(var(--sr) + 12px),calc(50% - 224px));bottom:calc(var(--sb) + 8px);height:var(--nav-h);padding:5px;border-radius:32px;grid-template-columns:repeat(4,minmax(0,1fr));gap:0;isolation:isolate;border:1px solid #e2efff30;background:linear-gradient(145deg,rgba(179,197,215,.18),rgba(36,48,62,.64) 42%,rgba(24,32,41,.74));backdrop-filter:blur(22px) saturate(150%);-webkit-backdrop-filter:blur(22px) saturate(150%);box-shadow:inset 0 1px 1px #ffffff38,inset 0 -1px 1px #e3efff1f,0 6px 24px #0005}
.tabs .ind{left:5px;top:5px;bottom:5px;width:calc((100% - 10px)/4);border-radius:27px;background:linear-gradient(150deg,#dbe7f320,#c6d6e71c);border:1px solid #dceaff29;box-shadow:inset 0 1px 1px #ffffff35;transition:transform .34s cubic-bezier(.22,.8,.25,1)}
.tabs button{min-width:0;min-height:44px;gap:4px;line-height:1.15;padding:2px 1px;font-size:10px;font-weight:550;letter-spacing:-.015em;white-space:nowrap;color:#c0c9d1;border-radius:26px}
.tabs button svg{width:21px;height:21px;stroke-width:1.8}
.tabs button.on{color:#ff9ac1;font-weight:680}
.tabs button.on svg{stroke-width:2}
.tabs button:active{transform:scale(.94)}
.card,.row{border-radius:19px;margin-bottom:7px}
.ch{padding:10px 11px;gap:8px}
.command-open{gap:9px}
.ic,.ic.pl{width:35px;height:35px;border-radius:11px;background:#e7f2ff0d;border-color:#e7f2ff19;box-shadow:none;color:#b9c9d8}
.ic.pl{color:#ff91bb;background:#ed4f8920;border-color:#ff96b52c}
.cn{font-size:14px;font-weight:640;gap:5px}
.cs{font-size:12px;line-height:1.35}
.tag{font-size:9px;padding:2px 6px}
.cp{width:44px;height:44px;min-width:44px;background:transparent;border-color:transparent;color:#b9c6d3}
.cp:active{background:#c9e6ff18}
.search input{height:44px;border-radius:15px;background:#0c141b55;font-size:16px}
.seg{padding:3px;border-radius:15px;margin-bottom:15px;box-shadow:none;background:#dce9f50b}
.seg button{height:40px;border-radius:12px;font-size:12px}
.seg button.on,.seg button.on.pl{background:#dce9f522;color:#f5f7fa;border:1px solid #e2eaff22;box-shadow:inset 0 1px 0 #fff2}
.seg button.on.pl{color:var(--pink2)}
.gt{font-size:11px;margin:16px 5px 7px;letter-spacing:.06em}
.pf{padding:22px;border-radius:26px}
.pf .av{width:80px;height:80px;box-shadow:0 0 0 2px #dce9f522}
.sb,.stat{border-radius:21px}
.sb{padding:15px}
.view{background:var(--page)}
.vh{margin:calc(var(--st) + 5px) 10px 0;padding:8px 10px;border-radius:20px;min-height:58px}
.back{width:44px;height:44px;box-shadow:inset 0 1px 0 #fff2}
.ov{background:#05090db5}
.sheet{max-width:480px;max-height:calc(100vh - var(--st) - 16px);max-height:calc(100dvh - var(--st) - 16px);border-radius:27px 27px 0 0;padding:10px max(16px,calc(var(--sr) + 12px)) calc(var(--sb) + 16px) max(16px,calc(var(--sl) + 12px));background:linear-gradient(150deg,#2b3640,#182029 65%)!important;box-shadow:0 -8px 30px #0004;overscroll-behavior:contain}
.sheet:before{content:"";display:block;width:32px;height:4px;background:#d9e3ed47;border-radius:8px;margin:0 auto 15px}
.sheet h3{font-size:20px;font-weight:680;letter-spacing:-.025em;margin:0 0 6px}
.sheet>.mut{font-size:12px;margin-bottom:12px}
.sheet .auto-panel{border-radius:19px;padding:13px;margin:10px 0}
.style-sheet-title{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:0 0 8px}
.style-sheet-title h3{margin:0;text-align:left}
.sheet-done{flex:none;min-height:44px;padding:0 13px;border-radius:15px;background:#eaf1ff13;border:1px solid #eaf1ff1f;color:var(--pink2);font-size:14px;font-weight:650}
.style-choices{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:7px;margin:10px 0 15px}
.style-choice{min-height:44px;min-width:0;white-space:normal;overflow-wrap:anywhere;border-radius:13px;border:1px solid #dce9f51f;background:#dce9f50a;color:var(--t2);font-size:13px;font-weight:550;padding:9px 10px;text-align:left}
.style-choice[aria-pressed=true]{color:#ff9ec3;background:#e73a7720;border-color:#ff8db75e;box-shadow:inset 0 1px 0 #ffd2e318}
.style-editor{padding:0;margin:0}
.style-editor label{font-size:12px;color:var(--t2);margin:10px 0 6px}
.style-editor textarea{height:86px}
.style-editor .auto-result{border-radius:13px;font-size:15px;min-height:49px;background:#dce9f50a}
.style-editor .btn{margin-top:13px}
@media(max-width:600px){
 body:has(input:not([type=checkbox]):not([type=radio]):focus) .tabs,body:has(textarea:focus) .tabs{visibility:hidden;transform:translateY(calc(90px + var(--sb)))}
}
@media(max-width:360px){.shell{padding-left:max(11px,calc(var(--sl) + 8px));padding-right:max(11px,calc(var(--sr) + 8px))}.home-brand{margin-bottom:14px}.home-head{padding-left:12px;padding-right:12px}.home-rows,.home-editor{padding-left:12px;padding-right:12px}.home-row-text strong{font-size:13px}.home-row-text small{font-size:11px}.tabs{left:max(8px,calc(var(--sl) + 6px));right:max(8px,calc(var(--sr) + 6px))}.tabs button{font-size:9.5px}.tabs button svg{width:20px;height:20px}}
@media(max-height:690px){.home-brand{margin-bottom:12px}.home-caption{margin-top:14px}.home-head{padding-top:12px;padding-bottom:10px}#home-auto .auto-toggle{min-height:50px}.quick-row{min-height:54px;padding-top:9px;padding-bottom:9px}}
@media(prefers-reduced-transparency:reduce){.tabs,.mus{backdrop-filter:none;-webkit-backdrop-filter:none;background:#27323d}}
html.lite .tabs,html.lite .mus{backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px)}
@media(prefers-reduced-motion:reduce){*,*:before,*:after{transition:none!important;animation:none!important}}

/* Daruv optical glass: graphite and silver from the existing logo, raspberry accents. */
.aurora{background:radial-gradient(ellipse at 18% 0%,#68778666,transparent 58%),radial-gradient(ellipse at 94% 28%,#d73c7e38,transparent 46%),radial-gradient(ellipse at 20% 85%,#68829932,transparent 60%),linear-gradient(155deg,#202a33,#0d1218 70%)}
.aurora i{display:block;filter:blur(18px);opacity:.55}
.glass{background:linear-gradient(150deg,#dce8f22b 0%,#a7bacc0d 25%,#18222b69 65%,#a6bacf12 100%);border:1px solid #e6f4ff33;box-shadow:inset 0 1px 1px #fff5,inset 0 -1px 1px #b4cde52b,0 12px 30px #0004}
#home-auto,.home-more,.sb,.pf{border-radius:34px}
.card,.row{border-radius:27px}
.home-brand img{width:58px;height:58px;border-radius:22px}
.home-brand{gap:14px;margin-bottom:23px}
.home-brand h1{font-size:35px}
.home-head{padding:21px 19px 15px}
.home-head h4{font-size:21px}
.home-rows,.home-editor{padding-left:19px;padding-right:19px}
#home-auto .auto-toggle{min-height:60px}
.auto-toggle input{width:52px;height:32px;border-radius:30px;background:linear-gradient(150deg,#60708048,#131b24);box-shadow:inset 0 1px 3px #0006}
.auto-toggle input:after{width:26px;height:26px}
.auto-toggle input:checked:after{transform:translateX(20px)}
.home-editor{padding-top:15px;padding-bottom:18px}
#home-auto textarea,.auto-panel textarea,.auto-panel select{border-radius:21px;background:#0b141c50;box-shadow:inset 0 1px 5px #0003}
.home-time{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:8px 0 12px}
.home-time label{margin:0;color:var(--t);font-size:13px;font-weight:600}
.home-time select{width:auto;min-width:100px;border-radius:99px;font-size:14px;padding:9px 13px;background:linear-gradient(150deg,#d5e5f220,#70859712)}
.home-time[hidden]{display:none}
.home-actions{flex-direction:column;align-items:stretch;gap:6px;margin-top:12px}
.home-save-status{text-align:center;min-height:15px}
.btn,#home-save{border-radius:999px;min-height:49px;box-shadow:inset 0 1.5px 1px #ffe4ed70,inset 0 -2px 3px #8e1e4b40,0 6px 18px #dd336444}
#home-save{width:100%;font-size:15px}
.quick-row{min-height:67px;padding:12px 17px}
.quick-icon{width:39px;height:39px;border-radius:50%}
.tabs{height:var(--nav-h);border-radius:999px;border:1px solid #e4f3ff66;background:linear-gradient(150deg,#dbe6f24a,#8da1b31c 42%,#16222c8f);backdrop-filter:blur(28px) saturate(165%);-webkit-backdrop-filter:blur(28px) saturate(165%);box-shadow:inset 0 2px 2px #fff5,inset 0 -1px 2px #e6f5ff45,0 12px 35px #0007}
.tabs .ind{border-radius:999px;background:linear-gradient(155deg,#f3f8ff55,#cfdeed19 52%,#8297ac26);border:1px solid #e9f4ff48;box-shadow:inset 0 1px 2px #fff6,0 3px 12px #0003;transition:transform .4s cubic-bezier(.2,.8,.2,1)}
.shell{touch-action:pan-y}
.shell>section.tab-arrive{animation:tab-arrive .32s cubic-bezier(.2,.8,.2,1) both}
@keyframes tab-arrive{from{opacity:.55;transform:translateX(var(--tab-enter,12px))}to{opacity:1;transform:translateX(0)}}
.ov{background:#060a11a6;backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px)}
.sheet{border-radius:38px 38px 0 0;background:linear-gradient(145deg,#465563f5,#202b35fa 45%,#151d26fa)!important;box-shadow:inset 0 1px 2px #fff5,0 -10px 40px #0006}
.sheet-done{border-radius:99px}
.style-sheet-title{align-items:center}
.style-sheet-title h3{font-size:24px}
.style-heading-note{font-size:13px;color:var(--t2);line-height:1.45;margin:4px 0 14px}
.style-source{padding:14px;border:1px solid #e9f3ff25;border-radius:25px;background:#0c141c35;margin-bottom:14px}
.style-source label{display:block;font-size:12px;color:var(--t2);margin-bottom:7px}
.style-source textarea{width:100%;min-height:70px;resize:vertical;font:inherit;font-size:16px;line-height:1.45;padding:11px 12px;background:#09121b60;border:1px solid #e2edfa27;border-radius:18px;color:var(--t)}
.style-choices{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:12px 0 16px}
.style-choice{display:flex;flex-direction:column;align-items:flex-start;gap:8px;min-height:148px;padding:12px;border-radius:25px;color:var(--t);background:linear-gradient(150deg,#d7e8f229,#96a9b50c 60%,#121e2945);border:1px solid #e7f2ff30;box-shadow:inset 0 1px 1px #fff3,0 3px 10px #0002;transition:transform .2s ease,border-color .2s ease,background .2s ease}
.style-choice:active{transform:scale(.97)}
.style-choice[aria-pressed=true]{border-color:#ff8cbbab;background:linear-gradient(145deg,#df699e3b,#8d35551c 70%);box-shadow:inset 0 1px 1px #ffcfe75c,0 0 15px #f3548b19;color:#fff}
.style-card-head{display:flex;align-items:center;gap:7px;font-size:13px;font-weight:700;width:100%;line-height:1.2}
.style-card-head .style-emoji{font-size:19px;flex:none}
.style-bubble{font-size:12.5px;font-weight:450;line-height:1.45;background:#0d16235c;border:1px solid #e4edff1a;border-radius:14px 14px 5px 14px;padding:9px;white-space:pre-wrap;overflow-wrap:anywhere;width:100%;display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;overflow:hidden}
.style-select-label{margin-top:auto;color:#ffd2e4;font-size:11.5px;font-weight:700;display:flex;align-items:center;gap:5px}
.style-footer{position:sticky;bottom:0;padding:12px 0 2px;background:linear-gradient(0deg,#17212bf8 70%,#17212b00);z-index:2}
.style-footer .btn{width:100%;margin:0}
.style-footer .style-reset{margin-top:7px;width:100%;border:0;background:none;color:var(--t2);font:inherit;font-size:13px;min-height:40px}
.style-result{font-size:14px;line-height:1.4;margin:0 0 9px;padding:12px;border-radius:19px;background:#182530eb;border:1px solid #cfe0ee22;max-height:120px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere}
@media(max-width:360px){.style-choices{gap:7px}.style-choice{padding:9px;border-radius:21px}.style-card-head{font-size:12px}.home-head,.home-rows,.home-editor{padding-left:14px;padding-right:14px}}
@media(prefers-reduced-transparency:reduce){.glass,.tabs{background:#28333d}.ov{backdrop-filter:none;-webkit-backdrop-filter:none}}
@media(prefers-reduced-motion:reduce){.shell>section.tab-arrive{animation:none}}


/* Daruv: optical, rounded controls and a readable one-column style picker. */
:root{--glass-edge:#e9f6ff54;--glass-light:#f5fbff3d;--glass-shadow:#03080f80}
.aurora{background:radial-gradient(ellipse at 9% 9%,#b0c1d245,transparent 46%),radial-gradient(ellipse at 93% 42%,#f04c9345,transparent 43%),radial-gradient(ellipse at 27% 88%,#7897b84d,transparent 52%),linear-gradient(145deg,#28333f,#101720 64%,#151b26)}
.glass{background:radial-gradient(ellipse at 18% 0%,#e0eeff24,transparent 62%),linear-gradient(150deg,#c8daea20,#8fa4b510 43%,#0b15243b 71%,#a1bdde16);border:1px solid var(--glass-edge);box-shadow:inset 0 1.5px 1px #fff5,inset 0 -1.5px 1px #b4cbe535,0 8px 28px #0005}
#home-auto,.home-more,.pf,.sb,.stat{border-radius:36px}
.home-more{padding:7px;overflow:visible}
.quick-row{border:1px solid #e8f3ff18;border-radius:999px;margin:0 0 6px;padding:8px 12px;min-height:62px;background:linear-gradient(145deg,#dceaff15,#b8cadb04);box-shadow:inset 0 1px 0 #fff2}
.quick-row+.quick-row{border-top:1px solid #e8f3ff18}
.quick-row:last-child{margin-bottom:0}
.quick-row:active{transform:scale(.975);background:#dcecff24}
.quick-row,.btn,.cp,.seg button,.sheet-done,.back{transition:transform .22s cubic-bezier(.2,.8,.2,1),background .25s,border-color .25s,box-shadow .25s}
.ic,.ic.pl,.quick-icon{width:42px;height:42px;border-radius:50%;box-shadow:inset 0 1px 1px #fff4,0 3px 8px #0003}
.search input,.seg,.seg button,.chip,.pill,.btn,.btn.sm,#home-save,.sheet-done,.tabs,.tabs .ind,.tabs button{border-radius:999px}
.search input{background:#dcecff12;border-color:#e4f2ff35;box-shadow:inset 0 1px 2px #fff2}
.seg{padding:5px;background:#a7bacb14;border-color:#e8f3ff38}
.seg button.on,.seg button.on.pl{background:linear-gradient(150deg,#ecf5ff42,#a4bedf16);box-shadow:inset 0 1px 1px #fff5,0 3px 10px #0003}
.btn,#home-save{background:radial-gradient(ellipse at 28% 0%,#ffb4d7b0,transparent 68%),linear-gradient(155deg,#ed6da5,#dc367c 57%,#a83169);color:#fff;border:1px solid #ffb6d59c;box-shadow:inset 0 1.5px 1px #ffe5f1a0,inset 0 -1.5px 2px #671e4b75,0 6px 20px #ec45813b}
.btn.ghost,.cp,.back,.sheet-done{background:linear-gradient(150deg,#e1f0ff28,#9fb4ca12 52%,#202c3e60);border:1px solid #e9f3ff4b;box-shadow:inset 0 1.5px 1px #fff4,inset 0 -1px 1px #c5dcf12a,0 4px 12px #0003;color:#f5f8ff}
.btn:disabled{opacity:.6;cursor:default}
.cp,.back{border-radius:50%}
.cp.ok{background:#217c55;border-color:#87e8ae}
#home-auto textarea,.auto-panel textarea,.auto-panel select{border-radius:24px;border-color:#e6f4ff34}
.tabs{background:linear-gradient(155deg,#e1eeff38,#adc7df20 30%,#25344876 72%,#c2d7ec1c);backdrop-filter:blur(30px) saturate(170%);-webkit-backdrop-filter:blur(30px) saturate(170%);border-color:#e9f5ff6b;box-shadow:inset 0 1.5px 2px #fff7,inset 0 -2px 2px #a4c0dc50,0 12px 30px #0007}
.tabs .ind{background:radial-gradient(ellipse at 25% 0%,#f0f8ff70,transparent 65%),linear-gradient(145deg,#e3f1ff33,#9cb6d51c);border-color:#ebf4ff6b;box-shadow:inset 0 1px 2px #fff8,0 3px 8px #0004}
.tabs button.on{color:#ffd2e6}
.ov:has(.daruv-style-sheet){background:#050a1390;backdrop-filter:blur(16px);-webkit-backdrop-filter:blur(16px)}
.sheet.daruv-style-sheet{border-radius:38px 38px 0 0;padding:10px max(14px,calc(var(--sr) + 10px)) calc(var(--sb) + 18px) max(14px,calc(var(--sl) + 10px));background:radial-gradient(ellipse at 0% 0%,#788b9d58,transparent 48%),radial-gradient(ellipse at 100% 32%,#8c38644d,transparent 57%),linear-gradient(150deg,#273340f5,#141d28fa 73%)!important;border-color:#e4f1ff66;box-shadow:inset 0 1.5px 2px #fff5,0 -10px 45px #0007;max-height:calc(100vh - var(--st) - 6px);max-height:calc(100dvh - var(--st) - 6px)}
.daruv-style-sheet:before{width:36px;height:5px;margin-bottom:12px;background:#e6edf86b}
.style-sheet-title{display:flex;align-items:center;gap:8px;margin:0 0 6px;padding:0 2px}
.style-sheet-title h3{font-size:25px;font-weight:750;letter-spacing:-.045em;flex:1}
.style-close{flex:none;width:44px;height:44px;padding:0;border-radius:50%;display:grid;place-items:center;font-size:23px;line-height:1}
.style-close:active{transform:scale(.93)}
.style-heading-note{font-size:12px;line-height:1.45;color:#d4dce7;margin:4px 2px 14px}
.style-source{padding:12px 13px;border:1px solid #e5f1ff36;border-radius:28px;background:linear-gradient(145deg,#dceaff18,#08131f45);margin-bottom:12px;box-shadow:inset 0 1px 1px #fff2}
.style-source label{display:block;color:#e3eaf3;font-size:12px;font-weight:600;margin:0 0 6px}
.style-source textarea{display:block;width:100%;min-height:56px;height:56px;padding:10px 13px;border-radius:23px;background:#0b152384;border-color:#dbeaff38;color:#fff;resize:vertical;font-size:16px;line-height:1.3}
.style-source textarea::placeholder{color:#bcc8d9}
.style-source-actions{display:flex;align-items:center;justify-content:space-between;gap:6px;margin-top:8px}
.style-source-actions .btn{min-height:38px;padding:8px 13px;margin:0;font-size:12px}
.style-current{color:#e1e9f3;font-size:12px;line-height:1.35;min-width:0}
.style-current strong{display:block;color:#ffd2e5;font-size:13px;font-weight:650}
.style-choices{display:flex;flex-direction:column;gap:8px;margin:10px 0 0}
.style-choice{width:100%;display:flex;flex-direction:row;align-items:center;gap:11px;text-align:left;min-height:90px;padding:11px 12px;border-radius:44px;color:#fff;white-space:normal;overflow:visible;background:radial-gradient(ellipse at 9% 0%,#dceaff2b,transparent 75%),linear-gradient(150deg,#c7d9ed1c,#859db20d 55%,#111b2870);border:1px solid #e4f1ff45;box-shadow:inset 0 1px 1px #fff4,inset 0 -1px 1px #bfd5ef21,0 4px 14px #0003;transition:transform .22s cubic-bezier(.2,.8,.2,1),border-color .22s,background .22s}
.style-choice:active{transform:scale(.977)}
.style-choice[aria-pressed=true]{color:#fff;background:radial-gradient(ellipse at 10% 0%,#ff91c14b,transparent 75%),linear-gradient(145deg,#cd578638,#632a4b36 68%,#9a567c20);border-color:#ffa0c7d0;box-shadow:inset 0 1px 2px #ffd5e77a,inset 0 -1px 1px #fd9ac138,0 4px 18px #ee5d951c}
.style-choice>.style-emoji{width:44px;height:44px;border-radius:50%;display:grid;place-items:center;flex:none;font-size:22px;background:radial-gradient(ellipse at 26% 0%,#f0f8ff5c,transparent 76%),linear-gradient(150deg,#b7cde82f,#536c8a15);border:1px solid #e3efff53;box-shadow:inset 0 1px 1px #fff5,0 4px 10px #0003}
.style-choice[aria-pressed=true]>.style-emoji{background:radial-gradient(ellipse at 26% 0%,#ffd1e65c,transparent 76%),linear-gradient(150deg,#e96a9b50,#7e355d30);border-color:#ffd0e59c}
.style-card-copy{flex:1;min-width:0;display:block}
.style-card-head{display:block;color:#fff;font-size:15px;line-height:1.25;font-weight:700;width:auto;letter-spacing:-.015em}
.style-bubble{display:block;margin:4px 0 0;padding:0;width:auto;border:0;border-radius:0;background:transparent;color:#dbe4f1;font-size:13px;font-weight:450;line-height:1.4;white-space:pre-wrap;overflow-wrap:anywhere;overflow:visible;-webkit-line-clamp:unset;-webkit-box-orient:initial}
.style-select-label{flex:none;display:inline-flex;align-items:center;justify-content:center;min-height:32px;min-width:66px;max-width:84px;margin:0;padding:6px 9px;border-radius:999px;background:linear-gradient(150deg,#e7f2ff31,#aac3df13);border:1px solid #dfedff40;color:#eff5ff;font-size:10.5px;font-weight:650;line-height:1.15;box-shadow:inset 0 1px 0 #fff3}
.style-choice[aria-pressed=true] .style-select-label{color:#fff;background:linear-gradient(150deg,#ee75a9b0,#c23a7780);border-color:#ffc1dc96;box-shadow:inset 0 1px 1px #ffe0ed74}
.style-reset{flex:none;border-radius:999px;min-height:40px;padding:0 12px;font-size:12px;font-weight:650}
.style-reset:disabled{opacity:.45}
.style-result{font-size:13px;line-height:1.4;margin:8px 0 0;padding:9px 12px;border-radius:21px;border:1px solid #dfeeff22;background:#0c162360;max-height:100px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;color:#f1f5fb}
.style-result[hidden]{display:none}
@media(max-width:360px){.style-choice{gap:7px;padding:10px 9px;border-radius:38px}.style-choice>.style-emoji{width:36px;height:36px;font-size:19px}.style-card-head{font-size:14px}.style-bubble{font-size:12px}.style-select-label{min-width:60px;padding:5px 7px;font-size:10px}.style-sheet-title h3{font-size:22px}.style-reset{padding:0 8px}}
@media(prefers-reduced-motion:reduce){.style-choice,.quick-row,.style-close{transition:none!important}}
@media(prefers-reduced-transparency:reduce){.glass,.tabs{background:#293644}.sheet.daruv-style-sheet{background:#202b38!important}.style-choice{background:#344353}.style-choice[aria-pressed=true]{background:#62344e}}

</style></head>
<body>
<div class="aurora" aria-hidden="true"><i></i><i></i></div>
<audio id="bgm" loop preload="none"></audio>
<main class="shell" id="shell">
  <section id="p-home" aria-labelledby="home-title">
    <header class="brand home-brand"><img class="lg" alt="" width="49" height="49"><div class="home-identity"><h1 id="home-title">Daruv</h1><p class="home-kicker">Личный помощник</p></div><button class="mus glass hidden" id="mus" aria-label="Включить музыку" aria-pressed="false"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg></button></header>
    <section class="auto-panel glass" id="home-auto" aria-label="Автоответчик"><div class="home-loading"><h4>Автоответчик</h4><p class="mut">Загрузка настроек…</p></div></section>
    <div class="home-caption">Инструменты</div>
    <section class="glass home-more" aria-label="Инструменты">
      <button class="quick-row" data-auto-open="1"><span class="quick-icon" data-icon="sparkles" aria-hidden="true"></span><span class="quick-text"><b>Daruv AI и автоответы</b><small>Дополнительные настройки</small></span><span class="quick-chevron" data-icon="next" aria-hidden="true"></span></button>
      <button class="quick-row" id="home-style-open" data-style-open="1"><span class="quick-icon" data-icon="type" aria-hidden="true"></span><span class="quick-text"><b>Стиль сообщения</b><small id="home-style-label">Выбрать стиль без ИИ</small></span><span class="quick-chevron" data-icon="next" aria-hidden="true"></span></button>
      <button class="quick-row" id="ui-sound" type="button" aria-pressed="false"><span class="quick-icon" data-icon="music" aria-hidden="true"></span><span class="quick-text"><b>Звуки интерфейса</b><small id="ui-sound-label">Выключены</small></span><span class="quick-chevron" aria-hidden="true">♪</span></button>
    </section>
  </section>
  <section id="p-cmd" class="hidden" aria-labelledby="cmd-title">
    <h1 id="cmd-title">Команды</h1><p class="sub">Только полезные инструменты</p>
    <div class="search"><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg><label class="sr-only" for="q">Поиск команды</label><input id="q" type="search" placeholder="Поиск команды" autocomplete="off" autocapitalize="off" spellcheck="false"><button class="search-clear hidden" id="clear-search" aria-label="Очистить поиск"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6"/></svg></button></div>
    <div class="seg glass" id="seg" role="group" aria-label="Доступность команд"><button data-f="base" class="on" aria-pressed="true">Бесплатные</button><button data-f="plus" aria-pressed="false">Plus команды ✦</button></div>
    <div id="list"></div>
  </section>
  <section id="p-chats" class="hidden" aria-labelledby="chats-title"><h1 id="chats-title">Чаты</h1><p class="sub">Сохранённая переписка подключённых чатов</p><div id="chats"></div></section>
  <section id="p-me" class="hidden" aria-label="Профиль"><div id="me"></div></section>
</main>
<nav class="tabs glass" id="tabs" aria-label="Основные разделы"><div class="ind" id="ind" aria-hidden="true"></div>
  <button data-t="home" class="on" aria-current="page"><svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 11 12 3l9 8v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1Z"/></svg>Главная</button>
  <button data-t="cmd"><svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m4 17 6-6-6-6M12 19h8"/></svg>Команды</button>
  <button data-t="chats"><svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12Z"/></svg>Чаты</button>
  <button data-t="me"><svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/></svg>Профиль</button>
</nav>
<section class="view" id="view" aria-hidden="true" aria-label="Переписка"><header class="vh glass"><button class="back" id="back" aria-label="Вернуться к чатам" data-icon="back"></button><div id="vav"></div><div><b id="vn"></b><span id="vs"></span></div></header><div class="msgs" id="msgs" role="log" aria-label="Сообщения"></div></section>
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
var G={mod:'Управление чатом',dl:'Загрузки',auto:'Автоответы',privacy:'История и приватность',tools:'Инструменты',txt:'Текст',ai:'Daruv AI',fun:'Для общения',fx:'Пранки'};
var GI={mod:'chat',dl:'download',auto:'bolt',privacy:'shield',tools:'sliders',txt:'type',ai:'sparkles',fun:'heart',fx:'sparkles'};
var C=[
['mod','.mute [время]','.мут','Удаляет входящие сообщения собеседника',['.mute 10m','.mute 2h','.mute']],
['mod','.unmute','.размут','Снимает мут в этом чате',['.unmute']],
['mod','.stop','.стоп','Останавливает текущий эффект',['.stop']],
['mod','.clear [количество]','.очистить','Удаляет последние сообщения',['.clear 10'],1],
['mod','.react эмодзи','.реакция','Добавляет реакцию на новые сообщения',['.react 🔥','.react off'],1],
['dl','.dl ссылка','.скачать','TikTok, Instagram, YouTube и Pinterest. YouTube до 500 МБ — крупные файлы по временной ссылке',['.dl https://youtu.be/…','.dl https://vm.tiktok.com/…','.dl https://instagram.com/reel/…','.dl https://pin.it/…']],
['auto','.afk [причина]','.афк','Сообщает собеседникам, что ты занят',['.afk Скоро вернусь','.afk off'],1],
['auto','.tpl [название]','.шаблон','Сохраняет и отправляет шаблоны ответов',['.tpl save цена Стоимость — 500 ₽','.tpl цена','.tpl list'],1],
['auto','.later время текст','.позже','Отправляет сообщение в этот чат позже',['.later 10m Скоро буду'],1],
['auto','.remind время текст','.напомни','Присылает напоминание тебе в личку',['.remind 30m Позвонить'],1],
['auto','.bday дд.мм [текст]','.др','Поздравляет собеседника с днём рождения',['.bday 25.12 С днём рождения!','.bday off'],1],
['privacy','.save','.сейв','Сохраняет выбранное сообщение или медиа в боте',['.save'],1],
['privacy','.editlog','.редакт','Сохраняет изменения сообщений собеседника',['.editlog'],1],
['privacy','.secret [секунды]','.секрет','Удаляет твои сообщения через заданное время',['.secret 10','.secret off'],1],
['privacy','.antimute','.антимут','Одна попытка восстановления быстро удалённого сообщения',['.antimute'],1],
['privacy','.export','.экспорт','Выгружает сохранённую переписку в файл',['.export'],1],
['privacy','.stats','.стат','Показывает статистику этой переписки',['.stats'],1],
['privacy','.photo','.фото','Запрашивает фото с подтверждением отправки',['.photo'],1],
['privacy','.geo','.гео','Запрашивает геопозицию с согласия собеседника',['.geo'],1],
['tools','.tr [язык] [текст]','.перевод','Переводит текст или сообщение в ответе',['.tr en','.tr en Привет'],1],
['tools','.tts текст','.голос','Превращает текст в голосовое сообщение',['.tts Привет!'],1],
['tools','.stt','.расшифровка','Расшифровывает голосовое или кружок в ответе',['.stt'],1],
['tools','.calc выражение','.счёт, .счет','Вычисляет математическое выражение',['.calc 2+2*2'],1],
['tools','.qr текст или ссылка','.кьюар','Создаёт QR-код',['.qr https://t.me/daruv_bot'],1],
['tools','.time [город]','.время','Показывает время и дату в городе',['.time','.time токио','.time +5']],
['tools','.pass [длина]','.пароль','Присылает новый пароль только тебе в личку',['.pass','.pass 24']],
['txt','.quote [текст]','.цитата','Создаёт картинку-цитату из сообщения',['.quote'],1],
['txt','.kao [название]','.рожа','Отправляет текстовый смайлик',['.kao shrug','.kao hug','.kao flip']],
['txt','.clap текст','.клап','Добавляет хлопки между словами',['.clap это было круто']],
['txt','.mock текст','.сарказм','Чередует заглавные и строчные буквы',['.mock да конечно']],
['txt','.spoiler текст','.спойлер','Скрывает текст под спойлером',['.spoiler секрет']],
['fun','.compliment','.комплимент','Отправляет случайный комплимент',['.compliment']],
['fun','.roll [кубики]','.кубы','Бросает несколько кубиков с нужными гранями',['.roll 2d6','.roll 1d20+3']],
['fun','.rand [от] [до]','.число','Выбирает случайное число',['.rand','.rand 50','.rand 10 20']],
['fun','.pick варианты','.выбор','Выбирает один из твоих вариантов',['.pick пицца | суши | шаурма']],
['fun','.rate [текст]','.оценка','Даёт случайную шуточную оценку',['.rate мой день']],
['fun','.match имя | имя','.пара','Считает шуточную совместимость имён',['.match Аня','.match Аня | Ваня']],
['fun','.tod','.правда','Предлагает вопрос или действие для игры',['.tod']],
['fun','.wish','.предсказание','Отправляет короткое пожелание',['.wish']],
['fx','.fake [режим]','.фейк','Показывает статус набора, голосового или кружка',['.fake typing','.fake voice','.fake video']],
['fx','.dox [имя]','.докс','Имитация поиска данных — только шутка',['.dox','.dox Саша']],
['fx','.snos [причина]','.снос','Имитация жалоб — только шутка',['.snos']],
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
function closeSheet(){AUTO_SEQ++;$('ov').innerHTML='';['shell','tabs','view','adm','mus'].forEach(function(k){$(k).inert=false});$('shell').inert=$('view').classList.contains('on')||$('adm').classList.contains('on');$('tabs').inert=$('shell').inert;$('mus').inert=$('shell').inert;document.body.style.overflow='';if(SHEET_FOCUS&&SHEET_FOCUS.isConnected)SHEET_FOCUS.focus();SHEET_FOCUS=null}
function post(path,body){return fetch(path,{method:'POST',headers:{'X-Init':INIT,'Content-Type':'application/json'},body:JSON.stringify(body)}).then(function(r){return r.json().then(function(j){if(!r.ok)throw j;return j})})}
function api(path){return fetch(path,{headers:{'X-Init':INIT}}).then(function(r){if(!r.ok)throw r.status;return r.json()})}
function au(){return '&a='+encodeURIComponent(INIT)}
function hue(s){var h=0;s=String(s);for(var i=0;i<s.length;i++)h=(h*31+s.charCodeAt(i))%360;return h}
function avatar(name,id,src){var h=hue(id||name),l=(String(name).replace(/[@]/g,'').trim()[0]||'?').toUpperCase();return '<div class="av" style="background:linear-gradient(145deg,hsl('+h+',24%,40%),hsl('+(h+28)%360+',28%,22%))"><span>'+esc(l)+'</span>'+(src?'<img src="'+esc(src)+'" alt="" onerror="this.remove()">':'')+'</div>'}
function countText(n){var a=n%10,b=n%100;return n+' '+(a===1&&b!==11?'команда':a>=2&&a<=4&&(b<12||b>14)?'команды':'команд')}
function daysText(n){var a=n%10,b=n%100;return n+' '+(a===1&&b!==11?'день':a>=2&&a<=4&&(b<12||b>14)?'дня':'дней')}
function empty(ic,title,text,extra){return '<div class="empty glass"><div class="big">'+icon(ic,26)+'</div><h3>'+esc(title)+'</h3><p>'+esc(text)+'</p>'+(extra||'')+'</div>'}

/* Availability filtering also applies while searching; categories stay meaningful. */
function renderCmds(){
  var q=$('q').value.trim().toLowerCase(),out='';
  $('clear-search').classList.toggle('hidden',!q);
  Object.keys(G).forEach(function(g){
    var items=C.filter(function(c){return c[0]===g&&(FILT==='plus')===!!c[5]&&(!q||(c[1]+' '+c[2]+' '+c[3]+' '+c[4].join(' ')).toLowerCase().indexOf(q)>-1)});
    if(!items.length)return;
    out+='<div class="gt"><span>'+esc(G[g])+'</span><b>'+items.length+'</b></div>';
    items.forEach(function(c){var pl=!!c[5],id=c[1],cmd=id.split(' ')[0],open=OPEN===id,domid='detail-'+cmd.slice(1);
      out+='<article class="card glass'+(open?' open':'')+'"><div class="ch"><button class="command-open" data-o="'+esc(id)+'" aria-expanded="'+open+'" aria-controls="'+domid+'"><span class="ic'+(pl?' pl':'')+'" aria-hidden="true">'+icon(({mod:'shield',dl:'download',auto:'clock',privacy:'lock',tools:'sliders',txt:'type',fun:'heart',fx:'sparkles'})[g]||'grid',18)+'</span><span class="ci"><span class="cn">'+esc(id)+'<span class="tag'+(pl?' pl':'')+'">'+(pl?'PLUS':esc(c[2]))+'</span></span><span class="cs" style="display:block">'+esc(c[3])+'</span></span></button><button class="cp" data-c="'+esc(cmd)+'" aria-label="Скопировать '+esc(cmd)+'">'+icon('copy',17)+'</button></div><div class="cb" id="'+domid+'"><div class="chips">'+c[4].map(function(e){return '<button class="chip" data-c="'+esc(e)+'" aria-label="Скопировать пример: '+esc(e)+'">'+esc(e)+'</button>'}).join('')+'</div><div class="al">Также: <code>'+esc(c[2])+'</code>'+(pl?' · доступно с Daruv Plus':' · бесплатно')+'</div></div></article>';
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
function locked(){return empty('lock','Сохрани важное с Plus','Переписка, удалённые и изменённые сообщения из подключённых чатов — в одном месте.','<button class="btn" data-pay="1">Открыть Daruv Plus</button>')}
function loadChats(){$('chats').innerHTML='<div class="skeleton" aria-label="Загрузка чатов"></div><div class="skeleton" aria-hidden="true"></div><div class="skeleton" aria-hidden="true"></div>';api('/api/chats').then(function(d){CHATS=d.chats||[];if(d.locked){$('chats').innerHTML=locked();return}if(!CHATS.length){$('chats').innerHTML=empty('chat','Здесь будут твои чаты','Сообщения из подключённых чатов появятся здесь, когда Daruv их сохранит.');return}$('chats').innerHTML=CHATS.map(function(c){var m=c.last||{},nm=c.name||(c.username?'@'+c.username:'ID '+c.id);return '<button class="row glass" data-chat="'+c.id+'">'+avatar(nm,c.id,'/api/avatar?id='+c.id+au())+'<span class="rm"><span class="rt"><span class="rn">'+esc(nm)+'</span><span class="rd">'+(m.ts?fmtT(m.ts):'')+'</span></span><span class="rl'+(m.d?' del':'')+'">'+(m.d?icon('trash',12)+'Сообщение удалено':(m.o?'<span style="color:var(--pink2)">Ты:</span>':'')+esc(lastText(m)))+(newDel(c)?'<span class="bdg" aria-label="Новых удалённых сообщений: '+newDel(c)+'">'+newDel(c)+'</span>':'')+'</span></span></button>'}).join('')}).catch(function(){$('chats').innerHTML=empty('signal',INIT?'Не удалось загрузить':'Открой через Telegram',INIT?'Проверь соединение и попробуй снова.':'Чаты доступны в Mini App внутри бота.','<button class="btn ghost" data-reload-chats="1">Повторить</button>')})}
var SEEN={},CHAT_REQUEST=0;try{SEEN=JSON.parse(localStorage.getItem('daruv_seen')||'{}')||{}}catch(e){SEEN={}}
function newDel(c){return Math.max(0,(c.del||0)-(SEEN[c.id]||0))}
function markSeen(id){var c=(CHATS||[]).filter(function(x){return x.id==id})[0];if(!c)return;SEEN[c.id]=c.del||0;try{localStorage.setItem('daruv_seen',JSON.stringify(SEEN))}catch(e){}var b=document.querySelector('[data-chat="'+id+'"] .bdg');if(b)b.remove()}
function openChat(id){var req=++CHAT_REQUEST,c=(CHATS||[]).filter(function(x){return x.id==id})[0]||{id:id},nm=c.name||(c.username?'@'+c.username:'ID '+id);$('vav').innerHTML=avatar(nm,id,'/api/avatar?id='+id+au());$('vn').textContent=nm;$('vs').textContent=c.username?'@'+c.username:'Сохранённая переписка';markSeen(id);$('msgs').innerHTML='<div class="day">Загружаю сообщения…</div>';$('view').classList.add('on');$('view').setAttribute('aria-hidden','false');$('tabs').classList.add('hide');$('tabs').inert=true;$('shell').inert=true;$('mus').inert=true;$('back').focus();hap();try{tg.BackButton.show()}catch(e){}api('/api/chat?id='+id).then(function(d){if(req!==CHAT_REQUEST)return;var h='',day='';(d.messages||[]).forEach(function(m){var dd=new Date(m.ts*1000).toLocaleDateString('ru',{day:'numeric',month:'long'});if(dd!==day){day=dd;h+='<div class="day">'+dd+'</div>'}var src='/api/file?c='+id+'&m='+m.id+au(),media='';if(m.f){if(m.k==='photo'||m.k==='sticker')media='<img class="'+(m.k==='sticker'?'stk':'')+'" src="'+src+'" alt="'+(TL[m.k]||'Изображение')+'" onerror="this.outerHTML=\'<span class=fl>Изображение недоступно</span>\'">';else if(m.k==='video'||m.k==='animation'||m.k==='video_note')media='<video src="'+src+'" controls playsinline preload="metadata"></video>';else if(m.k==='voice'||m.k==='audio')media='<audio src="'+src+'" controls preload="none"></audio>';else media='<span class="fl">'+(TL[m.k]||'Файл')+'</span>'}else if(m.k!=='text')media='<span class="fl">'+(TL[m.k]||'')+'</span>';var tm=new Date(m.ts*1000).toLocaleTimeString('ru',{hour:'2-digit',minute:'2-digit'});h+='<div class="b '+(m.o?'out':'in')+(m.d?' dl':'')+'"'+(m.t?' data-msg="'+esc(m.t)+'"':'')+'>'+(m.d?'<div class="dh">'+icon('trash',12)+'Сообщение удалено</div>':'')+'<div class="tx">'+media+(m.k==='sticker'&&m.f?'':esc(m.t))+'</div><span class="mt">'+(m.e?'изм. · ':'')+tm+'</span></div>'});$('msgs').innerHTML=h||'<div class="day">Сообщений пока нет</div>';$('msgs').scrollTop=1e9}).catch(function(e){if(req!==CHAT_REQUEST)return;$('msgs').innerHTML=e===403?locked():empty('signal','Не удалось загрузить','Вернись в список чатов и попробуй ещё раз.')})}
function closeChat(){CHAT_REQUEST++;$('view').classList.remove('on');$('adm').classList.remove('on');$('view').setAttribute('aria-hidden','true');$('adm').setAttribute('aria-hidden','true');$('tabs').classList.remove('hide');$('tabs').inert=false;$('shell').inert=false;$('mus').inert=false;try{tg.BackButton.hide()}catch(e){}var b=document.querySelector('#tabs button.on');if(b)b.focus()}

/* Profile, plans and Telegram Stars payment. */
function loadMe(){return api('/api/me').then(function(d){ME=d;musSetup(d.music);renderMe()}).catch(function(){var u=tg&&tg.initDataUnsafe&&tg.initDataUnsafe.user;ME=u?{name:u.first_name,username:u.username,photo:u.photo_url,id:u.id,plus:{state:'none'},offline:true}:null;renderMe()})}
function renderMe(){
  var d=ME;if(!d){$('me').innerHTML=empty('signal','Открой через Telegram','Твой профиль и подписка доступны в Mini App внутри бота.');return}
  var p=d.plus||{state:'none'},nm=d.name||'Пользователь',pill,big,mut,pc=0,btn;
  if(p.state==='forever'){pill='<span class="pill pk">✦ Навсегда</span>';big='Твой безлимит';mut='Подписка не заканчивается';pc=100;btn=''}
  else if(p.state==='active'){pill='<span class="pill on">Активна</span>';big='Ещё '+daysText(p.days);mut='до '+new Date(p.until*1000).toLocaleDateString('ru',{day:'numeric',month:'long',year:'numeric'});pc=Math.max(4,Math.min(100,p.days/30*100));btn='Продлить Plus'}
  else{pill='<span class="pill">Не активна</span>';big='Plus выключен';mut='Открой удалёнки, чаты и все команды';btn='Открыть Daruv Plus'}
  $('me').innerHTML='<div class="pf glass">'+avatar(nm,d.id,d.photo)+'<h2>'+esc(nm)+'</h2><div class="nk">'+(d.username?'@'+esc(d.username):'ID '+esc(d.id))+'</div></div>'+
  (d.offline?'<div class="notice">Не удалось обновить профиль и подписку. Попробуй ещё раз.</div><button class="btn ghost w" data-reload-me="1">Обновить профиль</button>':'<div class="sb glass"><div class="sbt"><b style="font-size:17px">Daruv Plus</b>'+pill+'</div><div class="big2">'+big+'</div><div class="mut">'+mut+'</div><div class="bar" aria-hidden="true"><i style="width:'+pc+'%"></i></div>'+(btn?'<button class="btn w" data-pay="1">'+btn+'</button>':'')+'</div><div class="stats"><div class="stat glass"><span class="mut">Баланс</span><b>'+(d.balance||0)+' ★</b></div><div class="stat glass"><span class="mut">Сохранено чатов</span><b>'+(d.chats||0)+'</b></div></div>')+
  (d.admin?'<button class="btn white w" data-admin="1" style="margin-top:14px">'+icon('shield',18)+'Админ-панель</button>':'');
}
var PAYING=false;
function showPlans(){var p=ME&&ME.prices;if(!p){api('/api/me').then(function(d){ME=d;showPlans()}).catch(function(){toast('Открой приложение через Telegram')});return}var save=Math.round((1-(p['30d']/30)/(p['7d']/7))*100);function row(k,t,s,hit){return '<button class="plan glass'+(hit?' hit':'')+'" data-buy="'+k+'"><span><b>'+t+'</b><span class="mut">'+s+'</span></span><span class="pr">'+esc(p[k])+' ★</span></button>'}sheet('<h3>Daruv Plus</h3><div class="mut">Выбери удобный срок.<br>Оплата звёздами Telegram.</div>'+row('unlimited','Безлимит навсегда','Один платёж. Все возможности Plus.',1)+row('30d','30 дней',save>0?'На '+save+'% выгоднее за день, чем 7 дней':'Plus на месяц')+row('7d','7 дней','Познакомиться с Plus')+'<button class="btn w ghost" data-close="1">Вернуться</button>')}
function buy(plan){if(PAYING)return;if(!tg||!tg.openInvoice){toast('Обнови Telegram, чтобы оплатить');return}PAYING=true;toast('Открываю оплату…');post('/api/invoice',{plan:plan}).then(function(d){try{tg.openInvoice(d.link,function(st){PAYING=false;if(st==='paid'){closeSheet();toast('Оплачено. Обновляю Plus…');var n=0,old=JSON.stringify(ME&&ME.plus);(function poll(){setTimeout(function(){api('/api/me').then(function(m){ME=m;if(TAB==='me')renderMe();if(JSON.stringify(m.plus)===old&&++n<6)poll()}).catch(function(){})},1500)})()}else if(st==='failed')toast('Оплата не прошла')})}catch(e){PAYING=false;toast('Не удалось открыть оплату')}}).catch(function(){PAYING=false;toast('Не удалось создать счёт')})}

/* Navigation and accessible interactions. */
function setTab(t){if(['home','cmd','chats','me'].indexOf(t)<0||t===TAB)return;var prev=['home','cmd','chats','me'].indexOf(TAB),next=['home','cmd','chats','me'].indexOf(t);TAB=t;['home','cmd','chats','me'].forEach(function(k,i){$('p-'+k).classList.toggle('hidden',k!==t);var b=document.querySelectorAll('#tabs button')[i];b.classList.toggle('on',k===t);if(k===t){b.setAttribute('aria-current','page');$('ind').style.transform='translateX('+i*100+'%)'}else b.removeAttribute('aria-current')});window.scrollTo(0,0);var pane=$('p-'+t);pane.style.setProperty('--tab-enter',next>prev?'16px':'-16px');pane.classList.remove('tab-arrive');void pane.offsetWidth;pane.classList.add('tab-arrive');uiFeedback();if(t==='chats')loadChats();if(t==='me')loadMe();if(t==='home')loadHomeAuto()}

var AUTO_SEQ=0,AUTO_BUSY=false;
var AUTO_STYLES={natural:'Естественный',anime:'Аниме',naruto:'Герой сёнэна',rough:'Резкий',bold:'Дерзкий',cute:'Милый',police:'Детектив',uncle:'Дядька',grandma:'Бабушка',teen:'Молодёжный',formal:'Деловой'};
function autoArea(id,val,max,ph){return '<textarea id="'+id+'" maxlength="'+max+'" placeholder="'+esc(ph||'')+'">'+esc(val||'')+'</textarea>'}
function autoCheck(id,on,title){return '<label class="auto-toggle"><input type="checkbox" id="'+id+'" '+(on?'checked':'')+'>'+esc(title)+'</label>'}
function autoSaveBtn(section){return '<button class="btn sm w" data-auto-save="'+section+'">Сохранить</button>'}
function autoRule(k,v){var row=document.createElement('div');row.className='auto-rule';row.innerHTML='<input class="inp rule-key" aria-label="Ключевое слово" placeholder="Ключевое слово" maxlength="60" value="'+esc(k||'')+'"><textarea class="rule-reply" aria-label="Ответ" placeholder="Ответ" maxlength="1000">'+esc(v||'')+'</textarea><button class="btn sm ghost w" data-auto-remove="1">Удалить правило</button>';return row}
function autoStyles(style){return Object.keys(AUTO_STYLES).map(function(k){return '<option value="'+k+'" '+(k===style?'selected':'')+'>'+esc(AUTO_STYLES[k])+'</option>'}).join('')}
function autoHour(id,val,min,max){return '<input class="inp" id="'+id+'" type="number" min="'+min+'" max="'+max+'" value="'+Number(val)+'">'}
function autoOpen(){
  var req=++AUTO_SEQ;
  if(ME&&ME.plus&&ME.plus.state==='none'){showPlans();return}
  sheet('<h3>Автоответчик</h3><div class="mut">Загрузка настроек…</div><button class="btn w ghost" data-close="1">Назад</button>');
  api('/api/auto').then(function(d){if(req!==AUTO_SEQ||!$('ov').firstChild)return;autoRender(d)}).catch(function(){if(req===AUTO_SEQ&&$('ov').firstChild)sheet('<h3>Автоответчик</h3><div class="mut">Открой Mini App через Telegram с активным Plus.</div><button class="btn w ghost" data-close="1">Назад</button>')})
}
function autoRender(d){
  var a=d.ai, opts='<option value="0">Выключен</option>'+d.chats.map(function(c){return '<option value="'+esc(c.id)+'" '+(String(a.chat_id)===String(c.id)?'selected':'')+'>'+esc(c.name)+'</option>'}).join('');
  var st={pending:'Ожидает согласия',accepted:'Согласие получено',denied:'Собеседник отказался'}[d.consent]||'Согласие ещё не получено';
  sheet('<h3>Автоответчик</h3><div class="mut">Daruv Plus · единые настройки</div>'+
  '<div class="auto-panel glass"><h4>Приветствие</h4><div class="mut">Пустое поле выключает функцию. {name} — имя.</div>'+autoArea('auto-greet',d.greet,1000,'Первое сообщение')+autoSaveBtn('greet')+'</div>'+
  '<div class="auto-panel glass"><h4>Ночной режим</h4>'+autoCheck('auto-night',d.night,'Включить')+'<div class="grid2"><label>С '+autoHour('auto-start',d.start,0,23)+'</label><label>До '+autoHour('auto-end',d.end,0,23)+'</label></div><label>Смещение UTC '+autoHour('auto-tz',d.tz,-12,14)+'</label>'+autoArea('auto-night-text',d.night_text,500,'Ответ ночью')+autoSaveBtn('night')+'</div>'+
  '<div class="auto-panel glass"><h4>Ключевые слова</h4><div id="auto-rules"></div><button class="btn sm ghost w" data-auto-add="1">Добавить правило</button>'+autoSaveBtn('rules')+'</div>'+
  '<div class="auto-panel glass"><h4>✦ Daruv AI</h4><div class="mut" id="ai-limit">'+(d.ready?'Запросов сегодня осталось: '+esc(d.remaining):'API пока не настроен')+'</div>'+autoCheck('ai-allowed',a.allowed,'Разрешаю передачу выбранного текста внешнему AI-сервису')+
  '<div class="mut">Текст запроса отправляется ai-funpay.ru. Не отправляй пароли или личные данные. История чата не передаётся.</div>'+
  '<label for="ai-style">Стиль ответа</label><select id="ai-style">'+autoStyles(a.style)+'</select><label for="ai-instructions">Свои пожелания к стилю</label>'+autoArea('ai-instructions',a.instructions,500,'Коротко, неформально, без лишних эмодзи')+
  '<label for="ai-chat">Чат для AI-автоответов</label><select id="ai-chat">'+opts+'</select><div class="mut" id="ai-consent">'+esc(a.chat_id?st:'Автоответы выключены')+'. Собеседник должен согласиться; AI стоп — отключение.</div>'+autoSaveBtn('ai')+
  '<label for="ai-test">Тест ответа — только для тебя</label>'+autoArea('ai-test','',2000,'Например: Ты где? Когда ответишь?')+'<button class="btn sm ghost w" data-ai-test="1">Проверить ответ</button><div class="auto-result hidden" id="ai-result" role="status"></div></div>'+
  '<button class="btn ghost w" data-close="1">Закрыть</button>');
  d.rules.forEach(function(r){$('auto-rules').appendChild(autoRule(r.keyword,r.reply))})
}
function autoForm(section){
  if(section==='afk')return {section:section,enabled:$('auto-afk').checked,text:$('auto-afk-text').value};
  if(section==='greet')return {section:section,text:$('auto-greet').value};
  if(section==='night')return {section:section,enabled:$('auto-night').checked,start:Number($('auto-start').value),end:Number($('auto-end').value),tz:Number($('auto-tz').value),text:$('auto-night-text').value};
  if(section==='rules')return {section:section,rules:Array.from($('auto-rules').querySelectorAll('.auto-rule')).map(function(x){return {keyword:x.querySelector('.rule-key').value,reply:x.querySelector('.rule-reply').value}})};
  return {section:'ai',allowed:$('ai-allowed').checked,style:$('ai-style').value,instructions:$('ai-instructions').value,chat_id:$('ai-chat').value}
}
function autoSave(btn){
  if(AUTO_BUSY)return;var body=autoForm(btn.dataset.autoSave),req=AUTO_SEQ;
  AUTO_BUSY=true;btn.disabled=true;
  post('/api/auto',body).then(function(d){if(req===AUTO_SEQ&&$('ov').firstChild){toast('Сохранено');if(body.section==='ai'){var result=$('ai-result');result.classList.remove('hidden');result.textContent=d.ai.chat_id?'AI выбран для чата. Ответы — после согласия собеседника.':'Настройки AI сохранены.';$('ai-consent').textContent=d.ai.chat_id?'Статус: '+({pending:'ожидает согласия',accepted:'согласие получено',denied:'отказ'}[d.consent]||'ещё нет согласия'):'Автоответы выключены'}}}).catch(function(){if(req===AUTO_SEQ)toast('Не удалось сохранить. Проверь настройки.')}).finally(function(){AUTO_BUSY=false;btn.disabled=false})
}
function autoTest(btn){
  if(AUTO_BUSY)return;
  var t=$('ai-test').value.trim(),out=$('ai-result'),req=AUTO_SEQ;
  if(!$('ai-allowed').checked||!t){toast('Разреши AI и введи тестовый текст');return}
  AUTO_BUSY=true;btn.disabled=true;out.classList.remove('hidden');out.textContent='Daruv AI отвечает…';
  post('/api/ai/test',{text:t,style:$('ai-style').value,instructions:$('ai-instructions').value}).then(function(d){if(req===AUTO_SEQ&&out.isConnected){out.textContent=d.answer;$('ai-limit').textContent='Запросов сегодня осталось: '+d.remaining}}).catch(function(e){if(req===AUTO_SEQ&&out.isConnected)out.textContent=e&&e.message?e.message:'Сохрани настройки AI и проверь доступность API.'}).finally(function(){AUTO_BUSY=false;btn.disabled=false})
}

function messageStyleCatalog(){
 return {natural:['Без стиля','◯'],funny:['Смешной','😂'],cute:['Милый','💕'],confident:['Уверенный','😎'],cold:['Холодный','🧊'],kind:['Добрый','🫶'],smart:['Умный','🧠'],beautiful:['Красивый','✨'],bold:['Дерзкий','🔥'],lazy:['Ленивый','💤'],gentle:['Нежный','🌸']};
}
function messageStyle(raw,key){
 var s=String(raw==null?'':raw).trim();
 if(!s||key==='natural'||!messageStyleCatalog()[key])return s;
 // Avoid changing URLs, handles and inline code. The local formatter is deliberately conservative.
 if(/(?:https?:\/\/|www\.|t\.me\/|@[\w]+|`)/i.test(s))return s;
 var flat=s.replace(/[ \t]+/g,' ');
 var rules={
 funny:[[/^привет(?:!|[,.])?/i,'Хей!'],[/\bLOL\b/gi,'ахах'],[/отвечу позже/gi,'позже вернусь на связь'],[/немного занят/gi,'в режиме занятости']],
 cute:[[/^привет(?:!|[,.])?/i,'Приветик!'],[/отвечу позже/gi,'напишу чуть позже']],
 confident:[[/^привет(?:!|[,.])?/i,'Привет.'],[/я сейчас немного занят/gi,'Сейчас занят'],[/отвечу позже/gi,'отвечу, когда освобожусь']],
 cold:[[/^привет(?:!|[,.])?/i,'Привет.'],[/я сейчас немного занят/gi,'Занят'],[/я немного занят/gi,'Занят']],
 kind:[[/^привет(?:!|[,.])?/i,'Привет!'],[/отвечу позже/gi,'напишу, когда освобожусь']],
 smart:[[/^привет(?:!|[,.])?/i,'Приветствую.'],[/я сейчас немного занят/gi,'Сейчас я занят'],[/отвечу позже/gi,'отвечу по возможности позже']],
 beautiful:[[/^привет(?:!|[,.])?/i,'Привет!'],[/отвечу позже/gi,'напишу, как освобожусь']],
 bold:[[/^привет(?:!|[,.])?/i,'Йо!'],[/я сейчас немного занят/gi,'Сейчас занят'],[/отвечу позже/gi,'отвечу потом']],
 lazy:[[/^привет(?:!|[,.])?/i,'прив'],[/я сейчас немного занят/gi,'щас занят'],[/отвечу позже/gi,'напишу потом']],
 gentle:[[/^привет(?:!|[,.])?/i,'Привет!'],[/отвечу позже/gi,'напишу чуть позже']]
 };
 (rules[key]||[]).forEach(function(pair){flat=flat.replace(pair[0],pair[1])});
 var lower=flat.charAt(0).toLowerCase()+flat.slice(1),upper=flat.charAt(0).toUpperCase()+flat.slice(1);
 var end=function(t){return /[.!?…]$/.test(t)?t:t+'.'}, bare=function(t){return t.replace(/[.!…]+$/,'')};
 switch(key){
  case 'funny':return bare(upper)+' 😅';
  case 'cute':return bare(lower)+' 💕';
  case 'confident':return end(upper.replace(/!+/g,'!'));
  case 'cold':return end(upper.replace(/!+/g,'.').replace(/\.{2,}/g,'.'));
  case 'kind':return end(upper)+' 🫶';
  case 'smart':return end(upper.replace(/\s+([,.;!?])/g,'$1').replace(/!{2,}/g,'!'));
  case 'beautiful':return '✦ '+bare(upper)+' ✨';
  case 'bold':return /[?]$/.test(upper)?upper+' 🔥':bare(upper)+'! 🔥';
  case 'lazy':return bare(lower.replace(/!+/g,''))+'… 💤';
  case 'gentle':return bare(upper)+' 🌸';
  default:return s;
 }
}
function messageStyleChoices(){var c=messageStyleCatalog(),r={};Object.keys(c).forEach(function(k){r[k]=c[k][0]});return r}
function savedMessageStyle(){
 var key='natural';try{key=localStorage.getItem('daruv_message_style')||'natural'}catch(e){}
 var old={soft:'gentle',casual:'lazy',formal:'smart',bright:'beautiful',minimal:'cold'};key=old[key]||key;
 return messageStyleChoices()[key]?key:'natural';
}
function syncStyleLabel(){var el=$('home-style-label');if(el)el.textContent=messageStyleChoices()[savedMessageStyle()]+' · без ИИ'}
function styleRow(k,style,source){
 var c=messageStyleCatalog()[k],on=k===style;
 if(!c)return '';
 return '<button type="button" class="style-choice" data-style-choice="'+esc(k)+'" aria-pressed="'+on+'"><span class="style-emoji" aria-hidden="true">'+esc(c[1])+'</span><span class="style-card-copy"><span class="style-card-head">'+esc(c[0])+'</span><span class="style-bubble">'+esc(messageStyle(source,k))+'</span></span><span class="style-select-label">'+(on?'✓ Выбран':'Выбрать')+'</span></button>';
}
function openMessageStyle(){
 var choices=messageStyleCatalog(),style=savedMessageStyle(),example='Привет! Я сейчас немного занят, отвечу позже.';
 sheet('<div class="style-sheet-title"><h3>Стиль сообщения</h3><button type="button" class="sheet-done style-reset" id="style-reset"'+(style==='natural'?' disabled':'')+'>Убрать</button><button type="button" class="sheet-done style-close" data-close="1" aria-label="Закрыть">×</button></div><p class="style-heading-note">Выбери по примеру или введи свой текст. Обработка без ИИ.</p><div class="style-source"><label for="style-input">Твоё сообщение</label>'+autoArea('style-input','',2000,example)+'<div class="style-source-actions"><span class="style-current">Сейчас выбран<strong id="style-current">'+esc(choices[style][0])+'</strong></span><button type="button" class="btn ghost" id="style-copy" disabled>'+icon('copy',15)+' Копировать</button></div><div class="style-result" id="style-output" role="status" hidden></div></div><div class="style-choices" id="style-choices">'+Object.keys(choices).map(function(k){return styleRow(k,style,example)}).join('')+'</div>');
 var panel=$('ov').querySelector('.sheet');panel.classList.add('daruv-style-sheet');
 var input=$('style-input'),output=$('style-output'),copyBtn=$('style-copy'),reset=$('style-reset'),current=$('style-current'),list=$('style-choices'),result='';
 var buttons=Array.prototype.slice.call(list.querySelectorAll('button[data-style-choice]'));
 function update(){
   var raw=input.value.trim(),source=raw||example;result=raw?messageStyle(raw,style):'';
   output.hidden=!raw;output.textContent=result;copyBtn.disabled=!raw;reset.disabled=style==='natural';current.textContent=choices[style][0];
   buttons.forEach(function(b){var k=b.dataset.styleChoice,on=k===style,preview=b.querySelector('.style-bubble'),action=b.querySelector('.style-select-label');b.setAttribute('aria-pressed',String(on));if(preview)preview.textContent=messageStyle(source,k);if(action)action.textContent=on?'✓ Выбран':'Выбрать'});
 }
 function choose(k){if(!choices[k])return;style=k;try{localStorage.setItem('daruv_message_style',style)}catch(e){}syncStyleLabel();uiFeedback();update()}
 buttons.forEach(function(b){b.onclick=function(){choose(b.dataset.styleChoice)}});
 input.oninput=update;
 copyBtn.onclick=function(){if(!copyBtn.disabled&&result){uiFeedback('success');copy(result,this)}};
 reset.onclick=function(){choose('natural')};
 update();
}

document.addEventListener('click',function(e){var n=e.target.nodeType===1?e.target:e.target.parentElement;if(!n||!n.closest)return;var el;
  if(n.closest('[data-style-open]')){openMessageStyle();return}
  if(n.closest('[data-auto-open]')){autoOpen();return}
  if(el=n.closest('[data-auto-save]')){autoSave(el);return}
  if(el=n.closest('[data-ai-test]')){autoTest(el);return}
  if(n.closest('[data-auto-add]')){var rules=$('auto-rules');if(rules.children.length<30)rules.appendChild(autoRule('',''));return}
  if(el=n.closest('[data-auto-remove]')){el.closest('.auto-rule').remove();return}
  if(n.closest('[data-close]')||n.getAttribute('data-bg')){closeSheet();return}
  if(el=n.closest('[data-mus]')){if(el.dataset.mus==='add')$('mfile').click();else musRemove();return}
  if(el=n.closest('[data-backup-create]')){createBackup(el);return}
  if(n.closest('[data-storage-retry]')){loadStorage();return}
  if(n.closest('[data-backups]')){loadBackups();return}
  if(el=n.closest('[data-backup-download]')){downloadBackup(el.dataset.backupDownload);return}
  if(el=n.closest('[data-buy]')){hap('medium');buy(el.dataset.buy);return}
  if(el=n.closest('[data-act]')){hap('medium');adminAct(el);return}
  if(el=n.closest('[data-user]')){userSheet(el.dataset.user);return}
  if(n.closest('[data-admin]')){openAdmin();return}
  if(n.closest('#aback')||n.closest('#back')){closeChat();return}
  if(!n.closest('video,audio,img')&&(el=n.closest('[data-msg]'))){if(!String(getSelection()))copy(el.dataset.msg);return}
  if(el=n.closest('[data-c]')){copy(el.dataset.c,el);return}
  if(el=n.closest('[data-o]')){var id=el.dataset.o;OPEN=OPEN===id?null:id;hap();renderCmds();var updated=Array.prototype.find.call(document.querySelectorAll('[data-o]'),function(b){return b.dataset.o===id});if(updated)updated.focus({preventScroll:true});return}
  if(n.closest('[data-pay]')){hap('medium');showPlans();return}
  if(el=n.closest('[data-chat]')){openChat(el.dataset.chat);return}
  if(el=n.closest('#tabs button')){setTab(el.dataset.t);return}
  if(el=n.closest('#seg button')){FILT=el.dataset.f;document.querySelectorAll('#seg button').forEach(function(b){var on=b===el;b.classList.toggle('on',on);b.classList.toggle('pl',on&&FILT==='plus');b.setAttribute('aria-pressed',String(on))});hap();renderCmds();return}
  if(n.closest('#clear-search')){$('q').value='';renderCmds();$('q').focus();return}
  if(n.closest('[data-reload-chats]')){loadChats();return}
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
try{tg.ready();tg.expand();tg.setHeaderColor('#10161b');tg.setBackgroundColor('#10161b');if(tg.setBottomBarColor)tg.setBottomBarColor('#10161b');tg.disableVerticalSwipes&&tg.disableVerticalSwipes();tg.BackButton.onClick(function(){if($('ov').firstChild)closeSheet();else closeChat()})}catch(e){}
var HOME_SEQ=0;
renderCmds();loadMe();syncStyleLabel();loadHomeAuto();initUiGestures();
function homeToggle(id,on,title,detail){
  return '<label class="auto-toggle" for="'+id+'"><span class="home-row-text"><strong>'+esc(title)+'</strong><small>'+esc(detail)+'</small></span><input type="checkbox" id="'+id+'" '+(on?'checked':'')+'></label>';
}
function loadHomeAuto(){
  var el=$('home-auto'),req=++HOME_SEQ;
  api('/api/auto').then(function(d){
    if(req!==HOME_SEQ)return;
    var m=d.mode||{},active=d.afk||m.inactive||m.delayed;
    el.innerHTML='<div class="home-head"><h4>Автоответчик</h4><span class="home-state '+(active?'on':'')+'"><i></i><span>'+ (active?'Активен':'Выключен')+'</span></span></div>'+
      '<div class="home-rows">'+
      homeToggle('home-afk',d.afk,'Сейчас занят','Ручной режим AFK')+
      homeToggle('home-inactive',m.inactive,'Когда меня нет','Нет исходящих сообщений 10 минут')+
      homeToggle('home-delay',m.delayed,'Не отвечаю','Автоответ, если не написал в чат')+'</div>'+
      '<div class="home-editor"><div class="home-time" id="home-time"><label for="home-minutes">Отвечать через</label><select id="home-minutes">'+[1,2,3,5,10,15,20,30,45,60].map(function(v){return '<option value="'+v+'" '+(v===Number(m.delay_minutes||5)?'selected':'')+'>'+v+' мин</option>'}).join('')+'</select></div><label for="home-text">Текст автоответа</label>'+autoArea('home-text',d.afk?d.afk_text:m.text,500,'Сейчас занят, отвечу позже.')+
      '<div class="home-actions"><span class="home-save-status" id="home-save-status" role="status">Настройки сохранены</span><button class="btn" id="home-save">Сохранить</button></div></div>';
    var fields=['home-afk','home-inactive','home-delay','home-text','home-minutes'].map($);
    var b=$('home-save'),status=$('home-save-status');
    function current(){return {section:'home',manual:fields[0].checked,inactive:fields[1].checked,delayed:fields[2].checked,text:fields[3].value,delay_minutes:Number(fields[4].value)}}
    var saved=JSON.stringify(current());b.disabled=true;
    function dirty(){var changed=JSON.stringify(current())!==saved;b.disabled=!changed;status.textContent=changed?'Есть изменения':'Настройки сохранены';$('home-time').hidden=!fields[2].checked}dirty();
    fields.forEach(function(f){f.addEventListener('input',dirty);f.addEventListener('change',dirty)});
    b.onclick=function(){
      var payload=current();b.disabled=true;fields.forEach(function(f){f.disabled=true});status.textContent='Сохраняю…';
      post('/api/auto',payload).then(function(){if(req===HOME_SEQ){uiFeedback('success');toast('Сохранено');loadHomeAuto()}}).catch(function(){if(req!==HOME_SEQ)return;fields.forEach(function(f){f.disabled=false});b.disabled=false;status.textContent='Не удалось сохранить';toast('Попробуй ещё раз')})
    };
  }).catch(function(status){if(req!==HOME_SEQ)return;el.innerHTML='<div class="home-error"><h4>Автоответчик</h4><p class="mut">'+(status===403?'Доступно с Daruv Plus.':'Не удалось загрузить настройки.')+'</p><button class="btn ghost w" id="home-retry">'+(status===403?'Открыть Daruv Plus':'Повторить')+'</button></div>';$('home-retry').onclick=status===403?showPlans:loadHomeAuto})
}
function uiSoundEnabled(){try{return localStorage.getItem('daruv_ui_sound')==='1'}catch(e){return false}}
function uiFeedback(kind){
 hap(kind==='success'?'medium':'light');if(!uiSoundEnabled())return;
 try{
   var Audio=window.AudioContext||window.webkitAudioContext;if(!Audio)return;
   var ctx=uiFeedback.ctx||(uiFeedback.ctx=new Audio());if(ctx.state==='suspended')ctx.resume().catch(function(){});
   var osc=ctx.createOscillator(),gain=ctx.createGain(),t=ctx.currentTime;
   osc.type='sine';osc.frequency.setValueAtTime(kind==='success'?740:490,t);osc.frequency.exponentialRampToValueAtTime(kind==='success'?980:360,t+.08);
   gain.gain.setValueAtTime(.0001,t);gain.gain.exponentialRampToValueAtTime(.055,t+.012);gain.gain.exponentialRampToValueAtTime(.0001,t+.11);
   osc.connect(gain);gain.connect(ctx.destination);osc.start(t);osc.stop(t+.12);osc.onended=function(){osc.disconnect();gain.disconnect()};
 }catch(e){}
}
function initUiGestures(){
 var sound=$('ui-sound'),label=$('ui-sound-label');function syncSound(){var on=uiSoundEnabled();sound.setAttribute('aria-pressed',String(on));label.textContent=on?'Включены':'Выключены'}syncSound();
 sound.onclick=function(){try{localStorage.setItem('daruv_ui_sound',uiSoundEnabled()?'0':'1')}catch(e){}syncSound();uiFeedback()};
 var start=null,order=['home','cmd','chats','me'],shell=$('shell');
 shell.addEventListener('touchstart',function(e){start=null;if(e.touches.length!==1||shell.inert||e.target.closest('button,input,textarea,select,a,label,video,audio,[contenteditable]')||$('ov').firstChild)return;var p=e.touches[0];if(p.clientX<22||p.clientX>window.innerWidth-22)return;start={x:p.clientX,y:p.clientY,t:Date.now()}},{passive:true});
 shell.addEventListener('touchend',function(e){if(!start)return;var p=e.changedTouches[0],dx=p.clientX-start.x,dy=p.clientY-start.y,dt=Date.now()-start.t;start=null;if(dt>650||Math.abs(dx)<64||Math.abs(dx)<Math.abs(dy)*1.7)return;var index=order.indexOf(TAB)+(dx<0?1:-1);if(order[index])setTab(order[index])},{passive:true});
 shell.addEventListener('touchcancel',function(){start=null},{passive:true});
 var sheetStart=null,overlay=$('ov');
 overlay.addEventListener('touchstart',function(e){sheetStart=null;var panel=e.target.closest('.sheet');if(!panel||panel.scrollTop>0||e.touches.length!==1||e.target.closest('button,input,textarea,select,a'))return;var p=e.touches[0];if(p.clientY-panel.getBoundingClientRect().top>62)return;sheetStart={x:p.clientX,y:p.clientY,t:Date.now()}},{passive:true});
 overlay.addEventListener('touchend',function(e){if(!sheetStart)return;var p=e.changedTouches[0],dy=p.clientY-sheetStart.y,dx=p.clientX-sheetStart.x,dt=Date.now()-sheetStart.t;sheetStart=null;if(dt<750&&dy>75&&dy>Math.abs(dx)*1.6)closeSheet()},{passive:true});
 overlay.addEventListener('touchcancel',function(){sheetStart=null},{passive:true});
}

</script></body></html>
"""

HTML_BYTES: bytes = MINI_APP_HTML.encode("utf-8")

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
</style></head>
<body><main class="shell">
  <header class="brand"><div class="wordmark">daruv</div><img src="__DARUV_LOGO__" alt="Персонаж Daruv"></header>
  <div class="eyebrow">Только с твоего согласия</div><h1 id="title">Поделиться фото</h1>
  <section class="card" id="card" aria-labelledby="title">
    <div class="icon" id="ico" aria-hidden="true"></div>
    <p class="intro" id="intro"></p>
    <div class="privacy" id="privacy"><svg width="15" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 15v2"/></svg><span id="privacy-text"></span></div>
    <p class="status" id="status" role="status" aria-live="polite">Ничего не отправлено.</p>
    <video id="feed" class="preview feed hidden" autoplay playsinline muted aria-label="Предпросмотр камеры"></video>
    <img id="photo" class="preview hidden" alt="Твой снимок перед отправкой">
    <div id="geo-preview" class="coords hidden"><span>Твоя геопозиция</span><b id="coordinates"></b><span id="accuracy"></span><br><a id="map" class="map" target="_blank" rel="noopener noreferrer">Открыть в Google Картах <span aria-hidden="true">↗</span></a></div>
    <p id="preview-caption" class="caption hidden">Проверь данные перед отправкой.</p>
    <div class="actions" id="actions">
      <button class="btn" id="start" type="button">Открыть камеру</button>
      <button class="btn hidden" id="capture" type="button">Сделать снимок</button>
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
  state('live');setStatus('Камера открыта. Выбери момент и сделай снимок.');$('capture').focus();
 }catch(e){if(run!==generation)return;stopCamera();state('initial');setStatus(errText(e),'error')}
}
async function capture(){
 if(stage!=='live')return;const run=generation;$('capture').disabled=true;
 try{
  const v=$('feed');if(!v.videoWidth||!v.videoHeight)throw new Error('Кадр ещё не готов.');
  const k=Math.min(1,1280/Math.max(v.videoWidth,v.videoHeight)),c=document.createElement('canvas');c.width=Math.max(1,Math.round(v.videoWidth*k));c.height=Math.max(1,Math.round(v.videoHeight*k));const x=c.getContext('2d');if(!x)throw new Error('Не удалось подготовить снимок.');x.translate(c.width,0);x.scale(-1,1);x.drawImage(v,0,0,c.width,c.height);
  const blob=await new Promise(resolve=>c.toBlob(resolve,'image/jpeg',.88));if(run!==generation)return;if(!blob)throw new Error('Не удалось создать снимок.');
  photoBlob=blob;photoUrl=URL.createObjectURL(blob);$('photo').src=photoUrl;stopCamera();show('photo',true);show('preview-caption',true);$('preview-caption').textContent='Этот снимок получит человек, который прислал ссылку.';state('preview');setStatus('Снимок готов. Он ещё не отправлен.');$('send').focus();
 }catch(e){if(run!==generation)return;$('capture').disabled=false;setStatus(errText(e),'error')}
}
function startGeo(){
 if(!['initial','preview'].includes(stage))return;const run=++generation;clearPreview();state('opening');setStatus('Разреши доступ, чтобы проверить координаты перед отправкой.');
 if(!navigator.geolocation){state('initial');setStatus('Геолокация не поддерживается этим браузером.','error');return}
 navigator.geolocation.getCurrentPosition(pos=>{if(run!==generation)return;geo={lat:pos.coords.latitude,lon:pos.coords.longitude,accuracy:pos.coords.accuracy};$('coordinates').textContent=geo.lat.toFixed(5)+', '+geo.lon.toFixed(5);$('accuracy').textContent='Точность: около '+Math.round(geo.accuracy)+' м';$('map').href='https://maps.google.com/?q='+encodeURIComponent(geo.lat+','+geo.lon);show('geo-preview',true);show('preview-caption',true);$('preview-caption').textContent='Эти координаты получит человек, который прислал ссылку.';state('preview');setStatus('Геопозиция определена. Она ещё не отправлена.');$('send').focus()},e=>{if(run!==generation)return;state('initial');setStatus(errText(e),'error')},{enableHighAccuracy:true,timeout:20000,maximumAge:0});
}
async function send(){
 if(stage!=='preview'||(IS_GEO?!geo:!photoBlob))return;
 state('sending');setStatus('Отправляю после твоего подтверждения…');
 try{
  const options={method:'POST',headers:{'Content-Type':IS_GEO?'application/json':'image/jpeg'},body:IS_GEO?JSON.stringify(geo):photoBlob,cache:'no-store',credentials:'omit'};
  const r=await fetch('/api/share/'+(IS_GEO?'geo/':'photo/')+encodeURIComponent(TOKEN),options),d=await r.json().catch(()=>({}));if(!r.ok||!d.ok)throw new Error(apiErr(d));
  state('success');$('card').classList.add('success');$('title').textContent='Готово';$('intro').textContent=IS_GEO?'Геопозиция отправлена.':'Фото отправлено.';$('privacy-text').textContent='Получатель — человек, который прислал тебе эту ссылку.';$('preview-caption').textContent=IS_GEO?'Отправленные координаты':'Отправленный снимок';setStatus('Отправлено по твоему подтверждению.','ok');
 }catch(e){state('preview');setStatus(e.message||'Не удалось подтвердить отправку. Попробуй ещё раз.','error')}
}
function start(){if(IS_GEO)startGeo();else startPhoto()}
$('start').addEventListener('click',start);$('capture').addEventListener('click',capture);$('send').addEventListener('click',send);$('retry').addEventListener('click',start);$('cancel').addEventListener('click',reset);
if(IS_GEO){$('title').textContent='Поделиться геопозицией';$('intro').innerHTML='Твои координаты получит <strong>человек, который прислал эту ссылку</strong>.';$('privacy-text').textContent='Сначала проверь точку. Отправка произойдёт только после нажатия «Отправить геопозицию».';$('ico').innerHTML=icon('<path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/>');$('start').textContent='Выбрать геопозицию';$('retry').textContent='Определить заново';document.title='Daruv · Геопозиция'}
else{$('intro').innerHTML='Один снимок получит <strong>человек, который прислал эту ссылку</strong>.';$('privacy-text').textContent='Доступ к камере ничего не отправляет. Ты увидишь снимок и отдельно подтвердишь отправку.';$('ico').innerHTML=icon('<path d="M3 7h4l2-3h6l2 3h4v13H3V7Z"/><circle cx="12" cy="13" r="4"/>');document.title='Daruv · Фото'}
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


def api_me(user: dict) -> dict:
    uid = int(user["id"])
    name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x) or "Пользователь"
    with closing(db_connect()) as conn:
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()
        try:
            chats = conn.execute("SELECT COUNT(*) FROM chat_peers WHERE owner_id = ?", (uid,)).fetchone()[0]
        except sqlite3.Error:
            chats = 0
    return {
        "id": uid, "name": name, "username": user.get("username") or (row["username"] if row else ""),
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
        peers = conn.execute(
            "SELECT chat_id, username, name FROM chat_peers WHERE owner_id = ? ORDER BY last_ts DESC LIMIT 100", (uid,)
        ).fetchall()
        for p in peers:
            last = conn.execute(
                "SELECT message_id, is_out, content_type, text_content, file_id, ts, deleted FROM chat_log "
                "WHERE owner_id = ? AND chat_id = ? ORDER BY ts DESC, message_id DESC LIMIT 1", (uid, p["chat_id"])
            ).fetchone()
            if not last:
                continue
            dels = conn.execute(
                "SELECT COUNT(*) FROM chat_log WHERE owner_id = ? AND chat_id = ? AND deleted = 1", (uid, p["chat_id"])
            ).fetchone()[0]
            out.append({
                "id": p["chat_id"], "name": p["name"], "username": p["username"], "del": dels,
                "last": {"t": (last["text_content"] or "")[:120], "k": last["content_type"], "ts": last["ts"],
                         "d": last["deleted"], "o": last["is_out"]},
            })
    return {"locked": False, "chats": out}


def api_chat(uid: int, chat_id: int) -> dict:
    if not has_plus(uid):
        raise PermissionError
    with closing(db_connect()) as conn:
        rows = conn.execute(
            "SELECT message_id, is_out, content_type, text_content, file_id IS NOT NULL AS hf, ts, deleted, edited "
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

    def _auth(self, query: dict):
        return validate_init_data(self.headers.get("X-Init") or query.get("a", ""))

    def _handle(self) -> None:
        try:
            url = urlparse(self.path)
            path = url.path
            query = dict(parse_qsl(url.query))

            if path in ("/health", "/healthz", "/ping"):
                return self._json({"status": "ok", "app": "daruv"})
            dl_match = re.fullmatch(r"/dl-file/([A-Za-z0-9_-]{43})", path)
            if dl_match:
                return daruv_downloads.serve(self, dl_match.group(1))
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
                page = (SHARE_PAGE_HTML.replace("__TOKEN__", token)
                        .replace("__KIND__", kind)
                        .replace("__BOT_USERNAME__", html.escape(BOT_USERNAME))
                        .replace("__DARUV_LOGO__", logo_data_uri)
                        .replace("__OG_TITLE__", html.escape(og_title, quote=True))
                        .replace("__OG_DESC__", html.escape(og_desc, quote=True))
                        .replace("__OG_IMAGE__", html.escape(og_base + "/logo.png", quote=True)))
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
                        name = query.get("name", "")
                        if not is_backup_filename(name):
                            return self._json({"error": "bad_name"}, 400)
                        backup_path = os.path.join(BACKUP_DIR, name)
                        if not os.path.isfile(backup_path):
                            return self._json({"error": "not_found"}, 404)
                        with open(backup_path, "rb") as fh:
                            data = fh.read()
                        return self._send(200, data, "application/octet-stream", {
                            "Content-Disposition": f'attachment; filename="{name}"',
                            "X-Content-Type-Options": "nosniff",
                        })
                    return self._json({"error": "not_found"}, 404)
                if path == "/api/auto":
                    if not has_plus(uid):
                        return self._json({"error":"plus"},403)
                    with closing(db_connect()) as conn:
                        return self._json(daruv_ai.get_auto_settings(conn,uid))
                if path == "/api/me":
                    return self._json(api_me(user))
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
                            "SELECT file_id FROM chat_log WHERE owner_id = ? AND chat_id = ? AND message_id = ?",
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
                if not 0 < length <= (256*1024 if path == "/api/auto" else 16384 if path == "/api/ai/test" else 4096):
                    raise ValueError
                self.connection.settimeout(15)
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self._json({"error": "bad_request"}, 400)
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
            if path in ("/api/auto", "/api/ai/test"):
                if not has_plus(uid):
                    return self._json({"error":"plus"},403)
                with closing(db_connect()) as conn:
                    try:
                        if path == "/api/auto":
                            daruv_ai.save_auto_settings(conn,uid,body)
                            return self._json(daruv_ai.get_auto_settings(conn,uid))
                        cfg = daruv_ai.settings(conn,uid)
                        if not cfg["allowed"]:
                            return self._json({"error":"consent","message":"Сначала сохрани разрешение AI."},403)
                        text = daruv_ai.clean_text(body.get("text",""),daruv_ai.MAX_INPUT)
                        style = daruv_ai.clean_style(body.get("style","natural"))
                        instructions = daruv_ai.clean_text(body.get("instructions",""),500)
                        if not text:
                            raise ValueError("text")
                        daruv_ai.reserve(conn,uid)
                        answer = daruv_ai.complete(text,"auto",style,instructions)
                        return self._json({"answer":answer,"remaining":daruv_ai.get_auto_settings(conn,uid)["remaining"]})
                    except daruv_ai.AIError as exc:
                        return self._json({"error":"ai","message":str(exc)},400)
                    except (ValueError,TypeError):
                        return self._json({"error":"bad_request"},400)
            if path == "/api/invoice":
                plan = body.get("plan")
                if not isinstance(plan, str) or plan not in PLANS:
                    return self._json({"error": "plan"}, 400)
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
