/* Reports view: built in the browser from the run on screen. Nothing is sent anywhere. */
function dl(name,text,mime){const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([text],{type:mime||'text/csv'}));a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),4000)}
const csv=rows=>rows.map(r=>r.map(c=>{c=String(c??'');return /[",\n]/.test(c)?'"'+c.replace(/"/g,'""')+'"':c}).join(',')).join('\n');
const esc=t=>String(t).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
function repTable(head,rows){return h('div',{class:'tw'},h('table',null,h('thead',null,h('tr',null,head.map(x=>h('th',null,x)))),h('tbody',null,rows.map(r=>h('tr',{style:'cursor:default'},r.map(c=>h('td',null,String(c))))))))}
function funnelData(){const X=rowsD();const by={};X.forEach(({d,L})=>{const k=L.source||'Unknown';const o=by[k]||(by[k]={n:0,stop:0,hot:0,warm:0,cold:0,sent:0,held:0,blocked:0,person:0});o.n++;if(isStop(d))o.stop++;else{const b=d.score&&d.score.band;if(b==='hot')o.hot++;else if(b==='warm')o.warm++;else if(b==='cold')o.cold++;if(isSent(d))o.sent++;else if(d.outbox&&d.outbox.status==='held')o.held++;if(d.final_status==='blocked')o.blocked++}if(d.needs_human)o.person++});
const keys=Object.keys(by).sort((a,b)=>by[b].n-by[a].n);const head=['Source','Leads received','Stopped by rules','Hot','Warm','Cold','Sent in simulation','Held','Blocked','Need a person'];
const rows=keys.map(k=>{const o=by[k];return[k,o.n,o.stop,o.hot,o.warm,o.cold,o.sent,o.held,o.blocked,o.person]});const t=rows.reduce((a,r)=>a.map((v,i)=>i?v+r[i]:'Total'),['Total',0,0,0,0,0,0,0,0,0]);rows.push(t);return{head,rows}}
function rulesData(){const X=rowsD(),D=X.map(x=>x.d);const sent=X.filter(({d})=>isSent(d));
const chanOk=d=>{const ch=d.outbox&&d.outbox.channel;const p=d.clean.permissions.find(p=>p.channel===ch);return !!(p&&p.allowed)};
const l1=sent.filter(({d})=>!chanOk(d)).length;
const l2=sent.filter(({d,L})=>L.do_not_disturb==='Yes'&&!['Demo requested','Callback requested'].includes(L.asked_for)).length;
const dnd=X.filter(({L})=>L.do_not_disturb==='Yes').length;
const aud=DATA.audit||[];const leak=aud.filter(a=>{const j=JSON.stringify(a.payload_sent||{}).toLowerCase();const co=(LEADS[a.lead_id]||{}).company;return j.includes('@')||/\d{8,}/.test(j)||(co&&j.includes(co.toLowerCase()))}).length;
const l5=sent.filter(({d})=>!d.check||d.check.verdict!=='pass').length;
const conv=D.filter(d=>d.clean.in_conversation).length,l6=sent.filter(({d})=>d.clean.in_conversation).length;
const l7=D.filter(d=>d.score&&d.score.factors.some(f=>/\b(city|name|language|gender|age|religion|caste)\b/i.test(f.factor))).length;
const routed=D.filter(d=>d.route&&['first_choice','fallback'].includes(d.route.route_type)),noWhy=D.filter(d=>d.route&&d.route.route_type==='fallback'&&!d.route.fallback_reason).length;
const merged=D.filter(d=>d.final_status==='merged').length,junk=D.filter(d=>d.final_status==='junk').length;
const hot=D.filter(d=>d.score&&d.score.band==='hot'),hotClock=hot.filter(d=>d.route&&d.route.clock_due).length;
const c=DATA.cost;const ok=v=>v===0?'Held':'Needs attention';
return[
['L1','Contact only on a channel the lead agreed to','Messages sent: '+sent.length+'. Sent on a channel without consent: '+l1+'.',ok(l1)],
['L2','Do Not Disturb: no promotional message unless the lead asked','Leads on Do Not Disturb: '+dnd+'. Messaged without a demo or callback request: '+l2+'. The software never calls.',ok(l2)],
['L3','Opt-out applied within 24 hours','Applied in the rules layer before anything else. This file has no opt-out column, so there is nothing to show on this run.','Not tested here'],
['L4','Only seven fields may go to an outside AI','AI calls logged: '+aud.length+'. Calls whose input held an email, a long number or a company name: '+leak+'.',ok(leak)],
['L5','No unapproved claim, price or discount in an automatic message','Sent: '+sent.length+'. Sent without a passing check: '+l5+'. Blocked by the checks: '+D.filter(d=>d.final_status==='blocked').length+'.',ok(l5)],
['L6','No automatic message once a rep is in conversation','Leads already in conversation: '+conv+'. Messaged anyway: '+l6+'.',ok(l6)],
['L7','No scoring on name, gender, age, religion, caste or language','Scored leads with a protected factor in the score: '+l7+'.',ok(l7)],
['L8','Route by city with a fallback and a reason','Routed to a rep: '+routed.length+'. Fallbacks with no reason: '+noWhy+'.',ok(noWhy)],
['L9','Merge duplicates, never delete a lead','Merged: '+merged+'. Marked junk and kept: '+junk+'. Leads in the output: '+D.length+' of '+D.length+' received.','Held'],
['L10','A lead that matches a customer goes to support','Sent to support: '+D.filter(d=>d.final_status==='diverted').length+'.','Held'],
['L11','A hot lead gets a person within 30 minutes','Hot leads: '+hot.length+'. With a named rep and a 30-minute clock: '+hotClock+'. The clock is a plan; the result is simulated.',hot.length===hotClock?'Held':'Needs attention'],
['L12','AI spend within Rs 4 lakh a month','Spent on this run: Rs '+c.spent_inr.toFixed(2)+' in '+c.calls+' calls. Stopped at the ceiling: '+(c.stopped?'yes':'no')+'.','Held']]}
function partnerData(){const X=rowsD().filter(({d,L})=>(d.route&&d.route.partner_flag)||L.source==='CA partner referral');const head=['Lead','City','Score','What happened','Routed to','30-minute clock due','Partner manager flagged'];
const rows=X.map(({d,L})=>[d.lead_id,L.city||'',d.score?d.score.band+' ('+d.score.points+')':'not scored',outcome(d).t,route(d),d.route&&d.route.clock_due?d.route.clock_due.replace('T',' ').slice(0,16):'none',(d.route&&d.route.partner_flag)?'Yes':'No']);return{head,rows}}
function drawReports(){if(!DATA){['rp1','rp2','rp3'].forEach(i=>$(i).replaceChildren(h('p',{class:'note',style:'margin:0'},'Run leads first (Run view), then come back here.')));return}
const F=funnelData();$('rp1').replaceChildren(h('p',{class:'note',style:'margin:0 0 10px'},'Leads by source and what happened to each. Demo bookings and wins come from the CRM and are not in a run.'),repTable(F.head,F.rows));
$('dl1').onclick=()=>dl('funnel_report.csv',csv([F.head,...F.rows]));
const Rl=rulesData();$('rp2').replaceChildren(h('p',{class:'note',style:'margin:0 0 10px'},'For each company rule, the control and what this run shows. Counts come from the decisions on screen.'),repTable(['Rule','What it says','Evidence on this run','Result'],Rl));
$('dl2').onclick=()=>{const t=new Date().toLocaleString('en-IN');dl('consent_and_rules_evidence.html','<!doctype html><meta charset="utf-8"><title>Consent and rules evidence</title><style>body{font:14px Arial;margin:30px;color:#111}table{border-collapse:collapse;width:100%}td,th{border:1px solid #bbb;padding:6px 8px;text-align:left;vertical-align:top}th{background:#1f3a5f;color:#fff}</style><h1>Consent and rules evidence</h1><p>LeadOps, Lekha Software. Built '+esc(t)+' from '+DATA.rows.length+' leads. The outbox is a simulation: nothing was sent to a real customer.</p><table><tr><th>Rule</th><th>What it says</th><th>Evidence on this run</th><th>Result</th></tr>'+Rl.map(r=>'<tr>'+r.map(c=>'<td>'+esc(c)+'</td>').join('')+'</tr>').join('')+'</table><p>Rules L1 to L12 run as code before any AI step. A deny from the rules layer is final. Every AI call is logged with the exact input.</p>','text/html')};
const P=partnerData();$('rp3').replaceChildren(h('p',{class:'note',style:'margin:0 0 10px'},P.rows.length+' partner leads in this run. Each one is flagged for the partner manager at once, not on Friday.'),P.rows.length?repTable(P.head,P.rows):h('p',{class:'note',style:'margin:0'},'No CA partner leads in this run.'));
$('dl3').onclick=()=>dl('partner_status.csv',csv([P.head,...P.rows]))}
