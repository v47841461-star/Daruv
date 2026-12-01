"""
daruv 💕 — Telegram Mini App сервер (1 файл, только стандартная библиотека).

Вкладки: Команды · Чаты · Профиль (стиль логотипа Daruv), оплата Stars и админ-панель.
API читает ту же SQLite-базу, что и бот (daruv_bot.db), и проверяет подпись Telegram initData.
Нужен BOT_TOKEN в переменных окружения (тот же, что у бота). Порт: PORT (по умолчанию 3000).
"""

import hashlib
import hmac
import json
import logging
import os
import re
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
DB_PATH: str = os.getenv("DB_PATH", "daruv_bot.db")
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
.aurora i{position:absolute;border-radius:50%;filter:blur(80px)}
.aurora i:nth-child(1){width:280px;height:280px;background:#ff2478;opacity:.2;left:calc(50% - 140px);top:-90px}
.aurora i:nth-child(2){width:300px;height:300px;background:#35505f;opacity:.35;right:-130px;bottom:-60px}
/* глянцевое тёмное стекло, как сфера на логотипе */
.glass{background:linear-gradient(165deg,rgba(190,215,230,.13),rgba(40,56,66,.22) 38%,rgba(8,11,14,.55));-webkit-backdrop-filter:blur(24px) saturate(150%);backdrop-filter:blur(24px) saturate(150%);border:1px solid rgba(190,212,225,.17);box-shadow:inset 0 1.5px 0 rgba(255,255,255,.26),inset 0 -10px 22px rgba(0,0,0,.28),0 12px 34px rgba(0,0,0,.42)}
.shell{position:relative;z-index:1;max-width:560px;margin:0 auto;padding:calc(16px + var(--st)) 16px calc(110px + var(--sb))}
.hidden{display:none!important}
h1{margin:0;font-size:32px;font-weight:800;letter-spacing:-.03em}
.sub{margin:4px 0 16px;font-size:14px;color:var(--t2)}
.search{position:relative;margin-bottom:12px}
.search input{width:100%;height:46px;border-radius:23px;border:1px solid rgba(255,255,255,.14);background:rgba(255,255,255,.09);-webkit-backdrop-filter:blur(20px);backdrop-filter:blur(20px);padding:0 16px 0 42px;font-size:16px;outline:none}
.search input::placeholder{color:var(--t3)}
.search svg{position:absolute;z-index:1;pointer-events:none;left:15px;top:14px;color:var(--t3)}
.seg{display:grid;grid-template-columns:1fr 1fr;gap:4px;padding:4px;border-radius:22px;margin-bottom:18px}
.seg button{border:0;background:transparent;height:36px;border-radius:18px;font-size:13.5px;font-weight:600;color:var(--t2);transition:.25s}
.seg button.on{background:linear-gradient(180deg,#fff,#d9dde1);color:#12171c;box-shadow:0 4px 14px rgba(0,0,0,.35),inset 0 -2px 4px rgba(0,0,0,.12)}
.seg button.on.pl{background:linear-gradient(135deg,#ff3d8b,#ff7ab3);color:#fff}
.gt{margin:20px 6px 9px;font-size:12px;font-weight:700;letter-spacing:.07em;text-transform:uppercase;color:var(--t2);display:flex;justify-content:space-between}
.gt b{font-weight:600;color:var(--t3)}
.card{border-radius:26px;margin-bottom:9px;overflow:hidden;transition:.25s}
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
.bdg{margin-left:auto;flex:none;min-width:22px;height:22px;padding:0 7px;border-radius:11px;background:#ff453a;font-size:12px;font-weight:700;display:grid;place-items:center}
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
.view{position:fixed;inset:0;z-index:30;display:flex;flex-direction:column;background:rgba(5,6,11,.55);-webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px);transform:translateX(105%);transition:transform .4s cubic-bezier(.3,1,.3,1)}
.view.on{transform:none}
.vh{display:flex;align-items:center;gap:11px;padding:calc(10px + var(--st)) 12px 10px;margin:0 10px;margin-top:6px;border-radius:30px}
.back{width:40px;height:40px;border-radius:50%;border:1px solid rgba(255,255,255,.18);background:rgba(255,255,255,.12);display:grid;place-items:center;flex:none}
.vh .av{width:42px;height:42px;font-size:17px}
.vh b{display:block;font-size:16px}
.vh span{font-size:12px;color:var(--t2)}
.msgs{flex:1;overflow-y:auto;padding:14px 14px calc(24px + var(--sb));display:flex;flex-direction:column;gap:5px;-webkit-overflow-scrolling:touch}
.day{align-self:center;margin:10px 0 6px;padding:4px 13px;border-radius:99px;font-size:12px;font-weight:600;color:var(--t2);background:rgba(255,255,255,.1)}
.b{max-width:80%;padding:9px 13px 7px;border-radius:22px;font-size:15.5px;line-height:1.38;word-wrap:break-word;overflow-wrap:anywhere;white-space:pre-wrap;position:relative}
.b.in{align-self:flex-start;border-bottom-left-radius:7px;background:rgba(255,255,255,.13);border:1px solid rgba(255,255,255,.14);-webkit-backdrop-filter:blur(16px);backdrop-filter:blur(16px)}
.b.out{align-self:flex-end;border-bottom-right-radius:7px;background:linear-gradient(135deg,rgba(255,61,139,.7),rgba(255,122,179,.45));border:1px solid rgba(255,255,255,.22);box-shadow:inset 0 1px 0 rgba(255,255,255,.35)}
.b.dl{background:rgba(255,69,58,.14);border:1.5px dashed rgba(255,120,110,.65)}
.dh{font-size:11.5px;font-weight:700;color:#ff8a80;margin-bottom:4px;white-space:normal}
.dl .tx{opacity:.82}
.mt{display:block;text-align:right;font-size:11px;color:rgba(255,255,255,.5);margin-top:3px;white-space:normal}
.b img,.b video{display:block;max-width:100%;border-radius:16px;margin:2px 0 6px}
.b audio{width:220px;max-width:100%;margin:2px 0 4px}
.b img.stk{width:150px;background:none}
.fl{display:inline-block;padding:6px 11px;border-radius:14px;background:rgba(255,255,255,.12);font-size:13px;margin-bottom:5px}
.toast{position:fixed;z-index:99;left:50%;top:calc(12px + var(--st));transform:translate(-50%,-90px);padding:11px 18px;border-radius:99px;font-size:14px;font-weight:600;transition:.4s cubic-bezier(.3,1.3,.4,1);white-space:nowrap;max-width:92vw;overflow:hidden;text-overflow:ellipsis}
.toast.on{transform:translate(-50%,0)}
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
.brand img{width:48px;height:48px;flex:none;filter:drop-shadow(0 4px 14px rgba(255,36,120,.35))}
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
</style></head>
<body>
<div class="aurora"><i></i><i></i><i></i></div>
<div class="shell">
  <section id="p-cmd">
    <div class="brand"><img class="lg" alt="daruv"><h1>Команды</h1></div><p class="sub">Нажми карточку — примеры. Кнопка справа копирует команду.</p>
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
<div class="view" id="adm"><div class="vh glass"><button class="back" id="aback"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="m15 18-6-6 6-6"/></svg></button><div><b>Админ-панель</b><span>пользователи и подписки</span></div></div><div class="body"><div class="stats" id="astats"></div><div style="height:12px"></div><input class="inp" id="aq" placeholder="ID, @username или имя" autocomplete="off"><div id="alist"></div></div></div>
<div id="ov"></div>
<div class="toast glass" id="toast"></div>
<script>
var LOGO='data:image/png;base64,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';
var tg=window.Telegram&&window.Telegram.WebApp,INIT=(tg&&tg.initData)||'',ME=null,TAB='cmd',FILT='base',OPEN=null,CHATS=null;
/* [группа, команда, алиас, описание, примеры|через|палку, plus] */
var G={dl:'Скачать видео и фото',love:'Для двоих',fun:'Игры и приколы',mod:'Чат',handy:'Полезное',txt:'Стиль текста',privacy:'Приватность',auto:'Автоматизация',tools:'Инструменты',fx:'Эффекты и пранки'};
var C=[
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
['mod','.mute','.мут','Мут: сообщения собеседника сразу удаляются','.mute|.mute 10m|.mute 2h|.мут 1d'],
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
['privacy','.antimute','.антимут','Обход мута, который включён через daruv','.antimute',1],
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
function toast(m){var t=$('toast');t.textContent=m;t.classList.add('on');clearTimeout(toast.h);toast.h=setTimeout(function(){t.classList.remove('on')},1800)}
function execCopy(text){
  var done=false,s=document.createElement('span');
  function onCopy(ev){if(ev.clipboardData){ev.clipboardData.setData('text/plain',text);ev.preventDefault();done=true}}
  s.textContent=text;s.style.cssText='position:fixed;left:0;top:0;opacity:.01;white-space:pre;-webkit-user-select:text;user-select:text';
  document.body.appendChild(s);document.addEventListener('copy',onCopy);
  try{var r=document.createRange();r.selectNodeContents(s);var sel=getSelection();sel.removeAllRanges();sel.addRange(r);document.execCommand('copy');sel.removeAllRanges()}catch(x){}
  document.removeEventListener('copy',onCopy);document.body.removeChild(s);return done}
function copy(text,btn){
  function good(){if(btn){btn.classList.add('ok');setTimeout(function(){btn.classList.remove('ok')},1100)}
    try{tg.HapticFeedback.notificationOccurred('success')}catch(x){}toast('Скопировано: '+text)}
  /* всё запускается прямо внутри нажатия — иначе iOS блокирует буфер обмена */
  if(execCopy(text)){good();return}
  if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(text).then(good,function(){manualCopy(text)})}
  else manualCopy(text)}
function manualCopy(text){
  sheet('<h3>Скопируй вручную</h3><div class="mut">Зажми текст и выбери «Скопировать»</div><div class="manual"><textarea id="mtx" readonly>'+esc(text)+'</textarea></div><button class="btn w ghost" data-close="1">Закрыть</button>')}
function sheet(h){$('ov').innerHTML='<div class="ov" data-bg="1"><div class="sheet glass">'+h+'</div></div>'}
function closeSheet(){$('ov').innerHTML=''}
function post(path,body){return fetch(path,{method:'POST',headers:{'X-Init':INIT,'Content-Type':'application/json'},body:JSON.stringify(body)}).then(function(r){return r.json().then(function(j){if(!r.ok)throw j;return j})})}
function api(path){return fetch(path,{headers:{'X-Init':INIT}}).then(function(r){if(!r.ok)throw r.status;return r.json()})}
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
  sheet('<h3>Что хочешь купить?</h3><div class="mut">Оплата звёздами Telegram прямо здесь</div>'+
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
function openAdmin(){$('adm').classList.add('on');$('tabs').classList.add('hide');try{tg.BackButton.show()}catch(e){}loadAdmin()}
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
      return '<button class="row glass" data-chat="'+c.id+'" style="border:1px solid rgba(255,255,255,.16)">'+avatar(nm,c.id,'/api/avatar?id='+c.id+au())+'<div class="rm"><div class="rt"><span class="rn">'+esc(nm)+'</span><span class="rd">'+(m.ts?fmtT(m.ts):'')+'</span></div><div class="rl'+(m.d?' del':'')+'">'+(m.d?'🗑 Сообщение удалено':(m.o?'<span style="color:var(--pink2)">Вы:</span>':'')+esc(lastText(m)))+(c.del?'<span class="bdg">'+c.del+'</span>':'')+'</div></div></button>'}).join('');
  }).catch(function(){$('chats').innerHTML='<div class="empty glass"><div class="big">📡</div><h3>Откройте через Telegram</h3><p>Чаты загружаются только внутри бота.</p></div>'});
}
function openChat(id){
  var c=(CHATS||[]).filter(function(x){return x.id==id})[0]||{id:id},nm=c.name||(c.username?'@'+c.username:'ID '+id);
  $('vav').innerHTML=avatar(nm,id,'/api/avatar?id='+id+au());$('vn').textContent=nm;$('vs').textContent=c.username?'@'+c.username:'личный чат';
  $('msgs').innerHTML='';$('view').classList.add('on');$('tabs').classList.add('hide');hap();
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
  api('/api/me').then(function(d){ME=d;renderMe()}).catch(function(){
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
$('aq').addEventListener('input',function(){clearTimeout(this.h);this.h=setTimeout(loadAdmin,300)});
document.querySelectorAll('img.lg').forEach(function(i){i.src=LOGO});
try{tg.ready();tg.expand();tg.setHeaderColor('#0a0e12');tg.setBackgroundColor('#0a0e12');tg.disableVerticalSwipes&&tg.disableVerticalSwipes();tg.BackButton.onClick(closeChat)}catch(e){}
renderCmds();loadMe();
</script>
</body></html>
"""

HTML_BYTES: bytes = MINI_APP_HTML.encode("utf-8")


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
            # Для действий принимаем подпись только из заголовка и не старше суток
            user = validate_init_data(self.headers.get("X-Init", ""), max_age=86400)
            if not user:
                return self._json({"error": "unauthorized"}, 401)
            uid = int(user["id"])
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 4096:
                    raise ValueError
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self._json({"error": "bad_request"}, 400)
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