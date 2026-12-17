import React, {useEffect, useState} from 'react';
import {createRoot} from 'react-dom/client';
import WebApp from '@twa-dev/sdk';
import './style.css';

const API = import.meta.env.VITE_API_URL ?? 'http://localhost:8000';
const dev = import.meta.env.VITE_DEV_AUTH === 'true';
const headers = () => {
  const h = {'Content-Type':'application/json'};
  if (WebApp.initData) h['X-Telegram-Init-Data'] = WebApp.initData;
  else if (dev) h['X-Dev-Telegram-Id'] = import.meta.env.VITE_DEV_TELEGRAM_ID || '100000001';
  return h;
};
async function request(path, options={}) {
  const res = await fetch(API+path, {...options, headers:{...headers(), ...(options.headers||{})}});
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (Array.isArray(body.detail)) detail = body.detail.map(d => (d.msg || '').replace(/^Value error, /, '')).join('; ');
      else if (body.detail) detail = body.detail;
    } catch {}
    throw new Error(detail);
  }
  return res.json();
}
const days=['Пн','Вт','Ср','Чт','Пт','Сб','Вс'];
const types=[['lecture','Лекция'],['seminar','Семинар'],['lab','Лабораторная'],['physical','Физкультура'],['exam','Экзамен'],['other','Другое']];
const parityLabels={both:'Обе недели',odd:'Нечётная',even:'Чётная'};
const campusOptions=['Б. Морская, 67','Ленсовета, 14','Гастелло, 15'];
const campusPatterns=[['Б. Морская, 67',/морск\w*\W{0,3}67/i],['Ленсовета, 14',/ленсовет\w*\W{0,3}14/i],['Гастелло, 15',/гастелл\w*\W{0,3}15/i]];
function canonicalCampus(text){
  const s=(text||'').replace(/\u00a0/g,' ');
  for(const [name,re] of campusPatterns){ if(re.test(s)) return name; }
  return '';
}
function cleanLessonLocation(room,campus){
  // Старые записи ГУАП: room = "52-35 (Б. Морская 67)", campus = "Кафедра 41".
  const r=(room||'').trim(), c=(campus||'').trim();
  const looksOld=/\([^)]*\)\s*$/.test(r)||/кафедр/i.test(c);
  if(!looksOld) return {room:r,campus:c};
  const fromRoom=canonicalCampus(r), campusCanonical=canonicalCampus(c);
  const m=r.match(/^(.*?)\s*\([^)]*\)\s*$/);
  const cleanRoom=(m?m[1]:r).trim();
  return {room:cleanRoom,campus:campusCanonical||fromRoom||''};
}
function App(){
 const [tab,setTab]=useState('plan'), [plan,setPlan]=useState(null), [lessons,setLessons]=useState([]), [rules,setRules]=useState([]), [me,setMe]=useState(null), [err,setErr]=useState(''), [day,setDay]=useState('today'), [parity,setParity]=useState('both'), [parseGroup,setParseGroup]=useState(''), [parsing,setParsing]=useState(false);
 const [weather,setWeather]=useState(null), [weatherLoading,setWeatherLoading]=useState(false);
 const [agentChats,setAgentChats]=useState([]), [facts,setFacts]=useState([]), [monitors,setMonitors]=useState([]), [agentQuestion,setAgentQuestion]=useState(''), [agentAnswer,setAgentAnswer]=useState(''), [monitorText,setMonitorText]=useState(''), [agentChat,setAgentChat]=useState(''), [agentDetail,setAgentDetail]=useState('normal');
 const [aiSettings,setAiSettings]=useState(null);
 const [bagTaken,setBagTaken]=useState([]);
 const [scheduleSuggestions,setScheduleSuggestions]=useState([]);
 const [editingLesson,setEditingLesson]=useState(null);
 const [lesson,setLesson]=useState({subject:'',lesson_type:'lecture',weekday:new Date().getDay()===0?6:new Date().getDay()-1,start_time:'09:00',end_time:'10:30',room:'',campus:'',teacher:'',week_parity:'both',notes:''});
 const [rule,setRule]=useState({match_type:'always',match_value:'',items:''}), [editingRule,setEditingRule]=useState(null);
 async function refresh(){
   try { setErr(''); const [p,l,r,m,par,s]=await Promise.all([request('/api/plan?day='+day),request('/api/lessons'),request('/api/bag-rules'),request('/api/me'),request('/api/week-parity'),request('/api/schedule-suggestions')]); setPlan(p);setLessons(l);setRules(r);setMe(m);setParity(par.parity||'both');setScheduleSuggestions(s);setBagTaken(await request('/api/bag/taken?day='+p.date)); }
   catch(e){setErr(e.message+' — проверьте запуск backend и авторизацию Mini App.');}
 }
 function applyTelegramTheme(){
   try {
     const scheme = WebApp.colorScheme || (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
     document.documentElement.dataset.theme = scheme;
     const p = WebApp.themeParams || {};
     const map = {bg_color:'--tg-theme-bg-color',secondary_bg_color:'--tg-theme-secondary-bg-color',text_color:'--tg-theme-text-color',hint_color:'--tg-theme-hint-color',button_color:'--tg-theme-button-color',button_text_color:'--tg-theme-button-text-color'};
     for(const [k,v] of Object.entries(map)){ if(p[k]) document.documentElement.style.setProperty(v, p[k]); else document.documentElement.style.removeProperty(v); }
     try { WebApp.setBackgroundColor && WebApp.setBackgroundColor(p.bg_color || (scheme==='dark' ? '#0f1115' : '#f4f6f9')); } catch {}
     try { WebApp.setHeaderColor && WebApp.setHeaderColor(p.secondary_bg_color || p.bg_color || (scheme==='dark' ? '#1b1e24' : '#f4f6f9')); } catch {}
   } catch {}
 }
 useEffect(()=>{try{WebApp.ready();WebApp.expand();applyTelegramTheme();WebApp.onEvent && WebApp.onEvent('themeChanged', applyTelegramTheme);}catch{} refresh(); return ()=>{try{WebApp.offEvent && WebApp.offEvent('themeChanged', applyTelegramTheme);}catch{}};},[day]);
 async function loadWeather(){setWeatherLoading(true);try{setErr('');setWeather(await request('/api/weather'));}catch(e){setErr(e.message)}finally{setWeatherLoading(false)}}
 useEffect(()=>{if(tab==='weather')loadWeather();},[tab]);
 async function loadAgent(){try{const [c,f,m,s]=await Promise.all([request('/api/agent/chats'),request('/api/agent/facts'),request('/api/agent/monitors'),request('/api/agent/ai-settings')]);setAgentChats(c);setFacts(f);setMonitors(m);setAiSettings(s)}catch(e){setErr(e.message)}}
 useEffect(()=>{if(tab==='agent')loadAgent();},[tab]);
 async function askAgent(e){e.preventDefault();try{setAgentAnswer('Ищу в переписке…');const r=await request('/api/agent/chat',{method:'POST',body:JSON.stringify({message:agentQuestion,chat_ids:agentChat?[+agentChat]:[],detail:agentDetail})});setAgentAnswer(r.answer+(r.model?'\n\nМодель: '+r.model:'')+(r.sources?.filter(s=>s.link).length?'\nИсточники:\n'+r.sources.filter(s=>s.link).slice(0,5).map(s=>s.link).join('\n'):''));loadAgent()}catch(e){setErr(e.message)}}
 async function addMonitor(e){e.preventDefault();try{await request('/api/agent/monitors',{method:'POST',body:JSON.stringify({query:monitorText,priority:'normal',cooldown_minutes:60})});setMonitorText('');loadAgent()}catch(e){setErr(e.message)}}
 async function addLesson(e){e.preventDefault();try{await request(editingLesson?'/api/lessons/'+editingLesson:'/api/lessons',{method:editingLesson?'PUT':'POST',body:JSON.stringify(lesson)});setLesson({...lesson,subject:''});setEditingLesson(null);refresh();}catch(e){setErr(e.message)}}
 async function addRule(e){e.preventDefault();try{await request(editingRule?'/api/bag-rules/'+editingRule:'/api/bag-rules',{method:editingRule?'PUT':'POST',body:JSON.stringify(rule)});setRule({match_type:'always',match_value:'',items:''});setEditingRule(null);refresh();}catch(e){setErr(e.message)}}
 async function parseSchedule(e){e&&e.preventDefault();setParsing(true);setErr('');try{const g=parseGroup.trim();console.log('[parseSchedule] started, group=',g);if(!g)throw new Error('Введите номер группы');const res=await request('/api/lessons/parse',{method:'POST',body:JSON.stringify({group_name:g})});console.log('[parseSchedule] response=',res);setErr('Расписание группы '+g+' спарсено: '+res.count+' занятий'+(res.count===0?' (занятия не найдены — проверьте номер группы)' :''));setParseGroup('');refresh();}catch(e){console.error('[parseSchedule] error=',e);setErr(e.message)}finally{setParsing(false)}}
 async function remove(path){try{await request(path,{method:'DELETE'});refresh()}catch(e){setErr(e.message)}}
 async function saveMe(e){
   e.preventDefault();
   try {
     const city=(me.home_address||'').split(',')[0];
     if(/[A-Za-z]/.test(city))throw new Error('Город (до первой запятой) укажите на русском языке, например: Санкт-Петербург, ул. Типанова, д. 5А');
     // Пустые числовые поля нельзя отправлять (иначе backend получит 0/NaN). Берём только заполненные.
     const NUM_FIELDS=['travel_minutes','prep_minutes','buffer_minutes','weather_buffer_minutes','min_window_minutes'];
     const payload={...me};
     for(const k of NUM_FIELDS){
       if(payload[k]===''||payload[k]===null||payload[k]===undefined){ delete payload[k]; }
       else if(typeof payload[k]==='string'){ payload[k]=Number(payload[k]); }
     }
     const result=await request('/api/me',{method:'PATCH',body:JSON.stringify(payload)});
     setErr(result.routes_error?`Настройки сохранены, но время до корпусов рассчитать не удалось: ${result.routes_error}. Проверьте адрес и сохраните ещё раз.`:result.routes_updated?'Настройки сохранены. Время до корпусов обновлено.':'Настройки сохранены');
     setMe(await request('/api/me'));
   }catch(e){setErr(e.message)}
 }
 return <main>
  <header><div className="logo">🎓 StudyPilot</div><div className="sub">Твой учебный день под контролем</div></header>
  <nav>{[['plan','План'],['schedule','Расписание'],['weather','Погода'],['bag','Рюкзак'],['agent','AI'],['settings','Настройки']].map(([id,label])=><button className={tab===id?'active':''} onClick={()=>setTab(id)} key={id}>{label}</button>)}</nav>
  {err&&<div className="alert">{err}</div>}
  {tab==='plan'&&<section><div className="row"><h2>План дня</h2><select value={day} onChange={e=>setDay(e.target.value)}><option value="today">Сегодня</option><option value="tomorrow">Завтра</option></select></div>
    {plan&&<><p className="muted">{plan.weekday} · {plan.date}</p><div className="hero"><span>🚪 Рекомендуемое время выхода</span><strong>{plan.departure_time||'—:—'}</strong><small>{plan.travel_text||plan.travel_fallback_text}</small></div>
    {plan.weather&&<p className="hint">{plan.weather.available?`Погода к выходу: ${plan.weather.label||'прогноз'}, осадки ${plan.weather.precip_prob}%. Погодный запас: ${plan.weather_adjustment_minutes} мин.`:plan.weather.message}</p>}
    <h3>Занятия</h3>{plan.lessons.length?plan.lessons.map(l=>{const loc=cleanLessonLocation(l.room,l.campus);return <article key={l.id}><b>{l.start}–{l.end}</b><span>{l.subject}</span><small>{l.type_label} {loc.room&&'· ауд. '+loc.room}{loc.campus?' · '+loc.campus:''}{l.teacher?' · '+l.teacher:''}</small></article>}):<p className="muted">Занятий нет. Добавьте расписание во вкладке «Расписание».</p>}
    <h3>🎒 Что взять</h3><div className="pilllist">{plan.bag.length?plan.bag.map(x=><label className="pill" key={x}><input type="checkbox" checked={bagTaken.includes(x)} onChange={async e=>{try{await request('/api/bag/taken',{method:'PUT',body:JSON.stringify({day:plan.date,item:x,taken:e.target.checked})});setBagTaken(await request('/api/bag/taken?day='+plan.date))}catch(err){setErr(err.message)}}}/> {x}{plan.auto_bag?.includes(x)?' (по погоде)':''}</label>):<span className="muted">Настройте правила рюкзака.</span>}</div>
    <h3>🪟 Свободные окна</h3>{plan.windows.length?plan.windows.map((w,i)=><article key={i}><b>{w.from}–{w.to}</b><span>Свободно около {w.available_minutes} мин. после переезда ({w.transfer_minutes} мин.)</span>{w.food?.length?<><small>{w.food_mode==='both'?`Окно ровно ${w.window_threshold||40} мин — времени не так уж и много, можно сходить покушать или в магазин за перекусом:`:w.food_mode==='shop'?'Окно короткое — сходите в магазин за перекусом:':`Окно больше ${w.window_threshold||40} минут — можно сходить покушать:`}</small><div className="pilllist">{w.food.map(p=><span className="pill" key={p.name} title={p.address}>{p.name} · {p.kind} · {p.walk_minutes} мин. пешком · {p.hours}</span>)}</div>{w.food_mode==='both'&&w.shops?.length?<><small>Магазины за перекусом:</small><div className="pilllist">{w.shops.map(p=><span className="pill" key={p.name} title={p.address}>{p.name} · {p.kind} · {p.walk_minutes} мин. пешком · {p.hours}</span>)}</div></>:null}</>:<small>Проверенных точек питания рядом нет.</small>}<small>{w.places?.length?'Другие места из OpenStreetMap: '+w.places.slice(0,3).map(p=>`${p.category}: ${p.name}`).join('; '):''} Переезд: {w.transfer_source==='Geoapify walk + 5 min reserve'?'пеший маршрут Geoapify + 5 мин. запаса':'приблизительная оценка'}.</small></article>):<p className="muted">Длинных окон не найдено.</p>}<p className="warning">ℹ️ {plan.disclaimer}</p></>}
  </section>}
  {tab==='schedule'&&<section><h2>Расписание</h2><p className="muted">Текущая неделя: {parityLabels[parity]||parity}</p><form onSubmit={addLesson} className="panel">
    {scheduleSuggestions.map(s=><article key={s.id}><b>Предложение из группы</b><span>Занятие: {lessons.find(l=>l.id===s.lesson_id)?.subject||s.lesson_id} ({lessons.find(l=>l.id===s.lesson_id)?.start||'?'}); аудитория: {s.proposed_room}{s.proposed_start_time?`; новое время: ${s.proposed_start_time}–${s.proposed_end_time}`:''}</span><small>Сообщение группы не является подтверждённым расписанием. Выберите нужную пару и проверьте источник перед применением.</small><button type="button" onClick={async()=>{try{await request('/api/schedule-suggestions/'+s.id+'/apply',{method:'POST'});refresh()}catch(e){setErr(e.message)}}}>Применить</button><button type="button" onClick={async()=>{try{await request('/api/schedule-suggestions/'+s.id+'/dismiss',{method:'POST'});refresh()}catch(e){setErr(e.message)}}}>Отклонить</button></article>)}
    <label>Предмет<input required value={lesson.subject} onChange={e=>setLesson({...lesson,subject:e.target.value})}/></label>
    <div className="two"><label>День<select value={lesson.weekday} onChange={e=>setLesson({...lesson,weekday:+e.target.value})}>{days.map((d,i)=><option value={i} key={d}>{d}</option>)}</select></label><label>Тип<select value={lesson.lesson_type} onChange={e=>setLesson({...lesson,lesson_type:e.target.value})}>{types.map(([v,t])=><option value={v} key={v}>{t}</option>)}</select></label></div>
    <div className="two"><label>Неделя<select value={lesson.week_parity} onChange={e=>setLesson({...lesson,week_parity:e.target.value})}>{Object.entries(parityLabels).map(([v,t])=><option value={v} key={v}>{t}</option>)}</select></label></div>
    <div className="two"><label>Начало<input type="time" value={lesson.start_time} onChange={e=>setLesson({...lesson,start_time:e.target.value})}/></label><label>Конец<input type="time" value={lesson.end_time} onChange={e=>setLesson({...lesson,end_time:e.target.value})}/></label></div>
    <div className="two"><label>Аудитория<input value={lesson.room} onChange={e=>setLesson({...lesson,room:e.target.value})}/></label><label>Корпус<select value={lesson.campus||''} onChange={e=>setLesson({...lesson,campus:e.target.value})}><option value="">Не указан</option>{campusOptions.map(c=><option value={c} key={c}>{c}</option>)}{lesson.campus&&!campusOptions.includes(lesson.campus)&&<option value={lesson.campus}>{lesson.campus} (из расписания)</option>}</select></label></div>
    <label>Преподаватель<input value={lesson.teacher||''} onChange={e=>setLesson({...lesson,teacher:e.target.value})} placeholder="Например, Турнецкая Е.Л."/></label>
    <button className="primary">{editingLesson?'Сохранить занятие':'Добавить занятие'}</button>{editingLesson&&<button type="button" className="cancel" onClick={()=>setEditingLesson(null)}>Отмена</button>}</form>
    <div className="panel"><h3 style={{margin:'0 0 8px 0'}}>Спарсить расписание ГУАП по группе</h3><p className="muted">Введите номер группы. Импорт обновит занятия с сайта. Ручные изменения сохранятся.</p><div className="two"><label>Номер группы<input value={parseGroup} onChange={e=>setParseGroup(e.target.value)} placeholder="Например, 4414"/></label><button className="primary" onClick={parseSchedule} disabled={parsing}>{parsing?'Идёт парсинг...':'Спарсить расписание'}</button></div></div>
    {lessons.map(l=>{const loc=cleanLessonLocation(l.room,l.campus);return <article key={l.id}><b>{days[l.weekday]} {l.start}–{l.end}</b><span>{l.subject}</span><small>{types.find(t=>t[0]===l.type)?.[1]||l.type} · {loc.room||'аудитория не указана'}{loc.campus?' · '+loc.campus:''}{l.teacher?' · '+l.teacher:''} · {parityLabels[l.week_parity]||l.week_parity}</small><button type="button" className="edit" onClick={()=>{setEditingLesson(l.id);setLesson({subject:l.subject,lesson_type:l.type,weekday:l.weekday,start_time:l.start,end_time:l.end,room:loc.room,campus:loc.campus,teacher:l.teacher||'',week_parity:l.week_parity,notes:l.notes||''});window.scrollTo(0,0)}}>Изменить</button><button className="delete" onClick={()=>remove('/api/lessons/'+l.id)}>Удалить</button></article>})}
  </section>}
  {tab==='weather'&&<section><div className="row"><h2>Погода</h2><button className="primary" onClick={loadWeather} disabled={weatherLoading}>{weatherLoading?'Загрузка...':'Обновить'}</button></div>
    {weather&&!weather.available&&<div className="hint">{weather.message} <br/>Город задаётся во вкладке «Настройки».</div>}
    {weather&&weather.available&&<><p className="muted">{weather.place}{weather.region?', '+weather.region:''}</p>
    <div className="hero"><span>{weather.current.icon} {weather.current.label}</span><strong>{Math.round(weather.current.temperature)}°C</strong><small>Ощущается как {Math.round(weather.current.feels_like)}°C · ветер {weather.current.wind} м/с · влажность {weather.current.humidity}%{weather.current.precipitation>0?' · осадки '+weather.current.precipitation+' мм':''}</small></div>
    <h3>🎒 Что надеть и взять</h3><div className="pilllist">{weather.advice.map(a=><span className="pill" key={a}>{a}</span>)}</div>
    <h3>Ближайшие сутки</h3>{weather.hours.slice(0,8).map(h=><article key={h.at}><b>{h.time}</b><span>{h.icon} {Math.round(h.temperature)}°C · {h.label}</span><small>Вероятность осадков: {h.precip_prob}%</small></article>)}
    <h3>На 3 дня</h3>{weather.days.map(d=><article key={d.date}><b>{d.weekday}, {d.date.slice(8,10)}.{d.date.slice(5,7)}</b><span>{d.icon} {Math.round(d.t_min)}…{Math.round(d.t_max)}°C · {d.label}</span><small>Вероятность осадков: {d.precip_prob}%</small></article>)}
    <p className="warning">Данные: Open-Meteo.</p></>}
    {!weather&&weatherLoading&&<p className="muted">Загружаем погоду…</p>}
  </section>}
  {tab==='bag'&&<section><h2>Правила рюкзака</h2><p className="muted">Вещи разделяйте запятыми. Примеры: зарядка, пропуск, наушники.</p><form onSubmit={addRule} className="panel">
    <label>Когда применять<select value={rule.match_type} onChange={e=>setRule({...rule,match_type:e.target.value})}><option value="always">Всегда</option><option value="type">По типу занятия</option><option value="keyword">По слову в названии</option></select></label>
    {rule.match_type!=='always'&&<label>{rule.match_type==='type'?'Тип занятия':'Ключевое слово'}{rule.match_type==='type'?<select value={rule.match_value} onChange={e=>setRule({...rule,match_value:e.target.value})}>{types.map(([v,t])=><option value={v} key={v}>{t}</option>)}</select>:<input value={rule.match_value} onChange={e=>setRule({...rule,match_value:e.target.value})} required/>}</label>}
    <label>Список вещей<input required value={rule.items} onChange={e=>setRule({...rule,items:e.target.value})} placeholder="зарядка, пропуск, наушники"/></label><label><input type="checkbox" checked={rule.enabled!==false} onChange={e=>setRule({...rule,enabled:e.target.checked})}/> Включено</label><button className="primary">{editingRule?'Сохранить правило':'Добавить правило'}</button>{editingRule&&<button type="button" onClick={()=>setEditingRule(null)}>Отмена</button>}</form>
    {rules.map(r=><article key={r.id}><b>{r.match_type==='always'?'Всегда':r.match_type==='type'?'Тип: '+(types.find(t=>t[0]===r.match_value)?.[1]||r.match_value):'Слово: '+r.match_value}</b><span>{r.items}</span><button type="button" onClick={()=>{setEditingRule(r.id);setRule({match_type:r.match_type,match_value:r.match_value,items:r.items,enabled:r.enabled});window.scrollTo(0,0)}}>Изменить</button><label><input type="checkbox" checked={r.enabled} onChange={async e=>{try{await request('/api/bag-rules/'+r.id,{method:'PUT',body:JSON.stringify({...r,enabled:e.target.checked})});refresh()}catch(err){setErr(err.message)}}}/> Включено</label><button className="delete" onClick={()=>remove('/api/bag-rules/'+r.id)}>Удалить</button></article>)}
    <div className="hint">По умолчанию физкультура добавляет форму и обувь, лабораторная — методичку и тетрадь, экзамен — студенческий билет и ручки.</div>
  </section>}
  {tab==='agent'&&<section><h2>AI-агент</h2>{aiSettings&&<div className="panel"><b>Настройки AI</b><label>Режим<select value={aiSettings.mode} onChange={async e=>{await request('/api/agent/ai-settings',{method:'PATCH',body:JSON.stringify({mode:e.target.value})});loadAgent()}}><option value="economy">Экономичный</option><option value="auto">Автоматический</option><option value="quality">Качественный</option></select></label><label><input type="checkbox" checked={aiSettings.ai_enabled} onChange={async e=>{await request('/api/agent/ai-settings',{method:'PATCH',body:JSON.stringify({ai_enabled:e.target.checked})});loadAgent()}}/> AI включён для меня</label><small>Провайдер: {aiSettings.provider} · основная: {aiSettings.primary_model} · фоновая: {aiSettings.background_model}</small><small>Статус: {aiSettings.configured?(aiSettings.provider_error?'приостановлен: '+aiSettings.provider_error:'подключён'):'ключ не настроен'} · очередь: {aiSettings.pending_messages}</small><small>За месяц: {aiSettings.usage.input_tokens+aiSettings.usage.output_tokens} токенов · примерно {aiSettings.usage.estimated_cost_rub} ₽</small></div>}<form className="panel" onSubmit={askAgent}><label>Чаты<select value={agentChat} onChange={e=>setAgentChat(e.target.value)}><option value="">Все доступные чаты</option>{agentChats.map(c=><option value={c.id} key={c.id}>{c.title}</option>)}</select></label><label>Подробность<select value={agentDetail} onChange={e=>setAgentDetail(e.target.value)}><option value="brief">Кратко</option><option value="normal">Обычно</option><option value="detailed">Подробно</option></select></label><label>Вопрос по переписке<textarea value={agentQuestion} onChange={e=>setAgentQuestion(e.target.value)} placeholder="Что решили по поводу экзамена?" required/></label><button className="primary">Спросить</button>{agentAnswer&&<pre className="agent-answer">{agentAnswer}</pre>}</form>
    <h3>Подключённые группы</h3>{agentChats.length?agentChats.map(c=><article key={c.id}><b>{c.title}</b><span>{c.analysis_enabled?'Анализ включён':'Анализ выключен'} · {c.role}</span>{['administrator','creator'].includes(c.role)&&<label><input type="checkbox" checked={c.external_ai_enabled} onChange={async e=>{await request('/api/agent/chats/'+c.id,{method:'PATCH',body:JSON.stringify({external_ai_enabled:e.target.checked})});loadAgent()}}/> Передавать сообщения внешнему AI</label>}<label>Сводки<select value={c.digest_mode} onChange={async e=>{await request('/api/agent/chats/'+c.id,{method:'PATCH',body:JSON.stringify({digest_mode:e.target.value})});loadAgent()}}><option value="off">Выключены</option><option value="daily">Ежедневно</option><option value="weekly">Еженедельно</option></select></label><label>Индивидуальные правила анализа<textarea defaultValue={c.custom_rules} placeholder="Например: особенно отмечай изменения экзаменов" onBlur={async e=>{await request('/api/agent/chats/'+c.id,{method:'PATCH',body:JSON.stringify({custom_rules:e.target.value})})}}/></label><button className="delete" onClick={async()=>{await request('/api/agent/chats/'+c.id,{method:'PATCH',body:JSON.stringify({enabled:false})});loadAgent()}}>Отключить для меня</button>{['administrator','creator'].includes(c.role)&&<button className="delete" onClick={async()=>{if(confirm('Удалить всю сохранённую историю этой группы?')){await request('/api/agent/chats/'+c.id+'/data',{method:'DELETE'});loadAgent()}}}>Удалить историю</button>}</article>):<p className="muted">Добавьте бота в группу, выполните /ai_on и затем /ai_join.</p>}
    <h3>Задачи и решения</h3>{facts.slice(0,20).map(f=><article key={f.id}><b>{f.kind} · {Math.round(f.confidence*100)}%</b><span>{f.statement}</span><small>{f.status}{f.assignee?' · '+f.assignee:''}</small>{f.kind==='task'&&<label><input type="checkbox" checked={!!f.done_for_me} onChange={async e=>{try{await request('/api/agent/tasks/'+f.id+'/status',{method:'PUT',body:JSON.stringify({done:e.target.checked})});loadAgent()}catch(err){setErr(err.message)}}}/> Выполнено для меня</label>}</article>)}{!facts.length&&<p className="muted">Значимые факты ещё не обнаружены.</p>}
    <h3>Мониторинг</h3><form className="panel" onSubmit={addMonitor}><label>О чём сообщить<input value={monitorText} onChange={e=>setMonitorText(e.target.value)} placeholder="перенос экзамена" required/></label><button className="primary">Добавить правило</button></form>{monitors.map(m=><article key={m.id}><span>{m.query}</span><small>Пауза между уведомлениями: {m.cooldown_minutes} мин.</small><button className="delete" onClick={async()=>{await remove('/api/agent/monitors/'+m.id);loadAgent()}}>Отключить</button></article>)}
  </section>}
  {tab==='settings'&&<section><h2>Личный кабинет</h2>{me&&<form onSubmit={saveMe} className="panel">
    <label>Имя<input value={me.name} onChange={e=>setMe({...me,name:e.target.value})}/></label><label>Домашний адрес<input value={me.home_address} onChange={e=>setMe({...me,home_address:e.target.value})} placeholder="Санкт-Петербург, ул. Типанова, д. 5А"/><small>Введите полный адрес через запятую: город, улица, дом. Город указывайте первым, до первой запятой: по нему определяется погода.</small></label>
    <label>Предпочитаемый вид транспорта<select value={me.travel_mode||'public_transport'} onChange={e=>setMe({...me,travel_mode:e.target.value})}><option value="public_transport">Общественный транспорт</option><option value="personal">Личный транспорт</option><option value="walking">Пешком</option></select></label>
    <div className="two"><label>Время первого уведомления<input type="time" required value={me.first_notification_time||'07:00'} onChange={e=>setMe({...me,first_notification_time:e.target.value})}/></label><label>Вечернее напоминание<input type="time" required value={me.evening_reminder_time||'20:00'} onChange={e=>setMe({...me,evening_reminder_time:e.target.value})}/></label><label>Сборы, мин. (напомню собираться за столько минут до выхода)<input type="number" min="0" max="180" value={me.prep_minutes??''} onChange={e=>setMe({...me,prep_minutes:e.target.value})}/></label></div>
    <label>Запас времени, мин.<input type="number" min="0" max="120" value={me.buffer_minutes??''} onChange={e=>setMe({...me,buffer_minutes:e.target.value})}/></label><label>Ручное время в пути, мин. (резерв, когда Geoapify недоступен)<input type="number" min="0" max="300" value={me.travel_minutes??''} onChange={e=>setMe({...me,travel_minutes:e.target.value})}/></label><label>Дополнительный запас при дожде, мин.<input type="number" min="0" max="60" value={me.weather_buffer_minutes??''} onChange={e=>setMe({...me,weather_buffer_minutes:e.target.value})}/></label><label>Минимальное свободное окно, мин.<input type="number" min="10" max="240" value={me.min_window_minutes??''} onChange={e=>setMe({...me,min_window_minutes:e.target.value})}/></label><button className="primary">Сохранить настройки</button></form>}
    <div className="hint">Погода загружается из Open-Meteo по адресу. Предполагаемое время до корпусов пересчитывается при изменении адреса или транспорта. В «Время первого уведомления» бот каждый день присылает расписание, рюкзак и окна (в дни без занятий — молчит).</div>
    <button type="button" className="delete" onClick={async()=>{const confirm=window.prompt('Удалить аккаунт, адрес, расписание, маршруты и свои сообщения в группах? Введите DELETE MY DATA');if(confirm!=='DELETE MY DATA')return;try{await request('/api/me/data',{method:'DELETE',body:JSON.stringify({confirm})});window.location.reload()}catch(e){setErr(e.message)}}}>Удалить мои данные</button>
  </section>}
  <footer>StudyPilot · MVP курсового проекта · Маршруты: <a href="https://www.geoapify.com/" target="_blank" rel="noreferrer">Geoapify</a> / <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a></footer>
 </main>
}
createRoot(document.getElementById('root')).render(<App/>);
