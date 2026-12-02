/* Desk view and Insight chat. Everything here runs in the browser on the run on screen. Only compact, name-free rows go to /api/chat. */
let OVR=[];try{OVR=JSON.parse(sessionStorage.getItem('ovr')||'[]')}catch(e){}
const saveOvr=()=>{try{sessionStorage.setItem('ovr',JSON.stringify(OVR.slice(-200)))}catch(e){}};
function compactRows(){if(!DATA)return[];return DATA.rows.map(r=>{const d=r.decision,cl=d.clean||{},ap=cl.ai_payload||{},tr=d.triage||{},sc=d.score||{},rt=d.route||{},ck=d.check||{},ob=d.outbox||{};
return{lead_id:d.lead_id,status:d.final_status||'',source:ap.source||'',business_type:ap.business_type||'',size_band:ap.size_band||'',city:ap.city||'',band:sc.band||'',points:sc.points??null,intent:tr.intent||'',urgency:tr.urgency||'',confidence:tr.confidence??null,needs_human:!!d.needs_human,human_reason:d.human_reason||'',rep_id:rt.rep_id||null,route_type:rt.route_type||'',fallback_reason:rt.fallback_reason||'',partner_flag:!!rt.partner_flag,clock_due:rt.clock_due||null,alert_manager:!!rt.alert_manager,check_verdict:ck.verdict||'',failed_checks:ck.failed_checks||[],outbox_status:ob.status||'',outbox_channel:ob.channel||null,outbox_reason:ob.reason||'',blocked_rules:(cl.permissions||[]).filter(p=>!p.allowed).map(p=>p.channel+':'+(p.rule||'rule')),factors:(sc.factors||[]).map(f=>({factor:f.factor,value:f.value,points:f.points}))}})}
const dkEmpty=t=>h('p',{class:'note'},t);
function drawDesk(){const ag=$('dk-ag');ag.innerHTML='';
if(!DATA){ag.append(dkEmpty('No run yet. Open Run and process the demo leads or your own file. The Desk fills from that run.'));$('dk-q').innerHTML='';$('dk-rep').innerHTML='';$('dk-wi').innerHTML='';$('dk-qn').textContent='';return}
const A=DATA.audit||[],n=DATA.rows.length,by=s=>A.filter(a=>a.step===s).length;
const cards=[['A01 Triage','ai','Reads the allowed fields only',by('triage')+' AI reads','Picks intent and urgency from fixed lists.'],
['A02 Rep brief','ai','Writes the brief for the rep',by('brief')+' briefs','Summary, reasons, next step. Messages come from approved sentences.'],
['A03 Checker','ai','Blocks unapproved claims',by('checker')+' checks','Defaults to block if it cannot run. Code checks the text again.'],
['A04 Insight chat','ai','Answers from this run','Ask below','Numbers come from fixed queries. The model only words them.'],
['Rules, score and routing','code','Plain code, no AI',n+' leads','Consent, Do Not Disturb, duplicates, points score, rep routing, 30-minute clock.']];
cards.forEach(c=>ag.append(h('div',{class:'agc'},h('h3',null,c[0],h('span',{class:'tag '+c[1]},c[1]==='ai'?'AI':'code')),h('div',{class:'big'},c[3]),h('p',null,c[2]),h('p',null,c[4]))));
const X=DATA.rows.map(r=>r.decision);
const Q=X.filter(d=>d.needs_human||(d.route&&d.route.alert_manager)),done=id=>OVR.filter(o=>o.lead_id===id).pop();
$('dk-qn').textContent=Q.length+' of '+n+' leads';const q=$('dk-q');q.innerHTML='';
if(!Q.length)q.append(dkEmpty('Nothing needs a person in this run.'));
const reps=[...new Set(X.map(d=>d.route&&d.route.rep_id).filter(Boolean))].sort();
Q.slice(0,60).forEach(d=>{const L=LEADS[d.lead_id]||{},o=done(d.lead_id),sc=d.score||{},rt=d.route||{};
const act=h('div',{class:'act'});
if(o)act.append(h('span',{class:'tag'},o.action==='reassign'?'Reassigned to '+o.to:o.action==='approve'?'Approved':'Rejected'),h('button',{class:'key ghost sm',onclick:()=>{OVR=OVR.filter(x=>x!==o);saveOvr();drawDesk()}},'Undo'));
else{const sel=h('select',{class:'f','aria-label':'Reassign '+d.lead_id},h('option',{value:''},'Reassign to…'),reps.map(r=>h('option',{value:r},r)));sel.onchange=()=>{if(sel.value){OVR.push({lead_id:d.lead_id,action:'reassign',to:sel.value,at:new Date().toISOString()});saveOvr();drawDesk()}};
act.append(h('button',{class:'key li sm',onclick:()=>{OVR.push({lead_id:d.lead_id,action:'approve',at:new Date().toISOString()});saveOvr();drawDesk()}},'Approve'),sel,h('button',{class:'key ghost sm',onclick:()=>{OVR.push({lead_id:d.lead_id,action:'reject',at:new Date().toISOString()});saveOvr();drawDesk()}},'Reject'))}
q.append(h('div',{class:'q'+(o?' done':'')},h('b',null,d.lead_id),h('div',null,(L.company||'')+(sc.band?' · '+sc.band+' '+sc.points+' pts':''),h('small',null,(d.human_reason||'Manager alert: first-choice rep not available')+(rt.rep_id?' · rep '+rt.rep_id:''))),act))});
if(Q.length>60)q.append(dkEmpty('Showing the first 60 of '+Q.length+'.'));
const load={};X.forEach(d=>{const r=d.route&&d.route.rep_id;if(!r)return;const o=load[r]||(load[r]={n:0,hot:0});o.n++;if(d.score&&d.score.band==='hot')o.hot++});
const mx=Math.max(1,...Object.values(load).map(o=>o.n)),br=$('dk-rep');br.innerHTML='';
Object.entries(load).sort((a,b)=>b[1].n-a[1].n).forEach(([r,o])=>br.append(h('div',{class:'br'},h('b',null,r),h('u',null,h('i',{style:'width:'+(100*o.n/mx)+'%'})),h('span',null,o.n+(o.hot?' ('+o.hot+' hot)':'')))));
if(!Object.keys(load).length)br.append(dkEmpty('No leads were routed to a rep in this run.'));
drawWhatIf()}
function drawWhatIf(){const t=+$('dk-th').value;$('dk-thv').textContent=t+' points';const w=$('dk-wi');w.innerHTML='';if(!DATA)return;
const P=DATA.rows.map(r=>r.decision).filter(d=>d.score).map(d=>d.score.points),base=P.filter(p=>p>=66).length,now=P.filter(p=>p>=t).length,warm=P.filter(p=>p<t&&p>=t-15).length;
w.append(h('div',{class:'row',style:'display:flex;gap:12px;flex-wrap:wrap'},[['Hot at '+t,now],['Hot at 66 (live)',base],['Change',(now-base>0?'+':'')+(now-base)],['Scored leads',P.length]].map(k=>h('div',{class:'nd'},h('div',{class:'kpi'},h('b',null,String(k[1])),h('span',null,k[0]))))),
h('p',{class:'note'},now>base?'More Hot leads means more 30-minute clocks for the same people. Check rep capacity before using a lower cut-off.':now<base?'Fewer Hot leads means some good leads fall to Warm and lose the 30-minute clock.':'Same as the live cut-off.'))}
$('dk-th').oninput=drawWhatIf;
$('dk-dl').onclick=()=>dl('desk_actions.csv',csv([['lead_id','action','reassigned_to','at']].concat(OVR.map(o=>[o.lead_id,o.action,o.to||'',o.at]))));
/* Insight chat */
const CH=[],SUG=['How many leads are Hot, Warm and Cold?','Why were messages held?','Which leads need a person?','What does rule L11 say?','How does the Checker agent work?','What does the AI cost so far?'];
function cadd(role,txt,x){const m=h('div',{class:'m '+(role==='u'?'u':'a')},txt);if(x){m.append(h('div',{class:'meta'},x.mode==='ai'?'Worded by AI, numbers counted by code':x.mode==='policy'?'Blocked by rule L4':'Answered by rules, no AI used'));
if(x.trace&&x.trace.length)m.append(h('details',null,h('summary',null,'How I got this'),h('pre',null,x.trace.map(t=>t.tool+' '+JSON.stringify(t.args||{})).join('\n')+(x.docs&&x.docs.length?'\nnotes: '+x.docs.join(', '):''))))}
$('cmsgs').append(m);$('cmsgs').scrollTop=1e9;return m}
async function cask(qq){qq=(qq||'').trim();if(!qq)return;cadd('u',qq);$('cin').value='';$('csug').style.display='none';const w=cadd('a','Thinking…');$('csend').disabled=true;
try{const r=await api('/api/chat',{method:'POST',body:JSON.stringify({question:qq,rows:compactRows(),cost:DATA?DATA.cost:{},overrides:OVR,history:CH.slice(-3),rules_only:$('stop')?$('stop').checked:false})});
w.remove();cadd('a',r.answer,r);CH.push({q:qq,a:r.answer});if(!DATA&&r.mode!=='policy')cadd('a','Tip: run the leads first (Run tab) so I can answer about them. I can already explain how the system works.')}
catch(e){w.remove();cadd('a',e.message)}finally{$('csend').disabled=false;$('cin').focus()}}
$('cform').onsubmit=e=>{e.preventDefault();cask($('cin').value)};
SUG.forEach(s=>$('csug').append(h('button',{type:'button',onclick:()=>cask(s)},s)));
const ctog=on=>{$('cdock').classList.toggle('on',on);$('cbtn').setAttribute('aria-expanded',on);if(on){if(!$('cmsgs').children.length)cadd('a','Hi. I answer from the leads in this run and from the company rules and workflow notes. I can count, list lead IDs, explain one lead, and explain how each agent works. I cannot show names, phone numbers or emails.');$('cin').focus()}};
$('cbtn').onclick=()=>ctog(!$('cdock').classList.contains('on'));$('cx').onclick=()=>ctog(false);
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&$('cdock').classList.contains('on'))ctog(false)});
