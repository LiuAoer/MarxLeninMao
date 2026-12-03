'use strict';
let timelineItems=[],timelineLimit=60,timelineTicket=0,editWork=null,editSources=[],discoveryTimer=null;
const workFields=['title','authors','written','published','heading_date','background','purpose','content','significance','evidence','notes','status'];
async function loadTimeline(){
 const ticket=++timelineTicket;
 const params=new URLSearchParams();for(const [key,id] of [['q','query'],['author','author'],['basis','basis'],['from','from'],['to','to'],['status','status']])params.set(key,$('tl-'+id).value);
 const data=await api('/api/timeline?'+params);if(ticket!==timelineTicket)return;
 timelineItems=data.items;$('timeline-count').textContent=`${data.matched} 条 / 全部 ${data.total} 条著作记录`;
 $('timeline-job').textContent=data.job.running?`正在更新主要著作：${data.job.processed} / ${data.job.total} 份资料，新增 ${data.job.added} 条。`:(data.job.error?'部分资料未完成发现：'+data.job.error:'自动更新仅匹配主要著作清单；清单外的重要著作可通过“新增主要著作”加入。');
 $('timeline-discover').disabled=data.job.running;renderTimeline();
 clearTimeout(discoveryTimer);if(data.job.running)discoveryTimer=setTimeout(()=>loadTimeline().catch(e=>toast(e.message)),3000);
}
function renderTimeline(){
 const list=$('timeline-list');list.replaceChildren();$('timeline-eras').replaceChildren();
 if(!timelineItems.length){list.append(el('div','empty','当前条件下没有条目。可重置筛选，或新增一个著作条目。'));$('timeline-more').hidden=true;return;}
 const eras=[...new Set(timelineItems.map(x=>x.sort_year?Math.floor(x.sort_year/10)*10:'未知'))];
 for(const era of eras){const b=el('button','',era==='未知'?'时间待核':era+'年代');b.type='button';b.addEventListener('click',()=>{const i=timelineItems.findIndex(x=>(x.sort_year?Math.floor(x.sort_year/10)*10:'未知')===era);timelineLimit=Math.max(timelineLimit,i+60);renderTimeline();$('era-'+era)?.scrollIntoView({behavior:'smooth',block:'start'});});$('timeline-eras').append(b);}
 let previous=null;
 for(const x of timelineItems.slice(0,timelineLimit)){
  const era=x.sort_year?Math.floor(x.sort_year/10)*10:'未知';if(era!==previous){const heading=el('h2','era-heading',era==='未知'?'时间待核对':era+' 年代');heading.id='era-'+era;list.append(heading);previous=era;}
  const row=el('article','timeline-work');const stamp=el('div','timeline-stamp',x.sort_year||'待核');
  const body=el('div','timeline-card');const top=el('div','work-top');top.append(el('span','work-author',x.authors),el('span','work-status '+x.status,{draft:'待核对',guide:'导读',reviewed:'已人工核对'}[x.status]));body.append(top,el('h3','',x.title));
  const dates=el('div','work-dates');for(const [key,label] of [['written','写作／讲演'],['published','发表／出版'],['heading_date','原文题注']])if(x[key]||key!=='heading_date')dates.append(el('p','',label+' · '+(x[key]||'尚未核实')));body.append(dates);
  if(x.content)body.append(el('p','work-overview',x.content));
  const detail=el('details','work-detail');detail.append(el('summary','','背景、目的与意义 · 展开'));
  const dl=el('dl');for(const [key,label] of [['background','背景'],['purpose','目的'],['content','主要内容'],['significance','意义']]){dl.append(el('dt','',label),el('dd','',x[key]||'尚未整理，可编辑补充。'));}detail.append(dl);
  if(x.evidence){const evidence=el('details','work-evidence');evidence.append(el('summary','','查看依据摘录'),el('p','ai-quote',x.evidence));detail.append(evidence);}
  if(x.notes)detail.append(el('p','fineprint',x.notes));body.append(detail);
  const actions=el('div','work-actions');for(const src of x.sources){const button=el('button','secondary',`原文 · 第 ${src.page} 页`);button.title=src.title;button.disabled=!src.available;button.addEventListener('click',safely(()=>openReader(src.doc_id,src.page)));actions.append(button);if(src.changed)actions.append(el('span','fineprint','源文件已变化，请重新核对页码'));if(!src.available)actions.append(el('span','fineprint','源文件暂不可用'));}
  const edit=el('button','plain','编辑条目');edit.addEventListener('click',()=>openEditor(x));actions.append(edit);body.append(actions);row.append(stamp,body);list.append(row);
 }
 $('timeline-more').hidden=timelineLimit>=timelineItems.length;
}
function renderSources(){
 $('work-sources').replaceChildren();editSources.forEach((src,index)=>{const row=el('div','editor-source');row.append(el('span','',src.title||src.doc_id));const label=el('label','','PDF页码 '),input=document.createElement('input');input.type='number';input.min=1;input.value=src.page;input.required=true;input.addEventListener('input',()=>src.page=Number(input.value));label.append(input);row.append(label);const del=el('button','plain','移除');del.type='button';del.addEventListener('click',()=>{editSources.splice(index,1);renderSources();});row.append(del);$('work-sources').append(row);});
}
function openEditor(work=null){editWork=work;editSources=work?work.sources.map(x=>({...x})):[];$('work-form').reset();for(const key of workFields)if(work)$('work-form').elements.namedItem(key).value=work[key]||'';$('work-editor-title').textContent=work?'编辑著作条目':'新增著作条目';$('work-error').hidden=true;$('work-source-options').replaceChildren();renderSources();$('work-editor').showModal();}
$('timeline-filters').addEventListener('submit',e=>{e.preventDefault();timelineLimit=60;loadTimeline().catch(e=>toast(e.message));});
$('timeline-filters').addEventListener('reset',()=>setTimeout(()=>{timelineLimit=60;loadTimeline().catch(e=>toast(e.message));},0));
$('timeline-more').addEventListener('click',()=>{timelineLimit+=60;renderTimeline();});
$('timeline-add').addEventListener('click',()=>openEditor());$('work-cancel').addEventListener('click',()=>$('work-editor').close());
$('timeline-discover').addEventListener('click',safely(async()=>{await api('/api/timeline/discover',{});await loadTimeline();}));
$('work-source-search').addEventListener('click',safely(async()=>{const q=$('work-source-query').value.trim();if(!q)return toast('请输入文件名称');const r=await api('/api/search?'+new URLSearchParams({kind:'files',q}));$('work-source-options').replaceChildren();for(const x of r.items){const b=el('button','source-option',x.title+' · '+x.pages+' 页');b.type='button';b.addEventListener('click',()=>{if(editSources.length>=15)return toast('最多关联15处原文');editSources.push({doc_id:x.id,page:1,title:x.title});renderSources();});$('work-source-options').append(b);}if(!r.items.length)$('work-source-options').textContent='未找到文件，请检查名称或先更新资料库。';}));
$('work-form').addEventListener('submit',async e=>{e.preventDefault();$('work-save').disabled=true;$('work-error').hidden=true;try{const body=Object.fromEntries(workFields.map(k=>[k,$('work-form').elements.namedItem(k).value]));body.sources=editSources;body.revision=editWork?.revision;await api('/api/timeline/works'+(editWork?'/'+editWork.id:''),body);$('work-editor').close();toast('条目已保存');await loadTimeline();}catch(error){$('work-error').textContent=error.message;$('work-error').hidden=false;}finally{$('work-save').disabled=false;}});
loadTimeline().catch(e=>{$('timeline-count').textContent='时间轴加载失败：'+e.message;});
$('work-suggest').addEventListener('click',async()=>{
 const b=$('work-suggest');b.disabled=true;$('work-save').disabled=true;b.textContent='正在整理关联原文…';$('work-error').hidden=true;
 try{const r=await api('/api/timeline/suggest',{title:$('work-form').elements.namedItem('title').value,sources:editSources});for(const [key,value] of Object.entries(r.fields))$('work-form').elements.namedItem(key).value=value;$('work-form').elements.namedItem('status').value='draft';toast(r.note);}catch(e){$('work-error').textContent=e.message;$('work-error').hidden=false;}finally{b.disabled=false;$('work-save').disabled=false;b.textContent='根据原文辅助整理';}
});
