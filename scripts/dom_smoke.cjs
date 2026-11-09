/* Optional DOM integration test. Requires jsdom, not a browser.
   NODE_PATH=/path/to/node_modules node scripts/dom_smoke.cjs
   Starts an isolated demo server/database and runs the real frontend JS.
   This checks behavior, not pixel layout or real browser compatibility. */
const {JSDOM, VirtualConsole} = require("jsdom");
const assert = require("node:assert/strict");
const {spawn} = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const crypto = require("node:crypto");
const root = path.resolve(__dirname,"..");
const temporary = fs.mkdtempSync(path.join(os.tmpdir(),"proof-dom-"));
const port = process.env.PROOF_DOM_PORT || "8767";
const url = `http://127.0.0.1:${port}`;
const server = spawn(process.env.PROOF_PYTHON || "python3", ["-m","proof_learning"], {
  cwd:root, env:{...process.env,PYTHONPATH:path.join(root,"src"),PROOF_MODE:"demo",PROOF_DB:path.join(temporary,"learning.db"),PROOF_PORT:port},
  stdio:["ignore","pipe","pipe"]
});
let serverLog="", dom, loseNext=false;
server.stdout.on("data",chunk=>serverLog+=chunk);server.stderr.on("data",chunk=>serverLog+=chunk);
const delay = ms => new Promise(resolve=>setTimeout(resolve,ms));
async function waitFor(predicate,label){for(let i=0;i<200;i++){if(await predicate())return;await delay(25);}throw new Error("Timed out: "+label);}
const errors=[];
async function open(storage={}){
  const virtualConsole=new VirtualConsole();virtualConsole.on("jsdomError",error=>errors.push(error.message));
  dom=await JSDOM.fromURL(url, {runScripts:"dangerously",resources:"usable",pretendToBeVisual:true,virtualConsole,
    beforeParse(window){
      for(const [key,value] of Object.entries(storage))window.localStorage.setItem(key,value);
      if(!window.crypto.randomUUID)window.crypto.randomUUID=crypto.randomUUID;
      window.fetch=async(input,options)=>{
        const target=new URL(input,url);const response=await fetch(target,options);
        if(loseNext&&target.pathname.endsWith("/commands")){loseNext=false;throw new Error("simulated response loss after commit");}
        return response;
      };
    }
  });
}
const node=id=>dom.window.document.getElementById(id);
const text=id=>node(id).textContent;
async function settled(){await waitFor(()=>node("busy-status").textContent==="","command completion");}
function fill(value){node("answer").value=value;node("answer").dispatchEvent(new dom.window.Event("input",{bubbles:true}));}
async function click(id){node(id).click();await settled();}
async function record(){const id=JSON.parse(dom.window.localStorage.getItem("proof-current"));return (await fetch(`${url}/api/sessions/${id}`)).json();}
async function main(){
  await waitFor(async()=>{try{return (await fetch(url+"/api/config")).ok;}catch{return false;}},"server startup");
  await open();await waitFor(()=>!node("setup").hidden,"onboarding");
  dom.window.document.querySelector('input[value="euclid"]').click();
  assert.equal(dom.window.document.querySelectorAll("#scope-options input:checked").length,4);
  await click("start-button");await waitFor(()=>!node("workspace").hidden,"workbench");
  assert.equal(text("problem-title"),"Transitivity of divisibility");
  fill("A draft that must survive reload.");
  const saved={...dom.window.localStorage};dom.window.close();
  await open(saved);await waitFor(()=>!node("workspace").hidden,"record restore");
  assert.equal(node("answer").value,"A draft that must survive reload.");
  fill("<img src=x onerror='window.pwned=1'> By definition, b=ar and c=bs, so c=a(rs).");
  await click("submit-button");
  assert.match(text("messages"),/Offline demo mode cannot review arbitrary proofs/);
  assert.equal(dom.window.document.querySelectorAll("#messages img").length,0);
  assert.equal(dom.window.pwned,undefined);
  assert.match(text("dimensions"),/No passing evidence yet/);
  await click("hint-button");assert.match(text("help-note"),/H1/);
  await click("solution-button");assert.match(text("help-note"),/Full solution viewed/);
  await click("next-button");assert.equal(text("problem-title"),"Changing the pair, preserving common divisors");
  await click("new-session");assert.equal(node("review-button").disabled,false);
  await click("review-button");assert.equal(text("task-mode"),"Unassisted review");
  assert.equal(text("problem-title"),"Common divisors and linear combinations");
  const before=await record();loseNext=true;await click("hint-button");
  assert.equal(node("network-retry").hidden,false);
  assert.equal((await record()).version,before.version+1);
  await click("retry-button");assert.equal(node("network-retry").hidden,true);
  const after=await record();assert.equal(after.version,before.version+1);assert.equal(after.active.hint_level,1);
  assert.equal(text("task-mode"),"Guided practice");
  const archived=[...dom.window.document.querySelectorAll(".archive-entry")].find(n=>n.textContent.includes("Transitivity of divisibility"));
  archived.querySelector("button").click();await settled();
  assert.equal(text("problem-title"),"Transitivity of divisibility");assert.match(text("help-note"),/Full solution viewed/);
  const exported=await (await fetch(new URL(node("export-link").getAttribute("href"),url))).json();
  const attempt=exported.record.active.attempts[0];
  assert.equal(attempt.independent_eligible,true);assert.equal(attempt.solution_seen,false);
  assert.equal(attempt.reviews[0].verdict,"uncertain");
  assert.equal(errors.length,0,errors.join("\n"));
  console.log("DOM integration passed: scope prerequisites, real API calls, draft/record restore, escaped student text, help, review, lost-response retry, task resume, and export.");
}
main().catch(error=>{console.error(error);console.error(serverLog);process.exitCode=1;}).finally(async()=>{
  if(dom)dom.window.close();server.kill();await new Promise(resolve=>server.once("exit",resolve));fs.rmSync(temporary,{recursive:true,force:true});
});
