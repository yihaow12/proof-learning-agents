"""Optional browser integration test. Start a disposable demo server first.

pip install playwright && playwright install chromium
python scripts/browser_smoke.py http://127.0.0.1:8765 /tmp/proof-learning-qa
Never run against a real learning record: this script creates synthetic records.
"""

import json
import os
import shutil
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"
output = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/proof-learning-qa")
output.mkdir(parents=True, exist_ok=True)

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, executable_path=os.getenv("PROOF_BROWSER") or shutil.which("chromium"))
    context = browser.new_context(viewport={"width": 1440, "height": 1100}, device_scale_factor=1)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url)
    expect(page.locator("#setup")).to_be_visible()
    page.screenshot(path=str(output / "01-start.png"), full_page=True)
    page.locator('input[value="euclid"]').check()
    assert page.locator("#scope-options input:checked").count() == 4
    page.locator("#start-button").click()
    expect(page.locator("#problem-title")).to_have_text("Transitivity of divisibility")
    page.locator("#answer").fill("Draft preserved across a page reload.")
    page.reload()
    expect(page.locator("#answer")).to_have_value("Draft preserved across a page reload.")
    page.locator("#answer").fill("<img src=x onerror='window.pwned=1'> By definition, b=ar and c=bs, so c=a(rs).")
    page.locator("#submit-button").click()
    expect(page.locator("#messages")).to_contain_text("Offline demo mode cannot review arbitrary proofs")
    assert page.locator("#messages img").count() == 0
    assert page.evaluate("window.pwned") is None
    assert "No passing evidence yet" in page.locator("#dimensions").inner_text()
    page.locator("#hint-button").click()
    expect(page.locator("#help-note")).to_contain_text("H1")
    page.locator("#solution-button").click()
    expect(page.locator("#help-note")).to_contain_text("Full solution viewed")
    page.locator("#next-button").click()
    expect(page.locator("#problem-title")).to_have_text("Changing the pair, preserving common divisors")
    page.locator("#new-session").click()
    expect(page.locator("#review-button")).to_be_enabled()
    page.locator("#review-button").click()
    expect(page.locator("#task-mode")).to_have_text("Unassisted review")
    expect(page.locator("#problem-title")).to_have_text("Common divisors and linear combinations")

    # Lose a response after the server has committed. Retrying must reuse the id.
    def lose_committed_response(route):
        route.fetch()
        route.abort()
    page.route("**/commands", lose_committed_response, times=1)
    page.locator("#hint-button").click()
    expect(page.locator("#network-retry")).to_be_visible()
    page.locator("#retry-button").click()
    expect(page.locator("#network-retry")).to_be_hidden()
    expect(page.locator("#help-note")).to_contain_text("H1")
    expect(page.locator("#task-mode")).to_have_text("Guided practice")

    # Restore the original task without dropping its answer or help exposure.
    page.locator("#archive-list").locator("..").locator("summary").click()
    page.locator(".archive-entry").filter(has_text="Transitivity of divisibility").get_by_role("button").click()
    expect(page.locator("#problem-title")).to_have_text("Transitivity of divisibility")
    expect(page.locator("#help-note")).to_contain_text("Full solution viewed")
    expect(page.locator("#messages")).to_contain_text("window.pwned")
    with page.expect_download() as download_info:
        page.locator("#export-link").click()
    download = download_info.value
    record = json.loads(Path(download.path()).read_text(encoding="utf-8"))
    assert record["record"]["active"]["attempts"][0]["independent_eligible"] is True
    assert record["record"]["active"]["attempts"][0]["reviews"][0]["verdict"] == "uncertain"

    # Clean illustrative record for screenshots; it is still marked as a demo.
    page.locator("#new-record").click()
    page.locator("#start-button").click()
    expect(page.locator("#problem-title")).to_have_text("Transitivity of divisibility")
    page.locator("#answer").fill("Since a | b, write b = ar for some r ∈ Z.\nSince b | c, write c = bs for some s ∈ Z.\nThen c = (ar)s = a(rs). As rs ∈ Z, a | c.")
    page.screenshot(path=str(output / "02-workbench.png"), full_page=True)
    page.locator("#submit-button").click()
    expect(page.locator("#messages")).to_contain_text("The submitted answer has been saved")
    page.screenshot(path=str(output / "03-evidence.png"), full_page=True)
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.screenshot(path=str(output / "04-mobile.png"), full_page=True)
    page.locator("#about-open").click()
    expect(page.locator("#about-dialog")).to_be_visible()
    page.locator("#about-close").click()
    assert not errors, errors
    browser.close()
    print("Browser smoke passed: desktop/mobile, persistence, XSS escaping, review/resume, lost-response retry, export.")
