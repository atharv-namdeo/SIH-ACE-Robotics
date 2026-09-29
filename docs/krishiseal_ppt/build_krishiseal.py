# -*- coding: utf-8 -*-
import copy
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
from pptx.oxml.ns import qn as pptx_qn
from lxml import etree
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE

SRC = "working.pptx"
OUT = "KrishiSeal-SIH26232-Presentation.pptx"

NAVY = '0D1B3E'
NAVY2 = '1F497D'
ORANGE = 'F5820D'
GREEN = '1B7A3D'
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

def add_ref_list(slide, left, top, width, height, refs, size=8, color_hex='222222', space_after=3):
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = 0; tf.margin_right = 0; tf.margin_top = 0; tf.margin_bottom = 0
    for i, ref in enumerate(refs):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = Pt(space_after)
        r = p.add_run()
        r.text = ref
        r.font.size = Pt(size)
        r.font.name = 'Arial'
        r.font.color.rgb = RGBColor.from_string(color_hex)
    return tb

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
    r0.font.size = Pt(22); r0.font.bold = True
    r0.font.color.rgb = RGBColor.from_string('FFFFFF'); r0.font.name = 'Arial'
    p1 = tf.add_paragraph()
    p1.alignment = PP_ALIGN.CENTER
    r1 = p1.add_run(); r1.text = label
    r1.font.size = Pt(9.5); r1.font.color.rgb = RGBColor.from_string('FFFFFF'); r1.font.name = 'Arial'
    return box

def flow_step(slide, left, top, width, height, title, body, bg_hex=NAVY):
    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
    box.fill.solid()
    box.fill.fore_color.rgb = RGBColor.from_string(bg_hex)
    box.line.fill.background()
    box.shadow.inherit = False
    box.adjustments[0] = 0.06
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = Pt(4); tf.margin_right = Pt(4); tf.margin_top = Pt(3); tf.margin_bottom = Pt(3)
    p0 = tf.paragraphs[0]
    p0.alignment = PP_ALIGN.CENTER
    r0 = p0.add_run(); r0.text = title
    r0.font.size = Pt(10.5); r0.font.bold = True
    r0.font.color.rgb = RGBColor.from_string('FFFFFF'); r0.font.name = 'Arial'
    p1 = tf.add_paragraph()
    p1.alignment = PP_ALIGN.CENTER
    r1 = p1.add_run(); r1.text = body
    r1.font.size = Pt(8.3)
    r1.font.color.rgb = RGBColor.from_string('FFFFFF'); r1.font.name = 'Arial'
    return box

def flow_arrow(slide, left, top, width, height=0.02):
    ln = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(left), Inches(top), Inches(left + width), Inches(top))
    ln.line.color.rgb = RGBColor.from_string('8A94A6')
    ln.line.width = Pt(1.5)
    return ln

print('helpers ready')

# =========================================================
# SLIDE 0 — TITLE
# =========================================================
s0 = slides[0]
subtitle = find_shape(s0, 'Subtitle 3')
for para in subtitle.text_frame.paragraphs:
    if para.runs:
        para.runs[0].text = 'KrishiSeal — Tamper-Proof IoT Traceability, Farm to Fork'
        para.runs[0].font.size = Pt(30)
        break

tb9 = find_shape(s0, 'TextBox 9')
fields = [
    ('Problem Statement ID – ', 'SIH26232'),
    ('Problem Statement Title- ', '"Low-Cost IoT Blockchain Nodes for Farm-to-Fork Traceability"'),
    ('Theme- ', 'Agriculture, FoodTech & Rural Development'),
    ('PS Category- ', 'Hardware'),
    ('Team ID- ', '168538'),
    ('Team Name (Registered on portal)- ', 'VITV FLYING ACE'),
]
paras = [p for p in tb9.text_frame.paragraphs if p.runs]
for i, (label, value) in enumerate(fields):
    p = paras[i]
    p.runs[0].text = label + value
    for run in p.runs:
        run.font.size = Pt(16)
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
        para.runs[-1].text = 'KRISHISEAL: TAMPER-PROOF COLD-CHAIN TRACEABILITY'
        para.runs[-1].font.size = Pt(22)
        for r in para.runs[:-1]:
            r.text = ''
        break
title1.left = Inches(1.9)
title1.width = Inches(8.6)
set_team_name(s1)
tb8_s1 = find_shape(s1, 'TextBox 8')
clear_textbox(tb8_s1)

# left box: idea/solution
add_box(s1, 0.35, 1.55, 6.1, 2.85)
add_label(s1, 0.55, 1.67, 5.7, 0.3, 'IDEA / SOLUTION', size=12.5, color_hex=NAVY2)
rich_bullets(s1, 0.55, 2.0, 5.7, [
    ('SE', [('Sign at birth: ', True), ('a secure element (ATECC608B) signs every reading on-device, hash-chained into append-only flash — tamper-evident even offline', False)], 0.55),
    ('3T', [('3-tier offline sync: ', True), ('LoRa mesh [12], BLE phone data-mule, store-and-forward — no data loss for ~35 days offline (1MB flash, 5-min sampling)', False)], 0.5),
    ('PW', [('Right-sized power: ', True), ('1000mAh LiFePO4/node lasts ~80-90 days; recharges at a packhouse solar dock between trips, not inside the sealed reefer', False)], 0.5),
    ('LG', [('Hybrid ledger: ', True), ('GS1 EPCIS 2.0 [4] events on a permissioned ledger [8]; only the Merkle root is anchored publicly', False)], 0.5),
], base_size=10.5)

# right box: innovation & uniqueness
add_box(s1, 6.6, 1.55, 6.35, 2.85)
add_label(s1, 6.8, 1.67, 6.0, 0.3, 'INNOVATION & UNIQUENESS', size=12.5, color_hex=NAVY2)
rich_bullets(s1, 6.8, 2.0, 6.0, [
    ('1', [('Provable data integrity — ', True),
           ('hash-chained signatures expose any alteration to a record; a separate tamper mesh flags a physically opened device. Live and demoable today', False)], 0.55),
    ('2', [('No-smartphone accessibility — ', True),
           ('a missed-call/IVR line reads shipment status aloud; no app or literacy required', False)], 0.45),
    ('3', [('TinyML ethylene fingerprinting (research goal) — ', True),
           ('builds on published drift-compensation work [9],[10] to target a low-cost ripeness indicator; needs our own bench validation', False)], 0.55),
    ('4', [('Parametric insurance trigger — ', True),
           ('signed breach evidence from the ledger triggers an insurer-partner payout over UPI/bank transfer, no claims paperwork', False)], 0.5),
], base_size=10.5)

add_label(s1, 0.35, 4.58, 6.0, 0.3, 'HOW A READING BECOMES A VERIFIED RECORD', size=12.5, color_hex=NAVY2)

flow_steps = [
    ('1 · SENSE & SIGN', 'Reading signed on-device by\nthe secure element, hash-\nchained into flash', NAVY),
    ('2 · MESH RELAY', 'LoRa to nearby nodes; a\nphone can BLE-relay data\nwith zero trust needed', NAVY),
    ('3 · GATEWAY UPLINK', 'NB-IoT/LTE-M carries the\nsigned batch onward to\nthe ledger', NAVY),
    ('4 · LEDGER ANCHOR', 'Fabric stores the EPCIS\nevent; only the Merkle root\ngoes public', NAVY),
    ('5 · SMART-CONTRACT\nCHECK', 'Arrhenius/Q10 model flags\nshelf-life breaches\nautomatically', NAVY),
    ('6 · VERIFY', 'Anyone scans the QR /\ne-paper display — verified\nfully offline', ORANGE),
]
n = len(flow_steps)
fw, fgap = 1.95, 0.14
fx = 0.35
fy = 4.95
fh = 1.15
for i, (title, body, color) in enumerate(flow_steps):
    x = fx + i * (fw + fgap)
    flow_step(s1, x, fy, fw, fh, title, body, bg_hex=color)
    if i < n - 1:
        flow_arrow(s1, x + fw, fy + fh / 2, fgap)

add_textbox(s1, 0.35, 6.15, 12.6, 0.5,
            'Chain of custody: an NFC tap or BLE sign-off at each Farm -> Truck -> Cold Store handoff writes a signed '
            'custody-transfer event to the ledger, so a breach is attributed to whoever actually held the node — not guessed after the fact.',
            size=9.5, italic=True, color_hex='444444', align='left')

print('Slide 1 done')

# =========================================================
# SLIDE 2 — TECHNICAL APPROACH
# =========================================================
s2 = slides[2]
set_team_name(s2)
tb8_s2 = find_shape(s2, 'TextBox 8')
clear_textbox(tb8_s2)

add_box(s2, 0.35, 1.25, 5.6, 5.55)
add_label(s2, 0.55, 1.4, 5.2, 0.3, 'HARDWARE STACK', size=13, color_hex=NAVY2)
rich_bullets(s2, 0.55, 1.78, 5.2, [
    ('MC', [('MCU + Radio: ', True), ('nRF52840 (BLE+NFC) + SX1262 (LoRa) — ultra-low sleep current, mesh-capable', False)], 0.5),
    ('GW', [('Gateway (Hub): ', True), ('nRF9151/SIM7080G (LTE-M/NB-IoT) + NavIC+GPS + Wi-Fi + roof solar for its own cellular draw', False)], 0.6),
    ('SC', [('Security: ', True), ('ATECC608B secure element + tamper mesh + secure boot — sufficient at this price tier', False)], 0.55),
    ('SN', [('Sensors: ', True), ('SHT45 (temp/RH), MOx ethylene, LIS2DW12 (shock), magnetometer (door), SCD41 CO2 (Pro tier)', False)], 0.62),
    ('PW', [('Power: ', True), ('1000mAh LiFePO4/node (~1.5mW draw, ~80-90 days), low-temp charge-cutoff IC (LiFePO4 can\'t charge below 0C); recharges at a packhouse solar dock', False)], 0.7),
    ('EN', [('Enclosure: ', True), ('IP67 case + ePTFE vent + conformal coating; Pro tier adds an e-paper status display', False)], 0.5),
], base_size=10.5)

add_label(s2, 6.15, 1.25, 6.6, 0.3, 'SYSTEM ARCHITECTURE', size=13, color_hex=NAVY2)
arch = [
    ('FIELD NODE', 'Sensors + secure element\nFlash log, NFC, LoRa/BLE\nLiFePO4 (dock-recharged)', NAVY),
    ('GATEWAY NODE (HUB)', 'LTE-M / NB-IoT, roof solar\nWi-Fi, NavIC+GPS\nEDHOC/OSCORE, DTN bundles', NAVY2),
    ('LEDGER & APPS', 'MQTT broker -> Fabric network [8] ->\npublic Merkle anchor -> inclusion\nproof -> dashboard + consumer QR', ORANGE),
]
aw, agap = 1.95, 0.18
ax, ay, ah = 6.15, 1.65, 1.55
for i, (title, body, color) in enumerate(arch):
    x = ax + i * (aw + agap)
    flow_step(s2, x, ay, aw, ah, title, body, bg_hex=color)
    if i < len(arch) - 1:
        flow_arrow(s2, x + aw, ay + ah / 2, agap)

add_label(s2, 6.15, 3.55, 6.6, 0.3, 'MULTI-LINK COMMS STACK (cheapest link first) [5],[6],[7]', size=12, color_hex=NAVY2)
add_table(
    s2,
    headers=['Layer', 'Technology', 'Used when'],
    rows=[
        ['Tap', 'NFC', 'Inspector tap, crate tags'],
        ['Personal area', 'BLE 5 (long range)', 'Phone data-mule relay'],
        ['Mesh', 'LoRa (sub-GHz)', 'Node-to-node, node-to-gateway'],
        ['Depot', 'Wi-Fi', 'Free bulk sync at packhouses/ports'],
        ['Cellular', 'LTE-M / NB-IoT', 'Primary wide-area backhaul'],
        ['Satellite', 'NB-IoT NTN — future roadmap', 'Not in core build; export-tier add-on only'],
    ],
    left=6.15, top=3.9, width=6.6, height=2.6, col_widths=[1.5, 2.4, 2.7], font_size=9.5,
)

add_label(s2, 0.55, 5.98, 5.0, 0.22, 'NODE PHYSICAL LAYOUT (INDICATIVE)', size=10, color_hex=NAVY2)
add_box(s2, 0.55, 6.22, 5.0, 0.62, line_hex=NAVY2, line_w=1)
zones = [('RF + MCU', NAVY), ('SECURE ELEM.', NAVY2), ('SENSORS', NAVY), ('FLASH + PMIC', NAVY2)]
zw, zgap, zx0, zy = 1.15, 0.06, 0.65, 6.31
for i, (ztitle, zcolor) in enumerate(zones):
    zx = zx0 + i * (zw + zgap)
    zbox = s2.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(zx), Inches(zy), Inches(zw), Inches(0.44))
    zbox.fill.solid(); zbox.fill.fore_color.rgb = RGBColor.from_string(zcolor)
    zbox.line.fill.background(); zbox.shadow.inherit = False
    ztf = zbox.text_frame; ztf.word_wrap = True
    ztf.margin_left = Pt(2); ztf.margin_right = Pt(2); ztf.margin_top = Pt(1); ztf.margin_bottom = Pt(1)
    zp = ztf.paragraphs[0]; zp.alignment = PP_ALIGN.CENTER
    zr = zp.add_run(); zr.text = ztitle
    zr.font.size = Pt(7.5); zr.font.bold = True; zr.font.color.rgb = RGBColor.from_string('FFFFFF'); zr.font.name = 'Arial'

print('Slide 2 done')

# =========================================================
# SLIDE 3 — FEASIBILITY AND VIABILITY
# =========================================================
s3 = slides[3]
set_team_name(s3)
tb8_s3 = find_shape(s3, 'TextBox 8')
clear_textbox(tb8_s3)

add_box(s3, 0.35, 1.25, 12.6, 2.05)
add_label(s3, 0.55, 1.38, 6.0, 0.3, 'FEASIBILITY', size=13, color_hex=NAVY2)
rich_bullets(s3, 0.55, 1.72, 12.2, [
    ('OK', [('Already built & working: ', True),
            ('a full browser-based Cold-Chain Console — real ECDSA P-256 signing + SHA-256 hash-chaining [11], a live '
             'tamper-attack demo, Merkle-proof verification, and fully offline QR checkpoint verification, all running client-side', False)], 0.45),
    ('DP', [('Low-cost & tiered: ', True),
            ('Seal Lite target Rs.2,500-3,500/node against a bare-BOM estimate of ~Rs.2,040 (see BOM breakdown, Slide 6) — '
             'nodes are reusable, enabling a rent-per-trip model for SMEs', False)], 0.55),
    ('GT', [('Scoped, gated build: ', True),
            ('single-node signing+flash -> offline mesh sync -> ledger anchoring -> TinyML ethylene classifier -> '
             'power integration -> full consignment demo', False)], 0.4),
], base_size=10.5)

add_box(s3, 0.35, 3.5, 6.15, 3.25)
add_label(s3, 0.55, 3.62, 5.6, 0.3, 'KEY RISKS & MITIGATIONS', size=13, color_hex=NAVY2)
add_table(
    s3,
    headers=['Risk', 'Mitigation'],
    rows=[
        ['Node separated from produce (spoofing)', 'Tamper-evident pallet mount; readings cross-checked against truck vibration + GPS track; multiple nodes per consignment cross-validated'],
        ['Cellular/satellite dead zones', '3-tier fallback (LoRa -> phone relay -> store-forward); signed at source, so relays stay untrusted'],
        ['Cheap MOx sensor cross-sensitivity', 'Heater-modulation fingerprint + classifier [9],[10] — needs bench validation vs. reference instrument'],
        ['Device swapped or cloned', "Secure element's key never leaves the chip; a swap can't produce valid signatures"],
        ['Clock rolled back to fake a timeline', 'GNSS/beacon-disciplined RTC + monotonic counter — rollback is detectable'],
    ],
    left=0.55, top=3.98, width=5.75, height=2.65, col_widths=[2.1, 3.65], font_size=8.7,
)

add_box(s3, 6.75, 3.5, 6.2, 3.25)
add_label(s3, 6.95, 3.62, 5.8, 0.3, 'LIVE DEMO — TAMPER-CHECK CONSOLE (BUILT)', size=12, color_hex=NAVY2)
add_picture_fit(s3, 'ui_tamper_check.png', left_in=6.95, top_in=3.95, max_w_in=5.8, max_h_in=2.15, valign='top')
add_textbox(s3, 6.95, 6.2, 5.8, 0.5,
            'Live in-browser: click "Change record #1045 to 1.0C" and the chain fails real ECDSA P-256 verification, '
            'live, in front of the judges. No physical node exists yet — only the crypto is real.',
            size=8.3, italic=True, color_hex='555555', align='left')

print('Slide 3 done')

# =========================================================
# SLIDE 4 — IMPACT AND BENEFITS
# =========================================================
s4 = slides[4]
set_team_name(s4)
tb8_s4 = find_shape(s4, 'TextBox 8')
clear_textbox(tb8_s4)

add_box(s4, 0.35, 1.25, 6.1, 2.9)
add_label(s4, 0.55, 1.38, 5.7, 0.3, 'WHO BENEFITS', size=13, color_hex=NAVY2)
rich_bullets(s4, 0.55, 1.75, 5.7, [
    ('SM', [('SME food processors & FPOs ', True), ('— export-grade traceability without enterprise cold-chain costs', False)], 0.5),
    ('EX', [('Exporters ', True), ('— GS1 EPCIS 2.0-compliant data eases integration with buyer/export requirements', False)], 0.5),
    ('FM', [('Farmers ', True), ('— parametric insurance triggers and fair, provable evidence in disputes', False)], 0.5),
    ('RG', [('MoFPI / regulators ', True), ('— tamper-proof, auditable data for food-safety and fraud investigations', False)], 0.5),
], base_size=10.8)

add_box(s4, 6.6, 1.25, 6.35, 2.9)
add_label(s4, 6.8, 1.38, 6.0, 0.3, 'IMPACT', size=13, color_hex=NAVY2)
rich_bullets(s4, 6.8, 1.75, 6.0, [
    ('CT', [('Cost: ', True), ('rent-per-trip reusable nodes make export-grade compliance affordable for SMEs priced out today', False)], 0.55),
    ('TR', [('Trust: ', True), ('hardware-signed, hash-chained data — no single party can dispute or alter the record', False)], 0.5),
    ('PL', [('Post-harvest loss: ', True), ('dynamic Q10 shelf-life modeling on real temperature data enables first-expiry dispatch today; ethylene ripeness is a planned add-on, pending bench validation', False)], 0.55),
    ('AC', [('Accessibility: ', True), ('missed-call/IVR status + offline QR verification — no smartphone or literacy required', False)], 0.5),
], base_size=10.8)

add_label(s4, 0.35, 4.3, 12.5, 0.25, 'THE SCALE OF THE PROBLEM WE ARE TARGETING', size=13, color_hex=NAVY2)
add_textbox(s4, 0.35, 4.58, 12.5, 0.28,
            'Pilot deployment: Nashik -> JNPT grape export corridor (~180 km reefer transit) + Himachal apple cold-storage-to-mandi network.',
            size=9.5, italic=True, color_hex='444444', align='left')

add_label(s4, 0.4, 4.88, 7.5, 0.25, "INDIA'S POST-HARVEST FOOD LOSS REMAINS LARGE", size=11.5, color_hex=NAVY2, align='left')
add_textbox(s4, 0.4, 5.1, 7.5, 0.2,
            'Nominal Rs.; different study methods [2],[3] — not a strict like-for-like trend.',
            size=7.8, italic=True, color_hex='666666', align='left')

chart_data = CategoryChartData()
chart_data.categories = ['2015 (ICAR-CIPHET)', '2022 (NABCONS)']
chart_data.add_series("Annual post-harvest loss, India (Rs. lakh crore)", (0.93, 1.53))
gframe = s4.shapes.add_chart(
    XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.4), Inches(5.38), Inches(7.5), Inches(1.38), chart_data
)
chart = gframe.chart
chart.has_legend = False
chart.has_title = False
plot = chart.plots[0]
plot.gap_width = 60
plot.has_data_labels = True
dls = plot.data_labels
dls.number_format = '0.00" L Cr"'
dls.number_format_is_linked = False
dls.font.size = Pt(11); dls.font.bold = True; dls.font.color.rgb = RGBColor.from_string('222222'); dls.font.name = 'Arial'
series = plot.series[0]
series.points[0].format.fill.solid()
series.points[0].format.fill.fore_color.rgb = RGBColor.from_string(NAVY)
series.points[1].format.fill.solid()
series.points[1].format.fill.fore_color.rgb = RGBColor.from_string(ORANGE)
cat_ax = chart.category_axis
cat_ax.tick_labels.font.size = Pt(10)
cat_ax.tick_labels.font.name = 'Arial'
cat_ax.has_major_gridlines = False
val_ax = chart.value_axis
val_ax.has_major_gridlines = False
val_ax.visible = False

stat_w, stat_h, sgap = 4.7, 0.78, 0.12
sx, sy = 8.2, 5.1
side_stats = [
    ('49.9 MMT', 'horticulture post-harvest loss per year (NABCONS 2022) [2]', ORANGE),
    ('0.87%', 'loss rate for milk — what an organised cold chain achieves [2]', NAVY),
]
for i, (num, label, color) in enumerate(side_stats):
    add_stat_box(s4, sx, sy + i * (stat_h + sgap), stat_w, stat_h, num, label, color)

print('Slide 4 done')

# =========================================================
# SLIDE 5 — RESEARCH AND REFERENCES
# =========================================================
s5 = slides[5]
set_team_name(s5)
tb8_s5 = find_shape(s5, 'TextBox 8')
clear_textbox(tb8_s5)

add_box(s5, 0.35, 1.25, 7.3, 5.55)
add_label(s5, 0.55, 1.38, 6.8, 0.3, 'REFERENCES', size=13, color_hex=NAVY2)
refs = [
    '[1] Smart India Hackathon 2026, "Problem Statement SIH26232," Ministry of Food Processing Industries, Govt. of India. [Online]. Available: https://sih.gov.in (accessed Sep. 2026).',
    '[2] NABCONS, Study to Determine Post Harvest Losses of Agri Produce in India (reference years 2020-22), commissioned by Ministry of Food Processing Industries, Govt. of India, New Delhi, India, 2022.',
    '[3] S. N. Jha et al., Assessment of Quantitative Harvest and Post-Harvest Losses of Major Crops and Commodities in India, ICAR-CIPHET, Ludhiana, India, 2015.',
    '[4] GS1, EPC Information Services (EPCIS) Standard, Release 2.0, GS1, Brussels, Belgium, Jun. 2022.',
    '[5] G. Selander, J. Preuss Mattsson, and F. Palombini, "Ephemeral Diffie-Hellman Over COSE (EDHOC)," IETF, RFC 9528, Mar. 2024.',
    '[6] G. Selander, J. Mattsson, F. Palombini, and L. Seitz, "Object Security for Constrained RESTful Environments (OSCORE)," IETF, RFC 8613, Jul. 2019.',
    '[7] S. Burleigh, K. Fall, and E. Birrane, "Bundle Protocol Version 7," IETF, RFC 9171, Jan. 2022.',
    '[8] E. Androulaki et al., "Hyperledger Fabric: A distributed operating system for permissioned blockchains," in Proc. 13th EuroSys Conf., Porto, Portugal, 2018, Art. no. 30, doi: 10.1145/3190508.3190538.',
    '[9] A. Krayden, M. Avraham, H. Ashkar, T. Blank, S. Stolyarova, and Y. Nemirovsky, "TinyML-based real-time drift compensation for gas sensors using spectral-temporal neural networks," Chemosensors, vol. 13, no. 7, Art. no. 223, 2025, doi: 10.3390/chemosensors13070223.',
    '[10] M. Z. M. Shamim, "TinyML model for classifying hazardous volatile organic compounds using low-power embedded edge sensors: Perfecting Factory 5.0 using edge AI," IEEE Sensors Lett., vol. 6, no. 9, pp. 1-4, Sep. 2022, doi: 10.1109/LSENS.2022.3201398.',
    '[11] H. Tschofenig and M. Pegourie-Gonnard, "Performance of state-of-the-art cryptography on ARM-based microprocessors," presented at the NIST Lightweight Cryptography Workshop, Gaithersburg, MD, USA, Jul. 2015.',
    '[12] R. Jedermann and W. Lang, "15 years of intelligent container research," in Dynamics in Logistics, M. Freitag, H. Kotzab, and N. Megow, Eds. Cham, Switzerland: Springer, 2021, pp. 227-247, doi: 10.1007/978-3-030-88662-2_11.',
]
add_ref_list(s5, 0.55, 1.72, 6.85, 5.0, refs, size=9, space_after=5)

add_box(s5, 7.85, 1.25, 5.1, 5.55)
add_label(s5, 8.05, 1.38, 4.7, 0.3, 'PRODUCT TIERS (KEEPS COST LOW)', size=12.5, color_hex=NAVY2)
add_table(
    s5,
    headers=['Tier', 'Target user', 'Cost (est.)'],
    rows=[
        ['Seal Lite (node)', 'SMEs, FPOs, domestic transit', 'Rs.2,500-3,500'],
        ['Seal Pro (node)', 'Fruit & vegetable exporters', 'Rs.4,500-6,000'],
        ['Seal Hub (gateway)', 'Transporters, 1/consignment', 'Rs.5,000-7,000'],
    ],
    left=8.05, top=1.75, width=4.7, height=1.4, col_widths=[1.5, 1.75, 1.45], font_size=9,
)
add_textbox(s5, 8.05, 3.2, 4.7, 0.4,
            'Node return: security deposit tied to crate return via partner 3PL/FPO hubs, or folded into existing '
            'reusable plastic crate (RPC) pool logistics.',
            size=8.3, italic=True, color_hex='444444', align='left')

add_label(s5, 8.05, 3.65, 4.7, 0.3, 'INDICATIVE BOM — SEAL LITE NODE', size=11.5, color_hex=NAVY2)
add_table(
    s5,
    headers=['Component', 'Est. cost'],
    rows=[
        ['MCU + radio (nRF52840 + SX1262)', 'Rs.600'],
        ['Secure element (ATECC608B)', 'Rs.70'],
        ['Sensors (temp/RH + ethylene MOx + accel.)', 'Rs.500'],
        ['Flash log + RTC (no FRAM, no e-paper)', 'Rs.70'],
        ['LiFePO4 cell + low-temp charge-cutoff IC', 'Rs.200'],
        ['PCB + IP67 enclosure + assembly', 'Rs.600'],
    ],
    left=8.05, top=3.98, width=4.7, height=1.7, col_widths=[3.3, 1.4], font_size=8.5,
)
add_textbox(s5, 8.05, 5.75, 4.7, 0.65,
            'Bare BOM ~Rs.2,040 -> Rs.2,500-3,500 retail is a thinner margin than earlier drafts assumed, covering '
            'testing/certification. Unverified estimate — price against live Mouser/DigiKey before the finale.',
            size=8.3, italic=True, color_hex='444444', align='left')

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
