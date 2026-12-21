/* Application roles and physical hosts are separate concepts on the diagram. */
let panelPlacement='entry';
const panelHost={id:'panel-host',name:'control-01',role:'Admin panel',country:'FI',region:'Helsinki',address:'192.0.2.80',provider:'Hetzner',health:'Unchecked',lastOK:null,lastFail:null};
function panelMachine(){return model.nodes.find(n=>n.id===panelPlacement)||panelHost}
function panelPlacementDialog(){
  const hosts=model.nodes.map(n=>[n.id,n.name+' · '+n.role]);
  formDialog('Admin panel host',selectField('host','Runs on',[...hosts,[panelHost.id,'Separate host · '+panelHost.name]],panelPlacement),'show layout',fd=>{
    panelPlacement=fd.get('host');graphState.selected='admin-service';history.replaceState(null,'','#overview');modal.close();render();fitMap();
  });
}
function adminDetails(box){
  const host=panelMachine(),separate=host===panelHost;
  box.innerHTML='<section class="node-profile"><div class="profile-head"><div class="mini-head">'+tag('Control plane','tag-outline')+'<h3>Admin panel</h3></div><div class="row-actions"></div></div><div class="profile-groups"><section><dl>'+[['Machine',host.name],['Placement',separate?'Dedicated host':'Shared with '+host.role.toLowerCase()],['Address',host.address],['Provider',host.provider||'Unspecified'],['Country',countryFlag(host.country)+' '+countryName(host.country)],['Host health',host.health],['Last success',host.lastOK?host.lastOK+' UTC':'No recorded success'],['Last failure',host.lastFail?host.lastFail+' UTC':'No recorded failure']].map(([k,v])=>'<div><dt>'+k+'</dt><dd>'+escapeText(v)+'</dd></div>').join('')+'</dl></section></div></section>';
  const bar=box.querySelector('.row-actions');bar.append(action('panel host',panelPlacementDialog));if(!separate)bar.append(action('open host',()=>nodeDetails(host.id)));
}
function panelSymbol(){
  return '<g stroke="#344c66" stroke-width="1.7" stroke-linejoin="round"><path fill="#d2dfeb" d="M-25 -26 L23 -28 L25 8 L-24 10Z"/><path fill="#eef4f9" d="M-20 -17 L19 -19 L20 3 L-19 5Z"/><path stroke-width="1.4" d="M-24 -20 L23 -22 M-5 10 L-6 15 M6 9 L8 15 M-13 17 L14 16"/><circle cx="-19" cy="-23" r="1" fill="#344c66"/><path fill="none" d="M-12 -6 L-8 -3 L-12 0 M-4 0 L4 -1"/></g>';
}
function gatewaySymbol(){
  return '<g stroke="#35495d" stroke-width="1.65" stroke-linejoin="round"><path fill="#dce8f1" d="M-31 -9 L-14 -24 L29 -18 L13 -3Z"/><path fill="#9fb7cb" d="M-31 -9 L13 -3 L13 10 L-31 4Z"/><path fill="#708ca4" d="M13 -3 L29 -18 L29 -5 L13 10Z"/><path d="M-19 -15 L-20 -34 M17 -18 L16 -35" stroke-width="3"/><path fill="none" d="M-10 -14 l12 2 -3 -4 M5 -9 l-11 -2 3 4"/><path d="M-25 -3 l4 .5 M-17 -2 l4 .5 M-9 -1 l4 .5"/></g>';
}
function healthColor(n){return n.health==='Healthy'?'#24794a':n.health==='Unhealthy'?'#bd3838':'#73777b'}
function probeStatus(n){
  if(n.health==='Healthy')return {label:'Online',time:n.lastOK};
  if(n.health==='Unhealthy')return {label:'Offline',time:n.lastFail};
  return {label:'Not checked',time:null};
}
function identityText(n){
  const status=probeStatus(n);
  return '<circle class="node-health" role="img" aria-label="'+status.label+'" cx="-27" cy="-33" r="4.3" stroke="#f7f7f8" stroke-width="1" fill="'+healthColor(n)+'"/><text text-anchor="middle" y="61" class="node-meta" aria-label="'+escapeText(countryName(n.country)+' · '+(n.provider||'Provider unspecified'))+'">'+escapeText(countryFlag(n.country)+' '+(n.provider||'Provider unspecified'))+'</text><text text-anchor="middle" y="78" class="node-addr">'+escapeText(n.address)+'</text>';
}
function panelBadge(){
  return '<g data-panel="true" tabindex="0" role="button" aria-label="Inspect co-located admin panel" transform="translate(30,-29)"><title>Admin panel on this machine</title><rect x="-15" y="-15" width="31" height="27" rx="3" fill="#ecf1f5" stroke="#859aab"/><g transform="scale(.48) translate(0,6)">'+panelSymbol()+'</g></g>';
}
