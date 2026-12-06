"""Render report.html to Solution_Design_Report.pdf with Chromium (Playwright)."""
from pathlib import Path
from playwright.sync_api import sync_playwright

here = Path(__file__).parent
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page()
    pg.goto((here / "report.html").resolve().as_uri())
    pg.pdf(path=str(here / "Solution_Design_Report.pdf"), format="Letter", print_background=True,
           display_header_footer=True, header_template="<span></span>",
           footer_template='<div style="font-size:8px;width:100%;text-align:center;color:#777">'
                           'Account-Scoped AI Trust &amp; Safety Review Gate &middot; CEN 4010 &middot; page '
                           '<span class="pageNumber"></span> of <span class="totalPages"></span></div>',
           margin={"top": "0.7in", "bottom": "0.8in", "left": "0.75in", "right": "0.75in"})
    b.close()
