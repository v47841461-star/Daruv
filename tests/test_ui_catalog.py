"""Mini App catalog and API contracts without starting the bot or contacting Telegram."""

import ast
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

from test_command_catalog import load_definitions, REMOVED_ALIASES
from daruv_preferences import render_style_examples


ROOT = Path(__file__).resolve().parents[1]
SERVER_SOURCE = (ROOT / "daruv_miniapp_server.py").read_text()
SERVER_TREE = ast.parse(SERVER_SOURCE)
PAGE = next(
    n.value.value for n in SERVER_TREE.body
    if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == "MINI_APP_HTML"
)
SCRIPT = "\n".join(re.findall(r"<script(?:\s[^>]*)?>([\s\S]*?)</script>", render_style_examples(PAGE)))
NODE = shutil.which("node")


def run_js(checks, result="true"):
    """Evaluate production declarations with inert DOM/network substitutes."""
    driver = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const elements = new Map(), requests = [], timers = [];
function element(id) {
  if (!elements.has(id)) elements.set(id, {
    innerHTML: '', textContent: '', value: '', style: {}, dataset: {}, children: [],
    classList: {add(){}, remove(){}, toggle(){}, contains(){return false}},
    setAttribute(){}, removeAttribute(){}, focus(){}, querySelector(){return null},
    querySelectorAll(){return []}
  });
  return elements.get(id);
}
const ctx = {
  assert, elements, requests, timers, window: {}, navigator: {},
  document: {getElementById: element, querySelector(){return null}},
  localStorage: {getItem(){return null}, setItem(){}},
  setTimeout(fn){timers.push(fn); return timers.length}, clearTimeout(){},
  fetch(url, options){
    requests.push({url, options});
    return Promise.resolve({ok: true, json: () => Promise.resolve({link:'https://t.me/$test'})});
  }
};
vm.createContext(ctx);
// Parse the entire production script, then omit DOM event wiring/startup effects.
new vm.Script(input.script);
const boundary = input.script.indexOf("document.addEventListener('click'");
assert(boundary > 0);
vm.runInContext(input.script.slice(0, boundary), ctx);
ctx.toast = () => {};
ctx.closeSheet = () => {};
ctx.sheet = html => { ctx.lastSheet = html };
ctx.flush = async () => {for (let i=0; i<10; i++) await Promise.resolve()};
(async () => {
  await vm.runInContext('(async()=>{' + input.checks + '})()', ctx);
  process.stdout.write(JSON.stringify(vm.runInContext(input.result, ctx)));
})().catch(error => {console.error(error); process.exitCode = 1});
"""
    process = subprocess.run(
        [NODE, "-e", driver], input=json.dumps({"script": SCRIPT, "checks": checks, "result": result}),
        text=True, capture_output=True, timeout=15,
    )
    if process.returncode:
        raise AssertionError(process.stderr or process.stdout)
    return json.loads(process.stdout)


@unittest.skipUnless(NODE, "Node.js is required to exercise the shipped JavaScript")
class MiniAppCatalogTests(unittest.TestCase):
    def test_style_examples_are_generated_by_the_bot_formatter(self):
        from daruv_preferences import INLINE, STYLE_EXAMPLE, style_examples, stylize
        self.assertEqual(run_js("", "STYLE_DEMOS"),
                         style_examples())
        surface = stylize(STYLE_EXAMPLE,"funny").casefold()
        for mark in INLINE["funny"]:
            surface=surface.replace(" "+mark+" "," ")
        self.assertIn(STYLE_EXAMPLE.casefold(), surface)

    @classmethod
    def setUpClass(cls):
        cls.catalog = run_js("", "C")
        cls.bot = load_definitions()

    def test_every_active_command_is_listed_once_without_removed_effects(self):
        actual = [entry[1].split()[0] for entry in self.catalog]
        expected = {
            alias for alias in self.bot["_KNOWN_CMD_SET"] | set(self.bot["DL_ALIASES"])
            if re.fullmatch(r"\.[a-z]+", alias)
        }
        self.assertEqual(len(actual), len(set(actual)))
        self.assertEqual(set(actual), expected)
        self.assertFalse(set(actual) & REMOVED_ALIASES)

    def test_free_and_plus_badges_follow_actual_bot_gates(self):
        for entry in self.catalog:
            command = entry[1].split()[0]
            with self.subTest(command=command):
                self.assertEqual(bool(entry[5]) if len(entry) > 5 else False,
                                 self.bot["is_plus_command"](command))

    def test_every_alias_and_copy_example_resolves_to_the_same_command(self):
        groups = [self.bot[key] for key in (
            "FREE_ALIASES", "FREE_EFFECT_ALIASES", "PACK_ALIASES", "DL_ALIASES"
        )]
        active = self.bot["_KNOWN_CMD_SET"] | set(self.bot["DL_ALIASES"])
        shown = set()
        for entry in self.catalog:
            command = entry[1].split()[0]
            aliases = entry[2].split(", ")
            shown.update([command, *aliases])
            for alias in aliases:
                with self.subTest(command=command, alias=alias):
                    self.assertIn(alias, active)
                    for group in groups:
                        if command in group:
                            self.assertEqual(group[alias], group[command])
            for example in entry[4]:
                with self.subTest(example=example):
                    self.assertEqual(self.bot["split_owner_command"](example)[0], command)
        self.assertEqual(shown, active)

    def test_free_effects_and_all_fake_modes_are_discoverable(self):
        effects = {entry[1].split()[0]: entry for entry in self.catalog if entry[0] == "fx"}
        self.assertEqual(set(effects), {".troll", ".haha", ".dox", ".snos", ".fake", ".spam"})
        self.assertTrue(all(len(entry) <= 5 or not entry[5] for entry in effects.values()))
        self.assertTrue({".fake typing", ".fake voice", ".fake video"}.issubset(effects[".fake"][4]))
        self.assertIn(".stop", {entry[1].split()[0] for entry in self.catalog})
        self.assertIn(".dl", {entry[1].split()[0] for entry in self.catalog})

    def test_compact_filters_keep_availability_during_search_and_examples_intact(self):
        run_js(r"""
assert.strictEqual(FILT, 'base');
$('q').value = '.dox'; FILT = 'base'; renderCmds();
assert($('list').innerHTML.includes('data-c=".dox"'));
FILT = 'plus'; renderCmds();
assert(!$('list').innerHTML.includes('data-c=".dox"'));
$('q').value = '.tts'; FILT = 'base'; renderCmds();
assert(!$('list').innerHTML.includes('data-c=".tts Привет!"'));
FILT = 'plus'; renderCmds();
assert($('list').innerHTML.includes('data-c=".tts Привет!"'));
$('q').value = '.time'; FILT = 'base'; renderCmds();
assert($('list').innerHTML.includes('data-c=".time токио"'));
$('q').value = ''; FILT = 'base'; renderCmds();
assert.strictEqual(($('list').innerHTML.match(/data-o=/g) || []).length, 12);
FILT = 'plus'; renderCmds();
assert.strictEqual(($('list').innerHTML.match(/data-o=/g) || []).length, 10);
assert($('list').innerHTML.includes(G.tools));
assert($('list').innerHTML.includes(G.privacy));
assert(!$('list').innerHTML.includes('data-c=".ai"'));
assert(!$('list').innerHTML.includes('data-c=".fix"'));
assert(!$('list').innerHTML.includes('data-c=".naruto"'));
""")

    def test_profile_and_chats_accept_server_response_fields(self):
        run_js(r"""
ME = {id: 42, name: '<Alice>', username: 'alice', photo: '', balance: 17, chats: 3,
      prices: {unlimited: 200, '30d': 50, '7d': 20}, plus: {state: 'none'}};
renderMe();
assert($('me').innerHTML.includes('&lt;Alice&gt;'));
assert($('me').innerHTML.includes('Купить Daruv Plus'));
ME.plus = {state:'active', days:7, until:2000000000}; renderMe();
assert($('me').innerHTML.includes('Ещё 7 дней'));
assert($('me').innerHTML.includes('Продлить Plus'));
ME.plus = {state:'forever'}; renderMe();
assert($('me').innerHTML.includes('Твой безлимит'));
api = () => Promise.resolve({locked:true, chats:[]});
loadChats(true); await flush();
assert($('chats').innerHTML.includes('data-pay'));
api = () => Promise.resolve({locked:false, chats:[{id:73, name:'<Bob>', username:'bob', del:2,
  last:{t:'Hello',k:'text',ts:1700000000,d:0,o:1}}]});
loadChats(true); await flush();
assert($('chats').innerHTML.includes('data-chat="73"'));
assert($('chats').innerHTML.includes('&lt;Bob&gt;'));
assert($('chats').innerHTML.includes('Hello'));
api = () => Promise.resolve({messages:[{id:9,o:0,k:'text',t:'<saved>',f:0,ts:1700000000,d:1,e:1}]});
openChat(73); await flush();
assert($('msgs').innerHTML.includes('Сообщение удалено'));
assert($('msgs').innerHTML.includes('&lt;saved&gt;'));
assert($('msgs').innerHTML.includes('изм.'));
""")

    def test_minimal_home_auto_form_and_payload(self):
        run_js(r"""
const off=homeAutoMarkup({afk:false,mode:{delayed:false,inactive:false,text:'default'}});
assert(off.includes('placeholder="Напиши автоответ…">'));
assert(!off.includes('type="checkbox"'));
assert(!off.includes('<select'));
assert.strictEqual((off.match(/<button/g)||[]).length,1);
assert(homeAutoMarkup({afk:false,mode:{delayed:true,text:'<текст>'}}).includes('&lt;текст&gt;'));
assert.deepStrictEqual(JSON.parse(JSON.stringify(homeAutoPayload('  Привет  '))),
 {section:'home',manual:false,inactive:false,delayed:true,text:'Привет',delay_minutes:5});
assert.strictEqual(homeAutoPayload(' ').delayed,false);
""")

    def test_command_previews_are_local_and_only_rendered_when_open(self):
        run_js(r"""
$('q').value='.stt'; FILT='plus'; OPEN=null; renderCmds();
assert(!$('list').innerHTML.includes('class="cmd-preview"'));
OPEN=C.find(x=>x[1].split(' ')[0]==='.stt')[1]; renderCmds();
assert.strictEqual(($('list').innerHTML.match(/class="cmd-preview"/g)||[]).length,1);
assert($('list').innerHTML.includes('Голосовое, на которое ты ответил'));
for(const c of C){const p=commandPreview(c);assert(p.includes('demo-request'));assert(p.includes('demo-result'));assert(!p.includes('<video'));assert(!p.includes('<script'));}
""")

    def test_invoice_calls_keep_signed_auth_plan_and_link_contract(self):
        run_js(r"""
INIT = 'signed-telegram-init-data';
var opened=[];
tg = {openInvoice: (link, callback) => {opened.push(link); callback('cancelled')}};
for (const plan of ['unlimited','30d','7d']) {
  buy(plan); await flush();
  const request = requests[requests.length-1];
  assert.strictEqual(request.url, '/api/invoice');
  assert.strictEqual(request.options.headers['X-Init'], INIT);
  assert.strictEqual(request.options.method, 'POST');
  assert.strictEqual(JSON.parse(request.options.body).plan, plan);
  assert.strictEqual(opened[opened.length-1], 'https://t.me/$test');
  assert.strictEqual(PAYING, false);
}
tg.openInvoice = () => {throw new Error('Unsupported client')};
buy('7d'); await flush();
assert.strictEqual(PAYING, false);
""")


if __name__ == "__main__":
    unittest.main()
