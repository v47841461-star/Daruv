/* Included only by tools/preview.py, never by the live app or the portable build. */
const sampleTime=Math.floor(Date.now()/1000);
const samples=[
 ['Вика',['Где встречаемся?', 'У входа в кафе. Я уже тут!', 'Ужин на четверых. Сколько каждому с чаевыми?', '.split 1500 4 10', 'По 412,50 с человека. Всего 1 650,00.', 'Идеально, спасибо!']],
 ['Лёша',['Нас шестеро. Кто с кем играет?', '.teams 2 Лиза, Аня, Лёша, Юра, Вика, Антон','1. Лиза, Юра, Вика\n2. Антон, Аня, Лёша', 'За первой командой поле!']],
 ['Юля',['Давай завтра созвонимся?', 'Удобно в 15 по Москве?', 'У меня в Токио будет 21:00. Подходит!']],
 ['Марк',['Попробуй прочитать', 'Ghbdtn!', '.layout Ghbdtn!', 'Привет!']],
 ['Соня',['Есть загадка для тебя', 'Без окон, без дверей, полна горница людей.', 'Огурец?','Да, угадала!']]
].map(([name,lines],index)=>{
 const messages=lines.map((t,i)=>({id:i+1,k:'text',t,o:i%2===1,ts:sampleTime-120-index*1400-(lines.length-i)*120,
  d:index===3&&i===1,e:index===0&&i===2}));
 return {id:100+index,name,messages,last:messages.at(-1),del:index===3?1:0}
});
const sampleAccount={id:1,name:'Демо-профиль',username:'daruv_demo',bot:'daruv_bot',admin:false,inline:false,
 plus:{state:'active',until:sampleTime+7*86400,days:7,trial:true},trial_eligible:false,balance:0,
 chats:samples.length,connected:true,prices:{'7d':20,'30d':50,unlimited:200},referrals:0,
 preferences:{sound:false,history:true,style:'default',outgoing_style:'natural'},
 auto:{afk:false,afk_text:'',mode:{delayed:false,delay_minutes:5,text:''}},music:null};
// These local scenarios never go into the Telegram build or a user profile.
function demoProfiles(){
 const choices=[
  ['start','Первый запуск','До подключения, без доступа к переписке'],
  ['trial','Пробная неделя','Чаты с вымышленными сообщениями и Plus'],
  ['return','Вернулся через 3 дня','30 дней Plus за 40 ★ вместо 50 ★']
 ];
 sheet(sheetTitle('Сценарии демо')+'<p class="mut">Здесь только вымышленные профили. Данные не отправляются, оплата отключена.</p>'+
  choices.map(([mode,title,note])=>'<button class="preview-option" data-preview="'+mode+'"><b>'+title+'</b><small>'+note+'</small>'+icon('next')+'</button>').join(''));
 for(const button of $('ov').querySelectorAll('[data-preview]')){
  button.onclick=async()=>{
   const scenario=button.dataset.preview,trial=scenario==='trial',deal=scenario==='return';
   clearPersonalView();discardHistory();
   Object.assign(sampleAccount,{
    id:trial?1:deal?3:2,trial_eligible:scenario==='start',connected:trial,chats:trial?samples.length:0,
    plus:trial?{state:'active',until:sampleTime+7*86400,days:7,trial:true}:{state:'none',trial:false},
    prices:{'7d':20,'30d':deal?40:50,unlimited:200},
    return_offer:deal?{base:50,price:40,issued:sampleTime,expires:sampleTime+2*86400}:null,
    return_reminder:deal?null:'off',
    auto:{afk:false,afk_text:'',mode:{delayed:false,delay_minutes:5,text:''}},
    preferences:{sound:false,history:true,style:'default',outgoing_style:'natural'}
   });
   await loadMe();
   if(deal)showPlans();
   if(scenario==='start')chatTrial()
  }
 }
}
$('choose-profile').addEventListener('click',demoProfiles);
async function api(path){
 const u=new URL(path,'https://example.invalid'),id=Number(u.searchParams.get('id'));
 const peer=samples.find(p=>p.id===id);
 switch(u.pathname){
  case '/api/me':return JSON.parse(JSON.stringify(sampleAccount));
  case '/api/chats':return {chats:samples};
  case '/api/auto':return sampleAccount.auto;
  case '/api/peer':return {name:peer.name,bio:'Вымышленный собеседник для демонстрации интерфейса.'};
  case '/api/chat':return {messages:peer.messages}
 }
 throw 404
}
async function post(path,body){
 if(path==='/api/auto'){
  sampleAccount.auto.mode={...body};return sampleAccount.auto
 }
 if(path==='/api/preferences'){
  sampleAccount.preferences[body.key]=body.value;return {...sampleAccount.preferences}
 }
 if(path==='/api/shop/open')return {ok:true};
 throw {status:403}
}
function offlineTip(){toast('Это демо. Для настоящего действия открой @daruv_bot в Telegram.')}
document.addEventListener('click',e=>{
 const hit=e.target.closest('a, [data-buy], [data-openbot], [data-feedback], [data-invite], #home-mark');
 if(!hit)return;
 e.preventDefault();e.stopImmediatePropagation();
 if(hit.id==='promo')return chatTrial();
 if(hit.matches('[data-invite]'))return sheet(sheetTitle('День Plus за друга')+
  '<p class="mut">В Telegram здесь появится личная ссылка. Друг запускает Daruv, проходит проверку и подключает чат. Ты получаешь сутки Plus.</p>'+
  '<button class="btn w" data-close>Понятно</button>');
 offlineTip()
},true);
