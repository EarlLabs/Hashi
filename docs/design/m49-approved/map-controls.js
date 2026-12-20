/* The camera changes the view; node positions remain in diagram coordinates. */
const camera={x:0,y:0,k:1},minZoom=.45,maxZoom=2.5;
const sampleDevices=[
  {id:'device-mac',user:'ada',name:'Ada’s Mac',role:'Device',address:'Happ · macOS',color:'#7652a6',report:{app:'Happ',os:'macOS',protocol:'XHTTP',entry:'entry',exit:'ams',hop:'XHTTP',stamp:'15:23:51'}},
  {id:'device-phone',user:'mira',name:'Mira’s phone',role:'Device',address:'Xray · Android',color:'#af5715',report:{app:'v2rayNG (Xray)',os:'Android',protocol:'VLESS / REALITY',entry:null,exit:'fra',stamp:'15:23:55'}}
];
const demoPresence={ada:'Online',mira:'Online',lev:'Offline'};
function presenceCell(u){
  const state=demoPresence[u.id]||'Unknown';
  const explanation=state==='Online'?'Connected in the sample snapshot':state==='Offline'?'Device explicitly reported disconnect at 15:18 UTC':'No device report';
  return '<span class="presence '+state.toLowerCase()+'" title="'+explanation+'">'+state+'</span>';
}
function userRouteCell(u){
  const dev=sampleDevices.find(d=>d.user===u.id);if(!dev)return demoPresence[u.id]==='Offline'?'Disconnected':'No report';
  const r=dev.report,stops=[dev.name,...(r.entry?[nodeName(r.entry)]:[]),nodeName(r.exit)];
  return '<a class="user-route" style="--user-color:'+dev.color+'" href="#overview/'+dev.id+'" aria-label="Show '+escapeText(u.name)+' route on the map">'+stops.map(name=>'<span>'+escapeText(name)+'</span>').join('')+'</a><small class="subrow">'+escapeText(r.app+' · '+r.protocol)+'</small>';
}
function reportPairs(n){
  const r=n.report;
  return [['Presence','Online · sample snapshot'],['App',r.app],['Platform',r.os],['Client protocol',r.protocol],['Reported path',(r.entry?nodeName(r.entry)+' → ':'Direct → ')+nodeName(r.exit)],...(r.hop?[['Inter-node transport',r.hop]]:[]),['Sample received',r.stamp+' UTC']];
}
function reportCard(n){return '<strong>'+escapeText(n.name)+'</strong><dl>'+reportPairs(n).map(([k,v])=>'<div><dt>'+escapeText(k)+'</dt><dd>'+escapeText(v)+'</dd></div>').join('')+'</dl><small>Illustrative device and fleet reports</small>'}
function healthCard(n){
  const check=probeStatus(n);
  const fields=[
    ['Provider',n.provider||'Unspecified'],
    ['Country',countryFlag(n.country)+' '+countryName(n.country)],
    ['Health',n.health]
  ];
  const rows=fields.map(([label,value])=>'<div><dt>'+label+'</dt><dd>'+escapeText(value)+'</dd></div>').join('');
  const time=check.time?escapeText(check.time)+' UTC':'—';
  return '<strong>'+escapeText(n.name)+'</strong><dl>'+rows+'<div><dt>Latest check</dt><dd>'+time+'</dd></div></dl>';
}
function updateCamera(){
  const g=document.querySelector('#mapWorld');if(!g)return;
  g.setAttribute('transform','translate('+camera.x+' '+camera.y+') scale('+camera.k+')');
  const label=document.querySelector('#zoomValue');if(label)label.textContent=Math.round(100*camera.k)+'%';
  document.querySelector('#zoomOut').disabled=camera.k<=minZoom+.001;
  document.querySelector('#zoomIn').disabled=camera.k>=maxZoom-.001;
}
function toWorld(p){return {x:(p.x-camera.x)/camera.k,y:(p.y-camera.y)/camera.k}}
function setZoom(next,p,anchor=toWorld(p)){
  camera.k=Math.max(minZoom,Math.min(maxZoom,next));camera.x=p.x-anchor.x*camera.k;camera.y=p.y-anchor.y*camera.k;updateCamera();
}
function fitMap(){
  const pts=Object.values(positions()),xs=pts.map(n=>n.x),ys=pts.map(n=>n.y);
  const x=Math.min(...xs)-78,y=Math.min(...ys)-62,w=Math.max(...xs)+78-x,h=Math.max(...ys)+80-y;
  const k=Math.min(1.3,graphState.width/w,graphState.height/h);
  setZoom(k,{x:graphState.width/2,y:graphState.height/2},{x:x+w/2,y:y+h/2});
}
function mapControls(map){
  const mid=()=>({x:graphState.width/2,y:graphState.height/2});
  $('#zoomIn').onclick=()=>setZoom(camera.k*1.25,mid());
  $('#zoomOut').onclick=()=>setZoom(camera.k/1.25,mid());
  $('#fitMap').onclick=fitMap;
  const toggle=$('#devices');
  toggle.checked=!!graphState.devices;
  toggle.onchange=()=>{
    graphState.devices=toggle.checked;
    if(graphState.selected==='clients'||sampleDevices.some(n=>n.id===graphState.selected)||graphState.selected.startsWith('report-'))graphState.selected='entry';
    $('#reportHint').hidden=!graphState.devices;hideTip();drawGraph();fitMap();
  };
  $('#reportHint').hidden=!graphState.devices;
  const points=new Map();let pinch=null;
  function screen(e){return new DOMPoint(e.clientX,e.clientY).matrixTransform(map.getScreenCTM().inverse())}
  const dist=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y);
  const middle=(a,b)=>({x:(a.x+b.x)/2,y:(a.y+b.y)/2});
  function hideTip(){const tip=$('#deviceTip');if(tip)tip.hidden=true;map.querySelectorAll('.route-lit').forEach(el=>el.classList.remove('route-lit'))}
  function showTip(el){
    const id=el?.dataset.node,dev=sampleDevices.find(d=>d.id===id),n=model.nodes.find(d=>d.id===id)||(id===panelHost.id?panelHost:null);
    hideTip();if(!n&&!dev)return;
    const tip=$('#deviceTip');tip.classList.toggle('node-tip',!!n);tip.innerHTML=n?healthCard(n):reportCard(dev);tip.hidden=false;
    const rect=el.getBoundingClientRect(),area=map.getBoundingClientRect();
    tip.style.left=Math.max(5,Math.min(rect.right-area.left+8,area.width-tip.offsetWidth-5))+'px';
    tip.style.top=Math.max(5,Math.min(rect.top-area.top,area.height-tip.offsetHeight-5))+'px';
    if(dev)map.querySelectorAll('[data-user="'+dev.user+'"]').forEach(el=>el.classList.add('route-lit'));
  }
  map.onpointerover=e=>{if(e.pointerType==='mouse'&&!graphState.drag)showTip(e.target.closest('[data-node]'))};
  map.onpointerout=e=>{if(!e.relatedTarget?.closest?.('[data-node]'))hideTip()};
  map.onfocusin=e=>showTip(e.target.closest('[data-node]'));map.onfocusout=hideTip;
  map.onwheel=e=>{if(!e.ctrlKey&&!e.metaKey&&document.activeElement!==map&&!map.contains(document.activeElement))return;e.preventDefault();hideTip();setZoom(camera.k*Math.exp(-e.deltaY*.0025),screen(e))};
  map.onpointerdown=e=>{
    if(e.button!==0)return;hideTip();map.setPointerCapture(e.pointerId);
    const s=screen(e);points.set(e.pointerId,s);
    if(points.size===2){
      const [a,b]=[...points.values()];pinch={distance:Math.max(1,dist(a,b)),k:camera.k,world:toWorld(middle(a,b))};graphState.drag=null;return;
    }
    const p=toWorld(s),panel=e.target.closest('[data-panel]'),node=e.target.closest('[data-node]'),edge=e.target.closest('[data-edge]'),id=panel?'admin-service':node?.dataset.node||edge?.dataset.edge;
    const kind=panel?'service':e.target.closest('.port')?'port':node?'node':edge?'edge':'pan';
    graphState.drag={id,kind,origin:p,screen:s,p,start:{...positions()[id]},pan:{x:camera.x,y:camera.y},pointer:e.pointerId,moved:false};
    if(kind==='pan')map.focus({preventScroll:true});
  };
  map.onpointermove=e=>{
    if(!points.has(e.pointerId))return;const s=screen(e);points.set(e.pointerId,s);
    if(pinch&&points.size===2){const [a,b]=[...points.values()];setZoom(pinch.k*dist(a,b)/pinch.distance,middle(a,b),pinch.world);return}
    const d=graphState.drag;if(!d||d.pointer!==e.pointerId)return;const p=toWorld(s);
    if(dist(s,d.screen)>4)d.moved=true;if(!d.moved)return;
    if(d.kind==='pan'){camera.x=d.pan.x+s.x-d.screen.x;camera.y=d.pan.y+s.y-d.screen.y;updateCamera();return}
    if(d.kind==='node'){
      const width=graphState.width,height=graphState.height;
      graphState.positions.set(layoutKey()+d.id,{x:(d.start.x+p.x-d.origin.x)/width,y:(d.start.y+p.y-d.origin.y)/height});
    }
    d.p=p;if(d.kind!=='edge')drawGraph(false);
  };
  function finish(e,cancelled){
    points.delete(e.pointerId);if(pinch){if(points.size<2)pinch=null;graphState.drag=null;return}
    const d=graphState.drag;if(!d||d.pointer!==e.pointerId)return;graphState.drag=null;
    if(cancelled){drawGraph(false);return}
    if(d.kind==='port'){
      const p=toWorld(screen(e)),pos=positions(),target=model.nodes.find(n=>n.role==='Leaf'&&Math.abs(pos[n.id].x-p.x)<64&&Math.abs(pos[n.id].y-p.y)<62);
      drawGraph(false);if(target||!d.moved)hopDialog(d.id,target?.id,model.hops.find(w=>w.from===d.id&&w.to===target?.id)?.id);else toast('drop the connector on a leaf');
    }else if(!d.moved&&d.id){
      selectGraph(d.id);
      if(e.pointerType==='touch'&&d.kind==='node'){
        requestAnimationFrame(()=>{if(graphState.selected===d.id)showTip(map.querySelector('[data-node="'+d.id+'"]'))});
      }
    }
    else if(d.kind!=='pan')drawGraph(false);
  }
  map.onpointerup=e=>finish(e,false);map.onpointercancel=e=>finish(e,true);
  map.onkeydown=e=>{
    const delta={ArrowLeft:[40,0],ArrowRight:[-40,0],ArrowUp:[0,40],ArrowDown:[0,-40]}[e.key];
    if(delta){e.preventDefault();camera.x+=delta[0];camera.y+=delta[1];updateCamera();return}
    if(['+','=','-','0'].includes(e.key)){e.preventDefault();if(e.key==='0')fitMap();else setZoom(camera.k*(e.key==='-'?.8:1.25),mid());return}
    if(!['Enter',' '].includes(e.key))return;e.preventDefault();const n=e.target.closest('[data-node]'),w=e.target.closest('[data-edge]');
    if(e.target.closest('[data-panel]'))selectGraph('admin-service');else if(e.target.closest('.port'))hopDialog(n.dataset.node);else if(n||w)selectGraph(n?.dataset.node||w.dataset.edge);
  };
}
