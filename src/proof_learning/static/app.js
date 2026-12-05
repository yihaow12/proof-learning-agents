"use strict";
const $ = id => document.getElementById(id);
const topicNames = {};
const dimensionNames = {definitions:"Definitions and conditions",tool_selection:"Method selection",proof_construction:"Proof construction",transfer:"Transfer",delayed_recall:"Delayed review"};
const roleNames = {tutor:"Main tutor",designer:"Teaching designer",reviewer:"Proof reviewer",assessor:"Assessment agent",controller:"Controller"};
const verdictNames = {pass:"Pass",gap:"Needs repair",uncertain:"Needs verification"};
let config, state, busy = false, noticeTimer;
function stored(key, fallback) { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; } }
function save(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* Server still persists the record. */ } }
function remove(key) { try { localStorage.removeItem(key); } catch {} }
function element(tag, className, text) { const node = document.createElement(tag); if(className) node.className=className; if(text!==undefined) node.textContent=text; return node; }
function notice(message, error=false) { clearTimeout(noticeTimer); $("notice").textContent=message; $("notice").className=error?"error":""; $("notice").hidden=false; noticeTimer=setTimeout(()=>$("notice").hidden=true,error?10000:5000); }
async function api(path, body) {
  let response;
  try { response=await fetch(path, body ? {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)} : {}); }
  catch { const error=new Error("Cannot connect to the local server. The action may already be saved; use “Retry last action” to confirm."); error.network=true; throw error; }
  let data;
  try { data=await response.json(); } catch { const error=new Error("The response was incomplete. Retry to confirm whether the action was saved."); error.network=true; throw error; }
  if(!response.ok) { const error=new Error(typeof data.detail==="string"?data.detail:"The input failed validation. Check it and try again."); error.status=response.status; throw error; }
  return data;
}
function setBusy(value) { busy=value; document.querySelectorAll("button, #record-select, #scope-options input").forEach(node=>node.disabled=value); $("busy-status").textContent=value?(config?.mode==="live"?"The team is processing your request…":"Saving…"):""; if(!value && state) updateButtons(); }
function draftKey(){return state?`proof-draft-${state.id}-${state.active.id}`:"";}
function saveDraft(){if(state)save(draftKey(),$("answer").value);$("char-count").textContent=`${$("answer").value.length} / 16000`;}
function pending(){return state?stored(`proof-pending-${state.id}`,null):null;}
function updateButtons(){
  if(!state)return;
  const task=state.active, lock=!!pending();
  ["submit-button","hint-button","explain-button","solution-button","next-button","review-button","new-session","recheck-button"].forEach(id=>$(id).disabled=lock);
  $("submit-button").disabled=lock||task.status==="passed";
  $("hint-button").disabled=lock||task.hint_level>=3||task.solution_seen;
  $("solution-button").disabled=lock||task.solution_seen;
  $("next-button").disabled=lock||state.practice_remaining===0;
  $("review-button").disabled=lock||!state.reviews.some(r=>r.due);
  $("recheck-button").disabled=lock||config.mode!=="live";
  $("network-retry").hidden=!lock;
}
function renderMessage(kind,text,label){const box=element("div",`message ${kind}`);box.append(element("div","message-label",label),element("p","",text));$("messages").append(box);}
function render(){
  $("setup").hidden=true;$("workspace").hidden=false;
  $("workspace-subtitle").textContent=`Study session ${state.study_session} · One question at a time · Record version ${state.version}`;
  $("demo-note").hidden=state.mode!=="demo";
  const records=stored("proof-records",[]), old=records.find(r=>r.id===state.id);
  if(!old) records.push({id:state.id,created_at:state.created_at});
  save("proof-records",records);save("proof-current",state.id);
  $("record-select").replaceChildren();
  records.slice().reverse().forEach((r,i)=>{const op=element("option","",`${new Date(r.created_at).toLocaleDateString()} · ${r.id.slice(0,6)}`);op.value=r.id;op.selected=r.id===state.id;$("record-select").append(op);});
  $("export-link").href=`/api/sessions/${state.id}/export`;
  const task=state.active;
  $("task-mode").textContent={assessment:"Unassisted review",practice:"Guided practice",unresolved:"Needs verification"}[task.mode];
  $("topic-label").textContent=topicNames[task.problem.topic];$("source-label").textContent=task.problem.source;
  $("problem-title").textContent=task.problem.title;$("problem-prompt").textContent=task.problem.prompt;
  $("conventions").textContent=task.problem.conventions;
  $("task-status").textContent={awaiting:"Waiting for your first attempt",passed:"Current proof passed review",needs_repair:"Original answer retained; continue repairing it",pending:"Original answer saved · Review needs verification",set_aside:"Set aside",skipped:"Not yet answered"}[task.status];
  $("next-button").textContent=task.status==="passed"?"Next question →":"Skip to another question →";
  $("attempt-label").textContent=task.attempts.length?`${task.attempts.length} original answer(s) retained`:(task.previously_seen?"Previously seen in another record":task.hint_level||task.solution_seen?"Help recorded":"First unassisted attempt");
  $("hint-button").textContent=`Hint H${Math.min(3,task.hint_level+1)}`;
  $("help-note").textContent=task.solution_seen?"Full solution viewed. Later completion will be recorded as assisted.":task.hint_level?`Help received on this problem (H${task.hint_level}). The existing first-attempt record is unchanged.`:"Help is provided on request. Results after help are recorded separately.";
  $("recheck-button").hidden=task.attempts.length===0;
  $("answer").value=stored(draftKey(),"");saveDraft();
  $("messages").replaceChildren();
  const shown=new Set();
  task.messages.forEach(message=>{
    if(message.kind==="intro")return;
    if(message.attempt_id&&!shown.has(message.attempt_id)){
      const attempt=task.attempts.find(a=>a.id===message.attempt_id);
      if(attempt){renderMessage("student",attempt.answer,`Your original answer · ${attempt.independent_eligible?"First unassisted attempt":attempt.previously_seen?"Repeated-item attempt":"Attempt after help / feedback"}`);shown.add(attempt.id);}
    }
    renderMessage(message.kind,message.text,{hint:"Main tutor · Graded hint",solution:"Main tutor · Full solution on request",explain:"Main tutor · Concept explanation",feedback:"Main tutor · Review feedback"}[message.kind]||"Learning record");
  });
  if(!task.messages.some(m=>m.kind!=="intro"))$("messages").append(element("p","empty-message","Your answers and the help you receive will be saved here."));
  $("dimensions").replaceChildren();
  Object.entries(dimensionNames).forEach(([key,name])=>{const row=element("div","dimension-row"),data=state.dimensions[key],empty=data.independent+data.assisted+data.repeated===0;row.append(element("span","",name),element("span",`dimension-count${empty?" empty":""}`,empty?"No passing evidence yet":`● ${data.independent}　○ ${data.assisted}　↻ ${data.repeated}`));$("dimensions").append(row);});
  $("evidence-list").replaceChildren();
  state.evidence.slice().reverse().forEach(e=>{const entry=element("div","attempt-entry");entry.append(element("p","",`${topicNames[e.topic]} · ${e.label}`),element("small","",`First: ${verdictNames[e.first_verdict]} · Latest: ${verdictNames[e.latest_verdict]} · ${e.review_count} review(s)`));$("evidence-list").append(entry);});
  if(!state.evidence.length)$("evidence-list").append(element("p","empty-message","No answer submitted yet."));
  $("review-count").textContent=state.reviews.filter(r=>r.due).length;
  $("review-list").replaceChildren();
  state.reviews.forEach(r=>{
    const entry=element("div",`review-entry${r.due?" due":""}`),label=r.kind==="delayed"?"Delayed review":"Next study session";
    let status={passed:"Passed independently",assisted:"Completed with assistance",active:"Review in progress",unfinished:"Set aside; resume from previous questions"}[r.status];
    if(!status)status=r.due?"Due now · Uses an unseen problem":r.kind==="next_session"?"Available in the next study session":`From ${new Date(r.due_at).toLocaleDateString()}, in a new study session`;
    entry.append(element("p","",`${label} · ${topicNames[r.topic]}`),element("small","",status));$("review-list").append(entry);
  });
  if(!state.reviews.length)$("review-list").append(element("p","empty-message","Review is scheduled after an answer submission or help request."));
  $("trace-list").replaceChildren();
  state.trace.slice().reverse().forEach(t=>{const kinds={model:"Model",rule:"Rule",reference:"Reference material",demo:"Demo",fallback:"Fallback",failed:"Incomplete"};$("trace-list").append(element("li","",`${roleNames[t.role]} · ${t.action} (${kinds[t.status]})`));});
  $("scope-tags").replaceChildren();state.scope.forEach(s=>$("scope-tags").append(element("span","",topicNames[s])));
  $("archive-list").replaceChildren();
  state.archive.slice().reverse().forEach(t=>{const row=element("div","archive-entry"),button=element("button","","Resume this question");button.type="button";button.addEventListener("click",()=>send("resume",{task_id:t.id}));row.append(element("p","",t.problem.title),button);$("archive-list").append(row);});
  if(!state.archive.length)$("archive-list").append(element("p","empty-message","No previous questions yet."));
  updateButtons();
}
async function send(action,extra={},retry=false){
  if(busy||!state)return;
  if(!retry&&pending()){notice("First confirm whether the last action was saved.",true);return;}
  saveDraft();const oldDraft=draftKey();
  const command=retry?pending():{request_id:crypto.randomUUID().replaceAll("-",""),version:state.version,action,...extra};
  if(!command)return;
  const currentId=state.id;save(`proof-pending-${currentId}`,command);setBusy(true);
  try{
    const result=await api(`/api/sessions/${currentId}/commands`,command);
    remove(`proof-pending-${currentId}`);
    if(command.action==="submit")remove(oldDraft);
    if(result.version>=state.version)state=result;
    render();
    if(command.action==="new_session")notice("Next study session started. Delayed reviews still wait until their due dates.");
    else notice("Saved.");
  }catch(error){
    if(!error.network)remove(`proof-pending-${currentId}`);
    if(error.status===409){try{state=await api(`/api/sessions/${currentId}`);render();}catch{}}
    notice(error.message,true);
  }finally{setBusy(false);}
}
function showSetup(){saveDraft();$("workspace").hidden=true;$("setup").hidden=false;$("setup-back").hidden=!state;}
async function loadRecord(id){setBusy(true);try{state=await api(`/api/sessions/${id}`);render();}catch(error){notice(error.message,true);if(!state)showSetup();}finally{setBusy(false);}}
$("start-form").addEventListener("submit",async event=>{event.preventDefault();if(busy)return;const scope=[...document.querySelectorAll("#scope-options input:checked")].map(n=>n.value);setBusy(true);try{state=await api("/api/sessions",{scope});render();}catch(error){notice(error.message,true);}finally{setBusy(false);}});
$("answer-form").addEventListener("submit",event=>{event.preventDefault();send("submit",{answer:$("answer").value});});
$("answer").addEventListener("input",saveDraft);
$("hint-button").addEventListener("click",()=>send("hint"));$("solution-button").addEventListener("click",()=>send("solution"));$("explain-button").addEventListener("click",()=>send("explain"));
$("next-button").addEventListener("click",()=>send("next"));$("review-button").addEventListener("click",()=>send("review"));$("new-session").addEventListener("click",()=>send("new_session"));$("recheck-button").addEventListener("click",()=>send("recheck"));
$("retry-button").addEventListener("click",()=>send(null,{},true));$("new-record").addEventListener("click",showSetup);$("setup-back").addEventListener("click",render);
$("record-select").addEventListener("change",event=>{saveDraft();loadRecord(event.target.value);});
$("about-open").addEventListener("click",()=>$("about-dialog").showModal());$("about-close").addEventListener("click",()=>$("about-dialog").close());
async function boot(){
  try{
    config=await api("/api/config");$("mode-badge").textContent=config.mode==="live"?"Live mode configured":"Offline demo";$("mode-badge").className=`pill ${config.mode}`;
    $("pilot-link").hidden = !config.synthetic_pilot;
    config.topics.forEach((t,index)=>{
      topicNames[t.id]=t.label;const label=element("label","scope-option"),check=element("input"),text=element("span","",t.label);
      check.type="checkbox";check.value=t.id;check.checked=index===0;
      text.append(element("small","",t.prerequisites.length?"Includes the preceding prerequisites":"Begin with the definition of divisibility"));label.append(check,text);$("scope-options").append(label);
      check.addEventListener("change",()=>{
        const checks=[...document.querySelectorAll("#scope-options input")];
        if(check.checked)t.prerequisites.forEach(id=>checks.find(c=>c.value===id).checked=true);
        else config.topics.filter(x=>x.prerequisites.includes(t.id)).forEach(x=>checks.find(c=>c.value===x.id).checked=false);
      });
    });
    const id=stored("proof-current",null);if(id)await loadRecord(id);else showSetup();
  }catch(error){notice(error.message,true);$("mode-badge").textContent="Server disconnected";}
}
boot();
