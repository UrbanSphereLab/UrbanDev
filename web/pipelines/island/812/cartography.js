// Orthographic planning document, independent of the perspective cameras.
const W=2160,H=1215,scale=.64,detailZoom=10
const X=x=>W/2+x*scale, Y=y=>H/2-y*scale
export const uses={apartment:'公寓',house:'住宅',shop:'商铺',market:'市场',office:'办公楼',workshop:'工场',warehouse:'货仓',hotel:'旅馆',school:'学校',clinic:'诊所',civic:'市政厅',cafe:'咖啡馆'}
const palette={school:'#c87f4e',clinic:'#c36045',civic:'#d1984c',market:'#da9545',shop:'#cd9758',office:'#52656c',warehouse:'#717f88',workshop:'#747889',hotel:'#b97b58',cafe:'#c6895a'}
function relief({n,size,heights:z}){
  const sheet=document.createElement('canvas')
  sheet.width=W;sheet.height=H
  const ctx=sheet.getContext('2d'), pixels=ctx.createImageData(W,H)
  const step=(n-1)/size/scale
  for(let j=0;j<H;j++){
    const v=(n-1)/2+(H/2-j)*step,y=Math.floor(v),fy=v-y
    for(let i=0;i<W;i++){
      const u=(n-1)/2+(i-W/2)*step,x=Math.floor(u),fx=u-x
      const p=4*(j*W+i),k=x+y*n
      const inside=x>=0&&x<n-1&&y>=0&&y<n-1
      const a=inside?z[k]:-22,b=inside?z[k+1]:-22,c=inside?z[k+n]:-22,d=inside?z[k+n+1]:-22
      // Match the two triangles used for elevation sampling in land.py.
      const h=fx+fy<1?a*(1-fx-fy)+b*fx+c*fy:d*(fx+fy-1)+c*(1-fx)+b*(1-fy)
      const shore=Math.exp(-Math.abs(h)*.16),height=Math.max(0,h)
      const slope=Math.min(35,Math.max(-50,((b-c)*17)))
      const tint=h<0?0:slope+(h%10<.18?-22:0)
      const grain=((Math.imul(i+307*j,2654435761)>>>23)%11)-5
      const light=grain+tint
      pixels.data[p]=h<0?15+58*shore+grain*.25:217-height*1.45+light+22*shore
      pixels.data[p+1]=h<0?54+90*shore+grain*.25:217-height*.88+light+14*shore
      pixels.data[p+2]=h<0?65+85*shore+grain*.25:181-height*.73+light+10*shore
      pixels.data[p+3]=255
    }
  }
  ctx.putImageData(pixels,0,0)
  return sheet
}
function path(ctx,road,color,width){
  ctx.beginPath()
  for(const [x,y] of road.points)ctx.lineTo(X(x),Y(y))
  ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke()
}
export function cartography(city){
  const base=relief(city.terrain)
  const links=new Map(city.roads.map(r=>[r.id,r]))
  const sites=new Map(city.lots.map(l=>[l.id,l]))
  const districts=new Map(city.districts.map(d=>[d.id,d]))
  function draw(canvas,month,transit=false,pick=null,view=null){
    const ctx=canvas.getContext('2d')
    const focus=view?.focus, zoom=focus?detailZoom:1
    ctx.save()
    if(focus){
      ctx.fillStyle='#0f3641';ctx.fillRect(0,0,W,H)
      ctx.translate(W/2,H/2)
      ctx.scale(zoom,zoom)
      ctx.translate(-X(focus.x),-Y(focus.y))
    }
    ctx.drawImage(base,0,0)
    ctx.lineJoin=ctx.lineCap='round'
    const roads=city.roads.filter(r=>r.month<=month)
    for(const r of roads)path(ctx,r,'#697769',r.width*scale+2/zoom)
    for(const r of roads)path(ctx,r,'#fff9dd',r.width*scale)
    // Show service only once its entire route is open. A common trunk should
    // not silently take the colour of the last route in the input array.
    const service=new Map()
    for(const t of city.transit){
      if(t.month>month)continue
      for(const id of t.roads)service.set(id,(service.get(id)||0)+1)
    }
    for(const [id,count] of service){
      const r=links.get(id)
      if(!view&&r&&r.month<=month)path(ctx,r,count>1?'#a14127':'#096969',count>1?5:3)
    }
    for(const l of city.lots){
      if(l.month>month)continue
      ctx.save();ctx.translate(X(l.x),Y(l.y));ctx.rotate(-l.yaw)
      const w=l.w*scale,d=l.d*scale
      ctx.fillStyle=palette[l.kind]||'#ede5cd'
      ctx.strokeStyle='#665844';ctx.lineWidth=.85/zoom
      ctx.fillRect(-w/2,-d/2,w,d);ctx.strokeRect(-w/2,-d/2,w,d)
      ctx.restore()
      if(l.month===month&&!transit&&!view){
        ctx.beginPath();ctx.arc(X(l.x),Y(l.y),12,0,Math.PI*2)
        ctx.strokeStyle='#cf4817';ctx.lineWidth=3;ctx.stroke()
      }
    }
    ctx.restore()
    const px=x=>W/2+(x-(focus?.x||0))*scale*zoom
    const py=y=>H/2-(y-(focus?.y||0))*scale*zoom
    if(view)view.paint(ctx,px,py,scale*zoom)
    if(month&&!focus){
      ctx.font='600 20px "Microsoft YaHei",sans-serif';ctx.textAlign='center'
      for(const d of city.districts){
        if(!roads.some(r=>[r.points[0],r.points.at(-1)].some(([x,y])=>x===d.x&&y===d.y)))continue
        const x=X(d.x),y=Y(d.y)
        ctx.fillStyle='#10342ee0';ctx.fillRect(x-32,y-18,64,32)
        ctx.fillStyle='#fffdf4';ctx.fillText(d.name,x,y+5)
      }
    }
    if(pick){
      ctx.beginPath();ctx.arc(px(pick.x),py(pick.y),focus?84:22,0,Math.PI*2)
      ctx.strokeStyle='#a93114';ctx.lineWidth=5;ctx.stroke()
    }
    ctx.textAlign='left';ctx.fillStyle='#e7f4e9';ctx.font='24px "Microsoft YaHei",sans-serif'
    if(transit)ctx.fillText('潮湾  /  青色单线 · 赭色共线',48,64)
    ctx.fillRect(W-205,115,scale*200,3)
  }
  function find(x,y,month,focus=null){
    if(focus){
      x=(X(focus.x)+(x-.5)*W/detailZoom)/W
      y=(Y(focus.y)+(y-.5)*H/detailZoom)/H
    }
    let nearest,margin=3
    for(const l of city.lots){
      if(l.month>month)continue
      const dx=x*W-X(l.x),dy=y*H-Y(l.y),c=Math.cos(l.yaw),s=Math.sin(l.yaw)
      const gap=Math.max(Math.abs(c*dx-s*dy)-l.w*scale/2,Math.abs(s*dx+c*dy)-l.d*scale/2)
      if(gap<=0)return l
      if(gap<margin){nearest=l;margin=gap}
    }
    return nearest
  }
  function crop(canvas,source,item){
    const ctx=canvas.getContext('2d'),w=canvas.width,h=canvas.height
    // An event refers to a market by site id. It carries no screen position.
    const site=sites.get(item.site)
    if(!site||site.district!==item.district)throw Error('Unknown event site')
    const x=X(site.entrance[0]),y=Y(site.entrance[1])
    const left=Math.max(0,Math.min(W-w,x-w/2))
    const top=Math.max(0,Math.min(H-h,y-h/2))
    ctx.drawImage(source,left,top,w,h,0,0,w,h)
    ctx.beginPath();ctx.arc(x-left,y-top,26,0,Math.PI*2);ctx.strokeStyle='#b03d16';ctx.lineWidth=6;ctx.stroke()
    const name=districts.get(item.district).name
    const label=item.kind==='sell'?districts.get(item.source).name+' → '+name:name
    ctx.fillStyle='#132e29';ctx.fillRect(24,h-84,384,60)
    ctx.font='28px "Microsoft YaHei",sans-serif';ctx.fillStyle='#fff'
    ctx.fillText(label+'  /  '+item.site,48,h-44)
  }
  return {draw,find,crop}
}
