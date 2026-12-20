/* Sample configuration is resolved by node identity on every render. */
const demoClockStart=Date.now();
function probeClock(){return new Date(Date.UTC(2026,11,20,15,24)+(Date.now()-demoClockStart)).toISOString().slice(11,19)}
function initializeProfiles(){
  const examples={
    entry:['RuWeb','Moscow','RU','Healthy','15:23:52','13:08:11'],
    ams:['AWS','Amsterdam','NL','Healthy','15:23:48',null],
    hel:['Hetzner','Helsinki','FI','Unhealthy','15:11:07','15:23:54'],
    fra:['Yandex Cloud','Frankfurt','DE','Healthy','15:23:45','14:09:02']
  };
  model.nodes.forEach(n=>{
    [n.provider,n.region,n.country,n.health,n.lastOK,n.lastFail]=examples[n.id];
    n.inService=true;n.checked=(n.health==='Unhealthy'?n.lastFail:n.lastOK)+' UTC · sample probe';
  });
  model.users.forEach(u=>{u.access={all:true,ids:u.id==='ada'?['hel']:u.id==='mira'?['fra']:[]};u.links.forEach(link=>link.inherit=true)});
}
const countryNames=new Intl.DisplayNames(['en'],{type:'region',fallback:'none'});
function countryName(code){return code?countryNames.of(code)||'Unknown country':'Country unspecified'}
function countryFlag(code){return code?String.fromCodePoint(...Array.from(code,c=>127397+c.charCodeAt(0))):'—'}
function availableFor(u,n){return n.public||n.owner===u.name||u.access?.ids.includes(n.id)}

function effectiveNodes(u,scope=u.access){
  return model.nodes.filter(n=>n.inService&&availableFor(u,n)&&((scope.all&&n.public)||scope.ids.includes(n.id)));
}
function accessLabel(scope){
  return [...(scope.all?['All public nodes']:[]),...scope.ids.map(nodeName)].join(' + ')||'No nodes';
}
function accessFields(u,current){
  function choices(nodes){
    return nodes.map(n=>'<label class="option"><input type="checkbox" name="extra" value="'+n.id+'" '+(current.ids.includes(n.id)?'checked':'')+'>'+escapeText(n.name)+' <small class="quiet">'+escapeText(n.provider||'')+'</small></label>').join('');
  }
  const priv=model.nodes.filter(n=>!n.public);
  return '<label class="option"><input type="checkbox" name="allPublic" '+(current.all?'checked':'')+'>All public nodes</label><small class="hint-form">Includes new public nodes as they enter service.</small><fieldset class="scope-options" id="individualPublic"><legend>Individual public nodes</legend>'+choices(model.nodes.filter(n=>n.public))+'</fieldset><fieldset class="scope-options"><legend>Additional private nodes</legend>'+ (priv.length?choices(priv):'<small>No private nodes in this fleet.</small>')+'</fieldset>';
}
function bindAccessFields(){
  const all=modal.querySelector('[name=allPublic]'),individual=modal.querySelector('#individualPublic');
  function update(){individual.hidden=all.checked;individual.disabled=all.checked}
  all.onchange=update;update();
}
function readAccess(fd){return {all:fd.has('allPublic'),ids:fd.getAll('extra')}}
function editAccess(u){
  formDialog('Node access · '+u.name,accessFields(u,u.access),'save access',(fd,f)=>{
    const scope=readAccess(fd);if(!scope.all&&!scope.ids.length)return error(f,'Select a node or include all public nodes.');
    u.access=scope;record('Node access updated · '+u.name);render();userDetails(u);
  },()=>userDetails(u));bindAccessFields();
}
function inheritedOrSelected(u,link){
  const allowed=effectiveNodes(u);
  return link.inherit?allowed:allowed.filter(n=>link.ids.includes(n.id));
}
function nodeDetails(id){if(modal.open)modal.close();navigate('nodes/'+id)}
function profileGroups(n){
  const users=model.users.filter(u=>effectiveNodes(u).some(node=>node.id===n.id)).map(u=>u.name);
  const links=model.hops.filter(w=>w.from===n.id||w.to===n.id).map(w=>nodeName(w.from)+' → '+nodeName(w.to)+' · '+w.transport+' '+w.port);
  const listeners=model.transports.filter(t=>t.node===n.id).map(t=>t.name+' · '+t.port+(t.enabled?'':' · disabled'));
  return [
    ['Node',[['Roles',n.role+(n.id===panelPlacement?' + admin panel':'')],['Address',n.address],['Country',countryFlag(n.country)+' '+countryName(n.country)],['Provider',n.provider||'Unspecified'],['Location',n.region||'Unspecified'],['Access',n.public?'Public':'Explicit grants'],...(n.public?[]:[['Primary user',n.owner]])]],
    ['Health',[['Last result',n.health],['Last checked',n.checked],['Last success',n.lastOK?n.lastOK+' UTC':'No recorded success'],['Last failure',n.lastFail?n.lastFail+' UTC':'No recorded failure'],['Service',n.inService?'In service':'Out of service'],['Configuration','Revision '+model.versions[n.id]]]],
    ['Connections',[['Listeners',listeners.join(', ')||'None'],['Hops',links.join(' / ')||'None']]],
    ['Configured users',[['Access granted',users.join(', ')||'None'],['Issued links',String(model.users.flatMap(u=>u.links.filter(l=>inheritedOrSelected(u,l).some(node=>node.id===n.id))).length)]]]
  ];
}
function nodeProfile(host,n,standalone){
  host.innerHTML='<section class="node-profile"><div class="profile-head"><div class="mini-head">'+tag(n.role,'tag-outline')+'<h3>'+escapeText(n.name)+'</h3>'+tag(n.inService?'in service':'out of service',n.inService?'tag-accent':'tag-neutral')+'</div><div class="row-actions"></div></div><div class="profile-groups">'+profileGroups(n).map(([title,pairs])=>'<section><h4>'+title+'</h4><dl>'+pairs.map(([k,v])=>'<div><dt>'+escapeText(k)+'</dt><dd>'+escapeText(v)+'</dd></div>').join('')+'</dl></section>').join('')+'</div></section>';
  const bar=host.querySelector('.row-actions');
  if(standalone)bar.append(action('show on map',()=>{graphState.selected=n.id;navigate('overview/'+n.id)}));
  else bar.append(action('open node page',()=>nodeDetails(n.id)));
  bar.append(action('edit node',()=>nodeForm(n)),action('probe',()=>loading('Checking '+n.name,['Checking demo host…','Checking listeners…'],()=>{
    const failed=n.health==='Unhealthy';const stamp=probeClock();n[failed?'lastFail':'lastOK']=stamp;n.health=failed?'Unhealthy':'Healthy';n.checked=stamp+' UTC · sample probe';modal.close();render();toast('demo probe '+(failed?'failed':'passed')+' · '+n.name)
  })));
  if(standalone)bar.append(action('enable transport',()=>transportForm(n.id)));
  if(n.role==='Entry')bar.append(action('connect hop',()=>hopDialog(n.id)));
}
function nodeForm(existing){
  const n=existing?.id?existing:null;
  const linked=n&&model.hops.some(w=>w.from===n.id||w.to===n.id);
  const roles=linked?[[n.role,n.role]]:[['Leaf','Leaf'],['Entry','Entry']];
  const fields=field('name','Node name',n?.name||'','required maxlength="36" placeholder="e.g. fra-02"')+
    field('address','Host address',n?.address||'','required maxlength="80" placeholder="e.g. 192.0.2.42"')+
    field('provider','Provider',n?.provider||'','maxlength="60" placeholder="e.g. RuWeb, Yandex Cloud, AWS"')+
    field('country','Country code',n?.country||'','maxlength="2" minlength="2" placeholder="e.g. NL"')+
    field('region','Location',n?.region||'','maxlength="60" placeholder="e.g. Frankfurt"')+
    selectField('role','Role',roles,n?.role||'Leaf')+
    selectField('visibility','Access',[['public','Public'],['private','Private']],n?.public===false?'private':'public')+
    '<div id="ownerField">'+selectField('owner','Available to',model.users.map(u=>[u.id,u.name]),model.users.find(u=>u.name===n?.owner)?.id)+'</div>'+
    (n?selectField('service','Service',[['in','In service'],['out','Out of service']],n.inService?'in':'out'):'');
  formDialog(n?'Edit '+n.name:'Connect node',fields,n?'save changes':'check connection',(fd,f)=>{
    const name=fd.get('name').trim(),address=fd.get('address').trim();
    if(!name||model.nodes.some(k=>k!==n&&k.name.toLowerCase()===name.toLowerCase()))return error(f,'Enter a unique node name.');
    if(!/^[a-z0-9][a-z0-9.:-]*$/i.test(address)||model.nodes.some(k=>k!==n&&k.address===address))return error(f,'Enter a unique hostname or IP address.');
    const country=fd.get('country').trim().toUpperCase();
    if(country&&(!/^[A-Z]{2}$/.test(country)||!countryNames.of(country)))return error(f,'Enter a two-letter country code such as NL.');
    const values={name,address,country,provider:fd.get('provider').trim(),region:fd.get('region').trim(),role:fd.get('role'),public:fd.get('visibility')==='public',owner:fd.get('visibility')==='private'?model.users.find(u=>u.id===fd.get('owner'))?.name:null,inService:fd.get('service')!=='out'};
    if(n){const becamePrivate=n.public&&!values.public;if(n.address!==address){n.health='Unchecked';n.checked='Address changed';n.lastOK=null;n.lastFail=null}Object.assign(n,values);
      for(const u of model.users)if(becamePrivate&&u.name!==n.owner){
        u.access.ids=u.access.ids.filter(id=>id!==n.id);
        for(const link of u.links)link.ids=link.ids.filter(id=>id!==n.id);
      }
      modal.close();record('Node updated · '+name);render();return}
    const fresh={...values,id:uid('node'),health:'Healthy',checked:'Just now · sample probe',lastOK:probeClock(),lastFail:null};
    loading('Checking '+name,['Checking demo host…','Checking SSH access…','Reading node configuration…'],()=>details('Ready to connect',[['Node',name],['Address',address],['Provider',values.provider||'Unspecified'],['Demo checks','3 passed']],[['cancel',()=>modal.close()],['connect node',()=>{model.nodes.push(fresh);model.versions[fresh.id]=1;record('Node connected · '+name);nodeDetails(fresh.id)},true]]));
  });const sel=modal.querySelector('[name=visibility]');sel.onchange=()=>$('#ownerField').hidden=sel.value==='public';sel.onchange();
}
