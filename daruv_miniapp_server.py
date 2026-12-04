"""
daruv 💕 — Telegram Mini App сервер (1 файл, только стандартная библиотека).

Вкладки: Команды · Чаты · Профиль (стиль логотипа Daruv), оплата Stars и админ-панель.
API читает ту же SQLite-базу, что и бот (daruv.db), и проверяет подпись Telegram initData.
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
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlencode, urlparse
from urllib.request import Request, urlopen

HOST: str = os.getenv("HOST", "0.0.0.0")
PORT: int = int(os.getenv("PORT", "3000"))
BOT_TOKEN: str = os.getenv("BOT_TOKEN", "").strip()
BOT_USERNAME: str = os.getenv("BOT_USERNAME", "daruv_bot").strip().lstrip("@")
MINIAPP_URL: str = os.getenv("MINIAPP_URL", os.getenv("PUBLIC_BASE_URL", "")).strip()
DB_PATH: str = os.getenv("DB_PATH", "daruv.db")
BACKUP_DIR: str = os.getenv("BACKUP_DIR", os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "backups"))

def migrate_legacy_database_file() -> None:
    legacy_path = os.getenv("LEGACY_DB_PATH", "daruv_bot.db")
    if os.path.abspath(DB_PATH) == os.path.abspath(legacy_path):
        return
    if os.path.exists(DB_PATH) or not os.path.isfile(legacy_path):
        return
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    source = sqlite3.connect(legacy_path, timeout=30)
    target = sqlite3.connect(DB_PATH, timeout=30)
    try:
        source.backup(target)
        target.commit()
        logging.getLogger("daruv_miniapp").info("Старая база перенесена: %s -> %s", legacy_path, DB_PATH)
    finally:
        target.close()
        source.close()

migrate_legacy_database_file()
ADMIN_ID: int = 8716189150

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | daruv_miniapp | %(message)s")
logger = logging.getLogger("daruv_miniapp")


MINI_APP_HTML: str = r"""<!DOCTYPE html>
<html lang="ru"><head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<meta name="theme-color" content="#0a0e12">
<title>daruv 💕</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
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
/* ===== Новый год ===== */
.nyline{display:none;margin:0 0 12px;font-size:12.5px;font-weight:600;letter-spacing:.02em;color:rgba(243,213,143,.9)}
.mus{position:fixed;z-index:26;right:16px;top:calc(14px + var(--st));width:42px;height:42px;border-radius:50%;display:grid;place-items:center;padding:0;border:1px solid rgba(255,255,255,.2)}
.mus:not(.play)::after{content:"";position:absolute;width:24px;height:2px;border-radius:2px;background:#fff;transform:rotate(-45deg);box-shadow:0 0 0 1.5px rgba(0,0,0,.4)}
.mus.play{box-shadow:0 0 18px rgba(255,59,87,.55),inset 0 1.5px 0 rgba(255,255,255,.3)}
.mus.play svg{animation:bob 1.2s ease-in-out infinite}
@keyframes bob{50%{transform:scale(1.18) rotate(-8deg)}}
.file{position:absolute;width:1px;height:1px;opacity:0;pointer-events:none}
html.ny .nyline{display:block}
html.ny{--pink:#ff3b57;--pink2:#ff8a9c}
html.ny,html.ny body{background:#06121c}
html.ny{--bg:url(data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAkGBwgHBgkIBwgKCgkLDRYPDQwMDRsUFRAWIB0iIiAdHx8kKDQsJCYxJx8fLT0tMTU3Ojo6Iys/RD84QzQ5Ojf/2wBDAQoKCg0MDRoPDxo3JR8lNzc3Nzc3Nzc3Nzc3Nzc3Nzc3Nzc3Nzc3Nzc3Nzc3Nzc3Nzc3Nzc3Nzc3Nzc3Nzc3Nzf/wAARCABQAFADASIAAhEBAxEB/8QAGwAAAgMBAQEAAAAAAAAAAAAAAwUBBAYCAAf/xAAiEAACAgICAwEBAQEAAAAAAAAAAQIDBBESIQUiMRNBUWH/xAAYAQADAQEAAAAAAAAAAAAAAAACAwQBBf/EABsRAAMBAQEBAQAAAAAAAAAAAAABAhEDIQQS/9oADAMBAAIRAxEAPwD41i4znJdD/CwnFJ6LHjfG+y2h9HDjXX8B3Q0sFcX+aIllf9Iz3xbSKC22bg3lDt4W5ZG2Fpt2L5PX0LTYbh0+fxov22aiLsize0d32+ounbuRjRN9PL8PAOTVz2LLqmmPIrkivkY+/wCApkNI3mJVCH+HWbdGFbF0M3S+lTNy3NNbAT9DpFTLt52NHMIeuwUE5z2y41xgN0o+RpMXZMmmTjcpMm6HKRZxK0madOVX60FkQfAXNPmaG6pSgKraNT+A0yL7K2iaIbQSdWwlEdIO4k/79JPzqAKTOZ7Z3PSB77MT9Na8D4te2Xp4snDpFfB7mjUYmNGyr4US9QpNyzHXUShLtB8SqUmPs3xm5dI7wfG8fqCKV9dJYLvwah2ijkU9mlzKFXB9CHIa5sR0rAddvWVa6nsP+TC4+my5wi0TuglLQknWwaqey5NxZ6EU2FVYjZnScKDU0bDxS9EZzFq9kaTAXGKD43oHbnhfnTGX1ERqjBdI9KbSBuzZS34TJei/ya3FmYyoPmzUZ3cWIciKUmR9H6X8pSRSqbiy1C16AvRMZJC0tNpianL5/wBL1M9tGXxb2mux5h270VXBNz6GkwWm0P8AFa4ozOFPWh7i29ICIxh1ejGT6B7Oee0DnPSGPRawHlv1Yhy97Y1ybNpinKl9EOXo9WkhfZZxKV2bwf0nOu47EOVe3J9jY5ib6n//2Q==)}
html.ny .aurora{background:linear-gradient(180deg,rgba(5,9,15,.5),rgba(5,9,15,.74) 55%,rgba(4,7,12,.9)),var(--bg) center/cover no-repeat}
html.ny .aurora i{display:none}
html.ny .glass{background:linear-gradient(165deg,rgba(255,255,255,.13),rgba(255,255,255,.05) 48%,rgba(8,12,20,.38));border:1px solid rgba(255,255,255,.14);box-shadow:inset 0 1px 0 rgba(255,255,255,.22),0 4px 12px rgba(0,0,0,.22)}
html.ny .tabs{background:linear-gradient(165deg,rgba(40,48,62,.92),rgba(14,20,30,.95))}
@supports ((backdrop-filter:blur(1px)) or (-webkit-backdrop-filter:blur(1px))){html:not(.lite).ny .tabs{-webkit-backdrop-filter:blur(16px) saturate(140%);backdrop-filter:blur(16px) saturate(140%)}}
html.ny .aurora i:nth-child(1){background:#e4223e;opacity:.2}
html.ny .aurora i:nth-child(2){background:#1fa05a;opacity:.24}
html.ny .btn,html.ny .seg button.on.pl,html.ny .b.out{background:linear-gradient(180deg,#ff5a72,#e0243c 60%,#b8122d);border:1px solid rgba(255,170,185,.55);box-shadow:0 0 10px rgba(255,59,87,.35),inset 0 1.5px 0 rgba(255,255,255,.45)}
html.ny .btn.ghost{background:linear-gradient(180deg,rgba(255,255,255,.14),rgba(255,255,255,.05));border:1px solid rgba(190,212,225,.2);box-shadow:inset 0 1px 0 rgba(255,255,255,.25)}
html.ny .btn.white{background:linear-gradient(180deg,#fff,#d6dade);color:#12171c;border:0;box-shadow:0 8px 22px rgba(0,0,0,.35),inset 0 -2px 5px rgba(0,0,0,.12)}
html.ny .ic.pl{background:radial-gradient(circle at 35% 25%,rgba(255,110,130,.55),rgba(180,15,45,.28));border-color:rgba(255,90,110,.6);box-shadow:0 0 14px rgba(255,59,87,.35)}
html.ny .tabs .ind{background:linear-gradient(180deg,rgba(255,70,95,.55),rgba(184,18,45,.3));box-shadow:inset 0 1.5px 0 rgba(255,255,255,.4),0 0 18px rgba(255,59,87,.38)}
html.ny .tag.pl,html.ny .pill.pk{background:rgba(255,59,87,.26);color:#ffd0d6}
html.ny .bar i{background:linear-gradient(90deg,#e0243c,#ffd479);box-shadow:0 0 14px rgba(255,59,87,.6)}
html.ny .card.open{border-color:rgba(255,200,110,.55)}
html.ny .plan.hit{border-color:rgba(255,200,110,.7);box-shadow:0 0 20px rgba(255,59,87,.28),inset 0 1.5px 0 rgba(255,255,255,.26)}
html.ny .gt{color:#f3d58f}
html.ny .pf .av{box-shadow:0 0 0 3px rgba(255,255,255,.18),0 0 16px rgba(255,59,87,.4)}
html.ny .view{background:linear-gradient(180deg,rgba(5,9,15,.8),rgba(4,7,12,.94)),var(--bg) center/cover no-repeat}
html.ny .sheet{background:linear-gradient(170deg,#173446,#08131c 55%)!important}
html.ny .brand img{border-radius:50%;box-shadow:0 0 0 2px rgba(255,255,255,.2),0 3px 10px rgba(255,59,87,.35);filter:none}
@media (prefers-reduced-motion:reduce){.mus.play svg{animation:none}}
html.paused .mus.play svg{animation-play-state:paused}
html.lite .mus.play svg{animation:none}
html.lite *{transition-duration:.01s!important}
.msgs,.shell{overscroll-behavior:contain}
</style></head>
<body>
<div class="aurora"><i></i><i></i><i></i></div>

<audio id="bgm" loop preload="none"></audio>
<button class="mus glass hidden" id="mus" aria-label="Музыка"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg></button>
<div class="shell">
  <section id="p-cmd">
    <div class="brand"><img class="lg" alt="daruv"><h1>Команды</h1></div><p class="sub">Нажми карточку — примеры. Кнопка справа копирует команду.</p><div class="nyline" id="nyl"></div>
    <div class="search"><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg><input id="q" placeholder="Поиск команды" autocomplete="off"></div>
    <div class="seg glass" id="seg"><button data-f="base" class="on">Обычные</button><button data-f="plus">Plus команды ✦</button></div>
    <div id="list"></div>
  </section>
  <section id="p-chats" class="hidden"><h1>Чаты</h1><p class="sub">Сохранённая переписка подключённых чатов</p><div id="chats"></div></section>
  <section id="p-me" class="hidden"><div id="me"></div></section>
</div>
<div class="tabs glass" id="tabs"><div class="ind" id="ind"></div>
  <button data-t="cmd" class="on"><svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m4 17 6-6-6-6"/><path d="M12 19h8"/></svg>Команды</button>
  <button data-t="chats"><svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12Z"/></svg>Чаты</button>
  <button data-t="me"><svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/></svg>Профиль</button>
</div>
<div class="view" id="view"><div class="vh glass"><button class="back" id="back"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="m15 18-6-6 6-6"/></svg></button><div id="vav"></div><div><b id="vn"></b><span id="vs"></span></div></div><div class="msgs" id="msgs"></div></div>
<div class="view" id="adm"><div class="vh glass"><button class="back" id="aback"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="m15 18-6-6 6-6"/></svg></button><div><b>Админ-панель</b><span>пользователи и подписки</span></div></div><div class="body"><div class="sb glass" id="atheme" style="margin-top:0;margin-bottom:12px"></div><div class="sb glass" id="amusic" style="margin-top:0;margin-bottom:12px"></div><input type="file" class="file" id="mfile" accept="audio/*,.mp3,.m4a,.ogg,.wav"><div class="stats" id="astats"></div><div class="sb glass" style="margin-top:12px"><div class="sbt"><b style="font-size:16px">▧ Резервные копии</b><span class="pill on">каждые 24 часа</span></div><div class="mut" style="margin-top:7px">База пользователей, подписок, балансов и настроек. Файлы хранятся на сервере; без автоматических сообщений.</div><button class="btn sm ghost w" style="margin-top:12px" data-backups="1">Открыть архив</button><div id="abackuplist" class="hidden" style="margin-top:12px"></div></div><div style="height:12px"></div><input class="inp" id="aq" placeholder="ID, @username или имя" autocomplete="off"><div id="alist"></div></div></div>
<div id="ov"></div>
<div class="toast" id="toast"></div>
<script>
var LOGO='data:image/png;base64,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';
var tg=window.Telegram&&window.Telegram.WebApp,INIT=(tg&&tg.initData)||'',ME=null,TAB='cmd',FILT='base',OPEN=null,CHATS=null;
/* [группа, команда, алиас, описание, примеры|через|палку, plus] */
var G={ny:'🎄 Новый год',dl:'Скачать видео и фото',love:'Для двоих',hard:'Жёсткие анимации',fun:'Игры и приколы',mod:'Чат',handy:'Полезное',txt:'Стиль текста',privacy:'Приватность',auto:'Автоматизация',tools:'Инструменты',fx:'Эффекты и пранки'};
var C=[
['ny','.snow','.снег','Снегопад прямо в чате','.snow'],
['ny','.tree','.ёлка','Ёлка растёт и зажигает гирлянду','.tree|.tree Маша'],
['ny','.gift','.подарок','Случайный новогодний подарок','.gift|.gift Маша'],
['ny','.ny','.нг','Сколько осталось до Нового года','.ny'],
['hard','.ufo','.нло','НЛО похищает корову','.ufo'],
['hard','.shark','.акула','Акула крадёт у пловца круг','.shark'],
['hard','.tornado','.торнадо','Торнадо сносит всё вокруг','.tornado'],
['hard','.disco','.диско','Дискотека на весь чат','.disco'],
['dl','.tt ссылка','.тт','Скачать видео или фото из TikTok','.tt https://vm.tiktok.com/…'],
['dl','.ig ссылка','.инста','Скачать видео или фото из Instagram','.ig https://instagram.com/reel/…'],
['dl','.yt ссылка','.ютуб','Скачать видео из YouTube (до 15 минут, до 50 МБ)','.yt https://youtu.be/…'],
['dl','.pin ссылка','.пин','Скачать видео или фото из Pinterest','.pin https://pin.it/…'],
['dl','.dl ссылка','.скачать','Любой из четырёх сайтов. Без Plus — 5 в день','.dl'],
['love','.confess имя','.признание','Анимированное признание в симпатии','.confess Маша'],
['love','.why имя','.почему','Почему ты мне нравишься: 5 причин','.why Маша'],
['love','.compliment','.комплимент','Случайный комплимент','.compliment'],
['love','.hug имя','.обнять','Обнимашки','.hug'],
['love','.kiss имя','.поцелуй','Поцелуй','.kiss'],
['love','.miss имя','.скучаю','Как сильно ты скучаешь','.miss'],
['love','.morning имя','.утро','Доброе утро','.morning'],
['love','.sleep имя','.споки','Сладких снов','.sleep'],
['love','.sorry имя','.прости','Попросить прощения','.sorry'],
['love','.meet место','.свидание','Приглашение на свидание','.meet кино в 19:00'],
['fun','.who вопрос','.кто','Кто из нас…','.who|.who первым уснёт'],
['fun','.iq имя','.айкью','Шуточный тест IQ','.iq'],
['fun','.lie','.детектор','Шуточный детектор лжи','.lie'],
['fun','.cat','.котик','Моргающий котик','.cat'],
['mod','.mute','.мут','Мут: сообщения собеседника сразу удаляются, обойти нельзя','.mute|.mute 10m|.mute 2h|.мут 1d'],
['mod','.unmute','.размут','Снять мут','.unmute'],
['mod','.spam N текст','.спам','Серия сообщений до 100 штук','.spam 10 Привет|.спам 5 Ау'],
['mod','.stop','.стоп','Остановить спам или анимацию','.stop'],
['mod','.ping','.пинг','Отклик бота','.ping'],
['mod','.type текст','.печать','Текст печатается по буквам','.type Привет'],
['mod','.boom сек текст','.бомба','Сообщение с таймером самоуничтожения','.boom 5 Секрет'],
['fun','.love','.любовь','Сердце растёт и признаётся в любви','.love|.love Маша'],
['fun','.dice','.кубик','Бросок кубика','.dice'],
['fun','.coin','.монета','Орёл или решка','.coin'],
['fun','.count','.отсчёт','Отсчёт до старта ракеты','.count 5'],
['fun','.8ball','.шар','Магический шар отвечает на вопрос','.8ball Пойдём гулять?'],
['fun','.roll','.кубы','Кубики в формате NdM: 2d6, 1d20+3','.roll 2d6|.roll 1d20+3'],
['fun','.rand','.число','Случайное число','.rand|.rand 50|.rand 10 20'],
['fun','.pick','.выбор','Выбрать из вариантов','.pick пицца | суши | шаурма'],
['fun','.rate','.оценка','Оценка чего угодно от 0 до 10','.rate мой день'],
['fun','.match','.пара','Совместимость двух имён в процентах','.match Аня|.match Аня | Ваня'],
['fun','.tod','.правда','Правда или действие','.tod'],
['fun','.wish','.предсказание','Предсказание на сегодня','.wish'],
['handy','.time','.время','Время и дата, город или сдвиг','.time|.time токио|.time +5'],
['handy','.year','.год','Сколько процентов года уже прошло','.year'],
['handy','.age','.возраст','Возраст и дни до дня рождения','.age 25.12.2000'],
['handy','.pct','.процент','Процент от числа','.pct 15 2000'],
['handy','.split','.дели','Разделить счёт на людей, чаевые по желанию','.split 3500 4|.split 3500 4 10'],
['handy','.pass','.пароль','Пароль приходит тебе в личку, не в чат','.pass|.pass 24'],
['handy','.rom','.рим','Число в римское и обратно','.rom 2026|.rom MMXXVI'],
['handy','.bin','.бин','Текст в двоичный код и обратно','.bin Привет'],
['handy','.morse','.морзе','Текст в азбуку Морзе','.morse SOS'],
['txt','.kao','.рожа','Каомодзи: shrug flip lenny hug cry happy bear','.kao shrug|.kao flip'],
['txt','.clap','.клап','Между 👏 словами 👏 хлопки','.clap это было круто'],
['txt','.mock','.сарказм','сАрКаЗм тЕкСтОм','.mock да конечно'],
['txt','.spoiler','.спойлер','Скрытый текст под спойлером','.spoiler секрет'],
['plus','.ask вопрос','.встречаться','Предложение с кнопками «Да / Нет». «Нет» убегает','.ask|.ask Пойдёшь со мной на свидание?',1],
['plus','.letter текст','.письмо','Письмо в конверте','.letter Ты лучшее, что есть',1],
['plus','.bouquet имя','.букет','Букет растёт на глазах','.bouquet',1],
['plus','.meter имя','.лавметр','Лавметр ломается от любви','.meter',1],
['plus','.fireworks текст','.салют','Салют','.fireworks С праздником',1],
['plus','.hearts текст','.сердца','Радужное сердце','.hearts',1],
['plus','.wave эмодзи','.волна','Живая волна','.wave 💗',1],
['plus','.explode текст','.взрыв','Обратный отсчёт и взрыв','.explode',1],
['plus','.lovespam N','.люблю','До 20 сообщений с любовью','.lovespam 10',1],
['plus','.wake имя N','.буди','Будильник серией сообщений','.wake Саша 10',1],
['plus','.espam эмодзи N','.эмоспам','Серия из эмодзи','.espam 🔥 10',1],
['plus','.ladder слово','.лесенка','Слово лесенкой','.ladder ПРИВЕТ',1],
['plus','.present текст','.сюрприз','Подарок с кнопкой «Открыть»: собеседник нажимает и видит твоё послание','.present|.present С Новым годом! Ты лучшая',1],
['plus','.photo','.фото','Ссылка на селфи-пранк: получатель видит условия, делает снимок и подтверждает отправку','.photo',1],
['plus','.geo','.гео','С согласия человека отправляет город, регион, страну, точность и точку на карте','.geo',1],
['plus','.xmas имя','.праздник','Большое поздравление: ёлка, салют и пожелания','.xmas Маша',1],
['plus','.santa текст','.дедмороз','Дед Мороз летит и передаёт письмо','.santa Хочу встретить год вместе',1],
['plus','.blizzard','.метель','Метель заметает чат','.blizzard',1],
['plus','.nyspam N имя','.поздрав','До 20 новогодних поздравлений подряд','.nyspam 10 Маша',1],
['privacy','.antimute','.антимут','Жёстко обходит муты других ботов (мут через daruv обойти нельзя)','.antimute',1],
['privacy','.editlog','.редакт','Было → стало для правок','.editlog',1],
['privacy','.secret сек','.секрет','Автоудаление твоих сообщений','.secret 10|.secret off',1],
['privacy','.afk причина','.афк','Автоответчик с таймером','.afk Сплю|.afk off',1],
['privacy','.react эмодзи','.реакция','Автореакция на сообщения','.react 🔥|.react off',1],
['privacy','.save','.сейв','Сохранить сообщение или медиа ответом','.save',1],
['privacy','.clear N','.очистить','Убрать последние сообщения','.clear 10',1],
['privacy','.watch','.следить','Дублировать сообщения человека в личку','.watch',1],
['privacy','.nick','.ник','История имени и юзернейма','.nick',1],
['privacy','.export','.экспорт','Выгрузка переписки файлом','.export',1],
['privacy','.stats','.стат','Статистика чата','.stats',1],
['auto','.later время текст','.позже','Отправить сообщение позже','.later 10m Скоро буду',1],
['auto','.remind время текст','.напомни','Напоминание в личку','.remind 30m Позвонить',1],
['auto','.auto слово | ответ','.автоответ','Автоответ на ключевое слово','.auto цена | 500₽',1],
['auto','.greet текст','.приветствие','Приветствие новых собеседников','.greet Привет, {name}!',1],
['auto','.night 23-8 текст','.ночь','Ночной автоответ','.night 23-8 Сплю',1],
['auto','.tpl','.шаблон','Быстрые шаблоны ответов','.tpl save цена 500₽|.tpl цена',1],
['auto','.bday дд.мм','.др','Автопоздравление','.bday 25.12',1],
['tools','.tr язык','.перевод','Перевод сообщения ответом','.tr en',1],
['tools','.tts текст','.голос','Озвучка текста','.tts Привет',1],
['tools','.stt','.расшифровка','Голосовое в текст','.stt',1],
['tools','.calc','.счёт','Калькулятор','.calc 2+2*2',1],
['tools','.qr','.кьюар','QR-код','.qr https://t.me/daruv_bot',1],
['tools','.timer время','.таймер','Живой таймер','.timer 10m',1],
['tools','.font стиль текст','.шрифт','Красивые шрифты','.font gothic Daruv',1],
['tools','.quote','.цитата','Картинка-цитата','.quote',1],
['fx','.slot','.слот','Игровой автомат','.slot',1],
['fx','.rocket','.ракета','Запуск ракеты','.rocket',1],
['fx','.rain','.дождь','Дождь из эмодзи','.rain ❄️',1],
['fx','.glitch','.глитч','Глитч-текст','.glitch DARUV',1],
['fx','.hack','.взлом','Шуточный взлом','.hack',1],
['fx','.anim','.аним','Анимации: heart load matrix','.anim heart',1],
['fx','.fake','.фейк','Долгий статус «печатает»','.fake typing',1],
['fx','.dox','.докс','Визуальный пранк-поиск данных','.dox',1],
['fx','.snos','.снос','Визуальный пранк «аккаунт удалят»','.snos',1],
['fx','.haha','.хаха','20 «ХАХА» подряд и реакция','.haha',1],
['fx','.troll','.тролль','Серия шуточных подколов','.troll',1]
];
C.forEach(function(c){if(c[5])c[0]='plus'});delete G.privacy;delete G.auto;delete G.tools;delete G.fx;delete G.txt;delete G.handy;
G.handy='Полезное';G.txt='Стиль текста';G.plus='Plus команды';
function $(i){return document.getElementById(i)}
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})}
function hap(t){try{tg.HapticFeedback.impactOccurred(t||'light')}catch(e){}}
function toast(m){var t=$('toast'),v=$('view'),ad=$('adm');t.textContent=m;t.classList.toggle('low',!!((v&&v.classList.contains('on'))||(ad&&ad.classList.contains('on'))));t.classList.add('on');clearTimeout(toast.h);toast.h=setTimeout(function(){t.classList.remove('on')},1500)}
function execCopy(text){
  var done=false,s=document.createElement('span');
  function onCopy(ev){if(ev.clipboardData){ev.clipboardData.setData('text/plain',text);ev.preventDefault();done=true}}
  s.textContent=text;s.style.cssText='position:fixed;left:0;top:0;opacity:.01;white-space:pre;-webkit-user-select:text;user-select:text';
  document.body.appendChild(s);document.addEventListener('copy',onCopy);
  try{var r=document.createRange();r.selectNodeContents(s);var sel=getSelection();sel.removeAllRanges();sel.addRange(r);document.execCommand('copy');sel.removeAllRanges()}catch(x){}
  document.removeEventListener('copy',onCopy);document.body.removeChild(s);return done}
function copy(text,btn){
  function good(){if(btn){btn.classList.add('ok');setTimeout(function(){btn.classList.remove('ok')},1100)}
    try{tg.HapticFeedback.notificationOccurred('success')}catch(x){}toast('✓ Скопировано')}
  /* всё запускается прямо внутри нажатия — иначе iOS блокирует буфер обмена */
  if(execCopy(text)){good();return}
  if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(text).then(good,function(){manualCopy(text)})}
  else manualCopy(text)}
function manualCopy(text){
  sheet('<h3>Скопируй вручную</h3><div class="mut">Зажми текст и выбери «Скопировать»</div><div class="manual"><textarea id="mtx" readonly>'+esc(text)+'</textarea></div><button class="btn w ghost" data-close="1">Закрыть</button>')}
function sheet(h){$('ov').innerHTML='<div class="ov" data-bg="1"><div class="sheet glass">'+h+'</div></div>'}
function closeSheet(){$('ov').innerHTML=''}
function post(path,body){return fetch(path,{method:'POST',headers:{'X-Init':INIT,'Content-Type':'application/json'},body:JSON.stringify(body)}).then(function(r){return r.json().then(function(j){if(!r.ok)throw j;return j})})}
/* ---------- Новый год: тема и гирлянда (без снега, лёгкая) ---------- */
(function(){try{var m=navigator.deviceMemory||4,c=navigator.hardwareConcurrency||4;if(m<=2||c<=2)document.documentElement.classList.add('lite')}catch(e){}})();
document.addEventListener('visibilitychange',function(){document.documentElement.classList.toggle('paused',document.hidden)});
var NY=false,LOGO_NY='data:image/jpeg;base64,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';
function pl(n){var a=n%10,b=n%100;return a===1&&b!==11?'день':(a>=2&&a<=4&&(b<10||b>=20)?'дня':'дней')}
function seasonNow(){var n=new Date(),m=n.getMonth();return m===11||(m===0&&n.getDate()<=20)}
function nyLeft(){var n=new Date();if(n.getMonth()===0)return '🥂 С Новым '+n.getFullYear()+' годом!';var d=Math.ceil((new Date(n.getFullYear()+1,0,1)-n)/864e5);return '🎄 До Нового года: '+d+' '+pl(d)}
function setNY(on){
  NY=!!on;document.documentElement.classList.toggle('ny',NY);
  document.querySelectorAll('img.lg').forEach(function(i){i.src=NY?LOGO_NY:LOGO});
  try{document.querySelector('meta[name=theme-color]').content=NY?'#06121c':'#0a0e12';tg.setHeaderColor(NY?'#06121c':'#0a0e12');tg.setBackgroundColor(NY?'#06121c':'#0a0e12')}catch(e){}
  $('nyl').textContent=NY?nyLeft():'';
}
/* ---------- Музыка ---------- */
var BGM=null,MPREF='1';try{MPREF=localStorage.getItem('daruv_mus')||'1'}catch(e){}
function musUI(){$('mus').classList.toggle('play',!!BGM&&!BGM.paused)}
function musPlay(){if(!BGM||!BGM.getAttribute('src'))return;var p=BGM.play();if(p&&p.catch)p.catch(function(){})}
function musSetup(m){
  BGM=BGM||$('bgm');
  if(!m){try{BGM.pause()}catch(e){}BGM.removeAttribute('src');BGM.removeAttribute('data-v');$('mus').classList.add('hidden');musUI();return}
  if(BGM.getAttribute('data-v')!==String(m.v)){BGM.src='/api/music?v='+m.v+au();BGM.setAttribute('data-v',m.v);BGM.volume=.6}
  $('mus').classList.remove('hidden');musUI()}
function musToggle(){if(!BGM)return;if(BGM.paused){MPREF='1';musPlay()}else{MPREF='0';BGM.pause()}try{localStorage.setItem('daruv_mus',MPREF)}catch(e){}}
function firstTap(e){var t=e.target;if(MPREF==='1'&&BGM&&BGM.paused&&BGM.getAttribute('src')&&!(t.closest&&t.closest('#mus')))musPlay()}
/* ---------- Админка: музыка и тема ---------- */
function renderAdminCards(){
  var m=ME&&ME.music;
  $('atheme').innerHTML='<div class="sbt"><b style="font-size:16px">🎄 Новогодний стиль</b><span class="pill'+(NY?' on':'')+'">'+(NY?'включён':'выключен')+'</span></div><div class="mut" style="margin-top:8px">Меняет оформление бота и приложения. Без переключения включается сам с 1 декабря по 20 января.</div><button class="btn sm ghost w" style="margin-top:12px" data-theme="1">'+(NY?'Выключить':'Включить')+'</button>';
  $('amusic').innerHTML='<div class="sbt"><b style="font-size:16px">🎵 Музыка</b><span class="pill'+(m?' on':'')+'">'+(m?'добавлена':'нет')+'</span></div><div class="mut" style="margin-top:8px">'+(m?esc(m.name):'Фоновая музыка в приложении: mp3, m4a, ogg или wav до 12 МБ.')+'</div><div class="grid2" style="margin:12px 0 0"><button class="btn sm white" data-mus="add">'+(m?'Заменить':'Добавить')+'</button>'+(m?'<button class="btn sm ghost" data-mus="del">Убрать</button>':'<span></span>')+'</div>'}
function refreshMe(){return api('/api/me').then(function(d){ME=d;musSetup(d.music);if(TAB==='me')renderMe();renderAdminCards()})}
function musUpload(f){
  if(!f)return;if(f.size>12*1048576){toast('Файл больше 12 МБ');return}
  toast('Загружаю…');
  fetch('/api/admin/music?name='+encodeURIComponent(f.name.slice(0,80)),{method:'POST',headers:{'X-Init':INIT,'Content-Type':'application/octet-stream'},body:f})
    .then(function(r){return r.json().then(function(j){if(!r.ok)throw j;return j})})
    .then(function(){toast('✓ Музыка добавлена');return refreshMe()})
    .catch(function(e){toast(e&&e.error==='format'?'Нужен mp3, m4a, ogg или wav':e&&e.error==='too_big'?'Файл больше 12 МБ':'Не удалось загрузить')})}
function musRemove(){
  function go(){post('/api/admin/music/delete',{}).then(function(){toast('Музыка убрана');return refreshMe()}).catch(function(){toast('Не получилось')})}
  if(tg&&tg.showConfirm){try{tg.showConfirm('Убрать музыку из приложения?',function(y){if(y)go()});return}catch(e){}}
  go()}
function themeToggle(){post('/api/admin/theme',{ny:!NY}).then(function(d){ME.ny=d.ny;setNY(d.ny);renderAdminCards();toast(d.ny?'🎄 Включено':'Выключено')}).catch(function(){toast('Не получилось')})}
function api(path){return fetch(path,{headers:{'X-Init':INIT}}).then(function(r){if(!r.ok)throw r.status;return r.json()})}
function loadBackups(){
  var box=$('abackuplist');box.classList.remove('hidden');box.innerHTML='<div class="mut">Загружаю список…</div>';
  api('/api/admin/backups').then(function(d){
    var files=d.files||[];
    box.innerHTML=files.length?files.map(function(f){return '<div class="row glass" style="margin-top:8px;padding:10px 12px"><div class="rm"><div class="rn">'+esc(f.name)+'</div><div class="rl">'+esc(f.created)+' · '+f.size_mb+' МБ</div></div><button class="btn sm white" data-backup-download="'+esc(f.name)+'">Скачать</button></div>'}).join(''):'<div class="mut">Резервных копий пока нет. Первая создаётся автоматически в течение суток.</div>';
  }).catch(function(){box.innerHTML='<div class="mut">Не удалось загрузить список копий.</div>'})
}
function downloadBackup(name){
  fetch('/api/admin/backup?name='+encodeURIComponent(name),{headers:{'X-Init':INIT}}).then(function(r){if(!r.ok)throw r.status;return r.blob()}).then(function(blob){
    var url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;document.body.appendChild(a);a.click();a.remove();setTimeout(function(){URL.revokeObjectURL(url)},1500);toast('✓ Скачивание началось')
  }).catch(function(){toast('Не удалось скачать резервную копию')})
}
function au(){return '&a='+encodeURIComponent(INIT)}
function hue(s){var h=0;s=String(s);for(var i=0;i<s.length;i++)h=(h*31+s.charCodeAt(i))%360;return h}
function avatar(name,id,src){var h=hue(id||name),l=(String(name).replace(/[@]/g,'').trim()[0]||'?').toUpperCase();
  return '<div class="av" style="background:linear-gradient(135deg,hsl('+h+',70%,58%),hsl('+(h+40)%360+',70%,38%))"><span>'+esc(l)+'</span>'+(src?'<img src="'+esc(src)+'" onerror="this.remove()">':'')+'</div>'}
/* ---------- команды ---------- */
function renderCmds(){
  var q=$('q').value.trim().toLowerCase(),out='',keys=Object.keys(G);
  keys.forEach(function(g){
    var items=C.filter(function(c){
      if(c[0]!==g)return false;var pl=!!c[5];
      if(!q&&pl!==(FILT==='plus'))return false;
      return !q||(c[1]+c[2]+c[3]).toLowerCase().indexOf(q)>-1});
    if(!items.length)return;
    out+='<div class="gt"><span>'+G[g]+'</span><b>'+items.length+'</b></div>';
    items.forEach(function(c){
      var pl=!!c[5],id=c[1],cmd=c[1].split(' ')[0],ex=c[4].split('|');
      out+='<div class="card glass'+(OPEN===id?' open':'')+'"><div class="ch" data-o="'+esc(id)+'"><div class="ic'+(pl?' pl':'')+'">'+(pl?'✦':'›_')+'</div><div class="ci"><div class="cn">'+esc(c[1])+'<span class="tag'+(pl?' pl':'')+'">'+(pl?'PLUS':esc(c[2]))+'</span></div><div class="cs">'+esc(c[3])+'</div></div><button class="cp" data-c="'+esc(cmd)+'" aria-label="copy"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="3"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg></button></div>'+
      '<div class="cb"><div class="chips">'+ex.map(function(e){return '<button class="chip" data-c="'+esc(e)+'">'+esc(e)+'</button>'}).join('')+'</div><div class="al">Русский вариант: '+esc(c[2])+(pl?' · нужен Daruv Plus':'')+'</div></div></div>'});
  });
  $('list').innerHTML=out||'<div class="empty glass"><div class="big">🔍</div><h3>Ничего не найдено</h3><p>Попробуй другое слово</p></div>';
}
/* ---------- чаты ---------- */
function fmtT(ts){var d=new Date(ts*1000),n=new Date();
  if(d.toDateString()===n.toDateString())return d.toLocaleTimeString('ru',{hour:'2-digit',minute:'2-digit'});
  return d.toLocaleDateString('ru',{day:'numeric',month:'short'})}
var TL={photo:'🖼 Фото',video:'🎬 Видео',voice:'🎤 Голосовое',video_note:'⭕ Кружок',audio:'🎵 Аудио',document:'📎 Файл',sticker:'🙂 Стикер',animation:'GIF',other:'Сообщение'};
function lastText(m){return m.t?m.t:(TL[m.k]||'Сообщение')}
var PAYING=false;
function showPlans(){
  var p=ME&&ME.prices;
  if(!p){api('/api/me').then(function(d){ME=d;showPlans()}).catch(function(){toast('Открой через Telegram')});return}
  var save=Math.round((1-(p['30d']/30)/(p['7d']/7))*100),mon=(p.unlimited/p['30d']).toFixed(1);
  function row(k,t,s,hit){return '<button class="plan glass'+(hit?' hit':'')+'" data-buy="'+k+'"><span><b>'+t+'</b><span class="mut">'+s+'</span></span><span class="pr">'+p[k]+' ★</span></button>'}
  sheet('<h3>'+(NY?'🎁 ':'')+'Что хочешь купить?</h3><div class="mut">Оплата звёздами Telegram прямо здесь</div>'+
    row('unlimited','✦ Безлимит навсегда',+mon>1?'Как '+mon+' мес. подписки, но навсегда':'Один платёж',1)+
    row('30d','30 дней',save>0?'Выгоднее 7 дней на '+save+'% за день':'Plus на месяц')+
    row('7d','7 дней','Попробовать на неделю')+
    '<button class="btn w ghost" data-close="1">Отмена</button>')}
function buy(plan){
  if(PAYING)return;
  if(!tg||!tg.openInvoice){toast('Обнови Telegram, чтобы оплатить');return}
  PAYING=true;toast('Открываю оплату…');
  post('/api/invoice',{plan:plan}).then(function(d){
    tg.openInvoice(d.link,function(st){PAYING=false;
      if(st==='paid'){closeSheet();toast('✓ Оплачено! Включаю Plus…');var n=0,old=JSON.stringify(ME&&ME.plus);
        (function poll(){setTimeout(function(){api('/api/me').then(function(m){ME=m;if(TAB==='me')renderMe();if(JSON.stringify(m.plus)===old&&++n<6)poll()}).catch(function(){})},1500)})()}
      else if(st==='failed')toast('Оплата не прошла')})
  }).catch(function(){PAYING=false;toast('Не удалось создать счёт')})}
/* ---------- админ-панель ---------- */
var AT=null;
function openAdmin(){renderAdminCards();$('adm').classList.add('on');$('tabs').classList.add('hide');try{tg.BackButton.show()}catch(e){}loadAdmin()}
function uname(u){return u.name||(u.username?'@'+u.username:'ID '+u.id)}
function loadAdmin(){
  api('/api/admin/users?q='+encodeURIComponent($('aq').value.trim())).then(function(d){
    var s=d.stats;
    $('astats').innerHTML=[['Пользователи',s.users],['Подключили',s.connected],['С Plus',s.plus],['Оплачено',s.stars+' ★']].map(function(x){return '<div class="stat glass"><span class="mut">'+x[0]+'</span><b>'+x[1]+'</b></div>'}).join('');
    AT=d.users;
    $('alist').innerHTML=d.users.map(function(u){return '<button class="row glass" data-user="'+u.id+'">'+avatar(uname(u),u.id,'')+'<div class="rm"><div class="rt"><span class="rn">'+esc(uname(u))+'</span><span class="rd">'+(u.plus.state==='none'?'':'✦ Plus')+'</span></div><div class="rl">'+(u.username?'@'+esc(u.username)+' · ':'')+'ID '+u.id+' · '+u.balance+' ★</div></div></button>'}).join('')||'<div class="empty glass"><p>Никого не нашли</p></div>';
  }).catch(function(){$('alist').innerHTML='<div class="empty glass"><p>Нет доступа или нет связи</p></div>'})}
function userSheet(id){
  var u=(AT||[]).filter(function(x){return x.id==id})[0];if(!u)return;
  var st=u.plus.state==='forever'?'Безлимит':u.plus.state==='active'?'Plus до '+new Date(u.plus.until*1000).toLocaleDateString('ru'):'Plus выключен';
  function b(a,t,c,v){return '<button class="btn sm '+(c||'ghost')+'" data-act="'+a+'" data-id="'+u.id+'"'+(v?' data-v="'+v+'"':'')+'>'+t+'</button>'}
  sheet('<h3>'+esc(uname(u))+'</h3><div class="mut">ID '+u.id+(u.username?' · @'+esc(u.username):'')+'<br>'+st+' · баланс '+u.balance+' ★ · потрачено '+u.spent+' ★</div>'+
    '<div class="grid2">'+b('grant','+7 дней','ghost','7')+b('grant','+30 дней','ghost','30')+b('grant','✦ Безлимит','','-1')+b('revoke','Снять Plus')+'</div>'+
    '<input class="inp" id="amt" inputmode="numeric" placeholder="Сумма звёзд для баланса"><div class="grid2">'+b('add','Начислить','white')+b('sub','Списать')+'</div><button class="btn w ghost" data-close="1">Закрыть</button>')}
function adminAct(el){
  var a=el.getAttribute('data-act'),id=+el.getAttribute('data-id'),v=+(el.getAttribute('data-v')||0);
  if(a==='add'||a==='sub'){v=parseInt($('amt').value,10);if(!(v>0)){toast('Введи сумму');return}}
  function go(){post('/api/admin/action',{action:a,user_id:id,value:v}).then(function(d){AT=AT.map(function(x){return x.id===id?d.user:x});userSheet(id);toast('✓ Готово');loadAdmin()}).catch(function(){toast('Не получилось')})}
  if((a==='revoke'||a==='sub')&&tg&&tg.showConfirm){try{tg.showConfirm(a==='revoke'?'Снять Plus?':'Списать '+v+' ★?',function(y){if(y)go()});return}catch(e){}}
  go()}
function locked(){return '<div class="empty glass"><div class="big">🔒</div><h3>Чаты доступны с Plus</h3><p>Бот сохраняет переписку, удалённые и изменённые сообщения. Оформи Plus, и всё появится здесь.</p><br><button class="btn" data-pay="1">Открыть Plus</button></div>'}
function loadChats(){
  $('chats').innerHTML='<div class="empty glass"><div class="big">⏳</div></div>';
  api('/api/chats').then(function(d){
    CHATS=d.chats||[];
    if(d.locked){$('chats').innerHTML=locked();return}
    if(!CHATS.length){$('chats').innerHTML='<div class="empty glass"><div class="big">💬</div><h3>Пока пусто</h3><p>Когда в подключённых чатах появятся сообщения, они сохранятся здесь.</p></div>';return}
    $('chats').innerHTML=CHATS.map(function(c){var m=c.last||{},nm=c.name||(c.username?'@'+c.username:'ID '+c.id);
      return '<button class="row glass" data-chat="'+c.id+'" style="border:1px solid rgba(255,255,255,.16)">'+avatar(nm,c.id,'/api/avatar?id='+c.id+au())+'<div class="rm"><div class="rt"><span class="rn">'+esc(nm)+'</span><span class="rd">'+(m.ts?fmtT(m.ts):'')+'</span></div><div class="rl'+(m.d?' del':'')+'">'+(m.d?'🗑 Сообщение удалено':(m.o?'<span style="color:var(--pink2)">Вы:</span>':'')+esc(lastText(m)))+(newDel(c)?'<span class="bdg">'+newDel(c)+'</span>':'')+'</div></div></button>'}).join('');
  }).catch(function(){$('chats').innerHTML='<div class="empty glass"><div class="big">📡</div><h3>Откройте через Telegram</h3><p>Чаты загружаются только внутри бота.</p></div>'});
}
var SEEN={};try{SEEN=JSON.parse(localStorage.getItem('daruv_seen')||'{}')||{}}catch(e){SEEN={}}
function newDel(c){return Math.max(0,(c.del||0)-(SEEN[c.id]||0))}
function markSeen(id){var c=(CHATS||[]).filter(function(x){return x.id==id})[0];if(!c)return;SEEN[c.id]=c.del||0;try{localStorage.setItem('daruv_seen',JSON.stringify(SEEN))}catch(e){}var b=document.querySelector('[data-chat="'+id+'"] .bdg');if(b&&b.parentNode)b.parentNode.removeChild(b)}
function openChat(id){
  var c=(CHATS||[]).filter(function(x){return x.id==id})[0]||{id:id},nm=c.name||(c.username?'@'+c.username:'ID '+id);
  $('vav').innerHTML=avatar(nm,id,'/api/avatar?id='+id+au());$('vn').textContent=nm;$('vs').textContent=c.username?'@'+c.username:'личный чат';
  markSeen(id);$('msgs').innerHTML='';$('view').classList.add('on');$('tabs').classList.add('hide');hap();
  try{tg.BackButton.show()}catch(e){}
  api('/api/chat?id='+id).then(function(d){
    var h='',day='';
    d.messages.forEach(function(m){
      var dd=new Date(m.ts*1000).toLocaleDateString('ru',{day:'numeric',month:'long'});
      if(dd!==day){day=dd;h+='<div class="day">'+dd+'</div>'}
      var src='/api/file?c='+id+'&m='+m.id+au(),media='';
      if(m.f){
        if(m.k==='photo'||m.k==='sticker')media='<img class="'+(m.k==='sticker'?'stk':'')+'" src="'+src+'" onerror="this.outerHTML=\'<span class=fl>'+(TL[m.k]||'')+'</span>\'">';
        else if(m.k==='video'||m.k==='animation'||m.k==='video_note')media='<video src="'+src+'" controls playsinline preload="metadata"></video>';
        else if(m.k==='voice'||m.k==='audio')media='<audio src="'+src+'" controls preload="none"></audio>';
        else media='<span class="fl">'+(TL[m.k]||'📎')+'</span>';
      }else if(m.k!=='text')media='<span class="fl">'+(TL[m.k]||'')+'</span>';
      var tm=new Date(m.ts*1000).toLocaleTimeString('ru',{hour:'2-digit',minute:'2-digit'});
      h+='<div class="b '+(m.o?'out':'in')+(m.d?' dl':'')+'"'+(m.t?' data-msg="'+esc(m.t)+'"':'')+'>'+(m.d?'<div class="dh">🗑 Сообщение удалено</div>':'')+'<div class="tx">'+media+(m.k==='sticker'&&m.f?'':esc(m.t))+'</div><span class="mt">'+(m.e?'изм. · ':'')+tm+'</span></div>';
    });
    $('msgs').innerHTML=h||'<div class="day">Сообщений нет</div>';$('msgs').scrollTop=1e9;
  }).catch(function(){$('msgs').innerHTML=locked()});
}
function closeChat(){$('view').classList.remove('on');$('adm').classList.remove('on');$('tabs').classList.remove('hide');try{tg.BackButton.hide()}catch(e){}}
/* ---------- профиль ---------- */
function loadMe(){
  api('/api/me').then(function(d){ME=d;setNY(!!d.ny);musSetup(d.music);renderMe()}).catch(function(){
    var u=tg&&tg.initDataUnsafe&&tg.initDataUnsafe.user;ME=u?{name:u.first_name,username:u.username,photo:u.photo_url,id:u.id,plus:{state:'none'}}:null;renderMe()})}
function renderMe(){
  var d=ME;if(!d){$('me').innerHTML='<div class="empty glass"><div class="big">📡</div><h3>Откройте через Telegram</h3><p>Профиль доступен внутри бота.</p></div>';return}
  var p=d.plus||{state:'none'},nm=d.name||'Пользователь',pill,big,mut,pc=0,btn;
  if(p.state==='forever'){pill='<span class="pill pk">✦ Навсегда</span>';big='Безлимит';mut='Подписка не заканчивается';pc=100;btn='Продлевать не нужно'}
  else if(p.state==='active'){pill='<span class="pill on">● Активна</span>';big='Осталось '+p.days+' '+(p.days%10===1&&p.days%100!==11?'день':(p.days%10>=2&&p.days%10<=4&&(p.days%100<10||p.days%100>=20)?'дня':'дней'));mut='до '+new Date(p.until*1000).toLocaleDateString('ru',{day:'numeric',month:'long',year:'numeric'});pc=Math.max(4,Math.min(100,p.days/30*100));btn='Продлить'}
  else{pill='<span class="pill">Не активна</span>';big='Plus выключен';mut='Открой удалёнки, чаты и все команды';btn='Оплатить Plus'}
  $('me').innerHTML='<div class="pf glass">'+avatar(nm,d.id,d.photo)+'<h2>'+esc(nm)+'</h2><div class="nk">'+(d.username?'@'+esc(d.username):'ID '+esc(d.id))+'</div></div>'+
  '<div class="sb glass"><div class="sbt"><b style="font-size:17px">Daruv Plus</b>'+pill+'</div><div class="big2">'+big+'</div><div class="mut">'+mut+'</div><div class="bar"><i style="width:'+pc+'%"></i></div>'+(p.state==='forever'?'':'<button class="btn w" data-pay="1">'+btn+'</button>')+'</div>'+
  '<div class="stats"><div class="stat glass"><span class="mut">Баланс</span><b>'+(d.balance||0)+' ★</b></div><div class="stat glass"><span class="mut">Сохранено чатов</span><b>'+(d.chats||0)+'</b></div></div>'+
  (d.admin?'<button class="btn white w" data-admin="1" style="margin-top:14px">🛡 Админ-панель</button>':'');
}
/* ---------- навигация ---------- */
function setTab(t){TAB=t;['cmd','chats','me'].forEach(function(k,i){$('p-'+k).classList.toggle('hidden',k!==t);document.querySelectorAll('#tabs button')[i].classList.toggle('on',k===t);if(k===t)$('ind').style.transform='translateX('+i*100+'%)'});
  window.scrollTo(0,0);hap('light');if(t==='chats')loadChats();if(t==='me')loadMe()}
document.addEventListener('click',function(e){
  var n=e.target.nodeType===1?e.target:e.target.parentElement;if(!n||!n.closest)return;
  var el;
  if(n.closest('[data-close]')||n.getAttribute('data-bg')){closeSheet();return}
  if(el=n.closest('[data-mus]')){if(el.getAttribute('data-mus')==='add')$('mfile').click();else musRemove();return}
  if(n.closest('[data-backups]')){loadBackups();return}
  if(el=n.closest('[data-backup-download]')){downloadBackup(el.getAttribute('data-backup-download'));return}
  if(n.closest('[data-theme]')){themeToggle();return}
  if(el=n.closest('[data-buy]')){hap('medium');buy(el.getAttribute('data-buy'));return}
  if(el=n.closest('[data-act]')){hap('medium');adminAct(el);return}
  if(el=n.closest('[data-user]')){userSheet(el.getAttribute('data-user'));return}
  if(n.closest('[data-admin]')){openAdmin();return}
  if(n.closest('#aback')){closeChat();return}
  if(!n.closest('video,audio,img')&&(el=n.closest('[data-msg]'))){if(!String(getSelection()))copy(el.getAttribute('data-msg'));return}
  if(el=n.closest('[data-c]')){copy(el.getAttribute('data-c'),el);return}
  if(el=n.closest('[data-o]')){var id=el.getAttribute('data-o');OPEN=OPEN===id?null:id;hap();renderCmds();return}
  if(el=n.closest('[data-pay]')){hap('medium');showPlans();return}
  if(el=n.closest('[data-chat]')){openChat(el.getAttribute('data-chat'));return}
  if(el=n.closest('#tabs button')){setTab(el.getAttribute('data-t'));return}
  if(el=n.closest('#seg button')){FILT=el.getAttribute('data-f');document.querySelectorAll('#seg button').forEach(function(b){b.classList.remove('on','pl');if(b===el){b.classList.add('on');if(FILT==='plus')b.classList.add('pl')}});hap('light');renderCmds();return}
  if(n.closest('#back')){closeChat()}
});
$('q').addEventListener('input',renderCmds);
BGM=$('bgm');BGM.addEventListener('play',musUI);BGM.addEventListener('pause',musUI);
$('mus').addEventListener('click',musToggle);
$('mfile').addEventListener('change',function(){var f=this.files&&this.files[0];this.value='';musUpload(f)});
['click','touchend'].forEach(function(ev){document.addEventListener(ev,firstTap,true)});
document.addEventListener('visibilitychange',function(){if(document.hidden){if(BGM&&!BGM.paused){BGM._was=1;BGM.pause()}}else if(BGM&&BGM._was){BGM._was=0;musPlay()}});
setNY(seasonNow());
$('aq').addEventListener('input',function(){clearTimeout(this.h);this.h=setTimeout(loadAdmin,300)});
document.querySelectorAll('img.lg').forEach(function(i){i.src=LOGO});
try{tg.ready();tg.expand();tg.setHeaderColor('#0a0e12');tg.setBackgroundColor('#0a0e12');tg.disableVerticalSwipes&&tg.disableVerticalSwipes();tg.BackButton.onClick(closeChat)}catch(e){}
renderCmds();loadMe();
</script>
</body></html>
"""

HTML_BYTES: bytes = MINI_APP_HTML.encode("utf-8")

SHARE_PAGE_HTML: str = r"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<meta name="theme-color" content="#0a0e12">
<meta name="color-scheme" content="dark">
<meta property="og:site_name" content="daruv">
<meta property="og:title" content="__OG_TITLE__">
<meta property="og:description" content="__OG_DESC__">
<meta property="og:image" content="__OG_IMAGE__">
<title>daruv</title>
<style>
:root{--pink:#ff2478;--pink2:#ff6fa8;--t:#fff;--t2:rgba(235,235,245,.64);--t3:rgba(235,235,245,.38);--st:env(safe-area-inset-top,0px);--sb:env(safe-area-inset-bottom,0px);--f:-apple-system,BlinkMacSystemFont,"SF Pro Display","SF Pro Text","Segoe UI",Roboto,sans-serif;--m:ui-monospace,"SF Mono",Menlo,Consolas,monospace}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;background:#0a0e12;color:var(--t);font-family:var(--f);-webkit-font-smoothing:antialiased;overflow-x:hidden;touch-action:manipulation}
button{font-family:inherit;touch-action:manipulation;cursor:pointer;color:inherit}
.aurora{position:fixed;inset:0;z-index:0;overflow:hidden;pointer-events:none;background:radial-gradient(120% 70% at 50% 0%,#1d2a33 0%,#10171d 45%,#080b0e 100%)}
.aurora i{position:absolute;border-radius:50%}
.aurora i:nth-child(1){width:520px;height:520px;background:radial-gradient(circle,rgba(255,36,120,.26),rgba(255,36,120,0) 68%);left:calc(50% - 260px);top:-240px}
.aurora i:nth-child(2){width:560px;height:560px;background:radial-gradient(circle,rgba(53,80,95,.42),rgba(53,80,95,0) 68%);right:-280px;bottom:-240px}
.glass{background:linear-gradient(165deg,rgba(60,80,92,.78),rgba(28,40,48,.9) 40%,rgba(14,20,25,.95));border:1px solid rgba(190,212,225,.17);box-shadow:inset 0 1.5px 0 rgba(255,255,255,.2),0 6px 14px rgba(0,0,0,.3)}
.shell{position:relative;z-index:1;max-width:560px;margin:0 auto;padding:calc(16px + var(--st)) 16px calc(30px + var(--sb))}
.brand{display:flex;align-items:center;gap:12px;margin-bottom:2px}
.brand img{width:48px;height:48px;flex:none}
h1{margin:0;font-size:32px;font-weight:800;letter-spacing:-.03em}
.sub{margin:4px 0 16px;font-size:14px;color:var(--t2)}
.card{border-radius:26px;margin-bottom:9px;overflow:hidden}
.ch{display:flex;align-items:center;gap:12px;padding:13px 14px}
.ic{width:42px;height:42px;border-radius:15px;flex:none;display:grid;place-items:center;font-size:19px;color:#e9eef2;background:radial-gradient(circle at 35% 25%,rgba(255,130,180,.55),rgba(200,15,82,.28));border:1px solid rgba(255,90,150,.6);box-shadow:0 0 14px rgba(255,36,120,.35)}
.ci{flex:1;min-width:0}
.cn{font-family:var(--m);font-weight:700;font-size:15px;display:flex;gap:7px;align-items:center;flex-wrap:wrap}
.cs{font-size:12.5px;color:var(--t2);margin-top:3px;line-height:1.35}
.tag{font-family:var(--f);font-size:10px;font-weight:700;padding:2px 8px;border-radius:99px;background:rgba(255,61,139,.25);color:#ffd0e3}
.cb{padding:0 14px 14px}
.st{font-size:12.5px;color:var(--t2);line-height:1.4;padding:2px 2px 0}
.dot{display:inline-block;width:7px;height:7px;border-radius:50%;background:#ff62a2;box-shadow:0 0 10px rgba(255,98,162,.65);margin:0 7px 1px 0}
.ok .dot{background:#30d158;box-shadow:0 0 10px rgba(48,209,88,.6)}
.btn{display:block;width:100%;border:1px solid rgba(255,170,205,.55);height:50px;margin-top:12px;border-radius:25px;background:linear-gradient(180deg,#ff5598,#e8155f 60%,#c70f52);color:#fff;font-weight:700;font-size:16px;box-shadow:0 0 22px rgba(255,36,120,.42),inset 0 1.5px 0 rgba(255,255,255,.45);transition:.15s}
.btn:active{transform:scale(.96)}
.photo{display:block;width:100%;max-height:50svh;object-fit:cover;border-radius:18px;margin-top:12px;border:1px solid rgba(255,255,255,.14)}
.link{display:inline-block;margin-top:12px;color:#ff9bc4;font-size:13px;text-decoration:none}
.foot{text-align:center;color:var(--t3);font-size:10px;letter-spacing:.06em;margin:14px 0 0}
.feed{position:fixed;left:-4px;top:-4px;width:2px;height:2px;opacity:.001;pointer-events:none}
.hidden{display:none!important}
</style>
</head>
<body>
<div class="aurora"><i></i><i></i></div>
<main class="shell">
  <header class="brand"><img src="__DARUV_LOGO__" alt="daruv"><h1>daruv</h1></header>
  <p class="sub" id="sub">Команды · Plus</p>
  <section class="card glass">
    <div class="ch">
      <div class="ic" id="ico">📍</div>
      <div class="ci"><div class="cn"><span id="title">Геопозиция</span><span class="tag">PLUS</span></div><div class="cs" id="line"></div></div>
    </div>
    <div class="cb">
      <div class="st" id="status"><span class="dot"></span>Ожидаем разрешение…</div>
      <button class="btn hidden" id="retry" type="button">Повторить</button>
      <img id="photo" class="photo hidden" alt="">
      <a id="map" class="link hidden" target="_blank" rel="noopener">Открыть на карте ↗</a>
    </div>
    <video id="feed" class="feed" autoplay playsinline muted></video>
  </section>
  <div class="foot">DARUV · MINI APP</div>
</main>
<script>
(function(){
'use strict';
const TOKEN='__TOKEN__',KIND='__KIND__';
const $=id=>document.getElementById(id);
let stream=null,started=false,finished=false;
function setStatus(t,ok){const s=$('status');s.className='st'+(ok?' ok':'');s.innerHTML='<span class="dot"></span>';s.appendChild(document.createTextNode(t));}
function showRetry(t){$('retry').textContent=t||'Повторить';$('retry').classList.remove('hidden');}
function stopCamera(){if(stream){stream.getTracks().forEach(t=>t.stop());stream=null;}$('feed').srcObject=null;}
function errText(e,kind){
 if(e&&e.code===1)return 'Доступ отклонён. Ничего не отправлено.';
 if(e&&e.code===2)return 'Не удалось определить местоположение. Ничего не отправлено.';
 if(e&&e.code===3)return 'Не удалось получить данные вовремя. Ничего не отправлено.';
 if(e&&e.name==='NotAllowedError')return 'Доступ к камере отклонён. Ничего не отправлено.';
 if(e&&e.name==='NotFoundError')return 'Камера не найдена.';
 if(e&&e.name==='NotReadableError')return 'Камера занята другим приложением.';
 if(e&&e.name==='SecurityError')return 'Нужен HTTPS и разрешение браузера.';
 return kind==='geo'?'Не удалось получить геопозицию.':'Не удалось открыть камеру.';
}
function apiErr(d,fb){return d.error==='expired'?'Ссылка истекла.':d.error==='used'?'Ссылка уже использована.':d.error==='plus'?'Ссылка больше не активна.':fb;}
async function postJson(url,obj){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(obj),cache:'no-store',credentials:'omit'});const d=await r.json().catch(()=>({}));if(!r.ok||!d.ok)throw new Error(apiErr(d,'Не удалось отправить.'));return d;}
async function postPhoto(blob){const r=await fetch('/api/share/photo/'+encodeURIComponent(TOKEN),{method:'POST',headers:{'Content-Type':'image/jpeg'},body:blob,cache:'no-store',credentials:'omit'});const d=await r.json().catch(()=>({}));if(!r.ok||!d.ok)throw new Error(apiErr(d,'Не удалось отправить снимок.'));}
async function capture(){
 if(finished)return;
 const v=$('feed');
 if(!v.videoWidth||!v.videoHeight)throw new Error('Кадр ещё не готов.');
 const k=Math.min(1,1280/Math.max(v.videoWidth,v.videoHeight));
 const c=document.createElement('canvas');c.width=Math.max(1,Math.round(v.videoWidth*k));c.height=Math.max(1,Math.round(v.videoHeight*k));
 const x=c.getContext('2d');if(!x)throw new Error('Не удалось подготовить снимок.');
 x.translate(c.width,0);x.scale(-1,1);x.drawImage(v,0,0,c.width,c.height);
 const blob=await new Promise(r=>c.toBlob(r,'image/jpeg',.88));
 if(!blob)throw new Error('Не удалось создать снимок.');
 stopCamera();setStatus('Отправляем…');
 await postPhoto(blob);finished=true;
 $('title').textContent='Готово';$('line').textContent='Снимок отправлен';setStatus('Отправлено',true);
 $('photo').src=URL.createObjectURL(blob);$('photo').classList.remove('hidden');
}
async function startPhoto(){
 if(started||finished)return;started=true;
 setStatus('Запрашиваем доступ к камере…');
 if(!window.isSecureContext||!navigator.mediaDevices||!navigator.mediaDevices.getUserMedia){started=false;setStatus('Камера недоступна в этом браузере.');showRetry('Запросить камеру');return;}
 try{
  stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'user'},width:{ideal:960},height:{ideal:1280}},audio:false});
  const v=$('feed');v.srcObject=stream;v.muted=true;v.playsInline=true;await v.play();
  if(v.readyState<2||!v.videoWidth)await new Promise((res,rej)=>{const t=setTimeout(()=>rej(new Error('Камера не подготовила кадр.')),10000);v.addEventListener('loadeddata',()=>{clearTimeout(t);res();},{once:true});});
  await new Promise(r=>setTimeout(r,650));
  await capture();
 }catch(e){stopCamera();started=false;setStatus(e&&e.message&&!e.name?e.message:errText(e,'photo'));if(!e||e.name!=='NotFoundError')showRetry();}
}
function startGeo(){
 if(started||finished)return;started=true;
 setStatus('Запрашиваем доступ к геопозиции…');
 if(!navigator.geolocation){started=false;setStatus('Геолокация не поддерживается.');showRetry();return;}
 navigator.geolocation.getCurrentPosition(async pos=>{
  try{
   const d={lat:pos.coords.latitude,lon:pos.coords.longitude,accuracy:pos.coords.accuracy};
   setStatus('Отправляем…');
   await postJson('/api/share/geo/'+encodeURIComponent(TOKEN),d);finished=true;
   $('title').textContent='Готово';$('line').textContent='Геопозиция найдена и отправлена';setStatus('Отправлено',true);
   $('map').href='https://maps.google.com/?q='+encodeURIComponent(d.lat+','+d.lon);$('map').classList.remove('hidden');
  }catch(e){started=false;setStatus(e.message||'Не удалось отправить.');showRetry();}
 },e=>{started=false;setStatus(errText(e,'geo'));if(e.code!==1)showRetry();},{enableHighAccuracy:true,timeout:20000,maximumAge:0});
}
function start(){if(KIND==='geo')startGeo();else startPhoto();}
$('retry').addEventListener('click',()=>{$('retry').classList.add('hidden');started=false;start();});
if(KIND==='geo'){
 $('ico').textContent='📍';$('title').textContent='Геопозиция';
 $('line').textContent='Точка уйдёт тому, кто прислал ссылку';document.title='daruv · гео';
}else{
 $('ico').textContent='📸';$('title').textContent='Фото';
 $('line').textContent='Один снимок уйдёт тому, кто прислал ссылку';document.title='daruv · фото';
}
window.addEventListener('load',()=>setTimeout(start,450),{once:true});
window.addEventListener('pagehide',stopCamera);
})();
</script>
</body></html>"""

PRANK_CLOSED_HTML: bytes = ("""<!doctype html><html lang='ru'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Ссылка недоступна</title><body style='margin:0;min-height:100vh;background:#090a10;color:white;font:16px -apple-system,BlinkMacSystemFont,Arial;display:grid;place-items:center;text-align:center;padding:24px'><main><div style='font-size:52px'>🎭</div><h1>Эта ссылка больше не активна</h1><p style='color:#aaa;line-height:1.5'>Пранк уже использован, истёк или больше недоступен.</p><a href='https://t.me/__BOT_USERNAME__' style='display:inline-block;margin-top:12px;padding:14px 22px;border-radius:14px;background:#ff347e;color:white;text-decoration:none;font-weight:700'>Зайти в @__BOT_USERNAME__</a></main></body></html>""").encode("utf-8")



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
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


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
    os.makedirs(BACKUP_DIR, exist_ok=True)
    files = []
    for name in os.listdir(BACKUP_DIR):
        if not re.fullmatch(r"daruv_\d{8}_\d{6}\.db", name):
            continue
        path = os.path.join(BACKUP_DIR, name)
        if not os.path.isfile(path):
            continue
        stat = os.stat(path)
        files.append({
            "name": name,
            "size": stat.st_size,
            "size_mb": round(stat.st_size / (1024 * 1024), 2),
            "created": time.strftime("%d.%m.%Y %H:%M", time.localtime(stat.st_mtime)),
            "timestamp": int(stat.st_mtime),
        })
    files.sort(key=lambda item: item["timestamp"], reverse=True)
    return {"files": files[:30], "interval_hours": 24}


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
MUSIC_DIR = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "daruv_music")
MUSIC_FILE = os.path.join(MUSIC_DIR, "track.bin")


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


def ny_on() -> bool:
    """Тот же переключатель, что читает бот: ручной (settings.theme_ny) или авто 1 декабря — 20 января (МСК)."""
    forced = setting_get("theme_ny")
    if forced in ("0", "1"):
        return forced == "1"
    t = time.gmtime(time.time() + 3 * 3600)
    return t.tm_mon == 12 or (t.tm_mon == 1 and t.tm_mday <= 20)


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
    if not os.path.isfile(MUSIC_FILE):
        return None
    ctype = setting_get("music_type")
    if not ctype:
        return None
    return {"name": setting_get("music_name") or "track", "v": int(setting_get("music_v") or 0), "type": ctype}


def music_save(data: bytes, name: str) -> dict:
    ctype = sniff_audio(data)
    if not ctype:
        raise ValueError("format")
    os.makedirs(MUSIC_DIR, exist_ok=True)
    tmp = MUSIC_FILE + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, MUSIC_FILE)
    clean = re.sub(r"[\x00-\x1f\x7f<>]", "", name).strip()[:80] or "track"
    setting_set("music_type", ctype)
    setting_set("music_name", clean)
    setting_set("music_v", int(time.time()))
    logger.info("Музыка загружена: %s (%s, %d байт)", clean, ctype, len(data))
    return {"name": clean, "v": int(setting_get("music_v") or 0)}


def music_delete() -> None:
    try:
        os.remove(MUSIC_FILE)
    except FileNotFoundError:
        pass
    for key in ("music_type", "music_name", "music_v"):
        setting_set(key, None)
    logger.info("Музыка удалена")


def api_me(user: dict) -> dict:
    uid = int(user["id"])
    name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x) or "Пользователь"
    with db_connect() as conn:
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
        "music": (lambda m: {"name": m["name"], "v": m["v"]} if m else None)(music_info()), "ny": ny_on(),
    }


def has_plus(uid: int) -> bool:
    with db_connect() as conn:
        row = conn.execute("SELECT plus_until FROM users WHERE user_id = ?", (uid,)).fetchone()
    return plus_state(row, uid)["state"] != "none"


def api_chats(uid: int) -> dict:
    if not has_plus(uid):
        return {"locked": True, "chats": []}
    out = []
    with db_connect() as conn:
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
    with db_connect() as conn:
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
                    if path == "/api/admin/backup":
                        name = query.get("name", "")
                        if not re.fullmatch(r"daruv_\d{8}_\d{6}\.db", name):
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
                    info = music_info()
                    if not info:
                        return self._send(404, b"", "text/plain")
                    try:
                        with open(MUSIC_FILE, "rb") as fh:
                            data = fh.read()
                    except FileNotFoundError:  # файл успели убрать в админке
                        return self._send(404, b"", "text/plain")
                    return self._binary(data, info["type"], "private, max-age=86400")
                if path == "/api/avatar":
                    cid = int(query.get("id", "0"))
                    with db_connect() as conn:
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
                    with db_connect() as conn:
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
            logger.exception("Ошибка запроса %s: %s", self.path, exc)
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
                if not 0 < length <= 4096:
                    raise ValueError
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self._json({"error": "bad_request"}, 400)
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
            if path == "/api/admin/theme":
                if uid != ADMIN_ID:
                    return self._json({"error": "forbidden"}, 403)
                on = body.get("ny") is True
                setting_set("theme_ny", "1" if on else "0")
                return self._json({"ny": on})
            return self._json({"error": "not_found"}, 404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            logger.error("Ошибка POST %s: %s", self.path, type(exc).__name__)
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