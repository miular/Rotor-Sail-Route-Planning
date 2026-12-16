const $=id=>document.getElementById(id)
const canvas=$('map'), ctx=canvas.getContext('2d')
let W,H,scale,zoom=1,cx=8,cy=39.5,coast=[],track=[],pick=-1,drag
const project=([x,y])=>[W/2+(x-cx)*scale,H/2-(y-cy)*scale/.77]
const locationAt=(x,y)=>[cx+(x-W/2)/scale,cy-(y-H/2)*.77/scale]
let south=37,north=42,west=1,east=15,rasterBounds
const towns=[['巴塞罗那',2.17,41.39,-1],['瓦伦西亚',-.38,39.47,1],['帕尔马',2.65,39.57,1],['阿尔及尔',3.06,36.75,1],['突尼斯',10.18,36.81,1],['卡利亚里',9.12,39.22,1],['巴勒莫',13.36,38.12,1],['那不勒斯',14.27,40.85,1],['罗马',12.48,41.9,-1],['马赛',5.37,43.29,-1],['阿雅克肖',8.74,41.92,1]]
function line(points,fill,stroke,width=1){
 ctx.beginPath()
 for(const ring of points){ring.forEach((p,i)=>i?ctx.lineTo(...project(p)):ctx.moveTo(...project(p)))}
 if(fill){ctx.fillStyle=fill;ctx.fill('evenodd')}
 if(stroke){ctx.strokeStyle=stroke;ctx.lineWidth=width;ctx.stroke()}
}
function label(text,x,y,color,size=12,bold=false){
 ctx.textAlign='center';ctx.font=(bold?'600 ':'')+size+'px sans-serif';ctx.fillStyle=color;ctx.fillText(text,x,y)
}
function draw(){
 const box=canvas.getBoundingClientRect(),d=window.devicePixelRatio||1
 W=box.width;H=box.height
 canvas.width=W*d;canvas.height=H*d;ctx.scale(d,d)
 scale=Math.min(W/((east-west)*1.14),H*.77/((north-south)*1.34))*zoom
 ctx.fillStyle='#cddff4';ctx.fillRect(0,0,W,H)
 const [a,b]=project([west,north]),[c,e]=project([east,south])
 ctx.fillStyle='#bad6f3';ctx.fillRect(a,b,c-a,e-b)
 coast.forEach((layer,i)=>layer.forEach(p=>line(p,['#c6def7','#d3e7fc','#e3f0fe','#faf9f5'][i],i===3?'#95b4cf':null)))
 renderLayer()
 ctx.setLineDash([3,5])
 const spacing=scale>150?.5:scale>65?1:scale>30?2:5
 for(let i=-10;i<=41;i+=spacing){
   line([[[i,30],[i,49]]],null,'#5985af44',.7)
   const x=project([i,0])[0];if(x>40&&x<W-150)label(i+'°',x,H-13,'#517598',10)
 }
 for(let i=30;i<=49;i+=spacing){
   line([[[-10,i],[41,i]]],null,'#5985af44',.7)
   label(i+'°N',22,project([0,i])[1]-4,'#517598',10)
 }
 ctx.strokeStyle='#5a86b7';ctx.lineWidth=1;ctx.strokeRect(a,b,c-a,e-b);ctx.setLineDash([])
 if(scale>30)for(let [name,x,y] of [['西 班 牙',.45,41.35],['撒 丁 岛',9.05,40.16],['西 西 里 岛',14.25,37.58],['科西嘉岛',9.12,42.44],['意 大 利',14.82,41.55],['阿 尔 及 利 亚',5.8,36.28]])label(name,...project([x,y]),'#687d96',12,true)
 if(scale>30)for(let [name,x,y] of [['地   中   海',6.25,38.5],['第 勒 尼 安 海',12.33,39.9],['巴利阿里海',3.94,40.45]]){
   label(name,...project([x,y]),'#5c85ad',W<600?11:15)
 }
 if(W>520&&scale>30)for(let [name,x,y,dir] of towns){
   let [u,v]=project([x,y]);ctx.beginPath();ctx.arc(u,v,2.6,0,7);ctx.fillStyle='#768aa1';ctx.fill()
   label(name,u,v+(dir===1?17:-9),'#476685',11)
 }
 if(track.length){
   ctx.lineJoin='round';line([track],null,'white',6);line([track],null,'#2166ad',3.6)
   for(const p of track.slice(1,-1)){
    ctx.beginPath();ctx.arc(...project(p),3,0,7);ctx.fillStyle='white';ctx.fill();ctx.strokeStyle='#2464a2';ctx.lineWidth=1.7;ctx.stroke()
   }
 }
 drawComparison()
 if(overlays.length)return
 for(let i=0;i<2;i++){
   if(!$('p'+(i*2))?.value||!$('p'+(i*2+1))?.value)continue
   const [x,y]=project([+$('p'+(i*2+1)).value,+$('p'+(i*2)).value])
   ctx.save();ctx.translate(x,y)
   ctx.fillStyle=i?'#1e416b':'#3078c4';ctx.shadowColor='#12396555';ctx.shadowBlur=6
   ctx.beginPath();ctx.moveTo(0,0);ctx.bezierCurveTo(-4,-6,-15,-14,-15,-24);ctx.arc(0,-24,15,Math.PI,2*Math.PI);ctx.bezierCurveTo(15,-14,4,-6,0,0);ctx.fill();ctx.strokeStyle='white';ctx.lineWidth=2;ctx.stroke();ctx.shadowBlur=0
   label(i?'B':'A',0,-19,'white',15,true);ctx.restore()
 }
 let km=[1,2,5,10,20,50,100,200].filter(n=>n*scale/85<100).pop()||1
 ctx.strokeStyle='#395979';ctx.lineWidth=1.6;ctx.beginPath();ctx.moveTo(18,H-24);ctx.lineTo(18,H-19);ctx.lineTo(18+km*scale/85,H-19);ctx.lineTo(18+km*scale/85,H-24);ctx.stroke()
 label(km+' km',18+km*scale/170,H-29,'#395979',11)
}
function fit(){zoom=1;cx=(east+west)/2;cy=(north+south)/2;draw()}
function magnify(f,x=W/2,y=H/2){
 const [lon,lat]=locationAt(x,y),old=zoom;zoom=Math.max(1,Math.min(32,zoom*f))
 cx=lon-(lon-cx)*old/zoom;cy=lat-(lat-cy)*old/zoom
 if(zoom===1)fit();else draw()
}
$('plus').onclick=()=>magnify(1.5);$('minus').onclick=()=>magnify(1/1.5);$('fit').onclick=fit
canvas.onwheel=ev=>{ev.preventDefault();magnify(ev.deltaY<0?1.25:.8,ev.offsetX,ev.offsetY)}
canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);drag=[e.offsetX,e.offsetY,cx,cy]}
canvas.onpointermove=e=>{
 const x=e.offsetX,y=e.offsetY
 if(drag){cx=Math.min(east,Math.max(west,drag[2]-(x-drag[0])/scale));cy=Math.min(north,Math.max(south,drag[3]+(y-drag[1])*.77/scale));draw()}
 let [lon,lat]=locationAt(x,y);$('cursor').textContent=lat.toFixed(4)+'° N   '+Math.abs(lon).toFixed(4)+'° '+(lon<0?'W':'E')
}
canvas.onpointerleave=()=>{$('cursor').textContent=''}
canvas.onpointercancel=()=>drag=null
canvas.onpointerup=e=>{
 if(drag&&Math.hypot(e.offsetX-drag[0],e.offsetY-drag[1])<5&&pick>=0){
   cx=drag[2];cy=drag[3];const [x,y]=locationAt(e.offsetX,e.offsetY)
   if(x>=west&&x<=east&&y>=south&&y<=north){setPoint(pick,x,y)}
   else $('hint').textContent='请在虚线范围内选择海上位置'
 }
 drag=null
}
fetch('/coast.json').then(r=>r.json()).then(data=>{coast=data;draw()})
new ResizeObserver(draw).observe(canvas)

let overlays=[], quality=null
const rasters={}
for(const key of ['depth','coverage']){
 const img=new Image()
 img.onload=()=>{
  const layer=document.createElement('canvas')
  layer.width=img.width;layer.height=img.height
  const g=layer.getContext('2d')
  g.drawImage(img,0,0)
  rasters[key]={layer,g,raw:g.getImageData(0,0,img.width,img.height).data}
  draw()
 }
 img.src='/'+key+'.png'
}
function renderLayer(){
 const key=$('layer').value,r=rasters[key]
 $('legend').hidden=!key
 if(!key||!r||!rasterBounds)return
 const bounds=rasterBounds[key]
 if(key==='depth'){
  const limit=parseFloat($('depth').textContent)
  if(r.limit!==limit){
   const img=r.g.createImageData(r.layer.width,r.layer.height)
   for(let i=0;i<r.raw.length;i+=4){
    const z=r.raw[i]*256+r.raw[i+1]
    const color=r.raw[i+2]?[104,119,143,125]:z===65535?[153,64,50,190]:
      z/10<limit?[205,82,47,190]:z<2000?[250,250,255,135]:z<10000?[73,135,202,80]:[41,90,150,118]
    img.data.set(color,i)
   }
   r.g.putImageData(img,0,0);r.limit=limit
  }
  $('legend').textContent='灰色陆地 · 橙红低于 '+limit+' m 或无数据 · 蓝色越深水越深'
 }else{

  $('legend').textContent='任一时次缺测区 · 橙色辅助字段 · 红色必要风场'
 }
 const [x,y]=project(bounds),[right,bottom]=project(bounds.slice(2))
 ctx.save();ctx.imageSmoothingEnabled=false
 ctx.drawImage(r.layer,x,y,right-x,bottom-y);ctx.restore()
}
$('layer').onchange=draw
function drawComparison(){
 for(const [i,job] of overlays.entries()){
  ctx.setLineDash(i?[8,4]:[])
  line([job.points],null,['#17376b','#477bd4','#8363a5'][i],3)
  ctx.setLineDash([])
  for(const pt of [job.points[0],job.points.at(-1)]){
   ctx.fillStyle='#fff';ctx.beginPath();ctx.arc(...project(pt),4,0,7);ctx.fill();ctx.stroke()
  }
 }
 if(quality){
  const [x,y]=project(quality.min_depth_position)
  ctx.beginPath();ctx.arc(x,y,4.5,0,7);ctx.fillStyle='#bc6022';ctx.fill()
  ctx.strokeStyle='white';ctx.lineWidth=1.6;ctx.stroke()
  ctx.fillStyle='#fff';ctx.fillRect(x-32,y+7,64,19)
  label('最浅点',x,y+21,'#9c4e1a',11)
 }
}
