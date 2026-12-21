/* Local prototype data and action flows. No requests, credentials or live operations. */
const tabs={overview:'Overview',users:'Users',nodes:'Nodes',hops:'Hops',routing:'Routing',transports:'Transports',keys:'Keys & configs',audit:'Audit log',settings:'Settings'};
const model={
  nodes:[
    {id:'entry',name:'entry-01',role:'Entry',address:'192.0.2.10',public:true},
    {id:'ams',name:'ams-01',role:'Leaf',address:'198.51.100.24',public:true},
    {id:'hel',name:'hel-02',role:'Leaf',address:'203.0.113.18',public:false,owner:'Ada'},
    {id:'fra',name:'fra-01',role:'Leaf',address:'198.51.100.87',public:false,owner:'Mira'}
  ],
  hops:[{id:'hop1',from:'entry',to:'ams',transport:'XHTTP',port:443},{id:'hop2',from:'entry',to:'hel',transport:'AWG',port:51821}],
  users:[{id:'ada',name:'Ada',links:[{id:'ada-desktop',all:true,ids:[]}]},{id:'mira',name:'Mira',links:[{id:'mira-phone',all:true,ids:[]}]},{id:'lev',name:'Lev',links:[]}],
  transports:[{id:'tr1',node:'entry',name:'XHTTP',port:443,enabled:true},{id:'tr2',node:'ams',name:'XHTTP',port:443,enabled:true},{id:'tr3',node:'fra',name:'REALITY',port:443,enabled:true}],
  rules:[{id:'rule1',value:'intranet.example',mode:'Direct'}],
  audit:['Configuration applied to entry-01','Link created for Ada'],limit:15,
  versions:{entry:3,ams:2,hel:1,fra:1},compact:false
};
const $=s=>document.querySelector(s);
const escapeText=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const uid=prefix=>prefix+'-'+(++sequence);let sequence=20,tab='overview',timer,pending=0;
const modal=$('#modal');
function action(label,fn,primary=false){const el=document.createElement('button');el.type='button';el.className='btn '+(primary?'btn-primary':'btn-secondary');el.textContent=label;el.onclick=fn;return el}
function toast(msg){const out=$('#toast');out.textContent=msg;out.classList.add('on');clearTimeout(timer);timer=setTimeout(()=>out.classList.remove('on'),2200)}
function record(msg){model.audit.unshift(msg);toast(msg)}
function navigate(key){if(location.hash==='#'+key)render();else location.hash=key}
function nodeName(id){return model.nodes.find(n=>n.id===id)?.name||'—'}
function tag(text,cls='tag-accent'){return '<span class="tag '+cls+'">'+escapeText(text)+'</span>'}
function showDialog(title,body,ready){
  pending++;
  $('#formArea').innerHTML='<div class="dlg-head"><h3 id="modalTitle">'+escapeText(title)+'</h3><button class="xbtn" type="button" aria-label="Close dialog">×</button></div><div class="dlg-content">'+body+'</div>';
  if(!modal.open)modal.showModal();
  modal.querySelector('.xbtn').onclick=()=>modal.close();
  ready?.(modal.querySelector('.dlg-content'));
  const focus=modal.querySelector('input:not([type=checkbox]):not([type=radio]),select,.actions button:last-child');focus?.focus({preventScroll:true});
}
modal.addEventListener('close',()=>pending++);
modal.addEventListener('click',e=>{if(e.target===modal){const r=modal.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)modal.close()}});
function buttons(box,pairs){const row=document.createElement('div');row.className='actions';for(const [label,fn,primary] of pairs)row.append(action(label,fn,primary));box.append(row)}
function error(box,msg){const out=box.querySelector('.err');out.hidden=false;out.textContent=msg}
const errSlot='<div class="err" role="alert" hidden></div>';
function formDialog(title,fields,submit,handler,cancel){
  showDialog(title,'<form class="options">'+fields+errSlot+'<div class="actions"><button type="button" class="btn btn-secondary cancel">cancel</button><button type="submit" class="btn btn-primary">'+escapeText(submit)+'</button></div></form>',box=>{
    const f=box.querySelector('form');f.querySelector('.cancel').onclick=cancel||(()=>modal.close());
    f.onsubmit=e=>{e.preventDefault();handler(new FormData(f),f)};
  });
}
function field(name,label,value='',attrs=''){return '<label class="field"><span>'+label+'</span><input class="input" name="'+name+'" value="'+escapeText(value)+'" '+attrs+'></label>'}
function selectField(name,label,options,selected){return '<label class="field"><span>'+label+'</span><select class="input" name="'+name+'">'+options.map(([value,text])=>'<option value="'+escapeText(value)+'" '+(value===selected?'selected':'')+'>'+escapeText(text)+'</option>').join('')+'</select></label>'}
function loading(title,steps,done){
  showDialog(title,'<div class="load-track" role="progressbar" aria-label="Simulated progress"><i></i></div><div class="checkline" aria-live="polite"></div>');
  const ticket=pending;
  function tick(i){if(ticket!==pending||!modal.open)return;if(i===steps.length){done();return}modal.querySelector('.checkline').textContent=steps[i];setTimeout(()=>tick(i+1),430)}
  tick(0);
}
function details(title,items,pairs){showDialog(title,'<div class="summary">'+items.map(([a,b])=>'<div class="kv"><span class="quiet">'+escapeText(a)+'</span><strong>'+escapeText(b)+'</strong></div>').join('')+'</div>',box=>buttons(box,pairs))}
function linkScope(link,u){return link.inherit?accessLabel(u.access):link.ids.map(nodeName).join(', ')}
function userForm(){
  const initial={all:true,ids:[]};
  const fields=field('name','Name','','required maxlength="48" autocomplete="off" placeholder="e.g. Alex"')+
    '<fieldset class="options"><legend>Node access</legend>'+accessFields({name:''},initial)+'</fieldset>';
  formDialog('Add user',fields,'save user',(fd,form)=>{
    const name=fd.get('name').trim();if(!name||model.users.some(u=>u.name.toLowerCase()===name.toLowerCase()))return error(form,'Enter a unique name.');
    const access=readAccess(fd);if(!access.all&&!access.ids.length)return error(form,'Select a node or include all public nodes.');
    const u={id:uid('user'),name,links:[],access};model.users.push(u);record('User saved · '+name);render();userDetails(u);
  });
  bindAccessFields();
}
function userDetails(u){
  const list=u.links.length?'<div class="saved-links">'+u.links.map((link,i)=>'<div class="saved-link"><span><strong>Link '+(i+1)+'</strong><span class="subrow">'+escapeText(linkScope(link,u))+'</span></span><button type="button" class="btn btn-secondary" data-link="'+i+'">open link</button></div>').join('')+'</div>':'<div class="quiet">No links yet</div>';
  showDialog(u.name,'<div>'+presenceCell(u)+'</div>'+userRouteCell(u)+'<div class="statusline"><strong>Node access</strong><div>'+escapeText(accessLabel(u.access))+'</div><small>'+escapeText(effectiveNodes(u).map(n=>n.name).join(', ')||'No serving nodes')+'</small></div>'+list,box=>{box.querySelectorAll('[data-link]').forEach(el=>el.onclick=()=>linkResult(u,u.links[Number(el.dataset.link)]));buttons(box,[['edit access',()=>editAccess(u)],['done',()=>modal.close()],['add link',()=>linkForm(u),true]])});
}
function linkForm(u){
  if(u.links.length>=model.limit){details('Link limit reached',[['User',u.name],['Limit',model.limit]],[['back',()=>userDetails(u)]]);return}
  const eligible=effectiveNodes(u);
  const fields='<fieldset class="options"><legend>Nodes for this link</legend><label class="option"><input type="radio" name="scope" value="public" checked>Use user access</label><small class="hint-form">'+escapeText(accessLabel(u.access))+'</small><label class="option"><input type="radio" name="scope" value="pick">Choose nodes</label><div class="scope" hidden>'+eligible.map(n=>'<label class="option"><input type="checkbox" name="node" value="'+n.id+'">'+escapeText(n.name)+' <small class="quiet">'+(n.public?'public':'private')+'</small></label>').join('')+'</div></fieldset>';
  formDialog('Add link for '+u.name,fields,'create link',(fd,f)=>{
    const all=fd.get('scope')==='public',ids=all?[]:fd.getAll('node');if(!all&&!ids.length)return error(f,'Select at least one node.');
    loading('Creating link',['Preparing node selection…','Issuing demo link…'],()=>{
      const link={id:uid('link'),inherit:all,ids};u.links.push(link);record('Link created for '+u.name);render();linkResult(u,link);
    });
  },()=>userDetails(u));
  modal.querySelectorAll('[name=scope]').forEach(el=>el.onchange=()=>{modal.querySelector('.scope').hidden=el.value!=='pick';modal.querySelector('.err').hidden=true});
}
function linkResult(u,link){
  const url='https://mesh.example.invalid/sub/'+link.id;
  showDialog(u.name+' · link',field('url','Demo subscription URL',url,'readonly')+'<div class="quiet">'+escapeText(linkScope(link,u))+'</div><small class="hint-form">Currently included · '+escapeText(inheritedOrSelected(u,link).map(n=>n.name).join(', ')||'none')+'</small>',box=>{
    buttons(box,[['done',()=>modal.close()],['copy link',async()=>{const input=box.querySelector('input');try{await navigator.clipboard.writeText(url);toast('link copied')}catch{input.select();if(document.execCommand('copy'))toast('link copied');else toast('link selected · use copy')}},true]]);
  });
}
function hopDialog(source='entry',target,existing){
  const entries=model.nodes.filter(n=>n.role==='Entry'),leaves=model.nodes.filter(n=>n.role==='Leaf');
  if(!leaves.length)return toast('connect a leaf node first');
  const current=model.hops.find(w=>w.id===existing),t=current?.transport||'AWG';
  formDialog(existing?'Edit hop':'Connect hop',selectField('from','Entry',entries.map(n=>[n.id,n.name]),source)+selectField('to','Leaf',leaves.map(n=>[n.id,n.name]),target||leaves.find(n=>!model.hops.some(w=>w.from===source&&w.to===n.id))?.id||leaves[0].id)+selectField('transport','Transport',[['AWG','AmneziaWG'],['XHTTP','XHTTP']],t)+field('port','Port',current?.port||51820,'type="number" min="1" max="65535" required'),'review',(fd,f)=>{
    const w={id:existing||uid('hop'),from:fd.get('from'),to:fd.get('to'),transport:fd.get('transport'),port:Number(fd.get('port'))};
    if(model.hops.some(h=>h.id!==existing&&h.from===w.from&&h.to===w.to))return error(f,'This pair is already connected. Select its line to edit the hop.');
    const old=current?nodeName(current.to):'';
    showDialog('Review hop','<div class="statusline">'+escapeText(current?'Traffic on this hop from '+nodeName(w.from)+' will use '+nodeName(w.to)+(old!==nodeName(w.to)?' in place of '+old:'')+' over '+w.transport+'.':'Connect '+nodeName(w.from)+' to '+nodeName(w.to)+' over '+w.transport+'.')+'</div>',box=>buttons(box,[['back',()=>hopDialog(w.from,w.to,existing)],['apply hop',()=>loading('Applying hop',['Updating demo configuration…'],()=>{if(current)Object.assign(current,w);else model.hops.push(w);graphState.selected=w.id;modal.close();record('Hop saved · '+nodeName(w.from)+' → '+nodeName(w.to));render()}),true]]));
  });
}
function transportForm(nodeId){
  formDialog('Enable transport',selectField('node','Node',model.nodes.map(n=>[n.id,n.name]),nodeId)+selectField('name','Protocol',[['XHTTP','XHTTP'],['AWG','AmneziaWG'],['Reality','Reality']],'XHTTP')+field('port','Port',443,'type="number" min="1" max="65535" required'),'enable',(fd,f)=>{
    const node=fd.get('node'),name=fd.get('name'),port=Number(fd.get('port'));const old=model.transports.find(t=>t.node===node&&t.port===port);
    if(old?.enabled)return error(f,'That port is already in use on this node.');
    if(old)Object.assign(old,{name,enabled:true});else model.transports.push({id:uid('tr'),node,name,port,enabled:true});
    modal.close();record(name+' enabled on '+nodeName(node));render();
  });
}
function ruleForm(){formDialog('Add routing rule',field('value','Domain or network','','required maxlength="100" placeholder="example.org"')+selectField('mode','Route',[['Direct','Direct'],['Tunnel','Tunnel']],'Direct'),'save rule',(fd,f)=>{
  const value=fd.get('value').trim();if(!value||model.rules.some(r=>r.value===value))return error(f,'Enter a unique domain or network.');model.rules.push({id:uid('rule'),value,mode:fd.get('mode')});modal.close();record('Rule saved · '+value);render();
})}
function changeLimit(){formDialog('Default link limit',field('limit','Links per user',model.limit,'type="number" min="1" max="999" required'),'save',(fd)=>{model.limit=Number(fd.get('limit'));modal.close();record('Default link limit set to '+model.limit);render()})}
function rotate(n){details('Rotate configuration key',[['Node',n.name],['New revision','v'+(model.versions[n.id]+1)]],[['cancel',()=>modal.close()],['rotate key',()=>loading('Rotating key',['Updating demo configuration…'],()=>{model.versions[n.id]++;modal.close();record('Key rotated · '+n.name);render()}),true]])}
function tableScreen(caption,headers,rows,tool){
  const view=$('#view');view.innerHTML='<section class="screen-enter"><div class="bar"><h3>'+escapeText(caption)+'</h3><div class="toolset"></div></div><div class="tablewrap"><table class="table"><thead><tr>'+headers.map(h=>'<th scope="col">'+escapeText(h)+'</th>').join('')+'</tr></thead><tbody></tbody></table></div></section>';
  const gloss={users:'Sample presence at 15:24 UTC. Open a colored route to see it on the map.',hops:'A hop connects an entry node to the leaf that carries its traffic out.',routing:'Rules choose which destinations the entry reaches directly and which go through a hop.',keys:'Inspect a node’s transport credentials and replace them when needed. Private keys stay hidden.'};
  if(gloss[tab]){const help=document.createElement('p');help.className='hint-form';help.textContent=gloss[tab];view.querySelector('.bar').after(help)}
  if(tool)view.querySelector('.toolset').append(tool);const tbody=view.querySelector('tbody');
  for(const [cells,menu] of rows){const tr=document.createElement('tr');for(const html of cells){const td=tr.insertCell();td.innerHTML=html}const td=tr.insertCell();if(menu)td.append(menu);tbody.append(tr)}
  if(!rows.length){let r=tbody.insertRow();let cell=r.insertCell();cell.colSpan=headers.length;cell.textContent='No records yet.';}
}
function render(){
  const [section,nodeId]=location.hash.slice(1).split('/');
  tab=Object.hasOwn(tabs,section)?section:'overview';
  $('#nav').innerHTML=Object.entries(tabs).map(([id,title])=>'<a href="#'+id+'" '+(id===tab?'aria-current="page"':'')+'>'+escapeText(title)+'</a>').join('');
  $('#title').textContent=tabs[tab];$('#app').dataset.density=model.compact?'compact':'comfortable';document.title=tabs[tab]+' · Hashi preview';
  if(tab==='overview'){if(sampleDevices.some(d=>d.id===nodeId)){graphState.devices=true;graphState.selected=nodeId;}if(nodeId&&model.nodes.some(n=>n.id===nodeId))graphState.selected=nodeId;topology();return}
  if(tab==='nodes'&&nodeId){const n=model.nodes.find(k=>k.id===nodeId);if(n){$('#title').textContent=n.name;nodeProfile($('#view'),n,true);return}}
  if(tab==='users'){tableScreen('Users · '+model.users.length,['Name','Presence','Reported route','Node access','Links',''],model.users.map(u=>[[escapeText(u.name),presenceCell(u),userRouteCell(u),escapeText(accessLabel(u.access)),String(u.links.length)],action('manage',()=>userDetails(u))]));return}
  if(tab==='nodes'){tableScreen('Fleet · '+model.nodes.length,['Node','Provider','Access',''],model.nodes.map(n=>[['<a class="node-link" href="#nodes/'+n.id+'">'+escapeText(n.name)+'</a><span class="subrow mono">'+escapeText(n.address)+'</span>',escapeText(n.provider||'—'),tag(n.public?'public':'private',n.public?'tag-accent':'tag-outline')],action('open',()=>nodeDetails(n.id))]),action('connect node',()=>nodeForm()));return}
  if(tab==='hops'){tableScreen('Connections · '+model.hops.length,['Entry → leaf','Transport',''],model.hops.map(w=>[[escapeText(nodeName(w.from))+' → '+escapeText(nodeName(w.to)),escapeText(w.transport)+' <span class="mono">'+w.port+'</span>'],action('edit hop',()=>hopDialog(w.from,w.to,w.id))]),action('connect hop',()=>hopDialog()));return}
  if(tab==='routing'){tableScreen('Routing rules',['Destination','Route',''],model.rules.map(r=>[[escapeText(r.value),tag(r.mode,'tag-outline')],action('change',()=>formDialog('Edit route',selectField('mode',escapeText(r.value),[['Direct','Direct'],['Tunnel','Tunnel']],r.mode),'save',fd=>{r.mode=fd.get('mode');modal.close();record('Route updated · '+r.value);render()}))]),action('add rule',ruleForm));return}
  if(tab==='transports'){tableScreen('Listeners',['Node','Protocol','State',''],model.transports.map(t=>[[escapeText(nodeName(t.node)),escapeText(t.name)+' <span class="mono">'+t.port+'</span>',tag(t.enabled?'enabled':'disabled',t.enabled?'tag-accent':'tag-neutral')],action(t.enabled?'disable':'enable',()=>details(t.enabled?'Disable listener':'Enable listener',[['Node',nodeName(t.node)],['Listener',t.name+' · '+t.port]],[['cancel',()=>modal.close()],['confirm',()=>{t.enabled=!t.enabled;modal.close();record('Listener '+(t.enabled?'enabled':'disabled')+' · '+nodeName(t.node));render()},true]]))]),action('enable transport',()=>transportForm('entry')));return}
  if(tab==='keys'){tableScreen('Node configurations',['Node','Revision',''],model.nodes.map(n=>[[escapeText(n.name),'<span class="mono">v'+model.versions[n.id]+'</span>'],action('rotate key',()=>rotate(n))]));return}
  if(tab==='audit'){tableScreen('Recent changes',['Event',''],model.audit.map(a=>[[escapeText(a)],null]));return}
  if(tab==='settings'){tableScreen('Preferences',['Setting','Current value',''],[[['Default link limit',String(model.limit)],action('change',changeLimit)],[['Table density',model.compact?'Compact':'Comfortable'],action('switch',()=>{model.compact=!model.compact;render();toast('density updated')})]]);return}
}
$('#addUser').onclick=userForm;
window.addEventListener('hashchange',()=>{if(modal.open)modal.close();render()});
initializeProfiles();
render();
