import markdown
import re
import sys

SRC = "pitch.md"
OUT = "pitch.html"

with open(SRC, encoding="utf-8") as f:
    text = f.read()

# split off the H1 title + subtitle line for a dedicated cover page
lines = text.split("\n")
title = lines[0].lstrip("# ").strip()
subtitle = ""
body_start = 1
for i in range(1, 6):
    if lines[i].startswith("## "):
        subtitle = lines[i].lstrip("# ").strip()
        body_start = i + 1
        break

body_md = "\n".join(lines[body_start:])
# section breaks are already handled by h2's page-break-before; drop only the
# hr lines that sit directly before a heading (keep the closing hr at the end)
body_md = re.sub(r"(?m)^---\s*\n(?=\s*\n#)", "", body_md)

html_body = markdown.Markdown(extensions=["extra", "sane_lists"]).convert(body_md)

# add id anchors + a hanging class to references list under "4.2 Research"
html_body = html_body.replace('<h3>4.2 Research', '<h3 id="refs">4.2 Research')

page = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{title}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Poppins:wght@600;700;800&family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
  @page {{ size: A4; margin: 22mm 20mm 20mm 20mm;
    @bottom-left {{ content: "ACE ROBOTICS"; font-family: 'Inter',sans-serif; font-weight:700; font-size: 9pt; color:#0d1b3e; letter-spacing:.04em; }}
    @bottom-right {{ content: counter(page); font-family: 'Inter',sans-serif; font-size: 9pt; color:#8a94a6; }}
  }}
  * {{ box-sizing: border-box; }}
  body {{ font-family:'Inter',Arial,sans-serif; color:#2a3550; font-size:11.2pt; line-height:1.62; margin:0; }}
  h1,h2,h3,h4 {{ font-family:'Poppins',Arial,sans-serif; color:#0d1b3e; font-weight:700; }}

  .cover {{ page-break-after: always; }}
  .cover-img {{ width:100%; border-radius:10px; display:block; margin-bottom:26px; }}
  .kicker {{ display:inline-block; background:#f5820d; color:#fff; font-family:'Poppins',sans-serif; font-weight:700;
             font-size:10.5pt; letter-spacing:.12em; padding:7px 16px; border-radius:20px; margin-bottom:18px; }}
  .cover h1 {{ font-size:29pt; line-height:1.15; margin:0 0 12px 0; }}
  .cover .sub {{ font-size:12.5pt; color:#48536b; max-width:640px; margin-bottom:16px; }}
  .pillrow {{ display:flex; gap:10px; flex-wrap:wrap; margin-bottom:20px; }}
  .pill {{ font-family:'Poppins',sans-serif; font-weight:600; font-size:9.5pt; padding:6px 14px; border-radius:16px; }}
  .pill.dark {{ background:#0d1b3e; color:#fff; }}
  .pill.light {{ background:#eef1f8; color:#0d1b3e; }}
  .cover .meta {{ font-size:9.5pt; color:#8a94a6; margin-top:30px; }}

  h2 {{ font-size:16.5pt; margin:30px 0 4px 0; padding-top:6px; }}
  h2 + p, h2 + table {{ margin-top:12px; }}
  h3 {{ font-size:13pt; margin:22px 0 9px 0; color:#0d1b3e; }}
  h3::before {{ content:""; display:inline-block; width:14px; height:14px; background:#f5820d; border-radius:3px;
                margin-right:8px; vertical-align:-1px; }}
  h1.doc-h2-top {{ display:none; }}

  /* top-level "N. Section" headings get a navy rule + orange kicker feel */
  h2 {{ border-bottom:2.5px solid #0d1b3e; padding-bottom:8px; page-break-before: always; }}
  h2:first-of-type {{ page-break-before: avoid; }}

  p {{ margin: 0 0 11px 0; text-align:justify; hyphens:auto; }}
  strong {{ color:#0d1b3e; }}
  ul, ol {{ margin:6px 0 14px 0; padding-left:22px; }}
  li {{ margin-bottom:5px; }}
  em {{ color:#3a4658; }}

  table {{ width:100%; border-collapse:collapse; margin:10px 0 18px 0; font-size:10pt; }}
  th {{ background:#0d1b3e; color:#fff; text-align:left; padding:8px 10px; font-family:'Poppins',sans-serif; font-weight:600; font-size:9.5pt; }}
  td {{ padding:7px 10px; border-bottom:1px solid #e4e8f0; vertical-align:top; }}
  tr:nth-child(even) td {{ background:#f7f9fc; }}

  img {{ max-width:100%; display:block; margin:14px auto; page-break-inside:avoid; }}
  .diagram-cap {{ text-align:center; font-size:9.5pt; color:#8a94a6; margin-top:-8px; margin-bottom:18px; }}

  a {{ color:#f5820d; text-decoration:none; }}

  hr {{ border:none; border-top:1.5px solid #e4e8f0; margin:26px 0; }}
  #refs ~ ul li {{ font-size:10pt; }}
</style>
</head>
<body>

<div class="cover">
  <span class="kicker">SMART INDIA HACKATHON &middot; SOLUTION DOCUMENT</span>
  <img class="cover-img" src="assets/cover.png">
  <h1>{title}</h1>
  <div class="sub">A resilient multi-agent aerial &amp; ground robotic system that autonomously searches disaster zones, detects survivors and hazards on-device, and hands a verified location to responders &mdash; built for harsh, communication-degraded environments.</div>
  <div class="pillrow">
    <span class="pill dark">Team ACE Robotics</span>
    <span class="pill light">SIH26177 &middot; Qualcomm Inc</span>
    <span class="pill light">Robotics &amp; Drones &middot; Hardware</span>
  </div>
  <div class="meta">Mentor: Dr. Boominathan P &mdash; HOD, CSE Core, SCOPE<br>Smart India Hackathon 2026 &middot; Solution Document</div>
</div>

{html_body}

</body></html>
"""

with open(OUT, "w", encoding="utf-8") as f:
    f.write(page)
print("wrote", OUT)
