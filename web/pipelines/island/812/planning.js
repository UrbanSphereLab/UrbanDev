// Optional planning annotations for the construction canvas, in east/north metres.
const color={water:'#006aa1',green:'#317c35',ditch:'#008279',risk:'#a23820',access:'#732c78'}
const hectares=p=>(p.catchmentM2/10000).toFixed(2)+' 公顷'
function paintLayer(ctx,X,Y,scale,layers,rows,focus){
  ctx.save()
  ctx.lineJoin=ctx.lineCap='round'
  const hits=[]
  function point(p,style,r,shape){
    const x=X(p.x),y=Y(p.y)
    if(x<-r||y<-r||x>ctx.canvas.width+r||y>ctx.canvas.height+r)return
    ctx.beginPath()
    if(shape==='square')ctx.rect(x-r,y-r,r*2,r*2)
    else if(shape==='triangle'){
      ctx.moveTo(x,y-r);ctx.lineTo(x+r,y+r);ctx.lineTo(x-r,y+r);ctx.closePath()
    }else ctx.arc(x,y,r,0,Math.PI*2)
    ctx.fillStyle=style;ctx.fill()
    ctx.lineWidth=2;ctx.strokeStyle='#fffef2';ctx.stroke()
    hits.push({p,x,y,r:Math.max(14,r)})
  }
  function line(row,style,width){
    ctx.beginPath()
    for(const [x,y] of row.points)ctx.lineTo(X(x),Y(y))
    ctx.lineWidth=width+3;ctx.strokeStyle='#fffef5ac';ctx.stroke()
    ctx.lineWidth=width;ctx.strokeStyle=style;ctx.stroke()
  }
  if(focus&&layers.has('access')){
    for(const path of rows.approaches){
      ctx.fillStyle=path.mode==='lift_required'?'#ccae79':'#f6ede0'
      ctx.lineWidth=1.5;ctx.strokeStyle='#5a3b60'
      for(const outline of path.outlines){
        ctx.beginPath()
        for(const [x,y] of outline)ctx.lineTo(X(x),Y(y))
        ctx.closePath();ctx.fill();ctx.stroke()
      }
    }
  }
  if(layers.has('green')){
    for(const p of rows.reserves)point(p,color.green+'b8',p.radiusM*scale)
  }
  if(layers.has('water')){
    for(const p of rows.streams)line(p,color.water,p.catchmentM2>100000?6:4)
    for(const p of rows.outlets)point(p,color.water,8)
  }
  if(layers.has('ditch')){
    for(const p of rows.diversions){
      line(p,color.ditch,Math.max(6,p.widthM*scale))
      const mid=Math.floor(p.points.length/2), [x,y]=p.points[mid], [a,b]=p.points[mid-1]
      ctx.save();ctx.translate(X(x),Y(y));ctx.rotate(Math.atan2(b-y,x-a))
      ctx.beginPath();ctx.moveTo(-10,-7);ctx.lineTo(6,0);ctx.lineTo(-10,7)
      ctx.strokeStyle='#fbfff8';ctx.lineWidth=3;ctx.stroke();ctx.restore()
      for(const spot of p.crossings)point(spot,color.ditch,8,'square')
    }
  }
  if(layers.has('risk'))for(const p of rows.risks)point(p,color.risk,8,'triangle')
  if(layers.has('access'))for(const p of rows.access)point(p,color.access,8,p.lift?'square':'circle')
  if(focus){
    ctx.textAlign='center'
    ctx.font='600 26px "Microsoft YaHei",sans-serif'
    ctx.fillStyle='#142e29'
    ctx.fillRect(X(focus.x)-110,Y(focus.y)-136,220,41)
    ctx.fillStyle='#fff'
    ctx.fillText(focus.id||focus.label,X(focus.x),Y(focus.y)-106)
  }
  ctx.restore()
  return hits
}

export function planning(city,data,redraw){
  const panel=document.querySelector('#planning'),hint=panel.querySelector('#planHint')
  const buttons=panel.querySelectorAll('[data-layer]'),sites=panel.querySelectorAll('[data-site]')
  const {drainage:d,paths,lifts}=data
  if(!d?.summary||![d.streams,d.outlets,d.risks,d.reserves,d.diversions,paths,lifts].every(Array.isArray))
    throw Error('Incomplete supplementary plans')
  const lots=new Map(city.lots.map(l=>[l.id,l]))
  const summary=d.summary
  const steep=new Map(paths.map(p=>[p.id,p]))
  const lift=new Set(lifts)
  const access=[]
  for(const lot of city.lots){
    if(!steep.has(lot.id)&&!lift.has(lot.id))continue
    const pos=steep.get(lot.id)?.maxGradeAtCm
    // UE's local axes are east and south in centimetres.
    const [x,y]=pos?[pos[0]/100,-pos[1]/100]:lot.entrance
    access.push({id:lot.id,month:lot.month,x,y,lift:lift.has(lot.id)})
  }
  const layers=new Set()
  let focus=null,hits=[],cursor=0
  function detail(p){
    const parts=[]
    const risk=d.risks.find(r=>r.id===p.id)
    if(risk)parts.push('天然汇流经过此处，上游汇水面积约 '+hectares(risk)+'。')
    const ditch=d.diversions.find(r=>r.lotIds.includes(p.id)||r.roadIds.includes(p.id))
    if(ditch)parts.push('拟沿 '+ditch.id+' 疏导 '+Math.round(ditch.lengthM)+' 米，沟底落差约 '+ditch.fallM.toFixed(1)+' 米。'+
      (ditch.roadIds.length?ditch.roadIds.join('、')+' 过路衔接待复核。':''))
    if(risk&&!ditch&&d.risks.some(r=>r.id===lots.get(p.id)?.road))
      parts.push('临街道路 '+lots.get(p.id).road+' 也与汇流线相交，需联合复核选址和过路排水。')
    const path=data.approaches?.[p.id]
    if(path){
      const type={straight:'直连步道',return:'折返步道',lift_required:'升降平台外侧步道'}[path.mode]
      const height=path.riseCm==null?'':('门口比路缘'+(path.riseCm>=0?'高':'低')+Math.abs(path.riseCm).toFixed(1)+' 厘米。')
      parts.push(height+type+'最大坡度 '+path.gradePct.toFixed(2)+'%。')
    }
    const slope=steep.get(p.id)
    if(slope)parts.push('坡面超过 8.33% 的设计目标，需调整。')
    if(lift.has(p.id))parts.push('入口高差待解决，已预留升降平台位置。')
    return parts.join('')
  }
  function reset(){
    layers.clear();focus=null;hits=[]
  }
  function locate(p){
    focus=p
    redraw(lots.get(p.id)||null,Math.max(cursor,p.month||0))
  }
  function inspect(lot){
    for(const name of Object.keys(color))layers.add(name)
    locate(lot)
  }
  for(const b of sites)b.onclick=()=>inspect(lots.get(b.dataset.site))
  for(const b of buttons)b.onclick=()=>{
    const name=b.dataset.layer
    if(layers.has(name))layers.delete(name)
    else layers.add(name)
    if(!layers.size)reset()
    const showFinal=layers.has(name)&&['risk','access','ditch'].includes(name)&&!cursor
    redraw(undefined,showFinal?city.months:cursor)
  }
  panel.querySelector('#clearLayers').onclick=()=>{reset();redraw(null)}
  function hit(x,y){
    const canvas=document.querySelector('#map')
    let nearest=null,dist=Infinity
    for(const mark of hits){
      const d=Math.hypot(mark.x-x*canvas.width,mark.y-y*canvas.height)
      if(d<=mark.r&&d<dist){nearest=mark.p;dist=d}
    }
    if(nearest)locate(nearest)
    return !!nearest
  }
  function view(m,pick){
    cursor=m
    if(focus&&(m<(focus.month||0)||(pick&&pick.id!==focus.id)))focus=null
    for(const b of buttons)b.setAttribute('aria-pressed',String(layers.has(b.dataset.layer)))
    for(const b of sites)b.setAttribute('aria-pressed',String(focus?.id===b.dataset.site))
    hint.hidden=!layers.size
    panel.querySelector('#clearLayers').disabled=!layers.size
    if(!layers.size)return null
    const rows={
      approaches:focus?city.lots.filter(l=>l.month<=m&&Math.abs(l.x-focus.x)<200&&Math.abs(l.y-focus.y)<130)
        .map(l=>data.approaches?.[l.id]).filter(Boolean):[],
      streams:d.streams,outlets:d.outlets,reserves:d.reserves,
      diversions:d.diversions.filter(r=>r.month<=m),
      risks:d.risks.filter(r=>r.month<=m),access:access.filter(r=>r.month<=m)
    }
    const parts=[]
    if(focus){
      const name=Number.isInteger(focus.district)?city.districts[focus.district].name+' · ':''
      parts.push(name+(focus.id||focus.label)+'　'+(focus.note||detail(focus)))
    }else{
      if(layers.has('water'))parts.push('蓝线为整平前的主要汇流，圆点标出 '+summary.outlets+' 个出海节点。')
      if(layers.has('green'))parts.push('预留 '+summary.detention+' 处调蓄绿地、'+summary.swales+' 处植草沟，合计约 '+summary.reserveM2+' 平方米。')
      if(layers.has('ditch'))parts.push('本月累计 '+rows.diversions.length+' 条截水沟方案，方块处预留过路位置。')
      if(layers.has('risk'))parts.push('本月有 '+rows.risks.length+' 处汇流冲突待复核，全期涉及 '+summary.roadRisks+' 条路、'+summary.lotRisks+' 处地块。')
      if(layers.has('access'))parts.push('本月有 '+rows.access.length+' 处入口待详设。全期 '+steep.size+' 处坡面超标（紫圆），'+lift.size+' 处预留升降平台（紫方）。')
    }
    hint.textContent=parts.join('')+' 点击标记放大。天然汇流仅供选址复核。'
    return {focus,paint(ctx,X,Y,scale){hits=paintLayer(ctx,X,Y,scale,layers,rows,focus)}}
  }
  for(const p of d.outlets){p.label='出海节点';p.note='上游汇水面积约 '+hectares(p)+'。'}
  for(const p of d.reserves){
    p.label=p.kind==='detention'?'调蓄绿地':'植草沟'
    p.note='拟预留半径 '+p.radiusM+' 米，上游汇水面积约 '+hectares(p)+'。'
  }
  for(const ditch of d.diversions)for(const p of ditch.crossings){
    p.note=ditch.id+' 在此预留过路位置，衔接标高待复核。'
  }
  panel.hidden=false
  return {view,hit,reset,detail,inspect}
}
