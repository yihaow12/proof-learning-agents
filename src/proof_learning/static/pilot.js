"use strict";
const byId = id => document.getElementById(id);
const base = "/api/v2/sessions";
const recordPath = id => base + "/" + encodeURIComponent(id);
const draftKey = (id, task) => "draft/" + id + "/" + task;
const pendingKey = id => "pending/" + id;
const startKey = sequence => "start/" + sequence;
const requestId = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");
const phaseLabels = {
  initial: "Initial practice", initial_closed: "Initial practice finished",
  immediate: "Immediate transfer", episode_closed: "Learning episode closed",
  delayed: "Delayed retest"
};
const reviewLabels = {
  queued: "Saved · Awaiting review", running: "Saved · Review in progress",
  completed: "Review complete", needs_retry: "Saved · Review needs an explicit retry",
  blocked_content: "Saved · Review blocked because the item is unavailable"
};
let state = null;
let busy = false;
let pollTimer;
let viewGeneration = 0;
const keyPrefix = "proof-pilot-v2/";
function read(key, fallback) {
  const value = localStorage.getItem(keyPrefix + key);
  return value === null ? fallback : JSON.parse(value);
}
function write(key, value) {
  localStorage.setItem(keyPrefix + key, JSON.stringify(value));
}
function forget(key) {
  localStorage.removeItem(keyPrefix + key);
}
function say(message = "", error = false) {
  byId("status").textContent = message;
  byId("status").className = error ? "error" : "";
}
function element(tag, text, className) {
  const el = document.createElement(tag);
  el.textContent = text;
  if (className) el.className = className;
  return el;
}
async function api(path, body) {
  const options = {cache: "no-store"};
  if (body) {
    options.method = "POST";
    options.headers = {"Content-Type": "application/json"};
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) {
    const detail = data.error || data.detail;
    const err = new Error(typeof detail === "string" ? detail : detail?.message || "The request could not be completed.");
    err.status = response.status;
    throw err;
  }
  return data;
}
function rememberRecord(id) {
  const records = read("records", []);
  if (!records.includes(id)) {
    records.push(id);
    write("records", records);
  }
  write("current", id);
  byId("record").textContent = "";
  for (const key of records) {
    const option = element("option", "Record " + key.slice(-8));
    option.value = key;
    byId("record").append(option);
  }
  byId("record").value = id;
  byId("records").hidden = false;
}
function setControls() {
  const sequence = byId("sequence");
  const recovering = !!read(startKey(sequence.value), null);
  sequence.disabled = busy;
  byId("start").disabled = busy || !sequence.options.length;
  byId("start").textContent = recovering ? "Recover sequence" : "Start sequence";
  byId("start-note").hidden = !recovering;
  byId("record").disabled = busy;
  if (!state) return;
  const pending = read(pendingKey(state.id), null);
  const locked = busy || !!pending;
  const allowed = state.read_only ? [] : state.allowed_actions;
  const reviewing = !!pendingAttempt();
  byId("recovery").hidden = !pending;
  byId("confirm").disabled = busy;
  byId("submit").disabled = locked || reviewing || !allowed.includes("submit");
  byId("answer").readOnly = !!pending;
  byId("session-controls").hidden = !!pending || reviewing || !allowed.includes("new_session");
  document.querySelectorAll("[data-action]").forEach(button => {
    button.hidden = !allowed.includes(button.dataset.action) || (button.dataset.action === "new_session" && reviewing);
    button.disabled = locked;
  });
  byId("close-form").hidden = !allowed.includes("close_episode");
  byId("close-form").querySelector("button").disabled = locked;
  const outcomes = state.allowed_immediate_outcomes || [];
  for (const option of byId("outcome").options) {
    option.disabled = !!option.value && !outcomes.includes(option.value);
  }
  if (!outcomes.includes(byId("outcome").value)) byId("outcome").value = "";
  document.querySelectorAll("#history button, #archive button").forEach(button => { button.disabled = locked || reviewing; });
}
function pendingAttempt() {
  const tasks = [...state.archive, state.active].filter(Boolean);
  return tasks.flatMap(task => task.attempts).find(attempt => ["queued", "running"].includes(attempt.review_status));
}
function showHistory(area, task) {
  if (task?.measurement_exclusions.includes("invalidated_item")) {
    area.append(element("p", "This revision was withdrawn. Its saved judgments are excluded from measurement."));
  }
  for (const [index, attempt] of (task?.attempts || []).entries()) {
    const entry = document.createElement("article");
    entry.append(element("h3", index === 0 ? "Original answer" : "Repair " + index));
    entry.append(element("p", attempt.original_answer, "answer-text"));
    entry.append(element("p", reviewLabels[attempt.review_status] || "Saved", "small"));
    for (const review of attempt.reviews) {
      entry.append(element("p", "Proof validity · " + review.proof_validity.replace(/_/g, " ")));
      if (review.independent_method_choice) {
        entry.append(element("p", "Independent method choice · " + review.independent_method_choice.replace(/_/g, " ")));
      }
      if (review.diagnostic) entry.append(element("p", review.diagnostic, "review-text"));
    }
    if (attempt.help_snapshot?.measurement_eligibility?.length) {
      entry.append(element("p", "Evidence · " + attempt.help_snapshot.measurement_eligibility.map(value => value.replace(/_/g, " ")).join(", "), "small muted"));
    }
    const evidence = attempt.help_snapshot;
    if (!state.read_only && Number.isFinite(evidence?.immediate_elapsed_seconds)) {
      entry.append(element("p", "Time since initial practice closed · " + evidence.immediate_elapsed_seconds + " s", "small"));
    }
    if (Number.isFinite(evidence?.actual_delay_seconds)) {
      const label = state.read_only ? "Recorded delay" : "Time since episode closure";
      entry.append(element("p", label + " · " + evidence.actual_delay_seconds + " s", "small"));
      if (!state.read_only) {
        entry.append(element("p", "Related help between closure and submission · " + evidence.related_assistance, "small"));
      }
    }
    if (!state.read_only && attempt.review_status === "needs_retry" && index === task.attempts.length - 1 && !task.measurement_exclusions.length) {
      const retry = element("button", "Retry review of this saved answer");
      retry.addEventListener("click", () => send("retry_review", {
        task_id: task.task_id, attempt_id: attempt.attempt_id, job_id: attempt.job_id
      }));
      entry.append(retry);
    }
    area.append(entry);
  }
}
function showTiming(data) {
  const when = data.timing;
  const local = value => new Date(value).toLocaleString();
  let message;
  if (when.delayed_target_at) {
    const windowLabel = {
      before_window: "The retest window has not opened yet.",
      in_window: "The retest window is open.",
      after_window: "The retest window has ended."
    };
    message = "Immediate transfer · " + when.immediate_outcome + ". " + windowLabel[when.window] +
      " Target · " + local(when.delayed_target_at) + ". Window · " +
      local(when.delayed_opens_at) + " to " + local(when.delayed_closes_at) + ".";
  } else if (when.immediate_anchor_at) {
    message = when.immediate_same_session_time_gate
      ? "The immediate transfer clock started at " + local(when.immediate_anchor_at) + ". Stay in this study session."
      : "This session cannot count toward immediate transfer. You can still close the learning episode.";
    message += " The retest clock starts only when you close the episode.";
  } else {
    message = "Finish initial practice to start the immediate transfer clock. Complete the transfer in the same study session.";
  }
  byId("timing").textContent = message;
  byId("session-label").textContent = "Study session " + data.study_session_id.slice(-8) + " · Change session";
  byId("session-note").textContent = when.immediate_same_session_time_gate
    ? "Switching now ends immediate transfer eligibility. Your saved work stays in this record."
    : "Reloading resumes this session. Switching keeps your saved work and any existing retest dates.";
}
function render(data) {
  const oldTask = state?.active?.task_id;
  if (data.id !== state?.id || data.study_session_id !== state?.study_session_id) {
    byId("session-controls").open = false;
    byId("outcome").value = "";
  }
  state = data;
  rememberRecord(data.id);
  byId("work").hidden = false;
  byId("stage").textContent = phaseLabels[data.stage] || "Practice sequence";
  byId("export").href = recordPath(data.id) + "/export";
  byId("historical").hidden = !data.read_only;
  byId("continue").hidden = data.read_only;
  const task = data.active;
  byId("question").hidden = !task;
  byId("answer-form").hidden = !task || data.read_only;
  byId("help").textContent = "";
  if (task) {
    const snapshot = task.display_snapshot;
    byId("title").textContent = snapshot.title;
    byId("statement").textContent = snapshot.statement;
    byId("conventions").textContent = snapshot.conventions;
    byId("source").textContent = snapshot.source_label;
    byId("answer-label").textContent = task.attempts.length ? "Your next repair" : "Your proof";
    if (oldTask !== task.task_id) {
      byId("answer").value = read(draftKey(data.id, task.task_id), "");
    }
    for (const help of task.help_events) byId("help").append(element("li", help.text));
  }
  byId("help-section").hidden = !byId("help").children.length;
  const history = byId("history");
  history.textContent = "";
  showHistory(history, task);
  byId("history-section").hidden = !history.children.length;
  const archive = byId("archive");
  archive.textContent = "";
  for (const previous of data.archive) {
    const detail = document.createElement("details");
    detail.append(element("summary", previous.display_snapshot.title));
    detail.append(element("p", previous.display_snapshot.statement, "review-text"));
    showHistory(detail, previous);
    archive.append(detail);
  }
  byId("archive-section").hidden = !data.archive.length;
  if (!data.read_only) showTiming(data);
  setControls();
  schedulePoll();
}
function schedulePoll(delay = 850) {
  clearTimeout(pollTimer);
  if (!state || busy || state.read_only) return;
  const pendingJob = pendingAttempt();
  if (!pendingJob) return;
  const view = viewGeneration;
  const id = state.id;
  const version = state.version;
  pollTimer = setTimeout(async () => {
    try {
      const path = recordPath(id);
      const job = await api(path + "/review-jobs/" + encodeURIComponent(pendingJob.job_id));
      if (view !== viewGeneration || busy || state.version !== version) return;
      if (!["queued", "running"].includes(job.review_status)) {
        const current = await api(path);
        if (view === viewGeneration && !busy && current.version >= state.version) render(current);
      } else schedulePoll();
    } catch {
      if (view === viewGeneration && !busy) {
        say("Cannot refresh review status. The saved answer remains available.", true);
        schedulePoll(3500);
      }
    }
  }, delay);
}
async function withBusy(operation) {
  if (busy) return;
  busy = true;
  viewGeneration++;
  clearTimeout(pollTimer);
  setControls();
  say();
  try {
    await operation();
  } catch (error) {
    say(error.message || "Could not reach the local pilot.", true);
  } finally {
    busy = false;
    setControls();
    if (!byId("recovery").hidden) {
      byId("confirm").focus({preventScroll: true});
      byId("recovery").scrollIntoView({block: "nearest"});
    }
    schedulePoll();
  }
}
async function transmit(id, body) {
  const key = pendingKey(id);
  let result;
  try {
    result = await api(recordPath(id) + "/commands", body);
  } catch (error) {
    if (!error.status || error.status >= 500) {
      say("The response was interrupted. Confirm the last request to recover its result.", true);
      return;
    }
    forget(key);
    if (error.status === 409) render(await api(recordPath(id)));
    throw error;
  }
  if (["submit", "retry_review"].includes(body.action)) {
    if (result.receipt?.request_id !== body.request_id || !result.receipt.attempt_id || !result.receipt.job_id) {
      throw new Error("Receipt could not be verified. Confirm the last request.");
    }
    if (body.action === "submit") {
      const key = draftKey(id, body.task_id);
      if (read(key, null) === body.answer) {
        forget(key);
        if (state?.active?.task_id === body.task_id) byId("answer").value = "";
      }
    }
  }
  forget(key);
  // An idempotent replay returns the original version. Always fetch the current record.
  const saved = result.state || result;
  if (saved.id === id && saved.version >= state.version && saved.study_session_id) render(saved);
  render(await api(recordPath(id)));
  if (body.action === "submit") say("Answer saved. Its review status appears under Saved attempts.");
  if (body.action === "new_session") say("New study session started. Your earlier work is still available.");
}
function send(action, fields = {}) {
  if (!state || state.read_only || read(pendingKey(state.id), null)) return;
  return withBusy(async () => {
    const id = state.id;
    const command = {protocol_version: 2, request_id: requestId(), version: state.version, action, ...fields};
    if (["close_initial", "assign_immediate", "close_episode", "new_session"].includes(action)) {
      command.episode_id = state.episode_id;
      command.sequence_revision_id = state.sequence_revision_id;
      command.study_session_id = state.study_session_id;
    }
    write(pendingKey(id), command);
    await transmit(id, command);
  });
}
async function startSequence() {
  const sequence = byId("sequence").value;
  const key = startKey(sequence);
  const body = read(key, null) || {sequence_id: sequence, request_id: requestId()};
  // Keep this exact request until the assigned record is reachable and saved locally.
  write(key, body);
  let created;
  try {
    created = await api(base, body);
  } catch (error) {
    if (error.status === 409 || error.status === 422) {
      if (read(key, null)?.request_id === body.request_id) forget(key);
      throw error;
    }
    return say("Could not confirm the start request. Choose Recover sequence to try again.", true);
  }
  if (!created.id || created.sequence_id !== sequence) throw new Error("Could not verify this sequence.");
  // An exact replay can return version zero after the learner has made progress.
  render(await api(recordPath(created.id)));
  if (read(key, null)?.request_id === body.request_id) forget(key);
}
byId("sequence").addEventListener("change", () => {
  say();
  setControls();
});
byId("start-form").addEventListener("submit", event => {
  event.preventDefault();
  withBusy(startSequence);
});
byId("record").addEventListener("change", event => {
  const id = event.target.value;
  withBusy(async () => render(await api(recordPath(id))));
});
byId("confirm").addEventListener("click", () => {
  const id = state.id;
  const pending = read(pendingKey(id), null);
  if (pending) withBusy(() => transmit(id, pending));
});
byId("answer").addEventListener("input", event => {
  write(draftKey(state.id, state.active.task_id), event.target.value);
});
byId("answer-form").addEventListener("submit", event => {
  event.preventDefault();
  if (!byId("answer").value.trim()) return say("Enter a sample proof before submitting.", true);
  send("submit", {task_id: state.active.task_id, revision_id: state.active.revision_id, answer: byId("answer").value});
});
document.querySelectorAll("[data-action]").forEach(button => {
  button.addEventListener("click", () => {
    const action = button.dataset.action;
    const fields = ["hint", "solution"].includes(action) ? {task_id: state.active.task_id, revision_id: state.active.revision_id} : {};
    send(action, fields);
  });
});
byId("close-form").addEventListener("submit", event => {
  event.preventDefault();
  send("close_episode", {immediate_outcome: byId("outcome").value});
});
withBusy(async () => {
  const config = await api("/api/v2/config");
  for (const sequence of config.sequences) {
    const option = element("option", sequence.label);
    option.value = sequence.id;
    byId("sequence").append(option);
  }
  const pendingStart = config.sequences.find(sequence => read(startKey(sequence.id), null));
  if (pendingStart) byId("sequence").value = pendingStart.id;
  const current = read("current", null);
  if (current) render(await api(recordPath(current)));
});
