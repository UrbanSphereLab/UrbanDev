import {cartography,uses} from './cartography.js'
import {ledger} from './ledger.js'

const $=s=>document.querySelector(s)
const url=file=>new URL('../../../api/islands/812/town/'+file,location.href)
async function read(file){
  const r=await fetch(url(file),{cache:'no-cache'})
  if(!r.ok)throw Error(file)
  return r.json()
}
const node=(tag,text)=>Object.assign(document.createElement(tag),{textContent:text})
const trades={transit:'交通组',streets:'市政组',housing:'住宅组',commerce:'商贸组',public:'公共服务组',industry:'工业组'}
function construction(city,map,cityHash,hasPlanning){
  const months=city.months
  const chapters=[[0,'海岸与丘陵'],[1,'首批道路'],[3,'第一栋住宅'],[8,'接通公交'],[23,'五线联运'],[46,'街区扩张'],[53,'九线连通'],[97,'路网成形'],[184,'规划建成']]
  const slider=$('#month'), play=$('#play'), sheet=$('#map')
  const events=city.events, phase=$('#chapters'),notes=$('#notes')
  const district=i=>city.districts[i].name
  let tick=0, speed=1, cursor=0, plans=null, view=null, currentLot=null
  slider.max=months
  for(const [m,name] of chapters){
    const b=node('button','')
    b.append(node('small','M'+String(m).padStart(3,'0')),node('span',name))
    b.onclick=()=>{stop();display(m)}
    phase.append(b)
  }
  function showNotes(open){
    notes.hidden=!open
    $('#book').setAttribute('aria-expanded',String(open))
    $('#book').textContent=(open?'－ ':'＋ ')+'施工日志与地块详情'
  }
  $('#book').onclick=()=>showNotes(notes.hidden)
  function display(m,pick){
    cursor=m
    currentLot=pick
    slider.value=m
    const current=events.filter(e=>e.month===m)
    const done=city.lots.filter(l=>l.month<=m).length
    const roads=city.roads.filter(l=>l.month<=m).length
    const line=city.transit.filter(l=>l.month<=m).length
    $('#stamp').textContent='潮湾   /   第 '+m+' 月'
    $('#totals').textContent=roads+' 段路　'+done+' 栋建筑　'+line+' 条公交线'
    $('#news').textContent=m?'本月完成 '+current.length+' 项工程 · 点击规划图中的建筑查地块':'原始地形 · 等高距 10 米'
    const chapter=chapters.findLastIndex(c=>c[0]<=m)
    Array.from(phase.children).forEach((b,i)=>b.setAttribute('aria-current',String(i===chapter)))
    view=plans?.view(m,pick)
    $('.key span').textContent=view?.focus?'20 m':'200 m'
    $('.screen').classList.toggle('focused',!!view?.focus)
    map.draw(sheet,m,false,pick,view)
    $('#selected').textContent=pick?district(pick.district)+' · '+pick.id+' '+uses[pick.kind]:'第 '+m+' 月施工记录'
    $('#explain').textContent=pick?
      pick.road+' 沿线，地坪海拔 '+pick.z.toFixed(1)+' 米。地块 '+pick.w+' × '+pick.d+' 米，共 '+pick.floors+' 层，第 '+pick.month+' 月建成。':
      '两支道路队先接通街区。各区的住宅、商贸、工业和公共服务组根据短缺程度竞标。每月最多六个区同时建楼，施工点数按道路和建筑分账。'
    if(pick&&plans)$('#explain').textContent+=plans.detail(pick)
    $('#events').replaceChildren(...current.map(e=>node('li',district(e.district)+' · '+trades[e.agent.split('-')[0]]+'　'+(e.lot?e.lot+' '+uses[e.kind]:e.road+' 通车')+'　支出 '+e.cost+' 点')))
  }
  function stop(){clearInterval(tick);tick=0;play.textContent='▶ 播放'}
  function start(){
    stop()
    if(cursor===months)display(0)
    play.textContent='Ⅱ 暂停'
    tick=setInterval(()=>{
      display(cursor+1)
      if(cursor===months)stop()
    },350/speed)
  }
  play.onclick=()=>tick?stop():start()
  play.disabled=false
  $('#speed').onclick=e=>{speed=speed===4?1:speed*2;e.target.textContent=speed+'×';if(tick)start()}
  slider.oninput=()=>{stop();display(Number(slider.value))}
  sheet.onclick=e=>{
    const x=e.offsetX/sheet.clientWidth,y=e.offsetY/sheet.clientHeight
    if(view&&plans.hit(x,y))return
    const l=map.find(x,y,cursor,view?.focus)
    if(l&&view)plans.inspect(l)
    else if(l){stop();display(cursor,l);showNotes(true)}
  }
  document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()})
  display(0)
  // The construction archive also works independently, without the optional survey.
  if(!hasPlanning){$('#planning').hidden=true}
  else read('planning.json').then(async data=>{
    if(data.cityHash!==cityHash||data.drainage?.cityHash!==cityHash)return
    const {planning}=await import('./planning.js')
    plans=planning(city,data,(lot,month)=>{
      stop()
      display(month??cursor,lot===undefined?currentLot:lot)
      if(lot)showNotes(true)
    })
    if(currentLot)display(cursor,currentLot)
    else plans.view(cursor)
  }).catch(()=>{$('#planning').hidden=true})
  return lot=>{
    stop();plans?.reset();display(lot.month,lot)
    if(plans)plans.inspect(lot)
    showNotes(true);location.hash='making-of'
  }
}

// The review gateway handles small requests more reliably. Reassemble the
// exact approved PNG before decoding it. There is no reduced preview.
// Keep partial bytes only in this page, keyed by the reviewed view object.
// An interrupted request must not discard the other verified-length parts.
const transfers=new WeakMap()
const block=512*1024
const maxBytes=64*1024*1024
function cancelPhoto(v){
  const t=transfers.get(v)
  if(!t?.job)return
  // Detach synchronously. A rapid return can resume the completed parts even
  // before the old workers finish handling their aborts.
  const job=t.job
  delete t.job
  job.controller.abort()
}

async function loadPhoto(v,onProgress){
  if(v.bytes!=null&&(!Number.isSafeInteger(v.bytes)||v.bytes<=0||v.bytes>maxBytes))throw Error('size')
  if(!globalThis.crypto?.subtle||!/^[a-f0-9]{64}$/.test(v.sha256))throw Error('checksum')
  let t=transfers.get(v)
  if(!t){
    t={raw:null,done:new Set(),bytes:0}
    transfers.set(v,t)
  }
  onProgress(t.bytes?Math.floor(t.bytes*100/t.raw.length):0)
  if(t.job){
    t.job.progress=onProgress
    return t.job.promise
  }
  const job=t.job={controller:new AbortController(),progress:onProgress}
  job.promise=assemble(v,t,job)
  try{return await job.promise}
  finally{if(t.job===job)delete t.job}
}

async function fetchPart(v,i,attempt,signal){
  const req=url(v.bytes>block?v.file+'.'+i+'.bin':v.file)
  req.searchParams.set('v',v.sha256)
  if(attempt)req.searchParams.set('retry',String(attempt))
  const controller=new AbortController()
  const abort=()=>controller.abort()
  signal.addEventListener('abort',abort,{once:true})
  const timer=setTimeout(abort,(attempt+2)*60000)
  try{
    const response=await fetch(req,{signal:controller.signal,cache:attempt?'no-store':'default'})
    if(!response.ok){abort();throw Error('chunk')}
    const part=new Uint8Array(await response.arrayBuffer())
    controller.signal.throwIfAborted()
    if(!part.length||part.length>maxBytes||(v.bytes&&part.length!==Math.min(block,v.bytes-i*block)))throw Error('length')
    return part
  }finally{
    clearTimeout(timer)
    signal.removeEventListener('abort',abort)
  }
}

async function assemble(v,t,job){
  const signal=job.controller.signal
  const parts=v.bytes?Math.ceil(v.bytes/block):1
  let next=0
  async function worker(){
    while(next<parts){
      signal.throwIfAborted()
      const i=next++
      if(t.done.has(i))continue
      let part
      for(let attempt=0;attempt<3;attempt++){
        try{part=await fetchPart(v,i,attempt,signal);break}
        catch{signal.throwIfAborted()}
      }
      if(!part)continue
      signal.throwIfAborted()
      t.raw??=new Uint8Array(v.bytes??part.length)
      t.raw.set(part,i*block)
      t.done.add(i)
      t.bytes+=part.length
      job.progress(Math.floor(t.bytes*100/t.raw.length))
    }
  }
  await Promise.all(Array.from({length:4},worker))
  signal.throwIfAborted()
  if(t.done.size!==parts||t.bytes!==t.raw.length)throw Error('incomplete')
  const value=new Uint8Array(await crypto.subtle.digest('SHA-256',t.raw))
  signal.throwIfAborted()
  transfers.delete(v)
  if(Array.from(value,b=>b.toString(16).padStart(2,'0')).join('')!==v.sha256)throw Error('checksum')
  return URL.createObjectURL(new Blob([t.raw],{type:'image/png'}))
}

function cafeView(v){
  return v.scope==='block_views' && /^block-(?:cafe|coffee)(?:-[a-f0-9]{16})?\.png$/.test(v.file)
}

function timberView(v){
  return v.scope==='block_views' && /^block-(?:timber|ramp)(?:-[a-f0-9]{16})?\.png$/.test(v.file)
}

function homeView(v){
  return v.scope==='block_views' && /^block-(?:home|entrywalk)(?:-[a-f0-9]{16})?\.png$/.test(v.file)
}

function viewRecord(v){
  if(v.scope!=='block_views' || !/^block-[a-z]+(?:-[a-f0-9]{16})?\.png$/.test(v.file))return ''
  const stoop=/^block-stoop(?:-[a-f0-9]{16})?\.png$/.test(v.file)
  const where=stoop?'潮心区 L0043':homeView(v)?'潮心区 R0103 · L0151':timberView(v)?'潮心区 R0121 · L0382':cafeView(v)?'潮心区 R0119 · L0299':'潮心区工场街区'
  const origin=stoop?'工场入口取材自美国旧金山恶魔岛 Electric Shop 的两张实拍照片。':
    homeView(v)?'部分素材来自 Poly Haven，采样地点未核实。窗帘为程序建模。':
    timberView(v)?'纹理来自 Poly Haven，采样地点未核实。':
    cafeView(v)?'红砖、木纹和路面沥青取自 Poly Haven，采样城市与街区未核实。':''
  const stamp=[v.receiptHash,v.reviewHash].every(s=>typeof s==='string'&&/^[a-f0-9]{64}$/.test(s))
    ?'　拍摄回执 '+v.receiptHash.slice(0,12)+' · 质检记录 '+v.reviewHash.slice(0,12):''
  return '当前机位 · '+v.label+'　'+where+'为虚构地点。'+origin+'仅此张原图通过静帧审核。'+stamp
}

function overview(city,map,media){
  const photo=$('#photo'),plan=$('#plan'),box=$('#city3d')
  map.draw(plan,city.months,true)
  let zoom=1,x=0,y=0,drag,serial=0,pending
  const verified=new WeakMap()
  function update(){
    const dx=box.clientWidth*(zoom-1)/2,dy=box.clientHeight*(zoom-1)/2
    x=Math.min(dx,Math.max(-dx,x));y=Math.min(dy,Math.max(-dy,y))
    for(const el of [photo,plan])el.style.transform='translate('+x+'px,'+y+'px) scale('+zoom+')'
  }
  function reset(){zoom=1;x=y=0;update()}
  function scale(k){zoom=Math.min(3,Math.max(1,zoom*k));update()}
  box.onpointerdown=e=>{
    if(e.target.closest('button'))return
    box.setPointerCapture(e.pointerId);drag=[e.clientX-x,e.clientY-y]
    e.preventDefault()
  }
  box.onpointermove=e=>{if(drag){x=e.clientX-drag[0];y=e.clientY-drag[1];update()}}
  box.onlostpointercapture=()=>{drag=null}
  box.onwheel=e=>{if(e.ctrlKey||zoom>1||e.deltaY<0){e.preventDefault();scale(e.deltaY<0?1.18:1/1.18)}}
  const buttons=$('#zoom').children
  buttons[0].onclick=()=>scale(1.4);buttons[1].onclick=()=>scale(1/1.4);buttons[2].onclick=reset
  $('#expandCity').onclick=()=>document.fullscreenElement?document.exitFullscreen():$('#scene').requestFullscreen()
  const tabs=$('#cameraTabs'),caption=$('#cameraCaption')
  const views=[...media.views,{label:'公交总图'}]
  for(const v of views){
    const button=node('button',v.label)
    tabs.append(button)
    button.onclick=async()=>{
      if(pending===v)return
      const ticket=++serial
      cancelPhoto(pending)
      pending=v.file?v:null
      if(v.file){
        const progress=n=>{if(ticket===serial)caption.textContent='正在加载 UE 4K 原图 · '+n+'%'}
        let src=verified.get(v)
        try{
          if(!src){
            src=await loadPhoto(v,progress)
            if(ticket!==serial){URL.revokeObjectURL(src);return}
            verified.set(v,src)
          }
          const image=new Image()
          image.src=src
          await image.decode()
          if(image.naturalWidth!==v.width||image.naturalHeight!==v.height)throw Error('size')
        }catch{
          if(ticket!==serial)return
          if(src)URL.revokeObjectURL(src)
          verified.delete(v)
          caption.textContent='未能载入完整原图，点击机位重试。'
          return
        }finally{if(ticket===serial)pending=null}
        if(ticket!==serial)return
        photo.alt='812 号岛 · 虚构街景 UE 静帧 · '+v.label
        photo.src=src
      }
      photo.hidden=!v.file;plan.hidden=Boolean(v.file)
      const record=$('#viewRecord')
      record.textContent=viewRecord(v)
      record.hidden=!record.textContent
      $('#streetSources').hidden=record.hidden
      reset()
      for(const b of tabs.children)b.setAttribute('aria-pressed',String(b===button))
      caption.textContent=v.scope==='block_views'?'潮心区'+(homeView(v)?' L0151 · R0103':timberView(v)?' L0382 · R0121':cafeView(v)?' L0299 · R0119':'')+' · '+v.label+' · 虚构街景 · UE 5.6 实机渲染静帧 · '+v.width+' × '+v.height+' · 仅此机位通过质检':v.file?'潮心区 L0043 · UE 5.6 实机取景 · '+v.width+' × '+v.height+' · 旧金山恶魔岛 Electric Shop · 仅闭合门扇局部，整面外墙仍在返修':'第 '+city.months+' 月 · 等高线与公交走廊 · 青色单线，赭色共线'
    }
  }
  tabs.lastElementChild.click()
  if(media.views.length)tabs.firstElementChild.click()
}

function library(city,inspect,hasCafe,hasTimber,hasHome){
  const area=$('#district'),kind=$('#kind'),query=$('#search')
  area.add(new Option('所有街区',''));kind.add(new Option('全部用途',''))
  for(const d of city.districts)area.add(new Option(d.name,String(d.id)))
  for(const [id,name] of Object.entries(uses))kind.add(new Option(name,id))
  const style={glass:'玻璃幕墙',brick:'砖墙',render:'抹灰',steel:'钢构',limestone:'石灰岩',concrete:'混凝土',timber:'木饰面'}
  let page=0
  function render(){
    const list=city.lots.filter(l=>(!area.value||l.district===Number(area.value))&&(!kind.value||l.kind===kind.value)&&
      (l.id+' '+l.road).includes(query.value.toUpperCase().trim()))
    const last=Math.max(0,Math.ceil(list.length/12)-1)
    $('#count').textContent='共 '+list.length+' 处规划地块 · 选择以回到建成当月'
    $('#page').textContent=(page+1)+' / '+(last+1)
    $('#prev').disabled=page===0;$('#next').disabled=page===last
    $('#shelf').replaceChildren(...list.slice(page*12,page*12+12).map(l=>{
      const button=node('button','')
      button.append(node('strong',city.districts[l.district].name+' · '+uses[l.kind]+' '+l.id),
        node('span',style[l.style]+' · '+l.floors+' 层 · '+l.road),
        node('span',l.id==='L0043'?'入口采样 · 美国旧金山恶魔岛':
          hasHome&&l.id==='L0151'?'虚构住宅 · 纹理采样地未核实':
          (hasCafe&&l.id==='L0299')||(hasTimber&&l.id==='L0382')?'虚构店面 · 素材采样地未核实':'模拟地块 · 无实拍绑定'),
        node('span','第 '+l.month+' 月建成 ↗'))
      button.onclick=()=>inspect(l)
      return button
    }))
  }
  $('#prev').onclick=()=>{page--;render()};$('#next').onclick=()=>{page++;render()}
  area.onchange=kind.onchange=query.oninput=()=>{page=0;render()}
  render()
}

async function main(){
  const [city,offline,media]=await Promise.all(['city.json','offline.json','media.json'].map(read))
  if(city.seed!==812||city.months!==184||offline.modelEvidence!==false||offline.cityHash!==media.cityHash)throw Error('version')
  const live=media.match?await read('match.json'):null
  if(live&&(!live.modelEvidence||live.cityHash!==offline.cityHash))throw Error('match')
  const map=cartography(city)
  $('#intro').textContent='潮湾是虚构岛，实拍原型仅用于建筑取材。岛中山脊最高约 74 米。42 个规则智能体从空岛开始铺路和施工，拖动时间轴查看 184 个月的规划变化。'
  $('#data').href=url('city.json');$('#controls').href=url('offline.json')
  ledger(offline,live,city)
  if(media.blocked){
    const summary=node('p','首轮已暂停。网关返回预算超限、超时或连接失败，11 个模型共 220 席均无有效决策。脚本对照单独展示。')
    $('#model-report').closest('.section-title').after(summary)
  }
  const inspect=construction(city,map,media.cityHash,media.planning)
  overview(city,map,media)
  const hasCafe=media.views.some(cafeView)
  const hasTimber=media.views.some(timberView)
  const hasHome=media.views.some(homeView)
  library(city,inspect,hasCafe,hasTimber,hasHome)
  if(hasHome){
    $('#homeSources').hidden=false
    $('#homeEntry').hidden=false
    $('#homeSourceLink').onclick=()=>{$('#sources').open=true}
    $('#visitHome').onclick=()=>inspect(city.lots.find(l=>l.id==='L0151'))
  }
  if(hasTimber){
    $('#timberSources').hidden=false
    $('#timberEntry').hidden=false
    $('#timberSourceLink').onclick=()=>{$('#sources').open=true}
    $('#visitTimber').onclick=()=>inspect(city.lots.find(l=>l.id==='L0382'))
  }
  if(hasCafe){
    $('#cafeSources').hidden=false
    $('#cafeEntry').hidden=false
    $('#cafeSourceLink').onclick=()=>{$('#sources').open=true}
    $('#visitCafe').onclick=()=>inspect(city.lots.find(l=>l.id==='L0299'))
  }
  $('#sourceLink').onclick=()=>{$('#sources').open=true}
  $('#visitLot').onclick=()=>inspect(city.lots.find(l=>l.id==='L0043'))
  $('#study').textContent=media.views.length?'仅展示通过独立审查的 UE 机位。街区整体验收仍在进行。':'本仓库未附 UE 渲染图。'
  for(const button of document.querySelectorAll('[data-task]')){
    const kind=button.dataset.task
    const record=offline.events.find(e=>e.kind===kind)
    if(record)map.crop(button.parentNode.querySelector('canvas'),$('#plan'),record)
    button.onclick=()=>document.dispatchEvent(new CustomEvent('island-task',{detail:kind}))
  }
  if(location.hash)document.getElementById(location.hash.slice(1))?.scrollIntoView()
}
main().catch(()=>{$('#intro').textContent='本次建设档案暂未完整载入，请刷新重试。'})
