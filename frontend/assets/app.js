'use strict';
const API = '/api';
const statuses = ['待揽收','运输中','派送中','已签收','已取消'];
const statusLabels = Object.fromEntries(statuses.map((status, i) => [status, ['Pending pickup', 'In transit', 'Out for delivery', 'Delivered', 'Cancelled'][i]]));
const statusLabel = status => statusLabels[status] || status;
let currentUser;
const el = (id) => document.getElementById(id);
const esc = (value) => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const date = value => value ? new Date(value).toLocaleString('en-HK', {hour12:false}) : '—';
const badge = status => `<span class="badge" data-status="${esc(status)}">${esc(statusLabel(status))}</span>`;
const isAdmin = () => currentUser?.role === 'admin';
function notice(message, error=false, target='notice') {const box=el(target); if(box){box.textContent=message;box.className='notice'+(error?' error':'');}}
async function api(path, options={}) {
  const headers = {...options.headers};
  const token = localStorage.getItem('token');
  if(token) headers.Authorization = `Bearer ${token}`;
  if(options.body) headers['Content-Type']='application/json';
  let result;
  try { result=await fetch(API+path,{...options,headers}); }
  catch { throw new Error('Unable to connect to the server. Make sure it is running and try again.'); }
  let payload;
  try {payload=await result.json();} catch {throw new Error('The server returned an invalid response.');}
  if(result.status===401){localStorage.removeItem('token');if(!location.pathname.endsWith('login.html')) location.replace('/login.html?expired=1');}
  if(!result.ok || payload.code!==200) throw new Error(payload.msg || 'Operation failed.');
  return payload.data;
}
function post(path,data,method='POST'){return api(path,{method,body:JSON.stringify(data)});}
function formData(form){return Object.fromEntries(new FormData(form));}
function bindForm(id,handler){el(id).addEventListener('submit',async event=>{event.preventDefault();const button=event.target.querySelector('[type=submit]');button.disabled=true;try{await handler(event.target);}catch(error){notice(error.message,true);}finally{button.disabled=false;}});}
function heading(title,description,action=''){return `<div class="page-heading"><div><div class="eyebrow">LOGISTICS / SHIPMENT MANAGEMENT</div><h1>${title}</h1><div class="muted">${description}</div></div>${action}</div>`;}
function mountShell(page){
  const links=[['index.html','Overview','dashboard'],['order-list.html','Shipments','orders'],...(isAdmin()?[['order-add.html','New shipment','add'],['outlet-list.html','Outlet management','outlets']]:[])];
  document.body.innerHTML=`<div class="app-shell"><aside class="sidebar"><a href="/index.html" class="brand">Tuxu Logistics<small>LOGISTICS WORKSPACE</small></a><div><div class="nav-label">WORKSPACE</div><nav>${links.map(([url,label,key])=>`<a href="/${url}" class="${page===key||(page==='detail'&&key==='orders')?'active':''}">${label}</a>`).join('')}</nav></div><div class="sidebar-foot">Keep every shipment on track<br>Logistics Management System · Course Project</div></aside><div><header class="topbar"><div>Logistics Workspace <small> / ${isAdmin()?'Administrator view':'Customer view'}</small></div><div class="user-box"><div class="avatar">${esc(currentUser.username.slice(0,1).toUpperCase())}</div><span>${esc(currentUser.username)} <small>· ${isAdmin()?'Administrator':'Customer'}</small></span><button id="logout" class="btn btn-sm">Sign out</button></div></header><main class="main"><div id="notice" role="alert"></div><div id="content" aria-busy="true">Loading…</div></main></div></div>`;
  el('logout').onclick=()=>{localStorage.removeItem('token');location.replace('/login.html');};
}
function orderTable(items,admin=false){
  if(!items.length)return '<div class="empty">No matching shipments found.</div>';
  return `<div class="table-wrap"><table><thead><tr><th>Shipment number</th>${admin?'<th>Customer</th>':''}<th>Sender → Recipient</th><th>Status</th><th>Created</th><th>Actions</th></tr></thead><tbody>${items.map(o=>`<tr><td><a href="/order-detail.html?id=${encodeURIComponent(o._id)}">${esc(o.orderNo)}</a></td>${admin?`<td>${esc(o.customerName)}</td>`:''}<td>${esc(o.senderName)} → ${esc(o.receiverName)}</td><td>${badge(o.status)}</td><td>${date(o.createTime)}</td><td><a href="/order-detail.html?id=${encodeURIComponent(o._id)}">View details ↗</a></td></tr>`).join('')}</tbody></table></div>`;
}
async function dashboard(){
  const result=await api('/order/list?pageSize=5');
  el('content').innerHTML=heading('Overview',isAdmin()?'Track shipments and manage every stage of delivery.':'View your shipments and their latest tracking updates.',isAdmin()?'<a class="btn btn-primary" href="/order-add.html">＋ Create shipment</a>':'')+
    `<div class="stats">${[['Total shipments',result.total],['Pending pickup',result.statusCounts['待揽收']],['In transit / Out for delivery',result.statusCounts['运输中']+result.statusCounts['派送中']],['Delivered',result.statusCounts['已签收']]].map(([label,value],i)=>`<div class="stat ${i===0?'stat-accent':''}"><div class="stat-label">${label}</div><div class="stat-value">${value}<small style="font-size:12px;color:#8b9ba6;margin-left:8px">shipments</small></div></div>`).join('')}</div>`+
    `<section class="panel"><div class="panel-head"><h2>Recent shipments</h2><a href="/order-list.html">View all →</a></div>${orderTable(result.items,isAdmin())}</section><p class="section-note">${isAdmin()?'Select a customer when creating a shipment. Tracking events and shipment status are managed separately. Update the status on the details page when needed.':'View your shipment details and tracking history. Contact an administrator to change shipment information.'}</p>`;
}
async function orderList(){
  el('content').innerHTML=heading('Shipments',isAdmin()?'Find and manage shipments for all customers.':'Only shipments assigned to you are shown.',isAdmin()?'<a class="btn btn-primary" href="/order-add.html">＋ Create shipment</a>':'')+
  `<section class="panel"><form id="filters" class="toolbar"><input aria-label="Search shipments" name="keyword" class="form-control" placeholder="Search by shipment number, sender or recipient" maxlength="100"><select name="status" class="form-select" aria-label="Shipment status"><option value="">All statuses</option>${statuses.map(s=>`<option value="${esc(s)}">${esc(statusLabel(s))}</option>`).join('')}</select><button type="submit" class="btn btn-primary">Search</button><button type="button" class="btn" id="reset-filters">Reset</button></form><div id="table"></div><div class="pager"><span id="page-info"></span><button class="btn btn-sm" id="previous">Previous</button><button class="btn btn-sm" id="next">Next</button></div></section>`;
  let page=1;
  async function load(){
    const query=new URLSearchParams({...formData(el('filters')),page,pageSize:10});
    const result=await api('/order/list?'+query);
    el('table').innerHTML=orderTable(result.items,isAdmin());
    el('page-info').textContent=`${result.total} shipments · Page ${page} of ${Math.max(1,Math.ceil(result.total/10))}`;
    el('previous').disabled=page<=1;el('next').disabled=page*10>=result.total;
  }
  bindForm('filters',async()=>{page=1;await load();});
  const safeLoad=()=>load().catch(e=>notice(e.message,true));
  el('previous').onclick=()=>{page--;safeLoad();};el('next').onclick=()=>{page++;safeLoad();};
  el('reset-filters').onclick=()=>{el('filters').reset();page=1;safeLoad();};
  await load();
}
function personFields(prefix,label){return `<h3 class="full">${label} details</h3><div class="field"><label for="${prefix}Name">Name *</label><input id="${prefix}Name" class="form-control" name="${prefix}Name" required maxlength="60" autocomplete="off"></div><div class="field"><label for="${prefix}Phone">Phone *</label><input id="${prefix}Phone" class="form-control" name="${prefix}Phone" type="tel" required maxlength="60"></div><div class="field full"><label for="${prefix}Address">Address *</label><textarea id="${prefix}Address" class="form-control" name="${prefix}Address" required maxlength="300" rows="2"></textarea></div>`;}
async function orderAdd(){
  if(!isAdmin())throw new Error('Only administrators can create shipments.');
  const customers=await api('/user/customers');
  el('content').innerHTML=heading('Create shipment','Enter sender and recipient details and assign the shipment to a customer.','<a class="btn" href="/order-list.html">Back to shipments</a>')+
    `<div class="two-col"><section class="panel"><form id="order-form"><div class="field"><label for="customerId">Customer *</label><select id="customerId" name="customerId" class="form-select" required><option value="">Select a customer</option>${customers.map(u=>`<option value="${esc(u._id)}">${esc(u.username)}${u.phone?' · '+esc(u.phone):''}</option>`).join('')}</select><small>Customers can only view shipments assigned to their account.</small></div><div class="form-grid">${personFields('sender','Sender')}${personFields('receiver','Recipient')}</div><button class="btn btn-primary" type="submit" ${customers.length?'':'disabled'}>Create shipment</button></form></section><aside><section class="panel"><h2>Instructions</h2><p class="muted">Fields marked * are required. Shipment numbers are generated automatically. New shipments start as Pending pickup.</p><p class="muted">After creating a shipment, add tracking events and update its status on the details page.</p>${customers.length?'':'<p class="notice error">No customers found. Register a customer account on the sign-in page first.</p>'}</section></aside></div>`;
  bindForm('order-form',async form=>{const order=await post('/order',formData(form));location.assign('/order-detail.html?id='+encodeURIComponent(order._id)+'&created=1');});
}
async function detail(){
  const id=new URLSearchParams(location.search).get('id');
  if(!id)throw new Error('Missing shipment ID. Open shipment details from the shipment list.');
  const path='/order/'+encodeURIComponent(id);
  const order=await api(path);
  el('content').innerHTML=heading(esc(order.orderNo),'Shipment details and tracking','<a class="btn" href="/order-list.html">Back to shipments</a>')+
    `<div class="two-col"><div><section class="panel"><div class="panel-head"><h2>Shipment information</h2>${badge(order.status)}</div><dl class="detail-grid"><div><dt>Sender</dt><dd>${esc(order.senderName)} · ${esc(order.senderPhone)}<br>${esc(order.senderAddress)}</dd></div><div><dt>Recipient</dt><dd>${esc(order.receiverName)} · ${esc(order.receiverPhone)}<br>${esc(order.receiverAddress)}</dd></div><div><dt>Customer</dt><dd>${esc(order.customerName)}</dd></div><div><dt>Created</dt><dd>${date(order.createTime)}</dd></div><div><dt>Status updated</dt><dd>${date(order.updateTime)}</dd></div></dl></section><section class="panel"><div class="panel-head"><h2>Tracking history</h2><button class="btn btn-sm" id="refresh">Refresh events</button></div><div id="timeline" aria-live="polite">Loading tracking events…</div></section></div><aside>${isAdmin()?`<section class="panel"><h2>Update shipment status</h2>${order.allowedStatuses.length?`<form id="status-form"><div class="field"><label for="new-status">Next status</label><select id="new-status" name="status" class="form-select">${order.allowedStatuses.map(s=>`<option value="${esc(s)}">${esc(statusLabel(s))}</option>`).join('')}</select></div><button type="submit" class="btn btn-primary">Update status</button></form>`:'<p class="muted">This shipment is closed. No further status changes are available.</p>'}</section><section class="panel"><h2>Add tracking event</h2><form id="node-form"><div class="field"><label for="location">Location *</label><input class="form-control" id="location" name="location" required maxlength="200" placeholder="e.g. Kowloon Distribution Centre"></div><div class="field"><label for="description">Description *</label><textarea class="form-control" id="description" name="description" required maxlength="1000" rows="3" placeholder="Enter the latest shipment update"></textarea></div><button type="submit" class="btn btn-primary">Add event</button></form></section><section class="panel"><h2>Delete shipment</h2><p class="muted">Deleting this shipment also removes all tracking events. This action cannot be undone.</p><button class="btn btn-danger" id="delete-order">Delete this shipment</button></section>`:'<section class="panel"><h2>Shipment progress</h2><p class="muted">Tracking events are listed from oldest to newest. Give this shipment number to an administrator if you need help.</p></section>'}</aside></div>`;
  if(new URLSearchParams(location.search).get('created'))notice('Shipment created successfully.');
  async function loadNodes(){
    const nodes=await api(path+'/tracking-nodes');
    el('timeline').innerHTML=nodes.length?`<ol class="timeline">${nodes.map(n=>`<li><time>${date(n.createTime)}</time><strong>${esc(n.location)}</strong><p>${esc(n.description)}</p><small>Operator: ${esc(n.operator)}</small></li>`).join('')}</ol>`:'<div class="empty">No tracking events yet.</div>';
  }
  el('refresh').onclick=async()=>{const button=el('refresh');button.disabled=true;try{await loadNodes();}catch(e){notice(e.message,true);}finally{button.disabled=false;}};
  if(isAdmin()){
    const editor = document.createElement('details');
    editor.className = 'panel';
    editor.innerHTML = `<summary>Edit shipment details</summary>
      <form id="contact-form"><div class="form-grid">
        ${personFields('sender','Sender')}${personFields('receiver','Recipient')}
      </div><button type="submit" class="btn btn-primary">Save shipment details</button></form>`;
    el('content').querySelector('aside').prepend(editor);
    for (const input of el('contact-form').querySelectorAll('[name]')) {
      input.value = order[input.name];
    }
    bindForm('contact-form', async form => {
      await post(path, {...formData(form), expectedUpdateTime: order.updateTime}, 'PUT');
      await detail();
      notice('Shipment details updated.');
    });
    if(el('status-form'))bindForm('status-form',async form=>{await post(path+'/status',formData(form),'PUT');await detail();notice('Shipment status updated.');});
    bindForm('node-form',async form=>{await post(path+'/tracking-nodes',formData(form));form.reset();notice('Tracking event added.');try{await loadNodes();}catch(e){notice('The tracking event was saved, but could not be refreshed. Click Refresh events. '+e.message,true);}});
    el('delete-order').onclick=async()=>{if(!confirm('Delete this shipment and all its tracking events? This action cannot be undone.'))return;const button=el('delete-order');button.disabled=true;try{await api(path,{method:'DELETE'});location.assign('/order-list.html');}catch(e){notice(e.message,true);button.disabled=false;}};
  }
  try{await loadNodes();}catch(e){el('timeline').innerHTML=`<div class="notice error">${esc(e.message)} Click Refresh events to try again.</div>`;}
}
async function outletPage(){
  if(!isAdmin())throw new Error('Only administrators can manage outlets.');
  el('content').innerHTML=heading('Outlet management','Manage service outlets, addresses and contact details.')+`<div class="two-col"><section class="panel"><h2>Service outlets</h2><div id="outlet-table"></div></section><section class="panel"><h2 id="outlet-heading">New outlet</h2><form id="outlet-form"><input name="id" type="hidden">${[['name','Outlet name',true],['address','Outlet address',true],['manager','Manager',false],['phone','Phone',false]].map(([name,label,required])=>`<div class="field"><label for="outlet-${name}">${label}${required?' *':''}</label><input id="outlet-${name}" class="form-control" name="${name}" ${required?'required':''} maxlength="300"></div>`).join('')}<div class="actions"><button type="submit" class="btn btn-primary">Save outlet</button><button type="button" class="btn" id="cancel-edit">Cancel edit</button></div></form></section></div>`;
  let outlets=[];
  function reset(){el('outlet-form').reset();el('outlet-form').elements.id.value='';el('outlet-heading').textContent='New outlet';}
  async function load(){outlets=await api('/outlet/list');el('outlet-table').innerHTML=outlets.length?`<div class="table-wrap"><table><thead><tr><th>Outlet</th><th>Manager / Phone</th><th>Actions</th></tr></thead><tbody>${outlets.map(o=>`<tr><td><strong>${esc(o.name)}</strong><div class="muted" style="white-space:normal;max-width:240px;margin-top:7px">${esc(o.address)}</div></td><td>${esc(o.manager)||'—'}<br>${esc(o.phone)||'—'}</td><td><div class="actions"><button class="btn btn-sm" data-edit="${o._id}">Edit</button><button class="btn btn-sm btn-danger" data-delete="${o._id}">Delete</button></div></td></tr>`).join('')}</tbody></table></div>`:'<div class="empty">No outlets yet. Use the form to add one.</div>';}
  bindForm('outlet-form',async form=>{const values=formData(form),id=values.id;delete values.id;await post('/outlet'+(id?'/'+encodeURIComponent(id):''),values,id?'PUT':'POST');reset();notice(id?'Outlet updated.':'Outlet created.');await load();});
  el('cancel-edit').onclick=reset;
  el('outlet-table').onclick=async event=>{const button=event.target.closest('button');if(!button)return;if(button.dataset.edit){const outlet=outlets.find(o=>o._id===button.dataset.edit);const form=el('outlet-form');for(const name of ['name','address','manager','phone'])form.elements[name].value=outlet[name];form.elements.id.value=outlet._id;el('outlet-heading').textContent='Edit outlet';el('outlet-name').focus();}if(button.dataset.delete&&confirm('Delete this outlet?')){button.disabled=true;try{await api('/outlet/'+encodeURIComponent(button.dataset.delete),{method:'DELETE'});if(el('outlet-form').elements.id.value===button.dataset.delete)reset();await load();notice('Outlet deleted.');}catch(e){notice(e.message,true);button.disabled=false;}}};
  await load();
}
function authPage(){
  const form=el('auth-form');let register=false;
  const setMode=mode=>{register=mode;el('tab-login').classList.toggle('active',!mode);el('tab-register').classList.toggle('active',mode);el('phone-field').hidden=!mode;el('auth-title').textContent=mode?'Create customer account':'Welcome back';el('auth-description').textContent=mode?'Register to view shipments assigned to you by an administrator.':'Sign in to view the latest shipment updates.';el('submit-auth').textContent=mode?'Register customer account':'Sign in';el('password').autocomplete=mode?'new-password':'current-password';el('password').minLength=mode?8:1;notice('');};
  el('tab-login').onclick=()=>setMode(false);el('tab-register').onclick=()=>setMode(true);
  if(new URLSearchParams(location.search).get('expired'))notice('Your session has expired. Please sign in again.',true);
  bindForm('auth-form',async()=>{const values=formData(form);if(register){await post('/user/register',values);setMode(false);el('password').value='';notice('Registration successful. Sign in with your new account.');}else{const result=await post('/user/login',values);localStorage.setItem('token',result.token);location.replace('/index.html');}});
}
document.addEventListener('DOMContentLoaded',async()=>{
  const page=document.body.dataset.page;
  if(page==='login'){authPage();return;}
  if(!localStorage.getItem('token')){location.replace('/login.html');return;}
  try{
    currentUser=await api('/user/me');mountShell(page);
    await ({dashboard,orders:orderList,add:orderAdd,detail,outlets:outletPage}[page]||dashboard)();
  }catch(error){if(!el('content'))document.body.innerHTML='<main class="main"><div id="notice" role="alert"></div><a href="/login.html">Back to sign in</a></main>';else el('content').innerHTML='<p class="muted">This page could not be loaded. Refresh to try again or return to the shipment list.</p><a class="btn" href="/order-list.html">Back to shipments</a>';notice(error.message,true);}
  finally{if(el('content'))el('content').setAttribute('aria-busy','false');}
});
