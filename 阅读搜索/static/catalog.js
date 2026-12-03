'use strict';
let catalogData=null,catalogRequest=0;
const catalogKey=s=>String(s).normalize('NFKC').replace(/\s/g,'').toLowerCase();
function browseCatalog(category,year=''){
 const params=new URLSearchParams({view:'files',category});if(year)params.set('year',year);return '/?'+params;
}
async function loadCatalog(){
 const ticket=++catalogRequest;$('catalog-refresh').disabled=true;$('catalog-status').textContent='正在整理馆藏…';
 try{const data=await api('/api/catalog');if(ticket!==catalogRequest)return;catalogData=data;
  $('catalog-summary').replaceChildren(...[[data.book_files,'著作与书籍文件'],[data.newspaper_files,'报刊文件'],[data.sections.length,'馆藏分区']].map(([n,label])=>{const card=el('div');card.append(el('strong','',format(n)),el('span','',label));return card;}));renderCatalog();
 }catch(e){$('catalog-status').textContent='馆藏加载失败：'+e.message;}finally{if(ticket===catalogRequest)$('catalog-refresh').disabled=false;}
}
function renderCatalog(){
 if(!catalogData)return;
 const q=catalogKey($('catalog-query').value),container=$('catalog-sections');container.replaceChildren();$('catalog-jumps').replaceChildren();let matched=0,sectionCount=0;
 for(const [i,section] of catalogData.sections.entries()){
  const sectionMatch=!q||catalogKey(section.name).includes(q);const shelves=[];
  const years=section.kind==='newspaper'?section.years.filter(y=>sectionMatch||catalogKey(y.year||'年份未标注').includes(q)):[];
  for(const shelf of section.shelves||[]){const items=shelf.items.filter(x=>sectionMatch||catalogKey(shelf.name).includes(q)||catalogKey(x.title).includes(q));if(items.length)shelves.push({...shelf,items});}
  if(!years.length&&!shelves.length)continue;
  const count=section.kind==='newspaper'?years.reduce((n,y)=>n+y.count,0):shelves.reduce((n,s)=>n+s.items.length,0);matched+=count;sectionCount++;
  const jump=el('a','',section.name);jump.href='#catalog-section-'+i;$('catalog-jumps').append(jump);
  const box=el('section','catalog-section');box.id='catalog-section-'+i;box.setAttribute('aria-label',section.name);
  const heading=el('div','catalog-section-heading'),text=el('div');text.append(el('span','eyebrow',section.kind==='newspaper'?'NEWSPAPERS':'BOOK COLLECTION'),el('h2','',section.name),el('p','',section.description));heading.append(text,el('span','catalog-count',format(count)+' 份'));box.append(heading);
  if(section.kind==='newspaper'){
   box.append(el('p','catalog-date',section.first?`实际收录范围 ${section.first} — ${section.last} · ${section.years.length} 个年份分组`:'按年份整理报刊文件'));
   const grid=el('div','newspaper-years');for(const y of years){const link=el('a','newspaper-year');link.href=browseCatalog(section.name,y.year);link.append(el('strong','',y.year?y.year+' 年':'年份未标注'),el('span','',format(y.count)+' 份文件 · '+format(y.dates)+' 个日期'),el('small','',y.first?y.first+' 至 '+y.last:'日期尚未标注'),el('b','','查看报刊 →'));grid.append(link);}box.append(grid);
  }else{
   for(const shelf of shelves){const details=el('details','catalog-shelf');details.open=!!q||shelf.items.length<=20;
    const summary=el('summary');summary.append(el('strong','',shelf.name),el('span','',shelf.items.length+' 份 · '+(details.open?'收起目录':'展开卷册目录')));details.append(summary);
    details.addEventListener('toggle',()=>{summary.querySelector('span').textContent=shelf.items.length+' 份 · '+(details.open?'收起目录':'展开卷册目录');});
    if(!details.open){const preview=el('p','catalog-preview',shelf.items.slice(0,3).map(x=>x.title).join('、')+' 等');summary.append(preview);}
    const grid=el('div','book-grid');for(const item of shelf.items){const book=el('button','book-card');book.type='button';book.title=item.path;const name=el('span','book-name',item.title);book.append(el('span','book-spine','文'),name,el('small','',(item.pages?format(item.pages)+' 页':'页数待提取')+' · '+(statusNames[item.status]||'等待索引')));book.addEventListener('click',safely(()=>openReader(item.id,1)));grid.append(book);}details.append(grid);box.append(details);
   }
  }
  container.append(box);
 }
 $('catalog-status').textContent=q?`匹配 ${sectionCount} 个分区、${format(matched)} 份资料`:`已整理 ${format(catalogData.total)} 份资料；展开卷册目录或点击书名即可阅读。`;
 if(!sectionCount)container.append(el('div','empty','没有匹配的馆藏名称。可清空条件查看全部资料，查找正文请使用“文献搜索”。'));
}
$('catalog-query').addEventListener('input',renderCatalog);$('catalog-refresh').addEventListener('click',loadCatalog);loadCatalog();
