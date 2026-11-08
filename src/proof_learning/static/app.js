"use strict";
const $ = id => document.getElementById(id);
const topicNames = {};
const dimensionNames = {definitions:"定义与条件",tool_selection:"工具选择",proof_construction:"证明构造",transfer:"迁移",delayed_recall:"延迟保持"};
const roleNames = {tutor:"主导师",designer:"教研员",reviewer:"审查员",assessor:"测评员",controller:"控制器"};
const verdictNames = {pass:"通过",gap:"需修补",uncertain:"待核实"};
let config, state, busy = false, noticeTimer;
function stored(key, fallback) { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; } }
function save(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* Server still persists the record. */ } }
function remove(key) { try { localStorage.removeItem(key); } catch {} }
function element(tag, className, text) { const node = document.createElement(tag); if(className) node.className=className; if(text!==undefined) node.textContent=text; return node; }
function notice(message, error=false) { clearTimeout(noticeTimer); $("notice").textContent=message; $("notice").className=error?"error":""; $("notice").hidden=false; noticeTimer=setTimeout(()=>$("notice").hidden=true,error?10000:5000); }
async function api(path, body) {
  let response;
  try { response=await fetch(path, body ? {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)} : {}); }
  catch { const error=new Error("无法连接本机服务。操作可能已保存，请使用“重试刚才操作”确认。"); error.network=true; throw error; }
  let data;
  try { data=await response.json(); } catch { const error=new Error("没有收到完整响应，请重试确认保存结果。"); error.network=true; throw error; }
  if(!response.ok) { const error=new Error(typeof data.detail==="string"?data.detail:"输入未通过校验，请检查后重试。"); error.status=response.status; throw error; }
  return data;
}
function setBusy(value) { busy=value; document.querySelectorAll("button, #record-select, #scope-options input").forEach(node=>node.disabled=value); $("busy-status").textContent=value?(config?.mode==="live"?"角色正在处理，请稍候…":"正在保存…"):""; if(!value && state) updateButtons(); }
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
  $("workspace-subtitle").textContent=`第 ${state.study_session} 次学习 · 每次只处理一个问题 · 记录版本 ${state.version}`;
  $("demo-note").hidden=state.mode!=="demo";
  const records=stored("proof-records",[]), old=records.find(r=>r.id===state.id);
  if(!old) records.push({id:state.id,created_at:state.created_at});
  save("proof-records",records);save("proof-current",state.id);
  $("record-select").replaceChildren();
  records.slice().reverse().forEach((r,i)=>{const op=element("option","",`${new Date(r.created_at).toLocaleDateString()} · ${r.id.slice(0,6)}`);op.value=r.id;op.selected=r.id===state.id;$("record-select").append(op);});
  $("export-link").href=`/api/sessions/${state.id}/export`;
  const task=state.active;
  $("task-mode").textContent={assessment:"无提示复测",practice:"辅导练习",unresolved:"待核实"}[task.mode];
  $("topic-label").textContent=topicNames[task.problem.topic];$("source-label").textContent=task.problem.source;
  $("problem-title").textContent=task.problem.title;$("problem-prompt").textContent=task.problem.prompt;
  $("conventions").textContent=task.problem.conventions;
  $("task-status").textContent={awaiting:"等待你的首次尝试",passed:"当前证明通过审查",needs_repair:"保留原答，继续修补",pending:"原答已保存 · 审查待核实",set_aside:"已暂存",skipped:"尚未作答"}[task.status];
  $("next-button").textContent=task.status==="passed"?"下一题 →":"跳过并换题 →";
  $("attempt-label").textContent=task.attempts.length?`已保留 ${task.attempts.length} 份原答`:(task.previously_seen?"曾在其他记录见过这道题":task.hint_level||task.solution_seen?"帮助已记录":"首次无提示尝试");
  $("hint-button").textContent=`提示 H${Math.min(3,task.hint_level+1)}`;
  $("help-note").textContent=task.solution_seen?"已看过完整解答。后续完成会记为辅助后完成。":task.hint_level?`本题已获得帮助（H${task.hint_level}）。已有首次作答记录不会被改写。`:"只在你请求时提供帮助。帮助后的结果会单独记录。";
  $("recheck-button").hidden=task.attempts.length===0;
  $("answer").value=stored(draftKey(),"");saveDraft();
  $("messages").replaceChildren();
  const shown=new Set();
  task.messages.forEach(message=>{
    if(message.kind==="intro")return;
    if(message.attempt_id&&!shown.has(message.attempt_id)){
      const attempt=task.attempts.find(a=>a.id===message.attempt_id);
      if(attempt){renderMessage("student",attempt.answer,`你的原答 · ${attempt.independent_eligible?"首次无提示":attempt.previously_seen?"重复题尝试":"辅助 / 反馈后尝试"}`);shown.add(attempt.id);}
    }
    renderMessage(message.kind,message.text,{hint:"主导师 · 分级提示",solution:"主导师 · 按请求展示完整解答",explain:"主导师 · 概念说明",feedback:"主导师 · 审查反馈"}[message.kind]||"学习记录");
  });
  if(!task.messages.some(m=>m.kind!=="intro"))$("messages").append(element("p","empty-message","你的作答与收到的帮助将保存在这里。"));
  $("dimensions").replaceChildren();
  Object.entries(dimensionNames).forEach(([key,name])=>{const row=element("div","dimension-row"),data=state.dimensions[key],empty=data.independent+data.assisted+data.repeated===0;row.append(element("span","",name),element("span",`dimension-count${empty?" empty":""}`,empty?"尚无通过证据":`● ${data.independent}　○ ${data.assisted}　↻ ${data.repeated}`));$("dimensions").append(row);});
  $("evidence-list").replaceChildren();
  state.evidence.slice().reverse().forEach(e=>{const entry=element("div","attempt-entry");entry.append(element("p","",`${topicNames[e.topic]} · ${e.label}`),element("small","",`首次：${verdictNames[e.first_verdict]} · 最新：${verdictNames[e.latest_verdict]} · 审查 ${e.review_count} 次`));$("evidence-list").append(entry);});
  if(!state.evidence.length)$("evidence-list").append(element("p","empty-message","尚未提交作答。"));
  $("review-count").textContent=state.reviews.filter(r=>r.due).length;
  $("review-list").replaceChildren();
  state.reviews.forEach(r=>{
    const entry=element("div",`review-entry${r.due?" due":""}`),label=r.kind==="delayed"?"延迟复测":"下一次学习";
    let status={passed:"已独立通过",assisted:"辅助后完成",active:"正在复测",unfinished:"已暂存，可从之前的题目恢复"}[r.status];
    if(!status)status=r.due?"已到期 · 使用未见题":r.kind==="next_session"?"开启下一次学习后可用":`${new Date(r.due_at).toLocaleDateString()} 起，且需新的学习会话`;
    entry.append(element("p","",`${label} · ${topicNames[r.topic]}`),element("small","",status));$("review-list").append(entry);
  });
  if(!state.reviews.length)$("review-list").append(element("p","empty-message","提交一次作答或请求帮助后，建立复测安排。"));
  $("trace-list").replaceChildren();
  state.trace.slice().reverse().forEach(t=>{const kinds={model:"模型",rule:"规则",reference:"参考材料",demo:"演示",fallback:"回退",failed:"未完成"};$("trace-list").append(element("li","",`${roleNames[t.role]} · ${t.action}（${kinds[t.status]}）`));});
  $("scope-tags").replaceChildren();state.scope.forEach(s=>$("scope-tags").append(element("span","",topicNames[s])));
  $("archive-list").replaceChildren();
  state.archive.slice().reverse().forEach(t=>{const row=element("div","archive-entry"),button=element("button","","恢复这道题");button.type="button";button.addEventListener("click",()=>send("resume",{task_id:t.id}));row.append(element("p","",t.problem.title),button);$("archive-list").append(row);});
  if(!state.archive.length)$("archive-list").append(element("p","empty-message","还没有其他题目。"));
  updateButtons();
}
async function send(action,extra={},retry=false){
  if(busy||!state)return;
  if(!retry&&pending()){notice("请先确认刚才操作的保存结果。",true);return;}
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
    if(command.action==="new_session")notice("已开启下一次学习；日期尚未到期的延迟复测仍会等待。");
    else notice("已保存。");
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
    config=await api("/api/config");$("mode-badge").textContent=config.mode==="live"?"已接入模型":"离线演示";$("mode-badge").className=`pill ${config.mode}`;
    config.topics.forEach((t,index)=>{
      topicNames[t.id]=t.label;const label=element("label","scope-option"),check=element("input"),text=element("span","",t.label);
      check.type="checkbox";check.value=t.id;check.checked=index===0;
      text.append(element("small","",t.prerequisites.length?"包含前面的基础知识":"从整除的定义开始"));label.append(check,text);$("scope-options").append(label);
      check.addEventListener("change",()=>{
        const checks=[...document.querySelectorAll("#scope-options input")];
        if(check.checked)t.prerequisites.forEach(id=>checks.find(c=>c.value===id).checked=true);
        else config.topics.filter(x=>x.prerequisites.includes(t.id)).forEach(x=>checks.find(c=>c.value===x.id).checked=false);
      });
    });
    const id=stored("proof-current",null);if(id)await loadRecord(id);else showSetup();
  }catch(error){notice(error.message,true);$("mode-badge").textContent="服务未连接";}
}
boot();
