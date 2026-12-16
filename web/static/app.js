const icons={route:'M7 6a3 3 0 1 1-6 0 3 3 0 1 1 6 0M17 18a3 3 0 1 0 6 0 3 3 0 1 0-6 0M7 6h10a3 3 0 0 1 0 6H7a3 3 0 0 0 0 6h10',clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l4 2',map:'M2 5l7-3 6 3 7-3v17l-7 3-6-3-7 3zM9 2v17M15 5v17',sliders:'M3 6h5m4 0h9M3 17h10m4 0h4M8 4h4v4H8zM13 15h4v4h-4z',reset:'M3 4v6h6M3 10A9 9 0 1 1 5 18',fit:'M9 4H4v5m11-5h5v5M4 15v5h5m6 0h5v-5',play:'M6 4l13 8-13 8z',check:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12l3 3 5-6',chart:'M3 3v18h18M7 15l5-5 4 3 5-7',pin:'M12 22S4 14 4 9a8 8 0 1 1 16 0c0 5-8 13-8 13M15 9a3 3 0 1 1-6 0 3 3 0 1 1 6 0'}
const icon=k=>'<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+icons[k]+'"/></svg>'
document.querySelectorAll('[data-icon]').forEach(el=>el.innerHTML=icon(el.dataset.icon))
const labels={BOAT_SPEED:['船速','m/s'],BOAT_SMCR_POWER:['额定功率','kW'],BOAT_FUEL_RATE:['比油耗 (g/kWh)',''],BOAT_LENGTH:['船长','m'],BOAT_BREADTH:['船宽','m'],BOAT_HBR:['驾驶台高度','m'],BOAT_DRAUGHT_FORE:['艏吃水','m'],BOAT_DRAUGHT_AFT:['艉吃水','m'],BOAT_UNDER_KEEL_CLEARANCE:['富余水深','m'],DELTA_FUEL:['每步燃油预算','kg'],ISOCHRONE_MAX_ROUTING_STEPS:['最大搜索步数','步']}
const states={running:'计算中',queued:'排队中',success:'验收通过',failed:'任务失败'}
const empty=$('result').innerHTML
let defaults,timer,activeId
async function api(url,options){
 const response=await fetch('/api/'+url,options),data=await response.json()
 if(!response.ok)throw Error(data.error||'任务不可用')
 $('online').textContent='计算服务在线'
 return data
}
function error(msg){$('error').hidden=!msg;$('error').textContent=msg}
function tab(key,value){
 document.querySelectorAll('[data-'+key+']').forEach(el=>{
  const on=el.dataset[key]===value;el.classList.toggle('active',on);$(el.dataset[key]).hidden=!on
 })
}
for(const key of ['panel','tab'])document.querySelectorAll('[data-'+key+']').forEach(el=>el.onclick=()=>tab(key,el.dataset[key]))
function field(id,name,unit,min,max){
 return '<label>'+name+'<div class="field"><input type="number" step="any" required id="'+id+'" min="'+min+'" max="'+max+'"><span>'+unit+'</span></div></label>'
}
function select(i){
 pick=i;canvas.style.cursor=i<0?'grab':'crosshair';$('hint').hidden=i<0
 $('hint').textContent='在海图上点击选择'+(i?'终点 B':'起点 A')+' · Esc 取消'
 document.querySelectorAll('[data-pick]').forEach((b,k)=>b.innerHTML=icon('pin')+(k===i?'取消选取':'地图选点'))
}
document.addEventListener('keydown',e=>{if(e.key==='Escape')select(-1)})
function setPoint(i,x,y){
 $('p'+(2*i)).value=y.toFixed(5);$('p'+(2*i+1)).value=x.toFixed(5);clearResult();select(i?-1:1)
}
function updateDepth(){
 $('depth').textContent=+(Math.max(+$('BOAT_DRAUGHT_AFT').value,+$('BOAT_DRAUGHT_FORE').value)+ +$('BOAT_UNDER_KEEL_CLEARANCE').value).toFixed(3)+' m'
}
function load(cfg){
 cfg.DEFAULT_ROUTE.forEach((v,i)=>$('p'+i).value=v)
 for(const k in labels)$(k).value=cfg[k]
 $('departure').value=cfg.DEPARTURE_TIME.slice(0,-1)
 updateDepth();select(-1);draw();scheduleCheck()
}
function clearResult(){
 activeId=null;clearTimeout(timer);track=[];overlays=[];quality=null;updateDepth();draw();error('');scheduleCheck()
 $('status').textContent='待提交';$('status').className='';$('result').innerHTML=empty;$('trace').textContent='暂无运行日志'
 $('files').textContent='任务完成后可在这里下载结果文件。';tab('tab','result');$('submit').disabled=false
}
function reset(){
 load({...defaults.fields,DEFAULT_ROUTE:defaults.route,DEPARTURE_TIME:defaults.time})
 clearResult();fit();tab('panel','voyage')
}
async function init(){
 defaults=await api('defaults')
 const m=defaults.coverage
 ;[south,west,north,east]=m.bounds
 rasterBounds=defaults.rasters
 $('areaTitle').textContent='地中海 · ERA5'
 $('departure').min=m.time_start.slice(0,16)
 $('departure').max=new Date(Date.parse(m.time_end)-60000).toISOString().slice(0,16)
 $('weatherPeriod').textContent='气象覆盖 '+m.time_start+' – '+m.time_end+' · '+m.step_hours+' h'

 for(let i=0;i<2;i++){
  $('coords').insertAdjacentHTML('beforeend','<div class="point '+(i?'end':'')+'"><em>'+(i?'B':'A')+'</em>'+(i?'终点':'起点')+'<button type="button" data-pick="'+i+'"></button></div><div class="grid">'+field('p'+(2*i),'纬度','° N',south,north)+field('p'+(2*i+1),'经度','° E',west,east)+'</div>')
 }
 for(const k in labels)$(['DELTA_FUEL','ISOCHRONE_MAX_ROUTING_STEPS'].includes(k)?'fuel':k==='BOAT_UNDER_KEEL_CLEARANCE'?'clearance':'ship').insertAdjacentHTML('beforeend',field(k,...labels[k],...defaults.bounds[k]))
 $('ISOCHRONE_MAX_ROUTING_STEPS').step='1'
 document.querySelectorAll('[data-pick]').forEach((b,k)=>b.onclick=()=>select(pick===k?-1:k))
 $('settings').oninput=clearResult
 $('settings').addEventListener('invalid',e=>tab('panel',e.target.closest('#vessel')?'vessel':'voyage'),true)
 $('reset').onclick=reset
 reset()
 const prev=localStorage.getItem('wrt-job')
 if(prev&&(await api('jobs')).some(j=>j.id===prev&&j.dataset===defaults.dataset))openJob(prev)
 else if(prev)localStorage.removeItem('wrt-job')
}
function link(id,f,title=f){return '<a download href="/api/jobs/'+id+'/'+f+'">'+title+'</a>'}
function show(job){
 const s=job.summary,v=s.validation
 track=job.points;quality=s.quality;draw()
 const values=[['航程 · km',s.distance_km.toFixed(2)],['航时 · h',s.duration_hours.toFixed(2)],['燃油 · t',s.fuel_tonnes.toFixed(3)],['平均功率 · kW',s.mean_power_kw.toFixed(1)],['到达时间 · UTC',s.arrival_utc.slice(0,19).replace('T',' ')]]
 $('result').innerHTML='<div class="metrics">'+values.map(([k,x])=>'<div>'+k+'<b>'+x+'</b></div>').join('')+'</div><div class="report">'+icon('check')+s.segments+' 段通过复算 · 陆地与浅水违规 '+(v.land_sample_count+v.shallow_sample_count)+' · 最浅 '+v.minimum_sampled_depth_m.toFixed(1)+' m · '+(quality?'沿线风场有效':'旧版验收')+' '+link(job.id,'results.zip','下载全部 ↓')+'</div>'
 if(quality){
  const waypointGaps=Object.entries(v.auxiliary_missing_waypoints).map(([key,n])=>key+' × '+n)
  const missing=Object.entries(v.auxiliary_missing_samples).map(([key,n])=>key+' × '+n)
  const box=document.createElement('div')
  box.className='quality'
  box.textContent='最浅点在第 '+quality.min_depth_segment+' 段，超过水深门槛 '+quality.margin_m.toFixed(2)+' m · 最大折角 '+quality.max_turn_deg.toFixed(1)+'° · 航程为直达距离的 '+quality.distance_ratio.toFixed(2)+' 倍 · '+s.points+' 个航点和 '+v.sample_count+' 次沿线采样的风场有效'
  const note=document.createElement('div')
  note.textContent=[quality.margin_m<1?'水深余量不足 1 m':'',quality.turns_over_60?quality.turns_over_60+' 处转向超过 60°':'',
   waypointGaps.length?'航点辅助字段缺测 '+waypointGaps.join('、'):'',
   missing.length?'沿线辅助字段缺测（共 '+v.sample_count+' 个采样点） '+missing.join('、'):''].filter(Boolean).join(' · ')
  box.append(note);$('result').append(box)
 }
 $('files').innerHTML='<b>任务 '+job.id+'</b>　'+link(job.id,'results.zip','下载全部 ZIP')+'<br>'+job.files.map(f=>link(job.id,f)).join('')
 tab('tab','result')
}
async function openJob(id){
 clearResult();activeId=id;localStorage.setItem('wrt-job',id);$('submit').disabled=true;tab('tab','log')
 async function refresh(first){
  try{
   const j=await api('jobs/'+id)
   if(id!==activeId)return
   if(first){load(j.config);fit()}
   $('status').textContent=states[j.status];$('status').className=j.status
   $('trace').textContent='任务 '+id+' · '+states[j.status]+'\n'+j.log;$('trace').scrollTop=$('trace').scrollHeight
   if(j.status==='success')show(j)
   else if(j.status==='failed'){
    $('result').innerHTML='<div class="failure"><b>任务 '+id+' 未完成</b><p></p><button type="button">查看运行日志</button>　</div>'
    const panel=$('result').querySelector('.failure')
    panel.querySelector('p').textContent=j.error
    panel.querySelector('button').onclick=()=>tab('tab','log')
    $('files').innerHTML=j.has_log?link(id,'runner.log','下载完整日志'):'未生成日志'
    for(const file of j.diagnostics||[])$('files').insertAdjacentHTML('beforeend',link(id,file))
    if(j.has_log)panel.insertAdjacentHTML('beforeend',$('files').innerHTML)
    tab('tab','result')
    $('result').scrollIntoView({block:'nearest'})
   }else{timer=setTimeout(()=>refresh(false),1300);return}
   $('submit').disabled=false
  }catch(e){error(e.message);$('online').textContent='连接异常';$('submit').disabled=false}
 }
 await refresh(true)
}
function payload(){
 const data={DEFAULT_ROUTE:[0,1,2,3].map(i=>+$('p'+i).value),DEPARTURE_TIME:$('departure').value+'Z'}
 for(const k in labels)data[k]=+$(k).value
 return data
}
$('settings').onsubmit=async e=>{
 e.preventDefault()
 const data=payload()
 $('submit').disabled=true
 try{const j=await api('jobs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
 await openJob(j.id)}catch(e){error(e.message);$('submit').disabled=false}
}
let checkTimer,revision=0
function scheduleCheck(){
 clearTimeout(checkTimer)
 const rev=++revision,box=$('precheck')
 box.textContent=''
 if($('settings').querySelector(':invalid'))return
 checkTimer=setTimeout(async()=>{
  try{
   const p=await api('preflight',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload())})
   if(rev!==revision)return
   box.classList.toggle('bad',!!p.errors.length)
   box.textContent=p.errors.join('。')||p.points.map(x=>x.label+' '+x.depth_m.toFixed(1)+' m').join(' · ')+' · 最短 '+p.earliest_hours.toFixed(1)+' / 可用 '+p.available_hours.toFixed(1)+' h · 预报请求 '+p.requested_hours+' h'+(p.points.some(x=>x.auxiliary_missing.length)?' · 辅助字段有缺测':'')
  }catch(e){if(rev===revision)box.textContent=e.message}
 },280)
}
const chosen=new Set()
function updateCompare(){
 $('compare').disabled=chosen.size<2||chosen.size>3
}
async function historyList(message='勾选 2–3 条通过验收的航线进行对比'){
 try{
  const jobs=await api('jobs')
  chosen.clear();updateCompare()
  $('feedback').textContent=jobs.length?message:'暂无任务'
  $('rows').replaceChildren()
  for(const j of jobs){
   const row=document.createElement('div'),check=document.createElement('input'),open=document.createElement('button'),del=document.createElement('button')
   row.className='job'
   check.type='checkbox';check.disabled=j.status!=='success';check.setAttribute('aria-label','对比 '+j.id)
   check.onchange=()=>{if(check.checked)chosen.add(j.id);else chosen.delete(j.id);updateCompare()}
   open.textContent=new Date(j.created).toLocaleString()+' · '+j.id+' · V'+j.version+(j.dataset==='med'?' ERA5':'')+' · '+states[j.status]
   const detail=document.createElement('small')
   detail.textContent=j.departure+' · '+(j.route||[]).join(', ')+' · '+j.fuel_step+' kg/步 × '+j.max_steps+(j.distance?' · '+j.distance.toFixed(2)+' km · '+j.fuel.toFixed(3)+' t · '+j.hours.toFixed(2)+' h':'')
   open.append(detail)
   open.onclick=()=>{$('dialog').close();openJob(j.id)}
   del.textContent='删除';del.className='danger';del.disabled=!['failed','success'].includes(j.status)
   del.onclick=()=>{
    $('deleteTarget').textContent=open.firstChild.textContent+' '+detail.textContent
    $('confirmDelete').showModal()
    $('remove').onclick=async()=>{
     $('remove').disabled=true
     try{
      await api('jobs/'+j.id,{method:'DELETE',headers:{'X-WRT-Delete':j.id}})
      if(localStorage.getItem('wrt-job')===j.id)localStorage.removeItem('wrt-job')
      if(activeId===j.id||overlays.some(x=>x.id===j.id))reset()
      $('deleteTarget').textContent=''
      await historyList('已删除 '+j.id+' 及其任务数据')
     }catch(e){$('feedback').textContent=e.message}
     finally{$('remove').disabled=false;$('confirmDelete').close()}
    }
   }
   row.append(check,open,del);$('rows').append(row)
  }
  if(!$('dialog').open)$('dialog').showModal()
 }catch(e){error(e.message)}
}
$('compare').onclick=async()=>{
 try{
  const jobs=await Promise.all([...chosen].map(id=>api('jobs/'+id)))
  clearResult();overlays=jobs;fit();$('dialog').close()
  $('status').textContent='航线对比'
  $('result').replaceChildren()
  const signature=j=>JSON.stringify([j.config.DEFAULT_ROUTE,j.config.DEPARTURE_TIME,...Object.keys(labels).filter(k=>k.startsWith('BOAT')).map(k=>j.config[k])])
  const same=new Set(jobs.map(signature)).size===1
  for(const [i,j] of jobs.entries()){
   const b=document.createElement('button'),s=j.summary
   b.className='compareRow';b.style.borderLeft='5px solid '+['#17376b','#477bd4','#8363a5'][i]
   b.textContent=j.id+' · '+j.config.DELTA_FUEL+' kg/步 · '+s.distance_km.toFixed(2)+' km · '+s.fuel_tonnes.toFixed(3)+' t · '+s.duration_hours.toFixed(2)+' h'
   if(same&&i){
    const diff=s.fuel_tonnes-jobs[0].summary.fuel_tonnes
    b.textContent+=' · 较首条 '+(diff>=0?'+':'')+diff.toFixed(3)+' t'
   }
   b.onclick=()=>openJob(j.id);$('result').append(b)
  }
  if(!same)$('result').append('起终点、时间或船舶参数不同，请勿直接比较燃油优劣。')
 }catch(e){$('feedback').textContent=e.message}
}
$('history').onclick=()=>historyList()
$('plan').onclick=()=>{$('settings').scrollIntoView({block:'nearest'})}
$('cancel').onclick=()=>$('confirmDelete').close()
$('close').onclick=()=>$('dialog').close()
init().catch(e=>error(e.message))
