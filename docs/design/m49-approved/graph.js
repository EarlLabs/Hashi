/* A local diagram editor. A move changes only the layout. Linking opens a review. */
const graphState = { positions: new Map(), selected:'entry', drag:null, width:0, height:0 };
const client = {id:'clients', name:'Clients', role:'Devices', address:'', public:false};
function graphNodes(){return [...(graphState.devices?sampleDevices:[client]),...model.nodes,...(panelPlacement===panelHost.id?[panelHost]:[])]}
function defaultPositions(width, mobile) {
  const endNodes=model.nodes.filter(n=>n.id!=='entry');
  const rows=Math.max(2,endNodes.length);
  const step=155;
  let height=mobile?346+Math.ceil(rows/2)*(step+20):Math.max(385,rows*step+75);
  const pos={};
  if(mobile){
    pos.clients={x:width/2,y:62}; pos.entry={x:width/2,y:212};
    endNodes.forEach((n,i)=>pos[n.id]={x:width*(i%2?.74:.26),y:385+Math.floor(i/2)*(step+20)});
  }else{
    pos.clients={x:width*.15,y:height*.50}; pos.entry={x:width*.47,y:height*.50};
    endNodes.forEach((n,i)=>pos[n.id]={x:width*.83,y:height*(i+0.58)/(rows+.16)});
  }
  if(graphState.devices){
    delete pos.clients;
    sampleDevices.forEach((d,i)=>pos[d.id]=mobile?{x:width*(i?.74:.26),y:64}:{x:width*.15,y:height*(i?.75:.28)});
  }
  if(graphState.devices&&mobile){
    pos.entry={x:width*.26,y:224};pos.fra={x:width*.74,y:224};
    const leaves=endNodes.filter(n=>n.id!=='fra');
    leaves.forEach((n,i)=>pos[n.id]={x:width*(i%2?.74:.26),y:438+Math.floor(i/2)*(step+20)});
    height=438+Math.floor((leaves.length-1)/2)*(step+20)+145;
  }
  if(panelPlacement===panelHost.id){
    if(mobile&&graphState.devices){height+=150;pos[panelHost.id]={x:width/2,y:height-145}}
    else{pos[panelHost.id]=mobile?{x:width*.22,y:208}:{x:width*.48,y:74};if(mobile)pos.entry.x=width*.74}
  }
  return {height,pos};
}
function topology(){
  const view=document.querySelector('#view');
  view.innerHTML='<section class="sheet blueprint"><div class="sheet-head"><div class="sheet-heading"><h3>Fleet topology</h3><span class="counts"></span></div><div class="toolset"><label class="device-toggle"><input id="devices" type="checkbox"> client devices</label><button class="btn btn-secondary" id="resetMap">reset layout</button></div></div><div class="graph-area"><svg id="map" tabindex="0" role="group" aria-label="Interactive fleet topology"></svg><aside id="deviceTip" class="device-tip" hidden></aside><div class="graph-hint">Drag canvas to pan · Drag a node to arrange</div><div class="map-tools"><button id="zoomOut" aria-label="Zoom out">−</button><span id="zoomValue">100%</span><button id="zoomIn" aria-label="Zoom in">+</button><button id="fitMap">fit</button></div></div><div id="reportHint" class="report-hint" hidden>Demo snapshot · 15:24 UTC. Purple · Ada via entry. Orange · Mira direct. Hover or tap to inspect.</div></section><div id="inspect" class="below-map" aria-label="Selected topology item"></div>';
  view.querySelector('.sheet').insertAdjacentHTML('beforeend',['tl','tr','bl','br'].map(c=>'<i aria-hidden="true" class="corner '+c+'"></i>').join(''));
  const legend=document.createElement('div');legend.className='symbol-legend';
  legend.innerHTML=[['Client',iconArtwork(true)],['Entry',gatewaySymbol()],['Leaf',iconArtwork(false)],['Admin panel',panelSymbol()]].map(([label,svg])=>'<span><svg aria-hidden="true" viewBox="-39 -42 79 65">'+svg+'</svg>'+label+'</span>').join('');
  view.querySelector('.graph-area').after(legend);
  view.querySelector('.counts').textContent=(model.nodes.length+(panelPlacement===panelHost.id?1:0))+' hosts · '+model.hops.length+' hops';
  const map=document.querySelector('#map');
  document.querySelector('#resetMap').onclick=()=>{Object.assign(camera,{x:0,y:0,k:1});resetPositions();toast('layout reset')};
  mapControls(map);
  drawGraph();
}
function resetPositions(){
  const before=positions(),width=graphState.width,layout=layoutKey(),goal=defaultPositions(width,width<570);
  graphState.positions.clear();
  if(matchMedia('(prefers-reduced-motion: reduce)').matches){drawGraph();return}
  const began=performance.now();
  function frame(now){
    if(graphState.drag||!document.querySelector('#map')||width!==graphState.width)return;
    const t=Math.min(1,(now-began)/250),weight=1-Math.pow(1-t,3);
    for(const [id,p] of Object.entries(goal.pos)){
      graphState.positions.set(layout+id,{x:(before[id].x+(p.x-before[id].x)*weight)/width,y:(before[id].y+(p.y-before[id].y)*weight)/goal.height});
    }
    drawGraph(false);
    if(t<1)requestAnimationFrame(frame);else graphState.positions.clear();
  }
  requestAnimationFrame(frame);
}
function layoutKey(){return graphState.width<570?'narrow/':'wide/'}
function positions(){
  const base=defaultPositions(graphState.width,graphState.width<570);
  graphState.height=base.height;
  for(const n of graphNodes()){
    const saved=graphState.positions.get(layoutKey()+n.id);
    if(saved)base.pos[n.id]={x:saved.x*graphState.width,y:saved.y*base.height};
  }
  return base.pos;
}
function iconArtwork(device){
  const stroke='#35495d',top='#e5edf3',front='#adc1d2',side='#718da5';
  if(device) return '<g stroke="'+stroke+'" stroke-width="1.7" stroke-linejoin="round"><path fill="'+top+'" d="M-31 -26 Q-32 -28 -29 -29 L17 -33 Q20 -34 21 -31 L23 -3 L-30 2Z"/><path fill="#c2d1df" d="M-25 -24 L16 -28 L18 -7 L-24 -3Z"/><path fill="'+front+'" d="M-30 2 L23 -3 L32 4 L-19 10 L-35 5Z"/><path fill="'+side+'" d="M-35 5 L-19 10 L32 4 L31 8 L-19 14 L-34 9Z"/><path fill="#edf2f5" d="M17 -14 L32 -16 Q34 -16 34 -13 L36 11 L20 14Z"/><path stroke-width="1" d="M23 10 L31 9 M-20 1 L15 -2"/></g>';
  return '<g stroke="'+stroke+'" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path fill="'+top+'" d="M-24 -24 L2 -36 Q4 -37 6 -36 L28 -24 L1 -12Z"/><path fill="'+front+'" d="M-24 -24 L1 -12 L1 19 L-24 6Z"/><path fill="'+side+'" d="M1 -12 L28 -24 L28 6 L1 19Z"/><path fill="none" d="M-24 -14 L1 -2 L28 -14 M-24 -4 L1 8 L28 -4"/><path fill="none" stroke-width="1.2" d="M-19 -16 L-8 -11 M-19 -6 L-8 -1 M-19 4 L-8 9 M7 -11 L20 -17 M7 -1 L20 -7 M7 9 L20 3"/><g fill="#eaf4fb" stroke-width=".8"><circle cx="-4" cy="-10" r="1.3"/><circle cx="-4" cy="0" r="1.3"/><circle cx="-4" cy="10" r="1.3"/></g></g>';
}
function nodeArt(n,p){
  const active=n.id===graphState.selected,device=n.id==='clients'||n.role==='Device';
  const artwork=n.role==='Entry'?gatewaySymbol():n.id===panelHost.id?panelSymbol():iconArtwork(device);
  const inner='translate('+p.x+' '+p.y+')';
  return '<g class="graph-node '+(active?'selected ':'')+(graphState.drag?.id===n.id?'dragging':'')+'" data-node="'+n.id+'" role="button" aria-label="Inspect '+escapeText(n.name)+'" tabindex="0" transform="'+inner+'"><rect x="-66" y="-56" width="132" height="112" rx="8" fill="transparent"/><path class="halo" d="M-48 -31 Q-56 -32 -54 -18 L-54 21 Q-54 28 -45 27 L44 27 Q53 27 53 20 L53 -24 Q53 -32 45 -32" transform="translate(0,-6)" fill="#e3eef6" fill-opacity=".72" stroke="#90aabe" stroke-dasharray="4 4"/><ellipse cx="1" cy="12" rx="35" ry="7" fill="#879bad" opacity=".17"/>'+artwork+(n.id===panelPlacement&&n.id!==panelHost.id?panelBadge():'')+'<text text-anchor="middle" y="44" class="node-name">'+escapeText(n.name)+'</text>'+(device?'<text text-anchor="middle" y="63" class="node-addr">'+escapeText(n.id==='clients'?'devices':n.address)+'</text>':identityText(n))+(n.color?'<circle cx="-39" cy="8" r="5" fill="'+n.color+'"/>':'')+
  (n.role==='Entry'?'<g class="port" tabindex="0" role="button" aria-label="Connect '+escapeText(n.name)+'"><title>Drag to connect a hop</title><circle cx="49" cy="-10" r="15" fill="transparent"/><circle cx="49" cy="-10" r="7" fill="#f3f6f9" stroke="#597ea3"/><path d="M46 -10h6 M49 -13v6" stroke="#416180" stroke-width="1.3"/></g>':'')+'</g>';
}
function wires(){
  const listeners=model.transports.filter(t=>t.enabled&&model.nodes.some(n=>n.id===t.node&&n.role==='Entry'));
  if(graphState.devices){
    const paths=sampleDevices.flatMap(d=>{
      const r=d.report,legs=[{from:d.id,to:r.entry||r.exit,transport:r.protocol}];
      if(r.entry)legs.push({from:r.entry,to:r.exit,transport:r.hop});
      return legs.map((leg,i)=>({...leg,id:'report-'+d.id+'-'+i,device:d.id,user:d.user,color:d.color,reported:true}));
    });
    return [...model.hops.filter(w=>!paths.some(p=>p.from===w.from&&p.to===w.to&&p.transport===w.transport)),...paths];
  }
  return [...listeners.map(t=>({id:'listener-'+t.id,from:'clients',to:t.node,transport:t.name,port:t.port})),...model.hops];
}
function wireArt(w,pos){
  const a=pos[w.from],b=pos[w.to];if(!a||!b)return '';
  const dx=b.x-a.x,dy=b.y-a.y,vertical=Math.abs(dy)>Math.abs(dx)*1.15;
  const sx=vertical?a.x:a.x+Math.sign(dx)*54,ex=vertical?b.x:b.x-Math.sign(dx)*48;
  const sy=vertical?a.y+(dy>0?69:-43):a.y-9,ey=vertical?b.y+(dy>0?-45:68):b.y-9;
  const mx=(sx+ex)/2,my=(sy+ey)/2;
  const path=vertical?'M'+sx+' '+sy+' C'+sx+' '+my+' '+ex+' '+my+' '+ex+' '+ey:'M'+sx+' '+sy+' C'+mx+' '+(sy+1)+' '+(mx+2)+' '+(ey-1)+' '+ex+' '+ey;
  const label=w.reported?w.transport:w.transport+' · '+w.port;const narrow=graphState.width<570;
  const siblings=wires().filter(other=>other.from===w.from&&other.to===w.to);
  const lane=siblings.findIndex(other=>other.id===w.id)-(siblings.length-1)/2;
  const lx=mx+(vertical&&narrow?(w.from==='clients'?55:Math.sign(dx)*18):0),ly=my-(vertical&&w.from==='clients'&&narrow?0:10)+lane*24;
  const isPrivate=model.nodes.find(n=>n.id===w.to)?.public===false;
  const dots=w.reported?'<g fill="'+w.color+'" stroke="#f6f7f8" stroke-width="1.2"><circle cx="'+sx+'" cy="'+sy+'" r="3"/><circle cx="'+ex+'" cy="'+ey+'" r="3"/></g>':'';
  return '<g class="edge" '+(w.reported?'data-user="'+w.user+'" style="--wire:'+w.color+'"':'')+' tabindex="0" data-edge="'+w.id+'" role="button" aria-label="Inspect '+escapeText(w.transport)+' connection"><path d="'+path+'" stroke="transparent" stroke-width="22" fill="none"/><path class="wire" vector-effect="non-scaling-stroke" d="'+path+'" marker-end="url(#arrow)" stroke="'+(w.color||(graphState.selected===w.id?'#294f70':'#678199'))+'" stroke-width="'+(w.reported?1.35:graphState.devices?1.25:2.1)+'" '+(isPrivate&&!w.reported?'stroke-dasharray="6 5"':'')+' fill="none"/>'+dots+'<g transform="translate('+lx+' '+ly+')"><rect x="-52" y="-11" width="104" height="22" rx="3" fill="#f5f7f8" stroke="#c3cdd5"/><text text-anchor="middle" y="4" class="edge-label">'+escapeText(label)+'</text></g></g>';
}
function drawGraph(updateDetails=true){
  const map=document.querySelector('#map');if(!map)return;
  graphState.width=Math.max(250,map.clientWidth);const pos=positions(),h=graphState.height;
  map.setAttribute('viewBox','0 0 '+graphState.width+' '+h);map.style.height=h+'px';
  const d=graphState.drag;
  const guide=d?.kind==='port'&&d.moved?'<path class="graph-link" d="M'+(pos[d.id].x+49)+' '+(pos[d.id].y-10)+' L'+d.p.x+' '+d.p.y+'" stroke="#456b8a" fill="none" stroke-width="2"/>':'';
  map.innerHTML='<defs><marker id="arrow" markerWidth="7" markerHeight="7" refX="5" refY="3" orient="auto" markerUnits="userSpaceOnUse"><path d="M0 0 L6 3 L0 6" fill="none" stroke="#607e96" stroke-width="1.4"/></marker></defs><g id="mapWorld">'+wires().map(w=>wireArt(w,pos)).join('')+guide+graphNodes().map(n=>nodeArt(n,pos[n.id])).join('')+'</g>';
  updateCamera();
  if(updateDetails)inspectGraph();
}
function selectGraph(id){graphState.selected=id;const n=graphNodes().find(n=>n.id===id);const url=n?'#overview/'+id:'#overview';if(location.hash!==url)history.pushState(null,'',url);drawGraph();const item=[...document.querySelectorAll('#map [data-node],#map [data-edge]')].find(el=>(el.dataset.node||el.dataset.edge)===id);item?.focus({preventScroll:true});if(innerWidth<570)document.querySelector('#inspect')?.scrollIntoView({block:'nearest',behavior:'instant'})}
function inspectGraph(){
  const inspect=document.querySelector('#inspect');if(!inspect)return;
  const n=graphNodes().find(n=>n.id===graphState.selected),w=wires().find(w=>w.id===graphState.selected);
  const label=id=>graphNodes().find(n=>n.id===id)?.name||'';
  if(graphState.selected==='admin-service'||n===panelHost){adminDetails(inspect);return}
  if(n?.role==='Device'){inspect.innerHTML='<section class="node-profile client-profile">'+reportCard(n)+'</section>';return}
  if(n&&n.id!=='clients'){nodeProfile(inspect,n,false);return}
  if(w?.reported){inspect.innerHTML='<section class="node-profile client-profile">'+reportCard(sampleDevices.find(d=>d.id===w.device))+'</section>';return}
  if(n){
    inspect.innerHTML='<div class="detail-text"><span class="tag '+(n.public===false&&n.id!=='clients'?'tag-outline':'tag-accent')+'">'+escapeText(n.role)+'</span><b>'+escapeText(n.name)+'</b><span class="quiet">'+(n.id==='clients'?'Client devices':n.public?'Public node':'Private node')+'</span></div><div class="row-actions"></div>';
    const actions=inspect.querySelector('.row-actions');
    if(n.id==='clients')actions.append(action('view users',()=>navigate('users')));
    else{actions.append(action('node details',()=>nodeDetails(n.id)));if(n.role==='Entry')actions.append(action('connect hop',()=>hopDialog(n.id)))}
  }else if(w){
    inspect.innerHTML='<div class="detail-text"><span class="tag tag-accent">'+(w.from==='clients'?'Listener':'Hop')+'</span><b>'+escapeText(label(w.from))+' → '+escapeText(label(w.to))+'</b><span class="mono">'+escapeText(w.transport)+' · '+w.port+'</span></div><div class="row-actions"></div>';
    inspect.querySelector('.row-actions').append(action(w.from==='clients'?'view transports':'edit hop',()=>w.from==='clients'?navigate('transports'):hopDialog(w.from,w.to,w.id)));
  }
}
let resizeTimer;window.addEventListener('resize',()=>{clearTimeout(resizeTimer);resizeTimer=setTimeout(()=>drawGraph(),80)});
