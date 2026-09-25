# -*- coding: utf-8 -*-
import copy
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.oxml.ns import qn as pptx_qn
from lxml import etree

SRC = "working.pptx"
OUT = "SIH2026-IDEA-Presentation-Format.pptx"

NAVY = '0D1B3E'
NAVY2 = '1F497D'
ORANGE = 'F5820D'
LGREY = 'EEF1F8'
DGREY = '333333'

NSMAP = {'a': 'http://schemas.openxmlformats.org/drawingml/2006/main'}
def qn(tag):
    pfx, local = tag.split(':')
    return f'{{{NSMAP[pfx]}}}{local}'

prs = Presentation(SRC)
slides = prs.slides

def find_shape(slide, name):
    for shp in slide.shapes:
        if shp.name == name:
            return shp
    return None

def clear_textbox(shape):
    txBody = shape.text_frame._txBody
    for p in txBody.findall(qn('a:p')):
        txBody.remove(p)

def set_team_name(slide, text='VITV FLYING ACE'):
    for shp in slide.shapes:
        if shp.name.startswith('Oval'):
            shp.text_frame.text = text
            for para in shp.text_frame.paragraphs:
                for run in para.runs:
                    run.font.size = Pt(14)
                    run.font.bold = True

def add_picture_fit(slide, path, left_in, top_in, max_w_in, max_h_in, valign='top', halign='center'):
    from PIL import Image
    im = Image.open(path)
    ar = im.width / im.height
    w = max_w_in
    h = w / ar
    if h > max_h_in:
        h = max_h_in
        w = h * ar
    if halign == 'center':
        left = left_in + (max_w_in - w) / 2
    else:
        left = left_in
    top = top_in if valign == 'top' else top_in + (max_h_in - h) / 2
    slide.shapes.add_picture(path, Inches(left), Inches(top), width=Inches(w), height=Inches(h))
    return w, h

def add_box(slide, left, top, width, height, line_hex=NAVY2, fill_hex=None, line_w=1.25, shadow=False):
    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
    box.adjustments[0] = 0.04
    if fill_hex:
        box.fill.solid()
        box.fill.fore_color.rgb = RGBColor.from_string(fill_hex)
    else:
        box.fill.background()
    box.line.color.rgb = RGBColor.from_string(line_hex)
    box.line.width = Pt(line_w)
    box.shadow.inherit = False
    return box

def add_label(slide, left, top, width, height, text, size=13, color_hex=NAVY2, bg_hex=None, align='left', bold=True):
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = 0; tf.margin_right = 0; tf.margin_top = 0; tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.alignment = {'left': PP_ALIGN.LEFT, 'center': PP_ALIGN.CENTER}.get(align, PP_ALIGN.LEFT)
    r = p.add_run()
    r.text = text
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.name = 'Arial'
    r.font.color.rgb = RGBColor.from_string(color_hex)
    return tb

def add_icon(slide, left, top, size, label, bg_hex=NAVY2, text_hex='FFFFFF', font_size=12):
    circ = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(left), Inches(top), Inches(size), Inches(size))
    circ.fill.solid()
    circ.fill.fore_color.rgb = RGBColor.from_string(bg_hex)
    circ.line.fill.background()
    circ.shadow.inherit = False
    tf = circ.text_frame
    tf.word_wrap = False
    tf.margin_left = 0; tf.margin_right = 0; tf.margin_top = 0; tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = label
    r.font.size = Pt(font_size)
    r.font.bold = True
    r.font.name = 'Arial'
    r.font.color.rgb = RGBColor.from_string(text_hex)
    return circ

def rich_bullets(slide, left, top, width, items, base_size=12, gap=0.08,
                  icon_bg=NAVY2, icon_size=0.32, text_color='222222', bold_color=NAVY):
    """items: list of (icon_label, [(text, bold), ...], row_height_in) — explicit height per row."""
    cursor_top = top
    for icon_label, segments, row_h in items:
        if icon_label is not None:
            add_icon(slide, left, cursor_top + 0.02, icon_size, icon_label, bg_hex=icon_bg, font_size=9.5)
            text_left = left + icon_size + 0.14
            text_w = width - icon_size - 0.14
        else:
            text_left = left
            text_w = width
        tb = slide.shapes.add_textbox(Inches(text_left), Inches(cursor_top), Inches(text_w), Inches(row_h))
        tf = tb.text_frame
        tf.word_wrap = True
        tf.margin_left = 0; tf.margin_top = 0; tf.margin_right = 0
        p = tf.paragraphs[0]
        for seg_text, seg_bold in segments:
            r = p.add_run()
            r.text = seg_text
            r.font.size = Pt(base_size)
            r.font.bold = seg_bold
            r.font.name = 'Arial'
            r.font.color.rgb = RGBColor.from_string(bold_color if seg_bold else text_color)
        cursor_top += row_h + gap
    return cursor_top

def add_textbox(slide, left, top, width, height, text, size=11, bold=False, italic=False,
                 color_hex='3A4658', align='center'):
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
               header_bg=NAVY2, font_size=11):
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
    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
    box.fill.solid()
    box.fill.fore_color.rgb = RGBColor.from_string(bg_hex)
    box.line.fill.background()
    box.shadow.inherit = False
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_top = Pt(4); tf.margin_bottom = Pt(4)
    p0 = tf.paragraphs[0]
    p0.alignment = PP_ALIGN.CENTER
    r0 = p0.add_run(); r0.text = number
    r0.font.size = Pt(24); r0.font.bold = True
    r0.font.color.rgb = RGBColor.from_string('FFFFFF'); r0.font.name = 'Arial'
    p1 = tf.add_paragraph()
    p1.alignment = PP_ALIGN.CENTER
    r1 = p1.add_run(); r1.text = label
    r1.font.size = Pt(10); r1.font.color.rgb = RGBColor.from_string('FFFFFF'); r1.font.name = 'Arial'
    return box

print('helpers ready')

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
    ('Team Name (Registered on portal)- ', 'VITV FLYING ACE'),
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
add_box(s0, 0.2, 1.95, 6.85, 5.5, line_hex=NAVY2, line_w=1)

print('Slide 0 done')

# =========================================================
# SLIDE 1 — PROPOSED SOLUTION
# =========================================================
s1 = slides[1]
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
tb8_s1 = find_shape(s1, 'TextBox 8')
clear_textbox(tb8_s1)

# left box: idea/solution
add_box(s1, 0.35, 1.5, 6.1, 2.85)
add_label(s1, 0.55, 1.63, 5.7, 0.3, 'IDEA / SOLUTION', size=13, color_hex=NAVY2)
rich_bullets(s1, 0.55, 2.0, 5.7, [
    ('AI', [('Mothership: ', True), ('S500 + Pixhawk + Pi 5/AI HAT+2, runs on-device YOLOv8 detection', False)], 0.5),
    ('2x', [('Scouts A/B: ', True), ('RC-less, fly closer-range inspection on a flagged candidate', False)], 0.5),
    ('GV', [('Ground rover: ', True), ('lidar/IMU navigation, approaches a confirmed finding', False)], 0.5),
    ('UI', [('GCS dashboard: ', True), ('live feeds, candidate review, manual/auto rover control', False)], 0.5),
], base_size=11.5)

# right box: innovation & uniqueness
add_box(s1, 6.6, 1.5, 6.35, 2.85)
add_label(s1, 6.8, 1.63, 6.0, 0.3, 'INNOVATION & UNIQUENESS', size=13, color_hex=NAVY2)
rich_bullets(s1, 6.8, 2.0, 6.0, [
    ('1', [('No candidate trusted from one distant look — ', True),
           ('scout re-inspection + human review first', False)], 0.55),
    ('2', [('3 independent comms channels — ', True),
           ('video, ELRS pilot link, LoRa — never one point of failure', False)], 0.55),
    ('3', [('Command-ownership handshake — ', True),
           ('blocks stale/conflicting motion commands', False)], 0.55),
    ('4', [('Removes the single-pilot bottleneck — ', True),
           ('on-device AI works with zero connectivity', False)], 0.55),
], base_size=11.5)

add_label(s1, 0.35, 4.55, 6.0, 0.3, 'MISSION FLOW', size=13, color_hex=NAVY2)
add_picture_fit(s1, 'diagram_missionflow.png', left_in=0.35, top_in=4.9, max_w_in=12.6, max_h_in=1.9, valign='top')

print('Slide 1 done')

# =========================================================
# SLIDE 2 — TECHNICAL APPROACH
# =========================================================
s2 = slides[2]
set_team_name(s2)
tb8_s2 = find_shape(s2, 'TextBox 8')
clear_textbox(tb8_s2)

add_box(s2, 0.35, 1.25, 4.55, 5.55)
add_label(s2, 0.55, 1.4, 4.2, 0.3, 'TECHNOLOGIES USED', size=13, color_hex=NAVY2)
rich_bullets(s2, 0.55, 1.8, 4.2, [
    ('FC', [('Flight: ', True), ('S500 + Pixhawk (ArduPilot via MAVLink); ELRS direct pilot link', False)], 0.55),
    ('AI', [('Compute: ', True), ('Pi 5 (8GB) + AI HAT+2 NPU (prototype) → roadmap to Qualcomm Snapdragon RB5 for production scale', False)], 0.78),
    ('RF', [('Comms: ', True), ('Ruby FPV/OpenHD (video+telemetry); LoRa backup, no video', False)], 0.65),
    ('GV', [('Rover: ', True), ('2D lidar + encoders + IMU, ROS 2/Nav2, motor watchdog + e-stop', False)], 0.65),
    ('SW', [('Software: ', True), ('Python, Flask, WebSockets (UI) · MAVLink & ROS 2 (motion control)', False)], 0.65),
    ('PW', [('Endurance (target): ', True), ('~15–18 min flight per sortie · 6S 5200mAh LiPo · ≤1.2 kg payload', False)], 0.55),
    ('RG', [('Ruggedization: ', True), ('IP54-rated rover enclosure · conformal-coated flight electronics for light rain/dust', False)], 0.55),
], base_size=11.5)

add_label(s2, 5.1, 1.4, 7.5, 0.3, 'SYSTEM ARCHITECTURE', size=13, color_hex=NAVY2)
add_picture_fit(s2, 'diagram_architecture_v2.png', left_in=5.1, top_in=1.8, max_w_in=7.7, max_h_in=5.0, valign='top')

print('Slide 2 done')

# =========================================================
# SLIDE 3 — FEASIBILITY AND VIABILITY
# =========================================================
s3 = slides[3]
set_team_name(s3)
tb8_s3 = find_shape(s3, 'TextBox 8')
clear_textbox(tb8_s3)

add_box(s3, 0.35, 1.25, 12.6, 2.2)
add_label(s3, 0.55, 1.38, 6.0, 0.3, 'FEASIBILITY', size=13, color_hex=NAVY2)
rich_bullets(s3, 0.55, 1.72, 12.2, [
    ('OK', [('Already built & verified: ', True),
            ('rover drive control, ~27 fps on-device detection, GCS dashboard with live '
             'connection-health monitoring — packaged as a standalone .exe', False)], 0.45),
    ('DP', [('Deployable & cost-effective: ', True),
            ('full swarm unpacks and launches in <10 min by a 2-person NDRF team from a single hard-case · '
             'Est. BOM ~₹1.2–1.5 lakh/unit (Mothership + 2 Scouts + Rover) — COTS parts only, no custom fabrication', False)], 0.55),
    ('7x', [('Scoped, gated build: ', True),
            ('7 sequential integration gates — single-vehicle → perception → scout network → rover '
             'autonomy → mothership → comms → full mission', False)], 0.4),
], base_size=11)

add_box(s3, 0.35, 3.6, 6.15, 3.15)
add_label(s3, 0.55, 3.72, 5.6, 0.3, 'KEY RISKS & MITIGATIONS', size=13, color_hex=NAVY2)
add_table(
    s3,
    headers=['Risk', 'Mitigation'],
    rows=[
        ['Wi-Fi / video congestion', 'Pre-demo channel scan; LoRa backup can’t be starved (no video)'],
        ['False-positive detection', 'Scout closer-inspection + human confirm/reject before ground action'],
        ['Stale command after handover', 'Explicit lease handshake — no motion before grant is acknowledged'],
        ['GPS-denied indoors', 'Local map anchored to entry point; GPS is enhancement, not dependency'],
    ],
    left=0.55, top=4.08, width=5.75, height=2.52, col_widths=[2.0, 3.75], font_size=10,
)

add_box(s3, 6.75, 3.6, 6.2, 3.15)
add_label(s3, 6.95, 3.72, 5.8, 0.3, 'WORKING PROTOTYPE — LIVE, THIS BUILD CYCLE', size=12.5, color_hex=NAVY2)
add_picture_fit(s3, 'dashboard_live.png', left_in=6.95, top_in=4.08, max_w_in=5.8, max_h_in=2.1, valign='top')
add_textbox(s3, 6.95, 6.25, 5.8, 0.45,
            'Real people, live on-device YOLOv8 detections + autonomous-steering log. Scout telemetry & '
            'Pixhawk panels: on track for full integration before the Grand Finale.',
            size=8.5, italic=True, color_hex='555555', align='left')

print('Slide 3 done')

# =========================================================
# SLIDE 4 — IMPACT AND BENEFITS
# =========================================================
s4 = slides[4]
set_team_name(s4)
tb8_s4 = find_shape(s4, 'TextBox 8')
clear_textbox(tb8_s4)

add_box(s4, 0.35, 1.25, 6.1, 3.0)
add_label(s4, 0.55, 1.38, 5.7, 0.3, 'WHO BENEFITS', size=13, color_hex=NAVY2)
rich_bullets(s4, 0.55, 1.75, 5.7, [
    ('R1', [('NDRF / SDRF units ', True), ('— first responders in flood, earthquake, landslide zones', False)], 0.55),
    ('R2', [('State & National Disaster Management Authorities ', True), ('— command visibility', False)], 0.75),
    ('R3', [('Civil Defence & disaster-response NGOs ', True), ('— secondary users for community-level search efforts', False)], 0.5),
], base_size=11.5)

add_box(s4, 6.6, 1.25, 6.35, 3.0)
add_label(s4, 6.8, 1.38, 6.0, 0.3, 'IMPACT', size=13, color_hex=NAVY2)
rich_bullets(s4, 6.8, 1.75, 6.0, [
    ('SP', [('Speed: ', True), ('parallel sweep vs. one serial pass — search in minutes, inside the golden-hours window', False)], 0.62),
    ('SF', [('Safety: ', True), ('no human enters the hazard zone during search', False)], 0.42),
    ('CS', [('Cost & scale: ', True), ('COTS parts — one unit today, scalable to district & pan-India', False)], 0.55),
    ('AC', [('Accessibility: ', True), ('single operator runs the full swarm from one laptop — minimal training, fits SDRF staffing', False)], 0.55),
], base_size=11)

add_label(s4, 0.35, 4.4, 12.5, 0.3, 'THE SCALE OF THE PROBLEM WE ARE TARGETING', size=13, color_hex=NAVY2)
stat_w, gap = 2.95, 0.2
stats = [
    ('10 States', 'hit by the 2024 floods', NAVY),
    ('1,878+', 'deaths in 2024 floods alone', ORANGE),
    ('4,419', 'deaths to extreme weather, 2025', NAVY),
    ('72 Hrs', 'the "golden window" for SAR ops', ORANGE),
]
for i, (num, label, color) in enumerate(stats):
    left = 0.4 + i * (stat_w + gap)
    add_stat_box(s4, left, 4.85, stat_w, 1.4, num, label, color)

print('Slide 4 done')

# =========================================================
# SLIDE 5 — RESEARCH AND REFERENCES
# =========================================================
s5 = slides[5]
set_team_name(s5)
tb8_s5 = find_shape(s5, 'TextBox 8')
clear_textbox(tb8_s5)

add_box(s5, 0.35, 1.25, 8.6, 5.55)
add_label(s5, 0.55, 1.38, 8.0, 0.3, 'RESEARCH & REFERENCES', size=13, color_hex=NAVY2)
rich_bullets(s5, 0.55, 1.75, 8.0, [
    ('PS', [('Official PS: ', True), ('SIH26177, Qualcomm Inc — SIH 2026 Problem Statements Archive (sih.gov.in)', False)], 0.45),
    ('Gv', [('NDMA: ', True), ('National Disaster Management Authority, Government of India — ndma.gov.in', False)], 0.45),
    ('24', [('2024 India Floods ', True), ('— Wikipedia / ReliefWeb, Jul 2024', False)], 0.35),
    ('25', [('Climate India 2025 ', True), ('— Centre for Science and Environment & Down To Earth', False)], 0.35),
    ('MT', [('Macintyre AG et al. ', True), ('— "Time-to-Rescue Analysis," Prehospital and Disaster Medicine 21(1), 2006', False)], 0.45),
    ('Y8', [('YOLO for SAR ', True), ('— Comparative Analysis of YOLO Models (2025); Valarmathi et al., YOLOv3 (2023)', False)], 0.45),
    ('EA', [('Edge-AI SAR robots ', True), ('— Huang et al., IEEE', False)], 0.35),
], base_size=11)

add_label(s5, 9.3, 1.4, 3.4, 0.4, 'WORKING PROTOTYPE', size=14, bold=True, color_hex=NAVY2, align='center')
add_picture_fit(s5, 'qr_github.png', left_in=9.5, top_in=1.9, max_w_in=3.0, max_h_in=3.0)
add_textbox(s5, 9.3, 5.0, 3.4, 0.7, 'Scan for source code + demo\ngithub.com/atharv-namdeo/\nSIH-ACE-Robotics',
            size=11, color_hex='333333', align='center')

print('Slide 5 done')

# =========================================================
# DELETE SLIDE 6 (instructions slide)
# =========================================================
xml_slides = prs.slides._sldIdLst
slide_ids = list(xml_slides)
xml_slides.remove(slide_ids[6])
print('Slide 6 removed')

prs.save(OUT)
print('saved final:', OUT)
