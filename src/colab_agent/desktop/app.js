'use strict';
const $=id=>document.getElementById(id);
const paths={
 coins:'M3 6a9 3.5 0 1 0 18 0 9 3.5 0 1 0-18 0 M3 6v12c0 4.7 18 4.7 18 0V6M3 12c0 4.7 18 4.7 18 0',
 refresh:'M20 10a8 8 0 1 0-1.6 7M20 4v6h-6',
 logo:'M12 2 2 7.5 12 13 22 7.5Z M2 12l10 5.5L22 12 M2 16.5 12 22l10-5.5',
 panel:'M4 3.5h16q2 0 2 2v13q0 2-2 2H4q-2 0-2-2v-13q0-2 2-2 M9 4v16',
 new:'M13 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-7 M10 14l1-4L19 2l3 3-8 8Z',
 search:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0M15 15l6 6',
 folder:'M2.5 7V5a1 1 0 0 1 1-1H9l2 3h9a1.5 1.5 0 0 1 1.5 1.5v10A1.5 1.5 0 0 1 20 20H4a1.5 1.5 0 0 1-1.5-1.5Z',
 down:'m6 9 6 6 6-6', up:'M12 20V4m-7 7 7-7 7 7', arrow:'M4 12h16m-7-7 7 7-7 7',
 power:'M12 2v9M6 5a9 9 0 1 0 12 0', sliders:'M3 7h5m5 0h8M3 17h9m5 0h4M8 7a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0M12 17a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0',
 more:'M5 11h1v2H5zm6.5 0h1v2h-1zm6.5 0h1v2h-1z',
 stack:'M3 6h18M3 12h14M3 18h10',download:'M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4',
 cube:'M12 2 3 7v10l9 5 9-5V7L12 2 M3 7l9 5 9-5m-9 5v10',
 shield:'M12 2 3 6c0 9 3 12 9 16 6-4 9-7 9-16ZM8 12l3 3 5-6',
 cloud:'M6 19a5 5 0 1 1 .2-10A7 7 0 0 1 20 11a4 4 0 0 1-1 8Z',
 computer:'M3 4h18v13H3ZM12 17v4m-5 0h10',
 x:'M6 6l12 12M18 6 6 18'
};
function icon(name){
 const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg'),p=document.createElementNS(ns,'path');
 for(const [k,v] of Object.entries({viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':name==='logo'?2:1.65,'stroke-linejoin':'round','stroke-linecap':'round','aria-hidden':true})) svg.setAttribute(k,v);
 p.setAttribute('d',paths[name]);svg.append(p);return svg;
}
document.querySelectorAll('[data-icon]').forEach(e=>e.prepend(icon(e.dataset.icon)));
function el(tag,text,cls){
 const e=document.createElement(tag);if(text)e.textContent=text;if(cls)e.className=cls;return e;
}
let state=null,source='local',busy='init',api,started=Date.now(),percent=null,latest=null,card=null;
let noticeTimer,finishTimer,closeAfter=false,searchTimer,setupOpener;
let lastBalance=null,gpuEligibility=null;
const gpuBaseLabels=new Map([...$('gpu').options].map(o=>[o.value,o.textContent]));
function canonicalGpu(label){
 const u=String(label||'').trim().toUpperCase();
 for(const code of ['H100','A100','L4','T4','G4']){
   if(new RegExp('(^|[^A-Z0-9])'+code+'($|[^A-Z0-9])').test(u))return code;
 }
 return u.includes('CPU')||u==='NONE'?'CPU':u;
}
function formatAge(ageS){
 if(ageS<60)return 'just now';
 if(ageS<3600)return Math.floor(ageS/60)+'m ago';
 return Math.floor(ageS/3600)+'h ago';
}
function estimateSizeGb(model){
 const known=sizes.get(model);
 if(known!==undefined)return known;
 const lower=String(model||'').trim().toLowerCase();
 const match=lower.match(/(?:^|[:/._-])(\d+(?:\.\d+)?)b(?=$|[:/._-])/);
 if(!match)return undefined;
 const params=Number(match[1]);
 return /bf16|fp16|f16/.test(lower)?params*2.1:params*0.62;
}
function autoOrderForUi(){
 const custom=state?.fallbackGpus?.length?state.fallbackGpus:null;
 const size=estimateSizeGb(selectedModel());
 const base=custom?[...custom]:(size>=35?['H100','A100','G4','L4','T4']:size>=18?['A100','L4','G4','H100','T4']:['L4','T4','A100','G4','H100']);
 const eligibleList=gpuEligibility?.eligible;
 let list=base;
 if(Array.isArray(eligibleList)){
   const allowed=new Set(eligibleList.map(canonicalGpu));
   const filtered=base.filter(g=>allowed.has(g)||(g==='CPU'&&custom?.includes('CPU')));
   list=filtered.length?filtered:(eligibleList.length?[...new Set(eligibleList.map(canonicalGpu))]:['CPU']);
 }
 const unavailable=state?.unavailable||{};
 const fresh=list.filter(g=>!unavailable[g]);
 const demoted=list.filter(g=>unavailable[g]).sort((a,b)=>unavailable[b].age_s-unavailable[a].age_s);
 return [...fresh,...demoted];
}
function renderGpuStatus(){
 const select=$('gpu'),status=$('gpuStatus');
 const eligible=new Set((gpuEligibility?.eligible||[]).map(canonicalGpu));
 const ineligible=new Set((gpuEligibility?.ineligible||[]).map(canonicalGpu));
 const sessions=Array.isArray(gpuEligibility?.sessions)?gpuEligibility.sessions:[];
 const activeGpus=new Set(sessions.map(s=>canonicalGpu(s.gpu)));
 const unavailable=state?.unavailable||{};
 for(const option of select.options){
   const base=gpuBaseLabels.get(option.value)||option.value;
   if(option.value==='AUTO'||option.value==='CPU'){option.textContent=base;continue}
   const notes=[];
   if(activeGpus.has(option.value))notes.push('active on Colab');
   if(unavailable[option.value])notes.push('unavailable '+formatAge(unavailable[option.value].age_s));
   if(ineligible.has(option.value))notes.push('not eligible on this account');
   else if(eligible.has(option.value)&&!unavailable[option.value])notes.push('eligible');
   option.textContent=notes.length?base+' · '+notes.join(' · '):base;
 }
 const parts=[];
 const selected=select.value;
 const isIneligible=ineligible.has(selected);
 const recentFailure=unavailable[selected];
 if(selected==='AUTO'){
   parts.push('Auto fallback order: '+autoOrderForUi().join(' → '));
 }else if(isIneligible){
   parts.push(selected+' is not eligible on your current Google Colab account.');
 }else if(recentFailure){
   parts.push(selected+' returned HTTP '+recentFailure.status+' ('+formatAge(recentFailure.age_s)+'). Try Auto or another GPU.');
 }
 if(sessions.length){
   const list=sessions.map(s=>s.gpu).join(', ');
   parts.push('Active on Colab: '+sessions.length+(sessions.length===1?' session':' sessions')+' ('+list+')');
 }
 if(gpuEligibility?.eligible?.length)parts.push('Eligible: '+gpuEligibility.eligible.join(', '));
 if(gpuEligibility?.ineligible?.length)parts.push('Not eligible: '+gpuEligibility.ineligible.join(', '));
 if(gpuEligibility&&!isIneligible&&!recentFailure&&selected!=='AUTO')parts.push('Live capacity is confirmed when allocating.');
 status.textContent=parts.join(' · ');
 status.classList.toggle('warning',isIneligible||Boolean(recentFailure));
 status.hidden=!parts.length;
}
function showBalance(units){
 const button=$('balance');
 button.disabled=false;
 $('refreshGpus').disabled=!!busy;
 button.classList.toggle('stale',units===null);
 if(units!==null){
   const number=units.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
   lastBalance={text:number+' units',time:new Date().toLocaleTimeString('en-US')};
 }
 $('units').textContent=units===null?(lastBalance?'≈ '+lastBalance.text:'Balance unavailable'):lastBalance.text;
 const when=lastBalance?'Last updated at '+lastBalance.time+'. ':'';
 button.title=(units===null?'Could not refresh. Check your Google sign-in. ':'Colab balance. ')+when+'Click to refresh.';
 button.setAttribute('aria-label',$('units').textContent+'. '+button.title);
}
function refreshBalance(){
 if(api&&state&&!$('balance').disabled){
   $('balance').disabled=true;
   $('refreshGpus').disabled=true;
   api.send('balance',{}).catch(()=>showBalance(null));
 }
}
$('balance').onclick=$('refreshGpus').onclick=refreshBalance;
setInterval(refreshBalance,120000);
function notify(text,error=false){
 clearTimeout(noticeTimer);
 $('notice').firstElementChild.textContent=text;
 $('notice').classList.toggle('error',error);
 $('notice').hidden=false;
 if(!error)noticeTimer=setTimeout(()=>$('notice').hidden=true,5000);
}
$('notice').lastElementChild.onclick=()=>$('notice').hidden=true;
function controls(){
 const wait=!!busy;
 for(const id of ['local','google','gpu','refreshGpus','catalog','hub','address','start','back','mode','settings','model','runtime','workspace','new','stop','extra','send','query']){
   $(id).disabled=wait;
 }
 if($('balance').disabled)$('refreshGpus').disabled=true;
 $('history').inert=wait;
 $('send').disabled=wait||!$('prompt').value.trim();
 $('cancel').hidden=!['chat','compact','configure'].includes(busy);
 $('extra').disabled=wait||!state?.sid;
 $('compact').disabled=!state?.ready;
}
function progress(label,n=null){
 clearTimeout(finishTimer);$('loading').hidden=false;$('step').textContent=label;percent=n;
 if(n===null)$('progress').removeAttribute('value');else $('progress').value=n;
 timer();
}
function timer(){
 const s=Math.floor((Date.now()-started)/1000);
 $('timer').textContent=(percent===null?'':percent+' % · ')+Math.floor(s/60)+':'+String(s%60).padStart(2,'0');
}
setInterval(timer,1000);
function request(action,data={},label='Updating…'){
 if(busy||!api)return;
 clearTimeout(searchTimer);
 busy=action; started=Date.now();$('notice').hidden=true;setOptionsMenu(false);
 progress(label); controls();
 api.send(action,data).catch(e=>{busy='';controls();$('loading').hidden=true;notify(String(e),true)});
}
// Size is the approximate download in GB, not the memory needed for inference.
const groups=[
 ['Qwen 4',[
   ['qwen4:35b-a3b','Qwen 4 · 35B-A3B',37],
   ['qwen4:35b-a3b-q4_K_M','Qwen 4 · 35B-A3B Q4_K_M',37],
   ['qwen4:35b-a3b-gguf-bf16','Qwen 4 · 35B-A3B BF16',114]
 ]],
 ['Qwen · coding and chat',[
   ['qwen3.5:4b','Qwen 3.5 · 4B',4],
   ['qwen3.5:9b','Qwen 3.5 · 9B',7.6],
   ['qwen3.6:27b','Qwen 3.6 · 27B',19],
   ['qwen3.6:27b-coding','Qwen 3.6 · 27B Coding',19],
   ['qwen3.6:35b','Qwen 3.6 · 35B',23],
   ['qwen3:8b'],['qwen2.5-coder:3b'],['qwen2.5-coder:7b'],['qwen2.5-coder:14b']
 ]],
 ['DeepSeek · reasoning and coding',[
   ['deepseek-r1:8b','DeepSeek R1 · 8B',5.2],
   ['deepseek-r1:14b','DeepSeek R1 · 14B',9],
   ['deepseek-r1:32b','DeepSeek R1 · 32B',20],
   ['deepseek-r1:70b','DeepSeek R1 · 70B',43],
   ['deepseek-coder-v2:16b','DeepSeek Coder V2 · 16B',8.9]
 ]],
 ['DeepSeek · Ollama Cloud only',[
   ['deepseek-v4.1-flash:1214-cloud','DeepSeek V4.1 Flash 1214 · Cloud'],
   ['deepseek-v4-pro:cloud','DeepSeek V4 Pro · Cloud']
 ]],
 ['Other models',[
   ['gemma3:4b'],['llama3.2:3b'],
   ['hf.co/katya228/Apertus-v1.5-70B-text-GGUF:apertus-70b-Q4_K_M.gguf','Apertus 1.5 · 70B GGUF (experimental)',43]
 ]]
];
const sizes=new Map(groups.flatMap(([,items])=>items.map(([name,,size])=>[name,size])));
const cloudModel=name=>/(:|-)cloud$/i.test(name);
const selectedModel=()=>$('catalog').value||$('address').value.trim();
function fillCatalog(){
 const catalog=$('catalog');
 catalog.replaceChildren();
 const extra=[...new Set([state.model,...state.local])].filter(name=>!sizes.has(name));
 for(const [label,items] of [['Other available models',extra.map(name=>[name])],...groups]){
   if(!items.length)continue;
   const section=el('optgroup');section.label=label;
   for(const [name,title,size] of items){
     const suffix=state.local.includes(name)&&!cloudModel(name)?' · installed on this computer':'';
     const gb=size?' · ≈ '+size.toLocaleString('en-US')+' GB':'';
     const option=new Option((title||name)+gb+suffix,name);
     option.title=name;
     section.append(option);
   }
   catalog.append(section);
 }
 catalog.add(new Option('Other model · Hugging Face URL or Ollama name',''));
 catalog.value=state.model;
}
function modelHint(){
 const name=selectedModel(),size=sizes.get(name),gpu=$('gpu').value;
 const warning=cloudModel(name)||size>=37;
 let text='';
 if(cloudModel(name)){
   text=source==='google'?'Select “This computer” to use Ollama Cloud. This model runs on Ollama servers.':'Sign in to Ollama to use this model. Requests run on Ollama servers.';
 }else if(size>=100){
   text='This model requires substantial memory. Choose Qwen 4 Q4_K_M to reduce memory usage.';
 }else if(size>=37){
   text='For this large model, prefer a GPU with 80 GB of memory. For T4 or L4, try Qwen 3.5 9B.';
 }else if(size>=18&&(source==='local'||['CPU','T4','L4'].includes(gpu))){
   text='Allow extra memory for context. Try Qwen 3.5 9B or DeepSeek R1 8B if memory is limited.';
 }
 $('modelHint').textContent=text;
 $('modelHint').classList.toggle('warning',warning);
 $('modelHint').hidden=!text;
 const google=source==='google';
 const info=$('info');
 info.textContent=cloudModel(name)?'Ollama Cloud uses your Ollama account quota.':google?'Colab uses compute units while your runtime is active. The model loads on the remote machine.':'Ollama downloads the model if needed. Local inference uses no Colab units.';
 if(state?.remote)info.textContent+=google?' Switching models or GPUs replaces the runtime and removes its temporary files.':' Your current Colab runtime will stop.';
}
function sourceSelect(value){
 source=value;
 const cloud=value==='google';
 for(const key of ['local','google']){
   $(key).classList.toggle('chosen',key===source);
   $(key).setAttribute('aria-pressed',String(key===source));
 }
 $('accelerator').hidden=!cloud;
 renderGpuStatus();
 modelHint();
}
function setSetup(open){
 $('setup').hidden=!open;
 for(const id of ['scroll','welcome','bottom'])$(id).inert=open;
}
function settings(event){
 if(!state||busy)return;
 if($('setup').hidden)setupOpener=event?.currentTarget||document.activeElement;
 setSetup(true);
 $('back').hidden=!state.ready&&!state.sid;
 $('gpu').value=state.gpu;
 fillCatalog();$('custom').hidden=true;
 sourceSelect(state.source);
 $('setup-title').focus();
}
$('local').onclick=()=>sourceSelect('local');$('google').onclick=()=>sourceSelect('google');
$('catalog').onchange=()=>{
 renderGpuStatus();
 modelHint();
 $('custom').hidden=!!$('catalog').value;
 if(!$('custom').hidden)$('address').focus();
};
$('gpu').onchange=()=>{renderGpuStatus();modelHint()};
$('address').oninput=()=>{renderGpuStatus();modelHint()};
$('hub').onclick=()=>{
 $('catalog').value='';$('catalog').onchange();$('address').select();
};
$('address').onkeydown=e=>{if(e.key==='Enter')$('start').click()};
$('settings').onclick=$('model').onclick=$('runtime').onclick=settings;
$('back').onclick=()=>{
 setSetup(false);$('notice').hidden=true;
 const target=setupOpener;
 setupOpener=null;
 if(target instanceof HTMLElement&&target!==document.body&&!target.matches(':disabled')&&target.getClientRects().length)target.focus();
 else $('runtime').focus();
};
$('start').onclick=()=>{
 const model=selectedModel(), gpu=$('gpu').value;
 if(!model){notify('Enter a model URL or name.',true);return}
 const cloud=cloudModel(model);
 if(cloud&&source==='google'){
   ask('This model uses Ollama Cloud','Ollama hosts this model. Choose DeepSeek R1 to use your Colab GPU, or connect to Ollama Cloud through this computer.',[['Back'],['Use this computer',()=>sourceSelect('local'),'primary']]);
   return;
 }
 const apply=()=>request('configure',{source,model,gpu,cloudConfirmed:cloud},'Preparing model');
 const warnings=[];
 if(cloud)warnings.push('Ollama Cloud will process messages, chat history and project data included in your requests. You need an Ollama account. Usage limits may apply.');
 if(sizes.get(model)>=37)warnings.push('This model requires about '+sizes.get(model)+' GB of downloads. Check available memory and storage before continuing.');
 if(state.remote&&(!state.ready||source!=='google'||gpu!==state.gpu||model!==state.model))warnings.push('Your Colab runtime may stop. Its temporary files will be lost. Chat history stays on this computer.');
 if(warnings.length)ask(cloud?'Use Ollama Cloud?':'Review settings',warnings.join('\n\n'),[['Cancel'],['Continue',apply,'primary']]);
 else apply();
};
function allocationHelp(info,action){
 const {gpu,status,tried}=info;
 if(action!=='configure'){
   settings();
   sourceSelect('google');
   $('gpu').value=gpu;
 }
 const selectGpu=(value,autoStart=false)=>{
   $('gpu').value=value;
   renderGpuStatus();
   modelHint();
   $('gpu').focus();
   $('info').textContent=value==='AUTO'
     ?'Auto mode selected. Click Start to try eligible GPUs in order.'
     :value+' selected. Check the memory requirements. Click Start to allocate this runtime and use Colab units.';
   if(autoStart)$('start').click();
 };
 if(gpu==='AUTO'){
   const attempts=Array.isArray(tried)&&tried.length?tried.map(t=>t.gpu+' (HTTP '+t.status+')').join(', '):'all eligible GPUs';
   ask('No fallback GPU available · HTTP '+status,
     'Google Colab could not allocate any GPU in the Auto fallback list ('+attempts+'). Capacity varies even when you have compute units left.\n\n'+
     'Retry Auto in a moment, switch to CPU, or open Colab to check active sessions and terms.',
     [['Back'],['Open Colab',()=>api.send('open_colab',{})],['Choose CPU',()=>selectGpu('CPU')],['Retry Auto',()=>$('start').click(),'primary']]);
   return;
 }
 const unavailable=state?.unavailable||{};
 const pool=Array.isArray(gpuEligibility?.eligible)&&gpuEligibility.eligible.length
   ?gpuEligibility.eligible.map(canonicalGpu)
   :['L4','T4','A100'];
 const alternatives=[...new Set(pool)]
   .filter(name=>name!==gpu&&name!=='CPU')
   .sort((a,b)=>Number(Boolean(unavailable[a]))-Number(Boolean(unavailable[b])))
   .slice(0,2);
 ask('Runtime '+gpu+' unavailable · HTTP '+status,
   'Google Colab could not allocate this runtime. Capacity varies even when you have compute units left. Your selection is saved.\n\n'+
   'Use Auto to try eligible GPUs automatically, choose another GPU, or retry later.\n\n'+
   'First time? Open Colab with the same Google account, review any terms presented, then return here.',
   [['Back'],['Open Colab',()=>api.send('open_colab',{})],
    ['Try Auto',()=>selectGpu('AUTO',true)],
    ...alternatives.map(name=>['Choose '+name,()=>selectGpu(name)]),
    ['Retry '+gpu,()=>$('start').click(),'primary']]);
}
function ask(title,body,options,tool=null){
 const modal=$('modal');
 if(modal.open)modal.close();
 modal.querySelector('h2').textContent=title;
 modal.querySelector('p').textContent=body;
 const input=modal.querySelector('input'),pre=modal.querySelector('pre');
 input.hidden=pre.hidden=!tool;input.value='';pre.replaceChildren();
 if(tool){
   pre.append(document.createTextNode(tool.args+'\n'));
   if(tool.diff)for(const l of tool.diff.split('\n'))pre.append(el('span',l+'\n',l.startsWith('+')?'add':l.startsWith('-')?'remove':''));
 }
 const row=modal.querySelector('.actions');row.replaceChildren();
 for(const [label,fn,cls] of options){
   const b=el('button',label,cls||'secondary');b.onclick=()=>{modal.close();if(fn)fn(input.value)};row.append(b);
 }
 // The native modal restores focus on close. Start on the existing cancel/decline
 // action, never on a confirmation button or in the optional feedback input.
 row.firstElementChild.autofocus=true;
 modal.oncancel=e=>{e.preventDefault();row.firstChild.click()};
 modal.showModal();
}
function historyList(){
 $('history').replaceChildren();
 if(!state.sessions.length)$('history').append(el('div',$('query').value?'No results':'No chats yet','empty'));
 for(const item of state.sessions){
   const b=el('button','',item.id===state.sid?'active':'');
   b.append(el('span',item.title));b.title=item.title+' · '+item.date;
   b.onclick=()=>{ $('query').value='';request('resume',{sid:item.id},'Opening chat') };
   $('history').append(b);
 }
}
function inline(text,node){
 for(const part of text.split(/(\*\*[^*\n]+\*\*|\x60[^\x60\n]+\x60)/g)){
  if(part.startsWith('**')&&part.endsWith('**'))node.append(el('strong',part.slice(2,-2)));
  else if(part.startsWith('\x60')&&part.endsWith('\x60'))node.append(el('code',part.slice(1,-1)));
  else node.append(document.createTextNode(part));
 }
}
function markdown(text,node){
 node.replaceChildren(icon('logo'));
 text.split(/\x60{3}/).forEach((part,i)=>{
   if(i%2)node.append(el('pre',part.replace(/^[\w.+-]*\n/,'')));
   else inline(part.replace(/^#{1,6}\s+(.+)$/gm,'**$1**'),node);
 });
}
function bubble(role,content){
 const node=el('article','',role);
 if(role==='assistant')markdown(content,node);
 else node.textContent=content;
 $('messages').append(node);
 return node;
}
function details(label,body){
 const box=el('details');box.append(el('summary',label),el('pre',body));$('messages').append(box);
 return box;
}
function bottom(){
 $('scroll').scrollTop=$('scroll').scrollHeight;
}
function render(s){
 const changed=state?.sid!==s.sid;
 state=s;
 $('title').textContent=s.title||'New chat';
 $('project').textContent=s.project;$('workspace').title=s.workspace;
 $('runtime').classList.toggle('ready',s.ready);
 $('hardware').textContent=s.ready?(s.hardware||(cloudModel(s.model)?'Ollama Cloud':'This computer')):(s.remote?'Check Colab':'Disconnected');
 $('mode').value=s.mode;$('stop').hidden=!s.remote;
 $('modelName').textContent=s.ready?s.model:'Choose a model';
 $('subtitle').textContent=s.project+'  ·  '+(s.ready?s.model:'Choose a model to get started');
 renderGpuStatus();
 historyList();
 if(changed||busy==='new')$('prompt').value='';
 if(busy==='search')return;
 $('messages').replaceChildren();latest=null;
 for(const row of s.messages){
  if(row.role==='tool'||row.role==='system')details(row.name||'Summary',row.text);
  else if(row.text)bubble(row.role,row.text);
  for(const tool of row.calls)details(tool.function.name,tool.function.arguments);
 }
 $('welcome').hidden=!!s.messages.length;$('scroll').hidden=!s.messages.length;
 bottom();
}
function chat(){
 const text=$('prompt').value.trim();
 if(!text||busy)return;
 if(!state.ready){settings();return}
 $('welcome').hidden=true;$('scroll').hidden=false;
 bubble('user',text);bottom();$('prompt').value='';$('prompt').style.height='';
 request('chat',{text},'Sending message');
}
$('send').onclick=chat;
$('prompt').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();chat()}};
$('prompt').oninput=()=>{controls();$('prompt').style.height='auto';$('prompt').style.height=Math.min(200,$('prompt').scrollHeight)+'px'};
$('new').onclick=()=>{$('query').value='';request('new',{},'New chat')};
$('workspace').onclick=()=>request('workspace',{},'Choosing a folder');
$('query').oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>request('search',{query:$('query').value},'Searching'),350)};
$('mode').onchange=()=>{
 const mode=$('mode').value;
 if(mode==='yolo')ask('Allow all actions?','Commands and edits will run without confirmation, even outside the workspace.',[['Cancel',()=>$('mode').value=state.mode],['Allow',()=>request('mode',{mode}),'primary']]);
 else request('mode',{mode});
};
function setOptionsMenu(open){
 $('menu').hidden=!open;
 $('extra').setAttribute('aria-expanded',String(open));
}
$('extra').onclick=()=>setOptionsMenu($('menu').hidden);
document.addEventListener('click',e=>{if(!e.target.closest('#extra'))setOptionsMenu(false)});
document.addEventListener('keydown',e=>{
 if(e.defaultPrevented||e.isComposing||$('modal').open)return;
 if(e.key==='Escape'&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&!e.shiftKey){
   if(!$('menu').hidden){
     e.preventDefault();setOptionsMenu(false);$('extra').focus();
   }else if(!$('setup').hidden&&!$('back').hidden&&!$('back').disabled){
     e.preventDefault();$('back').click();
   }
   return;
 }
 if(busy||!$('setup').hidden||!(e.ctrlKey||e.metaKey)||e.altKey||e.shiftKey)return;
 const key=e.key.toLowerCase();
 if(key!=='k'&&key!=='n')return;
 e.preventDefault();
 if(e.repeat)return;
 if(key==='k'){
   if(!$('expand').hidden)$('expand').click();
   $('query').focus();
 }else $('new').click();
});
$('md').onclick=$('json').onclick=e=>request('export',{format:e.currentTarget.id},'Exporting chat');
$('compact').onclick=()=>request('compact',{},'Summarizing chat');
$('cancel').onclick=()=>{$('cancel').hidden=true;api.send('cancel',{});progress('Cancelling…')};
$('stop').onclick=()=>ask('Stop Colab?','This removes the runtime and its temporary files. You keep your local chat history.',[['Cancel'],['Stop Colab',()=>request('stop',{},'Stopping Colab'),'primary']]);
$('collapse').onclick=$('expand').onclick=()=>{
 const side=document.querySelector('aside');side.hidden=!side.hidden;$('expand').hidden=!side.hidden;
};
function closing(){
 if(busy){notify('Wait for the request to finish or cancel it before quitting.');return}
 if(!state?.remote){api.send('close',{});return}
 ask('Quit Colab Agent?','A running VM can keep using your Colab compute units.',[
  ['Cancel'],['Keep VM running',()=>api.send('close',{})],
  ['Stop and quit',()=>{closeAfter=true;request('stop',{},'Stopping Colab')},'primary']
 ]);
}
function eventReceived(e){
 switch(e.kind){
 case 'balanceLoading':$('balance').disabled=true;$('refreshGpus').disabled=true;break;
 case 'balance':showBalance(e.units);break;
 case 'gpuEligibility':gpuEligibility=e;renderGpuStatus();break;
 case 'progress':progress(e.label,e.percent);break;
 case 'state':render(e);break;
 case 'done':
   busy='';controls();
   if(e.error){
     $('loading').hidden=true;closeAfter=false;
     if(e.allocation)allocationHelp(e.allocation,e.action);
     else notify(e.label,true);
   }
   else{
     progress('Done',100);
     finishTimer=setTimeout(()=>$('loading').hidden=true,500);
     if(e.action==='init'||e.action==='stop'||(e.action==='new'&&!state.ready))settings();
     if(['configure','resume','new'].includes(e.action)&&(state.ready||state.sid)&&!e.cancelled){
       setSetup(false);setupOpener=null;bottom();$('prompt').focus();
     }
     if(e.action==='chat')$('prompt').focus();
     if(e.action==='search')$('query').focus();
     if(e.label&&e.action!=='configure')notify(e.label);
     if(closeAfter)api.send('close',{});
   }
   break;
 case 'stream':{
   const pane=$('scroll'),follow=pane.scrollHeight-pane.scrollTop-pane.clientHeight<90;
   if(!latest)latest=bubble('assistant','');
   markdown(e.text,latest);if(follow)bottom();break;
 }
 case 'card':card=e;latest=null;details(e.name,e.args+'\n'+e.diff);bottom();break;
 case 'result':details(e.status,e.output);bottom();break;
 case 'approval':{
   const answer=choice=>feedback=>api.send('answer',{choice,id:e.id,feedback});
   ask('Allow '+e.name+'?',card.outside?'This file is outside the workspace.':'Review the arguments and proposed changes.',[
     ['Decline',answer('n')],['Allow for this session',answer('a')],['Allow once',answer('y'),'primary']
   ],card);break;
 }
 case 'notice':notify(e.label);break;
 case 'fatal':busy='';$('loading').hidden=true;notify(e.label,true);break;
 case 'closing':closing();break;
 }
}
async function poll(){
 try{for(const e of await api.poll())eventReceived(e)}
 catch(error){notify(String(error),true)}
 setTimeout(poll,busy?100:350);
}
controls();
for(const name of ['drop','dragover'])document.addEventListener(name,event=>event.preventDefault());
function connect(){if(!api){api=window.pywebview.api;poll()}}
window.addEventListener('pywebviewready',connect);
if(window.pywebview?.api)connect();
