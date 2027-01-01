/* Private previews. Names and amounts stay in this document until the user copies or shares. */
const hugClip='/hug.mp4';
const localLabs=['pick','layout','split','quiz','debt','meet','teams','focus','pct','hug' ];
const cityZones=/*__CITY_ZONES__*/{};
function nativeShare(){
 return !!(INIT&&ME?.id&&!ME.offline&&!ME.access_required&&tg?.shareMessage&&tg.isVersionAtLeast?.('8.0'))
}
function inlineShare(){
 return !!(ME?.inline&&tg?.switchInlineQuery&&tg.isVersionAtLeast?.('6.7'))
}
async function shareLab(button,command,text,current){
 if(button.hidden||button.disabled||!command)return;
 const kind=command.split(' ')[0].slice(1),epoch=accountEpoch;
 if(!nativeShare()){
  if(inlineShare())try{tg.switchInlineQuery(command,['users','groups'])}catch{toast('Не получилось открыть список. Скопируй результат.')}
  return
 }
 button.disabled=true;button.setAttribute('aria-busy','true');
 const active=()=>button.isConnected&&!button.hidden&&epoch===accountEpoch&&current()===text&&nativeShare();
 try{
  const result=await post('/api/prepare',{kind,text});
  if(!active())return;
  if(!result?.id)throw Error();
  tg.shareMessage(result.id,sent=>{if(sent&&active())toast('Отправлено')})
 }catch(e){
  if(active())toast(e?.status===429?'Слишком часто. Попробуй позже.':'Не удалось поделиться. Используй копирование.')
 }finally{
  button.disabled=false;button.removeAttribute('aria-busy')
 }
}
function hugLab(){
 const shareable=nativeShare()||inlineShare();
 const story=!!(INIT&&tg?.shareToStory&&tg.isVersionAtLeast?.('7.8')&&location.protocol==='https:');
 sheet(sheetTitle('Обнять с Дарувом')+
   '<button type="button" class="hug-preview" id="hug-play" aria-label="Включить анимацию">'+
   '<video id="hug-video" src="'+esc(hugClip)+'" poster="__HUG_COVER__" muted playsinline loop preload="none"></video>'+
   '<span id="hug-toggle">'+icon('play',18)+'</span></button>'+
   '<label class="field hug-field">Подпись <span id="hug-count"></span><input id="lab-caption" class="inp" type="text" autocomplete="off" maxlength="100" placeholder="Обнимаю!"></label>'+
   '<button id="hug-send" type="button" class="btn w"'+(shareable?'':' hidden')+'>'+icon('send')+'Выбрать чат</button>'+
   '<button id="hug-copy" type="button" class="btn w'+(shareable?' ghost':'')+'">'+icon('copy')+'Скопировать команду</button>'+
   (story?'<button id="hug-story" type="button" class="link-button w">Открыть в редакторе историй</button>':'')+
   '<p class="private-tip">'+(shareable?'По кнопке «Выбрать чат» Telegram подготовит анимацию с подписью. Отправку подтверждаешь ты.' :'Вставь команду в чат с ботом или в подключённый диалог и отправь. Дарув ответит анимацией.')+'</p>');
 const video=$('hug-video'),control=$('hug-play'),field=$('lab-caption'),copy=$('hug-copy'),send=$('hug-send');
 function update(){
  const raw=field.value.trim();
  $('hug-count').textContent=Array.from(raw).length+' / 100';
  copy.dataset.c='.hug'+(raw?' '+raw:'')
 }
 function state(){
  $('hug-toggle').innerHTML=icon(video.paused?'play':'pause',18);
  control.setAttribute('aria-label',video.paused?'Включить анимацию':'Остановить анимацию')
 }
 const play=()=>video.play().catch(()=>{if(video.isConnected)state()});
 video.muted=true;video.onplay=video.onpause=state;
 video.onerror=()=>{if(control.isConnected){toast('Видео пока недоступно. Команду можно скопировать.');control.disabled=true;$('hug-toggle').hidden=true}};
 control.onclick=()=>video.paused?play():video.pause();
 field.oninput=update;update();
 const caption=()=>field.value.trim()||'Обнимаю!';
 send.onclick=()=>shareLab(send,copy.dataset.c,caption(),caption);
 if(story)$('hug-story').onclick=()=>{
  try{tg.shareToStory(new URL('/hug.mp4',location.origin).href,{text:caption()})}
  catch{toast('Не удалось открыть редактор историй.')}
 };
 if(!lite())play()
}
function labOutput(group=''){
 return '<div id="lab-out" class="result" role="status" aria-live="polite"></div>'+
 '<button id="lab-copy" class="btn w" type="button">Скопировать результат</button>'+
 '<button id="lab-share" type="button" class="btn ghost w" hidden>'+icon('send')+'Выбрать чат</button>'+
 '<p class="label lab-label">Та же команда для Telegram</p><button id="lab-cmd" class="example" type="button"></button>'+
 '<p id="lab-note" class="private-tip">Расчёты выполняются на устройстве.</p>'+
 (group?'<div class="lab-links">'+group+'</div>':'')
}
function relatedLab(which,caption){
 return '<button class="link-button" data-lab="'+which+'" type="button">'+caption+icon('next',16)+'</button>'
}
function presenter(){
 const result=$('lab-out'),code=$('lab-cmd'),copyResult=$('lab-copy'),share=$('lab-share');
 const label=document.querySelector('.lab-label');
 share.onclick=()=>shareLab(share,code.dataset.c,result.textContent,()=>result.textContent);
 return (text,command='',valid=!!command)=>{
  if(!result.isConnected)return;
  result.textContent=text;result.classList.toggle('invalid',!valid&&!command);
  label.hidden=code.hidden=!command;copyResult.hidden=!valid;
  code.dataset.c=command;code.innerHTML=command?esc(command)+icon('copy'):'';
  if(valid)copyResult.dataset.c=text;else delete copyResult.dataset.c;
  const shareable=/^\.(?:meet|debt|layout|split|focus|pct) /.test(command);
  const exact=nativeShare()&&text.length<=2000&&new Blob([JSON.stringify({text})]).size<=4000;
  share.hidden=!(valid&&command&&(exact||(!nativeShare()&&shareable&&command.length<=256&&inlineShare())));
  $('lab-note').textContent=share.hidden?'Всё считается на устройстве. В чат ничего не отправится без тебя.':
   'При выборе чата Telegram получит '+(exact?'показанный результат с кнопкой Daruv':'команду')+'. Отправку подтверждаешь ты.';
 }
}
const moneyFormat=new Intl.NumberFormat('ru',{minimumFractionDigits:2,maximumFractionDigits:2});
const centsLabel=n=>moneyFormat.format(n/100);
function parseCents(value){
 const normalized=value.trim().replace(',','.');
 if(!/^(?:\d{1,9}|\d{1,3}(?:[ \u00a0\u202f]\d{3}){1,2})(?:\.\d{1,2})?$/.test(normalized))return null;
 const [units,frac='']=normalized.replace(/\s/g,'').split('.');
 return Number(units)*100+Number(frac.padEnd(2,'0'))
}
function peopleCosts(cents,n){
 const base=Math.floor(cents/n),r=cents%n;
 return r?r+' чел. × '+centsLabel(base+1)+'\n'+(n-r)+' чел. × '+centsLabel(base):'По '+centsLabel(base)+' с человека'
}
// Same stable sort and odd-cent policy as daruv_commands._settlements.
function settlements(paid){
 const sum=paid.reduce((a,b)=>a+b,0),share=Math.floor(sum/paid.length);
 const rank=paid.map((_,i)=>i).sort((a,b)=>paid[b]-paid[a]||a-b);
 const balances=paid.map(v=>v-share),transfers=[];
 for(let i=0;i<sum%paid.length;i++)balances[rank[i]]--;
 const creditors=rank.filter(i=>balances[i]>0);
 let creditor=0;
 for(let r=rank.length-1;r>=0;r--){
  const from=rank[r];
  while(balances[from]<0){
   const to=creditors[creditor],amount=Math.min(balances[to],-balances[from]);
   transfers.push([from,to,amount]);balances[to]-=amount;balances[from]+=amount;
   if(!balances[to])creditor++
  }
 }
 return transfers
}
function nameIssue(names){
 if(names.some(v=>!v||Array.from(v).length>32||!/[\p{L}\p{N}]/u.test(v)||/[\p{C}|=]/u.test(v)))return 'Для каждого укажи имя до 32 знаков без | и =.';
 if(new Set(names.map(v=>v.normalize('NFKC').toLowerCase().replace(/ß/g,'ss').replace(/ς/g,'σ'))).size!==names.length)return 'Имена совпадают. Добавь фамилию или номер.'
}
function adjustableList({max,initial,markup,placeholder,compute}){
 const box=$('lab-list'),add=$('add-row');
 function refresh(){
  Array.from(box.children).forEach((row,i)=>{
   const remove=row.querySelector('button');
   remove.disabled=box.children.length<=2;
   remove.setAttribute('aria-label','Убрать '+placeholder+' №'+(i+1));
   for(const input of row.querySelectorAll('input,select'))input.setAttribute('aria-label',input.dataset.title+' №'+(i+1))
  });
  add.hidden=box.children.length>=max;compute(Array.from(box.children))
 }
 function insert(fields){
  if(box.children.length>=max)return;
  const row=document.createElement('div');row.className='lab-line';
  row.innerHTML=markup(fields)+'<button type="button" class="round-action" data-remove>'+icon('x',20)+'</button>';
  row.querySelector('button').onclick=()=>{
   if(box.children.length<=2)return;
   const fallback=row.nextElementSibling||row.previousElementSibling;
   row.remove();refresh();fallback.querySelector('input,select').focus()
  };
  box.append(row);return row.querySelector('input,select')
 }
 for(const fields of initial)insert(fields);
 add.onclick=()=>{const input=insert();refresh();input?.focus()};
 box.addEventListener('input',refresh);
 box.addEventListener('change',refresh);
 refresh()
}
function debtLab(){
 sheet(sheetTitle('Кто кому должен')+
  '<p class="mut">Впиши, сколько заплатил каждый. Если кто-то не платил, оставь ноль. Разделю поровну до копейки.</p>'+
  '<div class="lab-line lab-head" aria-hidden="true"><span>Имя</span><span>Потрачено</span></div>'+
  '<div id="lab-list"></div><button id="add-row" class="link-button">+ Добавить участника</button>'+
  labOutput(relatedLab('split','Разделить один счёт')));
 const show=presenter();
 adjustableList({
  max:20,initial:[['Аня','1200'],['Илья','600'],['Маша','0']],placeholder:'участника',
  markup:([name='',amount='0']=[])=>'<input class="inp" data-title="Имя" maxlength="32" autocomplete="off" placeholder="Имя" value="'+esc(name)+'">'+
   '<input class="inp" data-title="Потрачено" maxlength="14" inputmode="decimal" autocomplete="off" value="'+esc(amount)+'">',
  compute(rows){
   const names=rows.map(row=>row.children[0].value.trim().replace(/\s+/g,' '));
   const paid=rows.map(row=>parseCents(row.children[1].value));
   const warning=nameIssue(names);
   if(warning)return show(warning);
   if(paid.includes(null))return show('Введи неотрицательные суммы. После запятой можно указать до двух цифр.');
   const transfers=settlements(paid);
   const total=paid.reduce((a,b)=>a+b,0);
   const summary=transfers.length?transfers.map(([a,b,x])=>names[a]+' → '+names[b]+' · '+centsLabel(x)).join('\n'):'Все в расчёте';
   show(summary+'\n\n'+peopleCosts(total,paid.length)+'\nВсего '+centsLabel(total),
    '.debt '+names.map((name,i)=>name+'='+paid[i]/100).join(' | '))
  }
 })
}
const zoneCache=new Map();
function clockAt(time,zone){
 if(!zoneCache.has(zone)){
  zoneCache.set(zone,new Intl.DateTimeFormat('en-GB',{timeZone:zone,calendar:'gregory',numberingSystem:'latn',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}))
 }
 const parts={};
 for(const part of zoneCache.get(zone).formatToParts(time))parts[part.type]=part.value;
 const date=[parts.year,parts.month,parts.day].join('-'),timeLabel=parts.hour+':'+parts.minute;
 const wall=Date.parse(date+'T'+timeLabel+':00Z');
 return {date,timeLabel,wall,offset:Math.round((wall-time)/60000)}
}
// Reconstruct both possible instants around a civil-time transition. Reject gaps and repeats.
function instantsAt(wall,zone){
 const day=86400000;
 const offsets=new Set([-day,0,day].map(delta=>clockAt(wall+delta,zone).offset));
 return Array.from(offsets,m=>wall-m*60000).filter(t=>clockAt(t,zone).wall===wall)
}
const shortDate=iso=>iso.split('-').reverse().join('.');
function meetingResult(date,time,cities){
 if(!/^\d{4}-\d{2}-\d{2}$/.test(date)||!/^\d{2}:\d{2}$/.test(time)||date<'1970-01-01'||date>'2100-12-31')return ['Укажи дату с 1970 по 2100 год и время встречи.'];
 if(!cities.every(c=>cityZones[c]))return ['Выбери города из списка.'];
 if(new Set(cities).size!==cities.length)return ['Этот город уже есть в списке.'];
 const wall=Date.parse(date+'T'+time+':00Z');
 if(!Number.isFinite(wall)||!new Date(wall).toISOString().startsWith(date+'T'+time))return ['Проверь дату и время.'];
 const matches=instantsAt(wall,cityZones[cities[0]]);
 if(matches.length!==1)return [matches.length?'При переводе часов это время наступает дважды. Выбери другое время или первый город.':'В первом городе такого времени нет из-за перевода часов. Выбери другое.'];
 const t=matches[0];
 return [cities.map(c=>{
  const local=clockAt(t,cityZones[c]),minutes=Math.abs(local.offset);
  const suffix='UTC'+(local.offset<0?'-':'+')+Math.floor(minutes/60)+(minutes%60?':'+String(minutes%60).padStart(2,'0'):'');
  return local.timeLabel+' · '+c+'\n'+shortDate(local.date)+' · '+suffix
 }).join('\n\n'),'.meet '+shortDate(date)+' '+time+' '+cities.join(' | ')]
}
function meetLab(){
 const now=Date.now();
 const options=Object.keys(cityZones).sort((a,b)=>a.localeCompare(b,'ru')).filter(c=>{
  try{clockAt(now,cityZones[c]);return true}catch{return false}
 });
 if(options.length<2){toast('Здесь нет базы часовых поясов. Напиши боту .meet');return}
 const first=options.includes('Москва')?'Москва':options[0];
 const date=clockAt(now+86400000,cityZones[first]).date;
 sheet(sheetTitle('Время встречи')+
  '<p class="mut">Укажи время по первому городу. В остальных покажу местные часы и дату с учётом перехода на летнее время.</p>'+
  '<div class="date-fields"><label class="field">День<input type="date" id="meet-date" class="inp" min="1970-01-01" max="2100-12-31" value="'+date+'"></label>'+
  '<label class="field">Время<input id="meet-clock" class="inp" type="time" value="18:00"></label></div>'+
  '<div id="lab-list" class="cities"></div><button class="link-button" id="add-row">+ Добавить город</button>'+
  labOutput(relatedLab('focus','Спланировать работу')));
 const show=presenter();
 const compute=()=>{
  const cities=Array.from(document.querySelectorAll('.cities select'),e=>e.value);
  try{show(...meetingResult($('meet-date').value,$('meet-clock').value,cities))}
  catch{show('Не могу определить время. Попробуй другую дату.')}
 };
 adjustableList({
  max:8,placeholder:'город',initial:[first,'Лондон','Токио'].filter(c=>options.includes(c)),
  markup:(selected)=>{
   const used=new Set(Array.from(document.querySelectorAll('.cities select'),s=>s.value));
   const city=selected||options.find(c=>!used.has(c));
   return '<select data-title="Город">'+options.map(c=>'<option'+(c===city?' selected':'')+'>'+esc(c)+'</option>').join('')+'</select>'
  },compute
 });
 for(const key of ['meet-date','meet-clock'])$(key).oninput=compute
}
function focusLab(){
 sheet(sheetTitle('План работы')+
  '<p class="mut">Задай ритм занятий. Это расписание без уведомлений.</p>'+
  '<form id="laboratory"><div class="grid2"><label class="field">Начало<input class="inp" id="focus-time" type="time" value="10:00"></label>'+
  inputField('rounds','Раундов','4','numeric')+inputField('work','Работа, мин','25','numeric')+inputField('break','Перерыв, мин','5','numeric')+'</div></form>'+
  labOutput(relatedLab('meet','Сверить время в городах')));
 const show=presenter();
 const clock=n=>[Math.floor(n/60)%24,n%60].map(k=>String(k).padStart(2,'0')).join(':')+(n>=1440?' (+'+Math.floor(n/1440)+' дн.)':'');
 $('laboratory').oninput=()=>{
  const time=$('focus-time').value;
  const [rounds,work,rest]=['rounds','work','break'].map(k=>/^\d{1,3}$/.test($('lab-'+k).value)?Number($('lab-'+k).value):-1);
  if(!time||rounds<1||rounds>12||work<1||work>180||rest<0||rest>60)return show('Укажи время и от 1 до 12 раундов. Работа от 1 до 180 минут, перерыв от 0 до 60.');
  const [hh,mm]=time.split(':').map(Number);
  let t=hh*60+mm;
  const lines=[rounds*work+' мин работы'+(rounds>1&&rest?' · паузы по '+rest+' мин':'')];
  for(let i=0;i<rounds;i++){
   lines.push((i+1)+'. '+clock(t)+' – '+clock(t+work));t+=work+rest
  }
  show(lines.join('\n'),'.focus '+time+' '+rounds+'x'+work+' '+rest)
 };
 $('laboratory').onsubmit=e=>e.preventDefault();
 $('laboratory').oninput()
}
function percentLab(){
 sheet(sheetTitle('Скидка и наценка')+
  '<form id="laboratory"><div class="grid2">'+inputField('base','Цена','2190','decimal')+
  inputField('percent','Процент','15','decimal')+'</div></form>'+labOutput(relatedLab('split','Разделить счёт')));
 const show=presenter();
 $('laboratory').oninput=()=>{
  const cents=parseCents($('lab-base').value);
  const raw=$('lab-percent').value.trim().replace(',','.').replace(/%$/,'');
  if(cents===null||cents>999999999||!/^\d{1,3}(?:\.\d{1,2})?$/.test(raw)||+raw>100)return show('Цена до 9 999 999,99. Укажи процент от 0 до 100.');
  const bp=Math.round(Number(raw)*100);
  const delta=cents*bp,exact=cents*10000;
  const fmt=n=>(n/1000000).toLocaleString('ru',{minimumFractionDigits:2,maximumFractionDigits:6});
  show(Number(raw).toLocaleString('ru')+'% от '+centsLabel(cents)+' = '+fmt(delta)+'\nСо скидкой · '+fmt(exact-delta)+'\nС наценкой · '+fmt(exact+delta),'.pct '+Number(raw)+' '+cents/100)
 };
 $('laboratory').onsubmit=e=>e.preventDefault();
 $('laboratory').oninput()
}
function teamsLab(){
 sheet(sheetTitle('Разделить на команды')+
  '<form id="laboratory">'+inputField('count','Сколько команд','2','numeric')+
  '<label class="field">Игроки через запятую или с новой строки<textarea id="members" rows="3" maxlength="1600" autocomplete="off">Аня, Паша, Даша, Маша, Лёша, Стас</textarea></label>'+
  '<button class="btn w" type="submit">Перемешать</button></form>'+labOutput(relatedLab('pick','Выбрать один вариант')));
 const form=$('laboratory'),show=presenter();
 function refresh(shuffle){
  const count=Number($('lab-count').value);
  const names=$('members').value.split(/[|,\n]/).map(s=>s.trim().replace(/\s+/g,' ')).filter(Boolean);
  if(!/^\d{1,2}$/.test($('lab-count').value)||count<2||count>12||names.length<count||names.length>48)return show('От 2 до 12 команд, до 48 игроков. В каждой команде нужен хотя бы один игрок.');
  const warning=nameIssue(names);if(warning)return show(warning);
  const command='.teams '+count+' '+names.join(' | ');
  if(!shuffle)return show('Игроков · '+names.length+'\nНажми «Перемешать»',command,false);
  for(let i=names.length-1;i>0;i--){
   const j=Math.floor(Math.random()*(i+1));
   [names[i],names[j]]=[names[j],names[i]]
  }
  const groups=Array.from({length:count},()=>[]);
  names.forEach((v,i)=>groups[i%count].push(v));
  show(groups.map((team,i)=>(i+1)+'. '+team.join(', ')).join('\n'),command)
 }
 form.oninput=()=>refresh(false);
 form.onsubmit=e=>{e.preventDefault();refresh(true);hap()};
 refresh(false)
}
