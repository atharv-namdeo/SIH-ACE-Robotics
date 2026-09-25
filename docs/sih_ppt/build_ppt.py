# -*- coding: utf-8 -*-
import copy
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from lxml import etree

SRC = "working.pptx"
OUT = "SIH2026-IDEA-Presentation-Format.pptx"

NSMAP = {
    'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
    'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
}

def qn(tag):
    pfx, local = tag.split(':')
    return f'{{{NSMAP[pfx]}}}{local}'

prs = Presentation(SRC)
slides = prs.slides

# ---- grab template paragraph elements (header-style, bullet-style) from slide 1 ----
s1 = slides[1]
tb8_s1 = [shp for shp in s1.shapes if shp.name == 'TextBox 8'][0]
paras_s1 = tb8_s1.text_frame._txBody.findall(qn('a:p'))
HEADER_TEMPLATE = paras_s1[0]      # bold underlined header, diamond bullet
BULLET_TEMPLATE = paras_s1[3]      # regular bullet paragraph (28pt)

def find_shape(slide, name):
    for shp in slide.shapes:
        if shp.name == name:
            return shp
    return None

def set_run_text(p_elem, text, bold=None, size=None, color_hex=None):
    """Set text on the first run of a paragraph element, drop extra runs."""
    runs = p_elem.findall(qn('a:r'))
    if not runs:
        return
    keep = runs[0]
    for r in runs[1:]:
        p_elem.remove(r)
    t = keep.find(qn('a:t'))
    t.text = text
    rpr = keep.find(qn('a:rPr'))
    if rpr is not None:
        if bold is not None:
            rpr.set('b', '1' if bold else '0')
        if size is not None:
            rpr.set('sz', str(int(size)))
        if color_hex is not None:
            for sf in rpr.findall(qn('a:solidFill')):
                rpr.remove(sf)
            sf = etree.SubElement(rpr, qn('a:solidFill'))
            clr = etree.SubElement(sf, qn('a:srgbClr'))
            clr.set('val', color_hex)
            rpr.insert(0, sf)  # keep solidFill before latin/cs per schema order (approx ok)

def make_para(template, text, bold=None, size=None, color_hex=None):
    p = copy.deepcopy(template)
    set_run_text(p, text, bold=bold, size=size, color_hex=color_hex)
    return p

def rebuild_textbox(shape, blocks, header_size=2000, bullet_size=1800, top=None, height=None):
    """blocks: list of (is_header, text) tuples."""
    txBody = shape.text_frame._txBody
    for p in txBody.findall(qn('a:p')):
        txBody.remove(p)
    for is_header, text in blocks:
        if is_header:
            p = make_para(HEADER_TEMPLATE, text, size=header_size, color_hex='1F497D')
        else:
            p = make_para(BULLET_TEMPLATE, text, size=bullet_size, color_hex='000000')
        txBody.append(p)
    if top is not None:
        shape.top = Inches(top)
    if height is not None:
        shape.height = Inches(height)

def set_team_name(slide, text='Flying ACE'):
    for shp in slide.shapes:
        if shp.name.startswith('Oval'):
            shp.text_frame.text = text
            for para in shp.text_frame.paragraphs:
                for run in para.runs:
                    run.font.size = Pt(14)
                    run.font.bold = True

def add_picture_fit(slide, path, left_in, top_in, max_w_in, max_h_in, valign='top'):
    from PIL import Image
    im = Image.open(path)
    ar = im.width / im.height
    w = max_w_in
    h = w / ar
    if h > max_h_in:
        h = max_h_in
        w = h * ar
    left = left_in + (max_w_in - w) / 2
    top = top_in if valign == 'top' else top_in + (max_h_in - h) / 2
    slide.shapes.add_picture(path, Inches(left), Inches(top), width=Inches(w), height=Inches(h))
    return Inches(w), Inches(h)

def add_textbox(slide, left, top, width, height, text, size=11, bold=False, italic=False,
                 color_hex='3A4658', align='center'):
    from pptx.enum.text import PP_ALIGN
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = {'center': PP_ALIGN.CENTER, 'left': PP_ALIGN.LEFT}.get(align, PP_ALIGN.CENTER)
    r = p.add_run()
    r.text = text
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.italic = italic
    r.font.name = 'Arial'
    r.font.color.rgb = RGBColor.from_string(color_hex)
    return tb

def add_table(slide, headers, rows, left, top, width, height, col_widths=None,
               header_bg='1F497D', font_size=11):
    n_rows = len(rows) + 1
    n_cols = len(headers)
    gshape = slide.shapes.add_table(n_rows, n_cols, Inches(left), Inches(top), Inches(width), Inches(height))
    table = gshape.table
    if col_widths:
        for i, w in enumerate(col_widths):
            table.columns[i].width = Inches(w)
    for c, h in enumerate(headers):
        cell = table.cell(0, c)
        cell.text = h
        cell.fill.solid()
        cell.fill.fore_color.rgb = RGBColor.from_string(header_bg)
        for p in cell.text_frame.paragraphs:
            for r in p.runs:
                r.font.bold = True
                r.font.size = Pt(font_size)
                r.font.color.rgb = RGBColor.from_string('FFFFFF')
                r.font.name = 'Arial'
    for ri, row in enumerate(rows):
        for c, val in enumerate(row):
            cell = table.cell(ri + 1, c)
            cell.text = val
            cell.fill.solid()
            cell.fill.fore_color.rgb = RGBColor.from_string('EEF1F8' if ri % 2 == 0 else 'FFFFFF')
            for p in cell.text_frame.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(font_size)
                    r.font.name = 'Arial'
                    r.font.color.rgb = RGBColor.from_string('222222')
    return table

def add_stat_box(slide, left, top, width, height, number, label, bg_hex):
    from pptx.enum.text import PP_ALIGN
    from pptx.enum.shapes import MSO_SHAPE
    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
    box.fill.solid()
    box.fill.fore_color.rgb = RGBColor.from_string(bg_hex)
    box.line.fill.background()
    box.shadow.inherit = False
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_top = Pt(4)
    tf.margin_bottom = Pt(4)
    p0 = tf.paragraphs[0]
    p0.alignment = PP_ALIGN.CENTER
    r0 = p0.add_run()
    r0.text = number
    r0.font.size = Pt(26)
    r0.font.bold = True
    r0.font.color.rgb = RGBColor.from_string('FFFFFF')
    r0.font.name = 'Arial'
    p1 = tf.add_paragraph()
    p1.alignment = PP_ALIGN.CENTER
    r1 = p1.add_run()
    r1.text = label
    r1.font.size = Pt(10.5)
    r1.font.color.rgb = RGBColor.from_string('FFFFFF')
    r1.font.name = 'Arial'
    return box

# =========================================================
# SLIDE 0 — TITLE
# =========================================================
s0 = slides[0]
subtitle = find_shape(s0, 'Subtitle 3')
for para in subtitle.text_frame.paragraphs:
    if para.runs:
        para.runs[0].text = 'Autonomous Aerial-Ground Swarm for Search & Rescue'
        break

tb9 = find_shape(s0, 'TextBox 9')
fields = [
    ('Problem Statement ID – ', 'SIH26177'),
    ('Problem Statement Title- ', '"A deployable AI-powered autonomous drone that aids search-and-rescue '
                                   'operations by detecting people and hazards, thereby improving responder '
                                   'safety and reducing victim discovery time."'),
    ('Theme- ', 'Robotics and Drones'),
    ('PS Category- ', 'Hardware'),
    ('Team ID- ', '168538'),
    ('Team Name (Registered on portal)- ', 'Flying ACE'),
]
paras = [p for p in tb9.text_frame.paragraphs if p.runs]
for i, (label, value) in enumerate(fields):
    p = paras[i]
    p.runs[0].text = label + value
    for run in p.runs:
        run.font.size = Pt(14) if i == 1 else Pt(16)
tb9.top = Inches(2.05)
tb9.height = Inches(5.35)
tb9.width = Inches(6.6)

print('Slide 0 done')

# =========================================================
# SLIDE 1 — PROPOSED SOLUTION
# =========================================================
title1 = find_shape(s1, 'Title 1')
for para in title1.text_frame.paragraphs:
    if para.runs:
        para.runs[-1].text = 'AUTONOMOUS DRONE SWARM FOR SEARCH & RESCUE'
        para.runs[-1].font.size = Pt(24)
        for r in para.runs[:-1]:
            r.text = ''
        break
title1.left = Inches(1.9)
title1.width = Inches(8.6)
set_team_name(s1)

blocks1 = [
    (True, 'Proposed Solution'),
    (False, 'Detailed explanation: S500 mothership (on-device AI) + 2 scout drones + 1 ground '
             'rover + GCS dashboard. Flow: Survey → Candidate flagged → Scout closer look → '
             'Operator verifies → Rover approaches → Responder briefed'),
    (False, 'How it addresses the problem: removes the single-pilot/single-spotter bottleneck; '
             'on-device AI keeps working with zero connectivity; no human enters the hazard zone '
             'during search'),
    (False, 'Innovation & uniqueness: no candidate trusted from one distant look — scout '
             're-inspection + human review first; 3 independent comms channels, never one point '
             'of failure; command-ownership handshake blocks stale/conflicting commands'),
]
rebuild_textbox(tb8_s1, blocks1, header_size=2400, bullet_size=1500, top=1.35, height=2.9)
add_picture_fit(s1, 'diagram_missionflow.png', left_in=0.4, top_in=4.15, max_w_in=12.5, max_h_in=2.75, valign='top')

print('Slide 1 done')

# =========================================================
# SLIDE 2 — TECHNICAL APPROACH
# =========================================================
s2 = slides[2]
tb8_s2 = find_shape(s2, 'TextBox 8')
set_team_name(s2)

blocks2 = [
    (False, 'Flight: S500 frame + Pixhawk (ArduPilot); ELRS direct pilot link'),
    (False, 'Compute: Raspberry Pi 5 (8GB) + AI HAT+2 NPU — on-device YOLOv8-nano / ONNX Runtime'),
    (False, 'Comms: Ruby FPV or OpenHD (primary video + telemetry); LoRa backup — heartbeats & '
             'candidate alerts only, never video'),
    (False, 'Rover: 2D lidar + wheel encoders + IMU, ROS 2/Nav2, independent motor watchdog + e-stop'),
    (False, 'Software: Python, Flask, WebSockets, OpenCV — packaged as a standalone dashboard.exe'),
]
rebuild_textbox(tb8_s2, blocks2, bullet_size=1400, top=1.3, height=2.1)
add_picture_fit(s2, 'diagram_architecture.png', left_in=1.0, top_in=3.4, max_w_in=11.3, max_h_in=3.4, valign='top')

print('Slide 2 done')

# =========================================================
# SLIDE 3 — FEASIBILITY AND VIABILITY
# =========================================================
s3 = slides[3]
tb8_s3 = find_shape(s3, 'TextBox 8')
set_team_name(s3)

blocks3 = [
    (True, 'Feasibility'),
    (False, 'Already built & verified: rover drive control, ~27 fps on-device detection, GCS '
             'dashboard with live connection-health monitoring — packaged as a standalone .exe'),
    (False, 'Scoped, gated build: 7 sequential integration gates (single-vehicle → perception → '
             'scout network → rover autonomy → mothership integration → comms → full mission)'),
]
rebuild_textbox(tb8_s3, blocks3, header_size=1900, bullet_size=1300, top=1.25, height=1.55)

add_textbox(s3, 0.4, 2.85, 6.0, 0.35, 'KEY RISKS & MITIGATIONS', size=14, bold=True,
            color_hex='1F497D', align='left')
add_table(
    s3,
    headers=['Risk', 'Mitigation'],
    rows=[
        ['Wi-Fi / video congestion', 'Pre-demo channel scan; LoRa backup can’t be starved (no video)'],
        ['False-positive detection', 'Scout closer-inspection + human confirm/reject before ground action'],
        ['Stale command after handover', 'Explicit lease handshake — no motion before grant is acknowledged'],
        ['GPS-denied indoors', 'Local map anchored to entry point; GPS is enhancement, not dependency'],
    ],
    left=0.4, top=3.25, width=6.1, height=3.4, col_widths=[2.1, 4.0], font_size=10.5,
)

add_textbox(s3, 6.75, 2.85, 6.15, 0.35, 'WORKING PROTOTYPE — LIVE, THIS BUILD CYCLE',
            size=14, bold=True, color_hex='1F497D', align='left')
add_picture_fit(s3, 'dashboard_live.png', left_in=6.75, top_in=3.25, max_w_in=6.15, max_h_in=3.0, valign='top')
add_textbox(s3, 6.75, 6.35, 6.15, 0.5,
            'Real people, on-device YOLOv8 detections, and a live autonomous-steering log — not staged.',
            size=10.5, italic=True, color_hex='555555', align='left')

print('Slide 3 done')

# =========================================================
# SLIDE 4 — IMPACT AND BENEFITS
# =========================================================
s4 = slides[4]
tb8_s4 = find_shape(s4, 'TextBox 8')
set_team_name(s4)

blocks4 = [
    (True, 'Who Benefits'),
    (False, 'NDRF / SDRF units, State & National Disaster Management Authorities, first '
             'responders in flood, earthquake, and landslide zones'),
    (True, 'Impact'),
    (False, 'Speed: parallel multi-agent sweep vs. one serial pass — search measured in minutes, '
             'inside the "golden hours" window where survival probability drops sharply with time'),
    (False, 'Safety: no human enters the hazard zone during search — only after a verified detection'),
    (False, 'Cost & scale: built from COTS parts — one local unit today, scalable to district '
             '(NDRF kits) and a pan-India command dashboard'),
]
rebuild_textbox(tb8_s4, blocks4, header_size=2000, bullet_size=1500, top=1.25, height=2.85)

add_textbox(s4, 0.4, 4.15, 12.5, 0.35, 'THE SCALE OF THE PROBLEM WE ARE TARGETING',
            size=14, bold=True, color_hex='1F497D', align='left')
stat_w, gap = 2.95, 0.2
stats = [
    ('10 States', 'hit by the 2024 floods', '0D1B3E'),
    ('1,878+', 'deaths in 2024 floods alone', 'F5820D'),
    ('4,419', 'deaths to extreme weather, 2025', '0D1B3E'),
    ('72 Hrs', 'the "golden window" for SAR ops', 'F5820D'),
]
for i, (num, label, color) in enumerate(stats):
    left = 0.4 + i * (stat_w + gap)
    add_stat_box(s4, left, 4.6, stat_w, 1.55, num, label, color)

print('Slide 4 done')

# =========================================================
# SLIDE 5 — RESEARCH AND REFERENCES
# =========================================================
s5 = slides[5]
tb8_s5 = find_shape(s5, 'TextBox 8')
set_team_name(s5)

blocks5 = [
    (False, 'Official Problem Statement: SIH26177, Qualcomm Inc — SIH 2026 Problem Statements Archive (sih.gov.in)'),
    (False, 'National Disaster Management Authority, Government of India — ndma.gov.in'),
    (False, '2024 India Floods — Wikipedia / ReliefWeb, Jul 2024'),
    (False, 'Climate India 2025 — Centre for Science and Environment & Down To Earth'),
    (False, 'Macintyre AG, Barbera JA, Smith ER — "Time-to-Rescue Analysis," Prehospital and Disaster Medicine 21(1), 2006'),
    (False, 'A Comparative Analysis of YOLO Models for Drone-Based SAR (2025); Valarmathi et al., YOLOv3 for SAR (2023)'),
    (False, 'Huang et al. — "An Edge AI Based Robot System for Search and Rescue Applications," IEEE'),
]
rebuild_textbox(tb8_s5, blocks5, bullet_size=1450, top=1.3, height=4.2)
tb8_s5.width = Inches(8.6)

import qrcode
qr_path = 'qr_github.png'
qr = qrcode.QRCode(border=1, box_size=10)
qr.add_data('https://github.com/atharv-namdeo/SIH-ACE-Robotics')
qr.make(fit=True)
qr.make_image(fill_color='#0D1B3E', back_color='white').save(qr_path)

add_textbox(s5, 9.3, 1.4, 3.4, 0.4, 'WORKING PROTOTYPE', size=14, bold=True, color_hex='1F497D', align='center')
add_picture_fit(s5, qr_path, left_in=9.5, top_in=1.9, max_w_in=3.0, max_h_in=3.0)
add_textbox(s5, 9.3, 5.0, 3.4, 0.7, 'Scan for source code + demo\ngithub.com/atharv-namdeo/\nSIH-ACE-Robotics',
            size=11, color_hex='333333', align='center')

print('Slide 5 done')

# =========================================================
# DELETE SLIDE 6 (instructions slide) — not part of the submission
# =========================================================
xml_slides = prs.slides._sldIdLst
slide_ids = list(xml_slides)
xml_slides.remove(slide_ids[6])

print('Slide 6 (instructions) removed')

prs.save(OUT)
print('saved final:', OUT)
