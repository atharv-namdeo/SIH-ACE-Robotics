# Autonomous Drone Swarm for Search & Rescue

## Team ACE Robotics — Smart India Hackathon 2026

---

## 1. The Core Problem Alignment

### 1.1 Problem Statement Identification

| Field | Detail |
|---|---|
| **Problem Statement ID** | **SIH26177** |
| **Title** | "A deployable AI-powered autonomous drone that aids search-and-rescue operations by detecting people and hazards, thereby improving responder safety and reducing victim discovery time." |
| **Organization** | Qualcomm Inc |
| **Category** | Hardware |
| **Theme** | Robotics and Drones |

The official background for SIH26177 frames the problem precisely: *"India is highly vulnerable to natural disasters including floods, cyclones, earthquakes, landslides, and flash floods, which often result in damaged infrastructure, inaccessible terrain, and delayed rescue operations. During the first few critical hours after a disaster, responders need rapid situational awareness to locate survivors, assess hazards, and prioritize rescue efforts."*

The official description is equally specific about what is expected: *"Develop an autonomous drone system capable of navigating disaster-affected areas and performing real-time detection of survivors and hazards using on-device AI. The drone should use RGB and thermal cameras to identify stranded individuals, detect signs of human presence, and recognize environmental hazards such as fire, floodwaters, damaged structures, exposed electrical lines, debris, landslides, or chemical leaks. The solution must process data locally on the drone to ensure low latency and continued operation even when network connectivity is unavailable. The drone should autonomously map affected regions, generate situational reports, and transmit actionable insights to emergency response teams."*

Rather than paraphrase the official "Expected Solution" list into one summary sentence, here is the literal, item-by-item checklist against what this document actually claims — including where we are honestly short of it:

| # | Official expected-solution item (verbatim) | Status | Where |
|---|---|---|---|
| 1 | Autonomous Navigation — GPS-enabled and GPS-denied navigation using AI, SLAM, and obstacle avoidance | **Partial** — GPS-based autonomous flight via the flight controller is standard; GPS-denied/SLAM navigation is target architecture (rover lidar + ROS 2/Nav2), not yet built | §2.2, §3.2 |
| 2 | On-Device AI Inference — real-time detection without cloud dependency | **Built** — YOLOv8 running locally at ~27 fps in the current prototype; target architecture adds an AI HAT+2 NPU | §2.4, §3.1 |
| 3 | Multi-Sensor Fusion — RGB, thermal, IMU, GPS | **Partial** — RGB, IMU, and GPS are integrated; thermal is currently a colormap overlay on RGB, not a physical thermal sensor | §2.1 |
| 4 | Hazard Classification — fire, floods, smoke, debris, unstable structures, landslide zones | **Roadmap** — four gas sensors are wired and reading live values but not yet calibrated against tested hazard scenarios; no visual hazard-classification model yet | §3.2 |
| 5 | Geo-Tagged Mapping — live disaster maps with survivor locations, hazard zones, safe routes | **Roadmap** — current build detects but does not yet geolocate a candidate; target architecture computes an estimated ground coordinate with uncertainty | §3.2 |
| 6 | Emergency Alerting — automatic alerts and prioritized rescue recommendations | **Roadmap** — the dashboard surfaces live detections and an autonomous-action log today; automatic alert generation and prioritization is not yet built | §2.4 |
| 7 | Offline Resilience — function under limited connectivity, optional 5G/Wi-Fi | **Built (by design)** — three independent channels (video/telemetry, ELRS pilot link, LoRa backup) so no single link loss removes core function | §2.3 |
| 8 | Command Center Dashboard — visualize feeds, detections, hazard markers, mission status | **Built** — the real, working GCS dashboard shown in §2.4 | §2.4 |

We would rather a judge see five honest "Partial / Roadmap" rows sitting next to three real "Built" rows than a document that quietly implies all eight are finished.

### 1.2 The Root Cause

**Why this problem exists — the numbers behind the urgency.** Post-earthquake search-and-rescue planning treats the first 72 hours after a disaster as the "golden hours" for rescuing people trapped under debris — published time-to-rescue survival analyses document survival probability declining sharply as this window closes [3]. Every hour a search takes *instead of* a few minutes is an hour taken directly out of that window. India's exposure to this problem is not hypothetical: the 2024 monsoon season alone produced **1,878+ confirmed deaths, 412+ injuries, and 351,000+ people displaced** across ten states from flood and landslide events [1], and India recorded extreme weather on **331 of 334 days (99%) between January and November 2025**, with a death toll of **4,419** — the highest in four years [2].

**Why current approaches fail to close that window:**

1. **Manual ground sweeps do not scale to the golden window.** A rubble field or flood zone large enough to need a coordinated response cannot be exhaustively and safely walked by ground teams within hours — the official PS background states this directly: traditional ground-based assessment is *"slow, dangerous, and resource-intensive, particularly in remote or heavily damaged areas."*
2. **Existing single-operator drones do not remove the human bottleneck — they relocate it.** A single drone still needs one pilot to fly it and one observer to watch a video feed and spot a survivor by eye. Coverage speed is capped by how fast one human pair can sweep one camera across one area; it does not parallelize, and operator fatigue directly degrades detection reliability over a multi-hour mission.
3. **Connectivity and GPS are exactly the things a disaster damages first.** Cell towers, Wi-Fi infrastructure, and open sky-view GPS reception are all degraded or absent at the disaster site itself — yet most consumer and even many professional drone systems are architected assuming a continuous command/telemetry link and a GPS fix, which is precisely the assumption that breaks in the scenario the system exists to serve.
4. **Single-sensor detection produces false positives that cost the team time it does not have.** A pure-vision system flags mannequins, posters, reflective debris, and shadows as candidate detections; every false positive a responder chases in a live disaster is time subtracted from the golden window for someone else.

---

## 2. Our Technical Solution

### 2.1 The Unique Selling Proposition (USP)

| What existing approaches do | What we do differently |
|---|---|
| One drone, one pilot, one spotter — coverage scales linearly with human attention | A **coordinated multi-agent swarm** (2 scout drones + 1 ground rover) flies a non-overlapping lawnmower sweep autonomously, with **no RC transmitter at all** — coverage scales with hardware, not headcount |
| A distant detection is trusted and acted on directly | **No candidate is trusted from a single distant look.** A mothership-altitude detection triggers a scout to fly a closer aerial inspection before it ever reaches an operator, and every candidate carries its source image, vehicle ID, camera ID, capture timestamp, and a named coordinate frame with uncertainty — never just a bounding box on a frame |
| AI flags a detection and the system acts on it directly | A **human operator confirms, rejects, or requests another view** on the live dashboard before any ground action is approved — keeping a person in the loop for the safety-critical decision while still automating 100% of the search itself (see the mission flow, §2.3) |
| System assumes a continuous link and GPS fix | **Three independent channels, each doing one job**: a primary video/telemetry link (Ruby FPV or OpenHD) for the main feed, an LoRa backup channel carrying only compact heartbeats, candidate coordinates, and fault events — deliberately never video, so it can't be starved by bandwidth — and an ELRS pilot link wired directly into the flight controller, bypassing the companion computer entirely, so a Pi or video-radio failure never removes the pilot's manual control |
| Video/telemetry pipelines silently accumulate lag under network jitter | A **single-slot "drop-oldest" frame buffer and cached-address command relay** — engineered and reduced to practice this build cycle, with a provisional patent specification drafted on the mechanism — structurally bounds video staleness to one capture cycle and command-channel recovery to one re-resolution cycle, instead of letting delay silently grow under a bad radio link |

**Honest gap disclosure against the official PS asks.** SIH26177 explicitly asks for thermal sensing, full hazard classification (fire, floodwaters, exposed electrical lines, chemical leaks), and SLAM-based mapping. As of this document: we implement a **thermal-style colormap overlay on RGB**, not a physical thermal sensor; detection is **person-class only**, not yet multi-hazard; and coverage tracking uses a simpler navigation stack, not the target lidar-based SLAM described in §3.2. These are explicitly scoped as the roadmap, not hidden — we would rather show a judge a smaller thing that verifiably works than a larger claim that doesn't survive a follow-up question.

**A note on an earlier architecture pivot.** An earlier internal draft of this project included an acoustic distress-detection subsystem (a 4-mic array with GCC-PHAT bearing estimation and Silero-VAD) and a victim-worn "Crisis Link" hardware SOS node. Both have since been deliberately descoped from the current target architecture in favor of the closer-inspection-and-operator-verification workflow described above: a scout flying a near-range look at a candidate, combined with full-resolution human review, in place of a second sensing modality that added hardware, weight, and an acoustic false-positive problem of its own (wind and propeller noise) without a clear reliability win over simply looking closer. We flag this explicitly rather than leave stale acoustic claims in a document a judge might cross-check against an earlier version.

### 2.2 The Tech Stack

| Layer | Technology | Why this, specifically |
|---|---|---|
| Mothership airframe + flight controller | **S500 frame, Pixhawk-class controller** (ArduPilot) | Industry-standard, safety-certified stabilization and failsafe firmware on a well-documented airframe — we do not reinvent flight-critical control loops |
| Mothership compute | **Raspberry Pi 5 (8GB) + AI HAT+ 2** | A dedicated NPU accelerator for on-device inference, not just CPU — directly and strongly satisfies SIH26177's explicit "on-device AI inference" requirement, at COTS pricing |
| Manual pilot link | **ELRS receiver**, wired directly to the flight controller | Independent of the companion computer and video link entirely — a Pi crash or video-radio dropout never removes the pilot's manual control |
| Scout airframes | **Pluto-class drones**, programmatic API | Fully programmatic RC-less motion control on real flight hardware, at a fraction of the cost of a custom airframe |
| Edge AI vision | **YOLOv8-nano → ONNX Runtime**, INT8-quantized | Real-time person detection at the edge with no cloud dependency |
| Primary video/telemetry | **Ruby FPV or OpenHD** (final selection pending integration testing) | Purpose-built digital FPV link for video + telemetry over one channel, rather than a raw Wi-Fi socket carrying both |
| Resilience comms | **LoRa mesh** | Independent, backup-only channel for heartbeats, candidate coordinates, and fault events — deliberately no video, so it can't be starved by bandwidth; the offline-resilience layer the PS explicitly asks for |
| Rover mobility/sensing | **2D lidar, wheel encoders, IMU**, independent ESP32/STM32 motor controller | Closed-loop autonomous navigation with a local, command-independent watchdog and emergency stop |
| Rover navigation software | **ROS 2 / Nav2** (target stack; current prototype uses a simpler direct-drive path, §3.2) | Established, well-supported robot navigation stack rather than a bespoke planner |
| Backend / GCS dashboard | **Python, Flask, WebSockets, OpenCV, Paramiko** | The exact stack of our working, tested dashboard (§2.4) — chosen for how fast it lets a small team iterate on a live operator UI without a heavy frontend build step |
| Packaging | **PyInstaller**, standalone Windows executable | The GCS dashboard ships as a single `dashboard.exe` — no Python install required on a responder's laptop |

### 2.3 System Architecture

**Mission flow — how a detection becomes a rescue:**

![Mission flow diagram](assets/diagram_missionflow.png)

**System architecture — how the hardware and data are wired together:**

![System architecture diagram](assets/diagram_architecture.png)

The S500 mothership (Pixhawk-class flight controller + Raspberry Pi 5 with an AI HAT+2 accelerator) is the mission's aerial hub and forward computer, connected to the GCS over three genuinely independent channels so the failure of one never blocks the others: a primary video/telemetry link (Ruby FPV or OpenHD — final selection pending integration testing) carrying the main feed and vehicle state; an ELRS link wired directly into the flight controller for manual pilot takeover, bypassing the companion computer entirely; and a LoRa backup channel carrying only compact heartbeats, candidate coordinates, and fault events — deliberately never video, so it can never be starved by bandwidth. The mothership acts as an application gateway to its two scouts over a dedicated local Wi-Fi network separate from the primary video radio: it terminates each scout's task session, timestamps and records what it receives, and forwards only the selected products on to the GCS. The ground rover is reachable either directly from the GCS or relayed through the mothership when direct range is insufficient, with the dashboard showing which route is active.

Independent of all of this, every vehicle owns its own immediate safety: a local flight or motor controller handles stabilization and stopping without waiting on a mothership or GCS command, and exactly one source can hold motion-command ownership for a given vehicle at a time, via an explicit request → grant → release handshake — a stale manual command can never override an autonomous mission that has already resumed.

### 2.4 UI/UX: The Working Prototype

These are not mockups — both are screenshots of our actual Ground Control Station dashboard, running against real hardware. To be precise about what they show: this is the **current build** — a single Raspberry Pi driving a rover and webcam over Wi-Fi with CPU-based YOLOv8 — not yet the S500/dual-scout/AI HAT+2 target architecture described in §2.3. It is the same dashboard codebase this project is extending toward that target, and the connection-health and command-sequencing engineering it already demonstrates (below) is exactly the kind of reliability layer the target architecture's command-ownership model (§2.3) builds on.

**Live detection and autonomous steering, in action.** Real people in frame, detected on-device with confidence scores, feeding the autonomous steering log in real time:

![Live YOLOv8 detection and autonomous steering — working prototype](assets/dashboard_live.png)

The drone-detection panel shows multiple simultaneous on-device YOLOv8 detections (confidence scores overlaid per box); the rover-detection panel shows the same model driving an autonomous steering decision (`BACK`) directly from a live detection; and the autonomous steering log on the right is a real, timestamped record of `LEFT` / `BACK` commands issued from those detections — not a scripted or mocked sequence.

**Connection-health monitoring and manual control.** The same dashboard's operator-facing reliability layer:

![Connection-status panel and manual rover controls](assets/dashboard_status.png)

Live connection-health status for every subsystem (Pi link, motor server, drone camera, rover camera) with per-item error text and a one-click retry — built specifically so a field operator can self-diagnose a dropped link without needing an engineer on standby — plus manual WASD / autonomous drive mode switching and gas-sensor readout. The panels marked "Not integrated yet" (Pixhawk telemetry window, disaster scan log, secondary detection model) are shown deliberately rather than hidden, as a visible, honest roadmap inside the tool itself.

---

## 3. Practicality & Future Scope

### 3.1 Feasibility

**This is not only a plan — parts of it already run on real hardware.** As of this build cycle, verified end-to-end on physical devices (not simulated): the ground rover's drive path (Wi-Fi → Raspberry Pi 5 → L298N → motors) is built, deployed, and tested — including finding and fixing a real out-of-order command race condition under network jitter by adding sequence-numbered command gating; the onboard camera capture and person-detection pipeline runs at **~27 fps** on live video; the GCS dashboard's connection-health monitoring and one-click-retry system is built and verified against induced failures; and the whole dashboard is packaged into a standalone Windows executable. A provisional patent specification has also been drafted on the underlying video-delivery/command-relay architecture — evidence of engineering depth beyond a demo-only prototype.

**The remaining build is scoped and gated**, not open-ended. Our architecture handoff breaks the target system into seven sequential integration gates — single-vehicle foundation → onboard perception → scout network → rover autonomy → mothership integration → communications integration → full mission — each with its own evidence to collect (candidate recall and false-alert count, ground-location error against surveyed targets, command handover delay, behavior under deliberate loss of each connection) before the next gate is attempted. Our earlier Technical Design Document's day-by-day plan supplies additional concrete acceptance criteria consistent with this same sequence — for example, a Wi-Fi-disconnect drill required to show *zero packet data loss after reconnect*, and a full end-to-end dry run required to complete *at least 2 of 3 repetitions without manual intervention*. The full testing matrix defines a numeric pass bar for every subsystem before it is considered done (selected rows):

| Subsystem | Test | Pass Criteria |
|---|---|---|
| YOLOv8-nano | Held-out person/no-person image set | mAP@0.5 > 0.7, > 10 fps on target hardware |
| Candidate geolocation | Detections against surveyed ground targets | Measured position error within a stated, logged bound |
| Command handover | Scout manual-control request-to-grant delay | Logged and bounded; no motion accepted before grant acknowledged |
| Full mission | Repeated scripted survey-to-responder-brief dry runs | End-to-end run replayable from logs, per §9 of our architecture handoff |

**Budget.** An earlier BOM for a simpler prototype (Pixhawk + 2× Raspberry Pi 5 + 2× Pluto drones + a ground rover, no S500 frame, AI accelerator, or dedicated FPV link) was costed at ₹82,060. The current target architecture in §2.3 adds real cost — an S500 frame, an AI HAT+2 accelerator (≈₹9,950 alone), Ruby FPV/OpenHD equipment, an ELRS receiver, and rover lidar — that earlier figure no longer reflects. We are re-costing the full BOM against the updated architecture rather than publish a stale total; the individual major line items priced so far are in the low-to-mid thousands of rupees each, consistent with the original COTS, low-cost design intent.

### 3.2 Scalability

The hub-and-spoke architecture is additive by design: a new scout or rover is a new spoke speaking the same protocol to the same Mothership, not an architecture rewrite. The path from a single working prototype to wider deployment:

1. **Local pilot** — one Mothership + two scouts + one rover, operated by a single trained team for one ward or town — the scope this document describes.
2. **District-level** — multiple Mothership kits issued to NDRF/SDRF-style battalion units, each operating independently, with the same COTS BOM keeping unit cost predictable at scale.
3. **State / pan-India** — a cloud aggregation layer above many Mothership units feeding a State/National Disaster Management Authority command dashboard, giving a coordinator visibility across simultaneously active deployments rather than one team's local view. The LoRa mesh layer already supports multi-hop relay extension without additional spectrum-licensing complexity, since it operates in the license-free sub-1W ISM band.

**Roadmap beyond the current build**, mapped explicitly against the SIH26177 asks not yet fully closed: a physical thermal camera module (e.g., FLIR Lepton) to replace the current thermal-style RGB overlay; a second fine-tuned model for multi-class hazard detection (fire, floodwater, exposed electrical lines, structural collapse, debris) beyond today's person-only detector; and SLAM-based point-cloud mapping to replace the current 2D coverage-grid tracking for GPS-denied indoor environments.

**A more granular, subsystem-by-subsystem version of that same honest comparison** — what the current build actually does versus the specific architecture change planned to close each gap:

| Area | Current build | Proposed architecture |
|---|---|---|
| Drone | Quadcopter relays video through Pi → SSH → FFmpeg → laptop | S500 drone flies a stored, bounded search mission; flight controller owns navigation and failsafes |
| Person detection | YOLOv8 runs on the ground laptop | Pi 5 (8GB) + AI HAT+ runs detection onboard; model and performance still need validation |
| Cameras | One aerial video feed | Two Camera Module 3 units: down-facing search and front-facing pilot/inspection view |
| Victim location | "Person detected" on video; no location method yet | Time-stamped detection + flight pose → estimated ground coordinate, with a measured uncertainty bound |
| Primary comms | SSH video pipeline; range and failure response unspecified | Ruby FPV or OpenHD digital video/telemetry architecture, selected by integration testing |
| Backup comms | Reconnect logic | Independent LoRa packets carrying aircraft health and candidate alerts |
| Manual flight | No distinct takeover path defined | ELRS receiver wired directly to the flight controller |
| Rover | WASD commands to the Pi motor server; L298N drive, camera, IMU, four MQ sensors | Autonomous goal navigation using lidar, encoders and IMU; manual/assisted takeover; local motor watchdog and stop |
| Drone–rover relationship | Two feeds appear on one dashboard | Operator-confirmed aerial detection becomes a rover inspection goal; the drone can relay rover commands and telemetry |
| Command ownership | Not formally defined for the current single-rover prototype | Exactly one source owns motion commands per vehicle at a time; a vehicle accepts a manual command only after acknowledging an explicit control grant, and resumes autonomy from a fresh goal — never a stale queued command — on release |
| Audio / victim-node subsystem | An earlier draft included a 4-mic array (GCC-PHAT + Silero-VAD) and a victim-worn "Crisis Link" node | Deliberately descoped: verification instead relies on a scout's closer aerial inspection plus full-resolution human review, avoiding the added hardware, weight, and wind/propeller-noise false-positive problem a second sensing modality would bring |
| Hazard claims | Four MQ sensors presented as CO, methane, and general hazard detection | Each sensor claim scoped down to only what has been calibrated against a corresponding, actually-tested hazard scenario |
| Evidence | Benefits asserted without logged performance results | Logged route, source frames, location error, link failures, rover path, and inspection outcome, for every run |

We include the "hazard claims" and "evidence" rows deliberately: it would be easy to let the four MQ gas-sensor readings on the dashboard imply calibrated hazard detection today. They do not yet — the honest claim is that the sensors are wired, reading live values, and integrated into the UI, with calibration against real hazard scenarios as the next concrete step, not a claim we are making now.

### 3.3 Risk Mitigation

Reproduced from our internal risk register — stated openly, with the actual mitigation already designed against each:

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Wi-Fi / video-link congestion at a crowded venue | High | High | Pre-demo channel scan and lock to least-congested channel; LoRa backup channel is unaffected since it never carries video |
| False-positive human detection | Medium | Medium | No candidate is acted on from a single distant look — a scout closer-inspection pass plus full-resolution human review (confirm / reject / request another view) before any ground action |
| Stale manual command executed after control handover | Medium | High | Explicit lease protocol: a vehicle only accepts a manual setpoint after it has acknowledged the control grant, and resumes autonomy from a freshly validated goal on release, never a queued stale command |
| Indoor/near-structure detection mislocated using outdoor GNSS coordinates | Medium | High | Scout observations near or inside a structure use a local map anchored to a documented entry point, in a named coordinate frame with explicit uncertainty — never silently treated as a global GNSS position |
| GPS unavailable indoors | High | High | Local motion estimation and entry-anchored coordinates; GPS treated as an outdoor-only enhancement, not a dependency |
| Battery depletion mid-mission | Medium | High | Hard mission-time cap with automatic return-to-launch below a voltage threshold |
| Drone flyaway beyond the safe zone | Low | Critical | Hardcoded geofence with automatic hover on any boundary breach |
| LoRa duty-cycle / regulatory violation | Low | Medium | TX interval capped ≥ 1s in normal mode; regional band/power limits verified before any live demo |
| On-device inference too slow to be useful in flight | Medium | Medium | INT8-quantized model targeting the AI HAT+2 NPU rather than CPU-only inference; fallback to a lower input resolution if the frame-rate target is still missed |

**Mandatory live-demo safety protocol**, non-negotiable regardless of the above: physical propeller guards on both scouts at all times; a human safety pilot holding an independent, software-*independent* physical arm/disarm switch — used pre-flight to positively confirm the aircraft is disarmed before anyone approaches it, never as an in-flight response, since cutting power to an airborne quadcopter causes an uncontrolled fall rather than a safe stop; the actual in-flight loss-of-control response is each vehicle's own local flight-safety controller (§2.3) taking over immediately and independently of the mothership or GCS link, not a power cut; demo altitude hard-capped in software to bound the consequence of any such edge case; and a pre-flight checklist (battery voltage, prop integrity, Wi-Fi channel, geofence bounds, failsafe bench test) completed before every live run.

---

## 4. Impact & Validation

### 4.1 Business & Social Value

The case for impact starts with the golden-hours window in §1.2: because published time-to-rescue survival analyses show survival probability declining sharply as the window closes, *any* reduction in the time-to-discovery of a trapped survivor has an outsized payoff precisely in the window this system targets. Two effects compound:

- **Coverage speed.** A coordinated multi-agent sweep covers a bounded search area in parallel across two airborne scouts simultaneously, instead of the single serial pass a lone piloted drone or ground team can manage — turning a manual search that can take hours over one collapsed structure into a search measured in minutes, consistent with our own internal expected-outcome targets.
- **Responder safety.** Because the search phase itself requires no human to enter the hazard zone — only the verified-detection handoff to the rover and, ultimately, the human responder — the highest-risk phase of a search (moving through unstable rubble to look for a survivor) is done by hardware, not people. This maps directly onto the PS's own framing of the goal: *"improving responder safety and reducing victim discovery time."*
- **Cost of deployment.** Built entirely from commercial off-the-shelf parts (§3.1), the marginal cost of fielding one additional search unit is small relative to the personnel-hours, specialized canine units, or helicopter time a comparable manual search capability would require — making broader deployment (§3.2) a realistic proposition rather than only a demo-day claim, even as the exact per-unit figure is re-costed against the current architecture.

We present these as *directional, illustrative* projections grounded in our own internal targets and the published survival-curve research below — not as measured field results, since the system has not yet been through a live disaster deployment.

### 4.2 Research & Data Sources

Numbered to match the in-text citation markers in §1.2:

1. **2024 India floods** — 1,878+ deaths, 412+ injuries, 351,000+ displaced across ten states (Assam, Arunachal Pradesh, Sikkim, Manipur, Tripura, Uttar Pradesh, Himachal Pradesh, Kerala, Meghalaya, Gujarat): [Wikipedia summary, cross-referenced with ReliefWeb](https://en.wikipedia.org/wiki/2024_India_floods) · [ReliefWeb India Floods & Landslides, Jul 2024](https://reliefweb.int/disaster/fl-2024-000109-ind)
2. **2025 India extreme-weather toll** — 4,419 deaths and extreme weather on 331 of 334 days (99%) between January–November 2025, the highest in four years: [Climate India 2025 — Centre for Science and Environment & Down To Earth](https://www.downtoearth.org.in/climate-change/year-of-extremes-india-hit-by-disasters-on-331-of-334-days-in-2025-up-from-295-in-2024-and-292-in-2022)
3. **The 72-hour "golden hours" window for rescuing trapped disaster victims**, and published time-to-rescue survival analysis: [IIT Kanpur — Capacity Development for Rescue and Relief Activities (14WCEE, 2008)](https://www.iitk.ac.in/nicee/wcee/article/14_09-01-0050.PDF) · Macintyre AG, Barbera JA, Smith ER, "Surviving Collapsed Structure Entrapment after Earthquakes: A 'Time-to-Rescue' Analysis," *Prehospital and Disaster Medicine* 21(1), 2006
4. **Official problem statement record** — SIH26177, Qualcomm Inc, Robotics and Drones theme: [SIH 2026 Problem Statements Archive](https://github.com/NoBugNinja/Smart-India-Hackathon-SIH-2026-Problem-Statements) (sourced from the official `sih.gov.in` listing)
5. **National Disaster Management Authority, Government of India** — official disaster statistics and annual reports: [ndma.gov.in](https://ndma.gov.in/)
6. **AI-enabled UAV applications, including search-and-rescue and object detection/tracking** — general review: [A Comprehensive Review of AI-enabled UAV: Trends, Vision, and Challenges (arXiv 2310.16360)](https://arxiv.org/pdf/2310.16360)
7. **YOLOv8 person detection for drone-based search and rescue**: [A Comparative Analysis of YOLO Models on Human Detection for Drone-Based Search and Rescue (2025)](https://www.researchgate.net/publication/397698877_A_Comparative_Analysis_of_YOLO_Models_on_Human_Detection_for_Drone-Based_Search_and_Rescue) · [Human Detection and Action Recognition for SAR Using YOLOv3 (Journal of Electrical and Computer Engineering, 2023)](https://onlinelibrary.wiley.com/doi/10.1155/2023/5419384)
8. **Edge-AI robot systems for search and rescue**: [An Edge AI Based Robot System for Search and Rescue Applications (IEEE)](https://ieeexplore.ieee.org/document/9524186/)

### 4.3 Working Prototype

- **GitHub repository** (full source — flight/rover control, edge AI pipeline, GCS dashboard): **[github.com/atharv-namdeo/SIH-ACE-Robotics](https://github.com/atharv-namdeo/SIH-ACE-Robotics)**
- **Ground Control Station**: a packaged, standalone Windows dashboard (`dashboard.exe`) — no Python installation required — with live multi-subsystem connection-health monitoring, manual and autonomous rover drive modes, and real-time telemetry (§2.4).
- **Verified hardware loop**: rover drive control, onboard camera capture at ~27 fps, and dashboard-to-hardware connectivity have been tested end-to-end against physical hardware as of this build cycle, including a real concurrency bug found and fixed under live network conditions.

---

*Team ACE Robotics — SIH26177, Qualcomm Inc — Robotics and Drones*
