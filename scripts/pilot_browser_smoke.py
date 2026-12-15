"""Exercise the synthetic student UI with Chromium, a temporary server, and an empty database.

Install Playwright and its Chromium binary, then run:
    PYTHONPATH=src python scripts/pilot_browser_smoke.py

An existing Chromium binary can be selected with PROOF_CHROMIUM.
"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.request import urlopen


def exercise(send):
    """Run the same assertions using a Chromium DevTools Protocol page session."""
    def evaluate(expression):
        reply = send("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True})
        if "exceptionDetails" in reply:
            raise AssertionError(reply["exceptionDetails"])
        return reply["result"].get("value")

    def wait(condition):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            try:
                if evaluate(condition):
                    return
            except AssertionError:
                # A reload replaces the page execution context.
                pass
            time.sleep(0.05)
        raise AssertionError((condition, evaluate("document.body.innerText")))

    def click(selector):
        node = "document.querySelector(" + json.dumps(selector) + ")"
        wait(f"{node} && !{node}.disabled && {node}.getClientRects().length")
        evaluate(f"{node}.click()")
        wait("!busy")

    def submit_sample():
        evaluate('byId("answer").value = "Synthetic proof for a timing check."')
        click("#submit")
        wait('state.active.attempts[0]?.review_status === "completed"')

    def switch_session():
        record, session = evaluate("[state.id, state.study_session_id]")
        click("#session-label")
        click('[data-action="new_session"]')
        assert evaluate("state.id") == record
        assert evaluate("state.study_session_id") != session

    def viewport(width):
        send("Emulation.setDeviceMetricsOverride", {
            "width": width, "height": 820, "deviceScaleFactor": 1, "mobile": False,
        })
        assert evaluate(f"innerWidth === {width} && document.documentElement.scrollWidth <= innerWidth")

    wait('document.querySelector("#sequence")?.options.length === 2')
    viewport(390)
    assert evaluate('byId("start").textContent === "Start sequence"')
    # Drop the committed 201. Only the test keeps the identifiers from the lost reply.
    evaluate("""
      const startFetch = window.fetch;
      window.fetch = async (...args) => {
        const response = await startFetch(...args);
        if (args[0] === "/api/v2/sessions" && response.status === 201) {
          const created = await response.json();
          window.lostStart = [created.id, created.active.task_id];
          throw new Error("Lost creation response");
        }
        return response;
      };
    """)
    click("#start")
    wait('!byId("start-note").hidden && !state')
    created = evaluate("window.lostStart")
    assert created and not evaluate('read("current", null)')
    evaluate("location.reload()")
    wait('!window.lostStart && !busy && !byId("start-note").hidden')
    assert evaluate('byId("start").textContent === "Recover sequence"')
    click("#start")
    wait('state?.stage === "initial" && !byId("question").hidden')
    assert evaluate("[state.id, state.active.task_id]") == created
    assert evaluate('byId("start-note").hidden && !byId("records").hidden')
    assert evaluate('byId("start").textContent === "Start sequence"')
    assert evaluate('state.timing.window === "missing_anchor" && state.study_session_id !== state.id')
    session = evaluate("state.study_session_id")
    answer = "  Synthetic attempt.\n  "
    evaluate(f'byId("answer").value = {json.dumps(answer)}; byId("answer").dispatchEvent(new Event("input"));')
    # The server commits the real HTTP request before this one response is discarded.
    evaluate("""
      window.originalFetch = fetch;
      window.fetch = async (...args) => {
        const response = await originalFetch(...args);
        if (String(args[0]).endsWith("/commands") && response.ok) {
          window.fetch = originalFetch;
          throw new Error("Response lost in the browser test");
        }
        return response;
      };
    """)
    evaluate('byId("submit").scrollIntoView({block: "center"})')
    click("#submit")
    wait('!byId("recovery").hidden')
    assert evaluate('byId("session-controls").hidden')
    assert evaluate('byId("confirm").getBoundingClientRect().top >= 0 && byId("confirm").getBoundingClientRect().bottom <= innerHeight')
    evaluate("location.reload()")
    wait('state?.active?.attempts.length === 1 && !byId("recovery").hidden')
    assert evaluate("state.study_session_id") == session
    assert evaluate('byId("answer").value') == answer
    click("#confirm")
    wait('byId("recovery").hidden && state.active.attempts[0].review_status === "completed"')
    assert evaluate("state.active.attempts.length") == 1
    assert evaluate('byId("answer").value') == ""
    assert "Synthetic attempt." in evaluate('byId("history").innerText')
    click("#hint")
    wait('byId("help").children.length === 1')
    for _ in range(3):
        click('[data-action="extra_practice"]')
    wait('byId("status").textContent.includes("No new approved practice")')
    click('[data-action="close_initial"]')
    assert evaluate("state.timing.immediate_same_session_time_gate && !state.timing.delayed_anchor_at")
    assert evaluate('byId("timing").innerText.includes("immediate transfer clock started")')
    click('[data-action="assign_immediate"]')
    wait('state.stage === "immediate"')
    submit_sample()
    assert evaluate('byId("history").innerText.includes("Time since initial practice closed")')
    assert evaluate('byId("outcome").querySelector("[value=skipped]").disabled')
    evaluate('byId("outcome").value = "completed"')
    click("#close-form button")
    wait('state.stage === "episode_closed" && !!state.timing.delayed_target_at')
    assert evaluate('state.timing.window === "before_window" && !state.timing.delayed_eligible')
    target = evaluate("state.timing.delayed_target_at")
    switch_session()
    assert evaluate("state.timing.delayed_target_at") == target
    viewport(390)
    disposition, record = evaluate("""(async () => {
      const response = await fetch(byId("export").href);
      return [response.headers.get("Content-Disposition"), await response.json()];
    })()""")
    assert "attachment" in disposition and len(record["receipts"]) == 2
    assert record["state"]["timing"]["immediate_outcome"] == "completed"
    assert "SYN-LC-DELAYED" not in json.dumps(record)
    evaluate('byId("sequence").selectedIndex = 1')
    click("#start")
    wait('state.sequence_id === "coprimality-divisibility"')
    submit_sample()
    click('[data-action="close_initial"]')
    switch_session()
    assert evaluate('document.querySelector("[data-action=assign_immediate]").hidden')
    assert evaluate('state.timing.window === "missing_anchor" && !state.timing.immediate_same_session_time_gate')
    assert evaluate('byId("timing").innerText.includes("cannot count toward immediate transfer")')
    evaluate('byId("outcome").value = "skipped"')
    click("#close-form button")
    wait('state.timing.immediate_outcome === "skipped" && !!state.timing.delayed_target_at')
    evaluate('byId("record").selectedIndex = 0; byId("record").dispatchEvent(new Event("change"))')
    wait('state.stage === "episode_closed" && state.timing.immediate_outcome === "completed"')
    viewport(1200)
    print("Pilot browser smoke passed on", evaluate("navigator.userAgent"))


def main():
    from playwright.sync_api import sync_playwright

    with socket.socket() as available:
        available.bind(("127.0.0.1", 0))
        port = available.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    root = Path(__file__).resolve().parents[1]
    with TemporaryDirectory() as directory:
        env = {
            **os.environ, "PYTHONPATH": str(root / "src"), "PROOF_DB": str(Path(directory) / "demo.db"),
            "PROOF_V2_DB": str(Path(directory) / "pilot.db"), "PROOF_V2_FIXTURES": "1",
            "PROOF_MODE": "demo", "PROOF_PORT": str(port),
        }
        server = subprocess.Popen([sys.executable, "-m", "proof_learning"], env=env, cwd=root)
        try:
            for _ in range(80):
                try:
                    with urlopen(url + "/api/v2/config", timeout=1):
                        break
                except URLError:
                    if server.poll() is not None:
                        raise RuntimeError("The local pilot server stopped during startup.")
                    time.sleep(0.1)
            else:
                raise RuntimeError("The local pilot server did not become ready.")
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=os.getenv("PROOF_CHROMIUM"))
                page = browser.new_page()
                page.goto(url + "/pilot")
                exercise(page.context.new_cdp_session(page).send)
                browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    main()
