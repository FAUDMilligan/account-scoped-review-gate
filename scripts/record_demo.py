"""Record the 3-minute console click path (CASE-1003) as a video. Needs Playwright + Chromium and ffmpeg.

    python scripts/record_demo.py          # writes docs/demo/console-demo.mp4

The video is a convenience for reviewers; the self-checking demo (python demo.py) and pytest are the evidence.
"""
import subprocess, sys, time, os, shutil
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "demo"
PORT = 5057
BASE = f"http://127.0.0.1:{PORT}"


def caption(page, text):
    page.evaluate("""t => { let d = document.getElementById('cap');
      if (!d) { d = document.createElement('div'); d.id = 'cap';
        d.style.cssText = 'position:fixed;left:0;right:0;bottom:0;z-index:99999;background:#1f3a68;color:#fff;font:600 18px sans-serif;padding:12px 20px;';
        document.body.appendChild(d); } d.textContent = t; }""", text)
    page.wait_for_timeout(5500)


def sign_in(page, who):
    page.goto(BASE + "/login")
    page.check(f'input[value="{who}"]')
    page.click("button:has-text(\"Continue\")")
    page.wait_for_load_state()


def main():
    env = dict(os.environ, FLASK_APP="app", TSGATE_SECRET_KEY="demo-recording")
    srv = subprocess.Popen([sys.executable, "-m", "flask", "run", "--port", str(PORT)], cwd=ROOT, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(3)
    tmp = OUT / "_raw"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(slow_mo=450)
            ctx = b.new_context(viewport={"width": 1280, "height": 760}, record_video_dir=str(tmp),
                                record_video_size={"width": 1280, "height": 760})
            page = ctx.new_page()
            sign_in(page, "analyst_ana"); page.goto(BASE + "/queue")
            caption(page, "1. Analyst queue: high-stakes cases first. Every case is synthetic.")
            page.goto(BASE + "/case/CASE-1003")
            caption(page, "2. CASE-1003 (suspected minor). Only this case's evidence is on screen.")
            page.click("text=Request AI draft")
            caption(page, "3. AI draft: every claim cites evidence. Three flags and a high-stakes notice.")
            page.mouse.wheel(0, 500); caption(page, "   The checker flags problems; it never edits the draft.")
            page.mouse.wheel(0, 500); caption(page, "   Each flag says what is wrong in plain words and points to the evidence.")
            page.check('input[value="approve"]'); page.fill("textarea[name=note]", "Looks fine.")
            page.click("text=Record decision")
            caption(page, "4. Approval is refused: flags must be read, and a high-stakes case must be escalated first.")
            page.check('input[value="escalate"]'); page.fill("textarea[name=note]", "Age evidence conflicts.")
            page.click("text=Record decision")
            caption(page, "5. Escalated to the Policy Lead.")
            sign_in(page, "lead_lee"); page.goto(BASE + "/case/CASE-1003")
            page.check('input[name=decision][value="request_info"]')
            page.fill("form[action$='/policy'] textarea[name=note]", "Get a live ID check.")
            page.click("text=Record Policy Lead decision")
            caption(page, "6. Policy Lead asks for a live ID check.")
            sign_in(page, "intake_ivy"); page.goto(BASE + "/intake")
            page.fill("input[name=case_id]", ""); page.fill("input[name=account_id]", "acct_1003b")
            page.select_option("select[name=kind]", "secondary_verification")
            page.fill("textarea[name=content]", "Live video ID check completed.")
            page.click("text=Save evidence")
            caption(page, "7. Evidence with no case ID is refused (untagged evidence never reaches the AI).")
            page.fill("input[name=case_id]", "CASE-1003"); page.fill("input[name=account_id]", "acct_1003b")
            page.select_option("select[name=kind]", "secondary_verification")
            page.fill("input[name=verified_age]", "19")
            page.fill("textarea[name=content]", "Live video ID check completed.")
            page.click("text=Save evidence")
            caption(page, "8. Same evidence with case and account tags is accepted.")
            sign_in(page, "analyst_ana"); page.goto(BASE + "/case/CASE-1003")
            page.click("text=Request a fresh AI draft")
            caption(page, "9. Fresh draft: the age mismatch now shows as resolved.")
            page.check('input[value="approve"]'); page.check("input[name=ack]")
            page.fill("textarea[name=note]", "Verified adult.")
            page.click("text=Record decision"); caption(page, "10. Analyst confirms flags were read and approves.")
            page.click("text=Execute approved action"); caption(page, "11. Executed. The account system re-checked the approval.")
            page.goto(BASE + "/audit")
            caption(page, "12. Audit log: every step and refusal, hash chain intact.")
            ctx.close(); b.close()
    finally:
        srv.terminate()
    raw = next(tmp.glob("*.webm"))
    mp4 = OUT / "console-demo.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-crf", "30", "-preset", "veryfast", str(mp4)], check=True)
    shutil.rmtree(tmp, ignore_errors=True)
    print("wrote", mp4)


if __name__ == "__main__":
    main()
