# SiteGuard: PPE Detection with YOLO26

[![CI](https://github.com/Ibrahim278/SiteGuard-PPE-Detection-using-YOLO26S/actions/workflows/ci.yml/badge.svg)](https://github.com/Ibrahim278/SiteGuard-PPE-Detection-using-YOLO26S/actions/workflows/ci.yml)
**Live demo:** [siteguardx.vercel.app](https://siteguardx.vercel.app)

This started as a course project for **CST8508 Machine Vision at Algonquin College**: fine-tune a YOLO model to
tell construction workers wearing hard hats from workers with bare heads. It has since grown into **SiteGuard**, an
end-to-end hard-hat compliance system. It tracks every worker in a video or camera feed, confirms a violation
only when a bare head persists, logs each incident with a snapshot, and presents everything in a web dashboard.

<p align="center"><img src="web/public/landing/hero.jpg" alt="SiteGuard detecting seven workers with hard hats and one worker in a cap without one" width="760"></p>

## Contents

- [From course project to SiteGuard](#from-course-project-to-siteguard)
- [Features](#features)
- [Analyzing a video link](#analyzing-a-video-link)
- [How it works](#how-it-works)
- [Architecture](#architecture)
- [Model and results](#model-and-results)
- [Repository structure](#repository-structure)
- [Run locally with Docker](#run-locally-with-docker)
- [Development setup](#development-setup)
- [Deployment](#deployment)
- [Training and evaluation](#training-and-evaluation)
- [Limitations](#limitations)
- [Future additions](#future-additions)
- [Acknowledgements](#acknowledgements)

---

## From course project to SiteGuard

**The course project (v2)** is a single Google Colab notebook, [`PPE_Detection_Project_Code.ipynb`](PPE_Detection_Project_Code.ipynb).
It parses the Kaggle annotations, converts them to YOLO format, fine-tunes YOLO26s on three classes (`helmet`,
`head`, `person`), evaluates on a held-out test set, and runs the model on construction videos. The course write-up
is in `Project Report.docx` and `Project Presnetation.pptx`, and the original outputs are kept in
`Training and Validation/ppe_yolo26s_v2/`, `Evaluation and Testing/` and `Project Demo Videos/`.

**What was built on top**, in four phases:

| Phase | What it added | Where |
|---|---|---|
| 1. Model and tracking | 2-class model (v3), retrained on the same split; people come from a pretrained COCO detector; ByteTrack tracking, temporal smoothing and one event per violation; tuned per-class thresholds; ONNX export | [`ml/`](ml/README.md) |
| 2. Backend API | FastAPI service: image detection, video jobs from uploads or links, live WebSocket stream, events stored in SQLite | [`api/`](api/README.md) |
| 3. Web app | React + Tailwind dashboard: landing page, Live Monitor, Analyze, Violations, Model, with charts | [`web/`](web/README.md) |
| 4. Shipping | Docker images and Compose stack, GitHub Actions CI, hosting on Vercel (frontend) and Render (API) | [Deployment](#deployment) |

## Features

- **Live Monitor:** use a webcam, or play a recording as if it were a camera. Boxes are drawn over the video, alongside a live compliance count, trend sparklines and a violation feed with snapshots.
- **Analyze:** check a photo instantly, or upload a video (MP4, MOV, AVI, MKV, WebM) or paste a link, optionally just a section. See [Analyzing a video link](#analyzing-a-video-link) for which links work. You get an annotated MP4, compliance over time, a per-worker violation timeline, and each incident with a snapshot.
- **Violations dashboard:** every incident from videos and live sessions, with filters, an incidents-over-time chart, a weekday × hour heatmap and CSV export.
- **Model page:** test-set metrics, v2 vs v3, per-class results, thresholds, and how alerts are decided.

## Analyzing a video link

On the **Analyze** page, choose **Video link**, paste the address and press **Analyze link**. The server downloads the
video itself, so the link has to point **straight at a video file**, not at a web page that plays one.

**Sample links to try.** Two short raw clips from [Pexels](https://www.pexels.com), stored in [`samples/`](samples/), and a
Pixabay video page:

| Clip | Link to paste | Expected result |
|---|---|---|
| Hard-hat violation (8 s) | `https://github.com/Ibrahim278/SiteGuard-PPE-Detection-using-YOLO26S/raw/main/samples/hard-hat-violation.mp4` | About 87% compliance and 1 violation: the worker in a cap |
| Workers walking (10 s) | `https://github.com/Ibrahim278/SiteGuard-PPE-Detection-using-YOLO26S/raw/main/samples/workers-walking.mp4` | About 97% compliance, no violations |
| Concrete pour, Pixabay page (set **Start** `0` and **End** `10`) | `https://pixabay.com/videos/construction-worker-construction-site-135891/` | 15 workers tracked, about 97% compliance, 1 short violation |

The hosted demo runs on a single CPU, so each clip takes several minutes; the page shows progress as it goes.

**Which links work on the hosted demo**

| Link | Works? | Why |
|---|---|---|
| Direct video file: the address ends in `.mp4`, `.mov`, `.webm` etc., is public and under 500 MB (e.g. the samples above, a public S3 or Cloudinary file) | ✅ Yes | The server can download the file directly |
| Pixabay video page, e.g. `https://pixabay.com/videos/construction-worker-construction-site-135891/` | ✅ Yes | Pixabay's pages block downloads, so SiteGuard asks the official Pixabay API for the video file instead |
| Pexels video page | ⏳ Not yet | Built in, but switched off on the hosted demo: Pexels has paused new API keys. See [Future additions](#future-additions) |
| YouTube | ❌ No | YouTube blocks cloud servers with a "confirm you're not a bot" check |
| Vimeo | ❌ No | Vimeo only allows downloads with a signed-in account |
| Other stock-video sites (Shutterstock, Adobe Stock, …) | ❌ No | They block automated downloads, and their clips are paid or watermarked |
| Sharing pages (Google Drive, OneDrive previews) | ❌ Usually not | The link opens a web page, not the file |

**Quick check:** open the link in a new browser tab. If you see only the video, or the file starts downloading, the link
will work. If you see a website around the video, download the video and use **Upload** instead. When a link fails, the
app says why (for example, YouTube's bot check or an HTTP 403 from the site).

YouTube and Vimeo links usually work when you [run SiteGuard locally](#run-locally-with-docker), because the blocks
target cloud servers rather than home connections. Check each platform's terms before downloading its videos.

## How it works

1. **Detect:** YOLO26s finds every head and whether it wears a hard hat. A COCO model finds people, so workers whose head isn't visible still count.
2. **Track:** ByteTrack keeps a stable ID per worker across frames.
3. **Confirm:** a violation opens only after about 1.5 s of a bare head on the same worker, and closes after 1 s with a helmet or 2 s out of view.
4. **Alert and log:** each incident is stored with a snapshot, start time and duration.

## Architecture

### System

```mermaid
flowchart LR
    user(["User<br/>browser · webcam · video files"])

    subgraph vercel["Vercel"]
        web["Web app<br/>React + Tailwind<br/>Landing · Live Monitor · Analyze<br/>Violations · Model"]
    end

    subgraph render["Render (Docker, 1 CPU)"]
        api["FastAPI<br/>REST /api/*<br/>WebSocket /api/stream<br/>/media files"]
        jobs["Job worker<br/>one video at a time"]
        monitor["Compliance monitor<br/>YOLO26s helmet/head<br/>+ COCO person model<br/>+ ByteTrack + smoothing"]
        store[("/data disk<br/>SQLite events · annotated MP4s<br/>snapshots")]
    end

    sources["Video sources<br/>uploads · direct links<br/>YouTube / Vimeo (yt-dlp)"]

    user --> web
    web -- "images, video jobs, events (HTTPS)" --> api
    web <-- "live frames / detections (WebSocket)" --> api
    api --> jobs
    sources --> jobs
    api --> monitor
    jobs --> monitor
    monitor --> store
    api --> store
```

### Per-frame pipeline

```mermaid
flowchart LR
    frame["Video frame"] --> ppe["YOLO26s<br/>helmet / head boxes"]
    frame --> person["COCO detector<br/>person boxes"]
    ppe --> track["ByteTrack<br/>one ID per worker"]
    track --> assoc["Match heads<br/>to people"]
    person --> assoc
    assoc --> smooth{"Bare head for<br/>more than 1.5 s?"}
    smooth -- "yes" --> open["Open violation<br/>+ snapshot"]
    smooth -- "no" --> ok["Compliant /<br/>at risk"]
    open --> close["Close after 1 s with helmet<br/>or 2 s out of view"]
    close --> event[("Event: start,<br/>duration, snapshot")]
```

### Build and deploy

```mermaid
flowchart LR
    push["git push<br/>to main"] --> ci["GitHub Actions CI<br/>tests · web build + audit<br/>Docker build + smoke test"]
    ci -- "API image" --> ghcr[("GitHub Container Registry<br/>siteguard-api:latest / :sha")]
    ci -. "deploy hook (optional)" .-> renderapi["Render<br/>API service"]
    ghcr --> renderapi
    push -- "auto deploy" --> vercelweb["Vercel<br/>web app (web/)"]
    vercelweb -- "VITE_API_URL" --> renderapi
```

## Model and results

**Dataset:** [Safety Helmet Detection](https://www.kaggle.com/datasets/andrewmvd/hard-hat-detection) on Kaggle. It has 5,000 images (about 416×416) with Pascal VOC annotations: 18,966 `helmet`, 5,785 `head` and 751 `person` boxes. Both versions use the same 70/20/10 train/val/test split (3,499 / 999 / 502 images).

**v2, the course model (3 classes, test set, conf 0.4):** strong on helmets and heads, but the `person` class failed because it had too few, inconsistent labels, which pulled the overall score down.

| | Overall | `helmet` | `head` | `person` |
|---|---|---|---|---|
| mAP@50 | 0.643 | 0.970 | 0.950 | 0.008 |
| mAP@50-95 | 0.434 | 0.652 | 0.644 | 0.005 |

**v3, the current model (2 classes) vs v2, on the same 502 test images (helmet + head):**

| Model | mAP@50 | mAP@50-95 | Precision | Recall |
|---|---|---|---|---|
| v2 | 0.963 | 0.635 | 0.942 | 0.918 |
| **v3** | **0.963** | **0.639** | 0.932 | **0.926** |

Accuracy is effectively a tie. v3's gains are in the system around the model: no broken `person` class, tracking,
confirmed alerts and tuned thresholds (helmet 0.39, head 0.45). v3 was trained for 100 epochs (best epoch 86) at
640 px on an Apple M5. The weights are in `Training and Validation/ppe_yolo26s_v3/weights/` (PyTorch and ONNX, via
Git LFS), and the metrics and demo outputs are in `Evaluation and Testing/v3/`.

**Speed:**
- Apple M5 GPU (MPS): 11 ms per frame, detector only.
- CPU in Docker: about 9 FPS for live tracking with both models.
- Hosted demo on 1 CPU: about 1 s per image.

## Repository structure

```
├── ml/                          # Python package: data prep, training, evaluation, tracking, export (Phase 1)
├── api/                         # FastAPI backend + Dockerfile (Phase 2)
├── web/                         # React + Tailwind frontend + Dockerfile / nginx (Phase 3)
├── docker-compose.yml           # full stack locally
├── render.yaml                  # Render blueprint for the API
├── .github/workflows/ci.yml     # tests, builds, image publishing
├── PPE_Detection_Project_Code.ipynb   # original course notebook (v2)
├── Config Files/                # v2 training / validation configs
├── Training and Validation/     # v2 and v3 runs: weights, curves, configs
├── Evaluation and Testing/      # v2 metrics and samples; v3/ metrics, thresholds, demo videos
├── Project Demo Videos/         # v2 annotated demo clips
├── samples/                     # short raw clips to try as video links (Pexels)
└── Project Report.docx, Project Presnetation.pptx   # course deliverables
```

## Run locally with Docker

Requires Docker and Git LFS.

```bash
git clone https://github.com/Ibrahim278/PPE-Detection-using-Computer-Vision-and-YOLO26S
cd PPE-Detection-using-Computer-Vision-and-YOLO26S
git lfs pull --include="Training and Validation/ppe_yolo26s_v3/weights/best.pt"
docker compose up --build
```

Open <http://localhost:8080>. nginx serves the web app and proxies `/api` and `/media` to the API, which isn't exposed
directly. Data (database, videos, snapshots) persists in the `ppe-data` volume. The image runs on CPU. For real-time
Live Monitor, run the development setup on a machine with a GPU.

## Development setup

**Backend** (Python 3.10+, ffmpeg):

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ml -e "api[platforms,dev]"
git lfs pull --include="Training and Validation/ppe_yolo26s_v3/weights/best.pt"
cd api && uvicorn app.main:app --reload --port 8000      # docs at http://localhost:8000/docs
```

It uses Apple MPS or CUDA automatically when available. Endpoints, the WebSocket protocol and settings are in [`api/README.md`](api/README.md).

**Frontend** (Node 20):

```bash
cd web && npm install && npm run dev                     # http://localhost:5173, proxies /api to :8000
```

**Tests:** `pytest ml/tests api/tests`. CI also type-checks and builds the web app, audits npm packages, builds both
Docker images and smoke-tests the stack on every push.

## Deployment

The live demo runs as two services: the **frontend on Vercel** and the **API on Render**. The browser calls the
API directly, over HTTPS for requests and media and WSS for Live Monitor. Vercel can't host the API: PyTorch exceeds
its function size limit, and the API needs background jobs, a persistent disk and WebSockets.

**1. Backend on Render**

CI builds the API image with the model weights on every push to `main`, smoke-tests it, and publishes it to
`ghcr.io/ibrahim278/siteguard-api` (`:latest` and `:sha-<commit>`). Render runs that image, so it never needs Git LFS.

1. In Render, choose *New → Blueprint* and pick this repository (branch `main`, path [`render.yaml`](render.yaml)). That sets up the Standard plan (1 CPU, 2 GB RAM), a 5 GB disk at `/data`, and a health check on `/api/health`.
2. When asked, set `PPE_CORS_ORIGINS` to the frontend URL, e.g. `https://siteguardx.vercel.app` (no trailing slash). Optionally, set `PPE_CORS_ORIGIN_REGEX` to allow Vercel preview URLs.
3. After the first deploy, check that `https://<service>.onrender.com/api/health` returns `{"status":"ok"}`.
4. Optional, for automatic deploys: copy the service's *Deploy Hook* into the GitHub secret `RENDER_DEPLOY_HOOK_URL`. Each green CI run then deploys its exact image. Without it, use *Manual Deploy → Deploy latest reference*.

Cost is about $25/month for the plan plus about $1.25/month for the disk; you can suspend the service between demos.
The free and starter plans (512 MB RAM) are too small for the models.

**2. Frontend on Vercel**

1. *Add New → Project*, import this repository, and set **Root Directory** to `web`. [`web/vercel.json`](web/vercel.json) sets the build, SPA routing and headers.
2. Add the environment variable `VITE_API_URL` = the Render URL (type *Config*, Production), then deploy. It's built into the site, so **redeploy** after changing it.
3. Leave Git LFS off in Vercel; the frontend doesn't need the model files.
4. Check: the Model page shows metrics when the API is reachable and CORS is correct.

**Common problems**
- *"Can't reach the API server"* or CORS errors: the Vercel URL isn't in `PPE_CORS_ORIGINS`, or `VITE_API_URL` is wrong (check for a trailing slash or `http://`), or the site wasn't redeployed after changing it.
- *Live Monitor won't connect:* the API host must allow WebSockets on `/api/stream`.
- *Jobs stop or disappear:* the service restarted or was suspended. Keep exactly one instance running.
- *Build fails with "best.pt is a Git LFS pointer":* run `git lfs pull --include="Training and Validation/ppe_yolo26s_v3/weights/best.pt"` before building.

**Other hosts.** Any Docker host with HTTPS works:
- Build `api/Dockerfile` from the repository root.
- Give it a persistent volume at `/data` and 2 GB or more of RAM.
- Run **one** instance only: the job queue and stream limit live in memory, and SQLite is a single file.
- Serve the frontend from `web/Dockerfile` (nginx, which also proxies the API) or from any static host.

All settings are listed in [`api/README.md`](api/README.md#configuration-environment-variables).
- **Webcam:** browsers only allow it over HTTPS (or `localhost`).
- **Speed:** on a CPU-only host, live tracking runs at only a few frames per second. Use a GPU host for real-time monitoring of several cameras.

**Security:** there is no login yet. Anyone with the URL can upload videos and see worker snapshots. Keep a
deployment private, or add authentication, before sharing it widely. Keep `PPE_ALLOW_PRIVATE_URLS=false` (the
default), and check privacy rules before recording real people.

## Training and evaluation

The original workflow is the Colab notebook. The [`ml/`](ml/README.md) package makes it reproducible from the command line:

```bash
cd ml
python -m ppe.data.prepare                                   # download (Kaggle CLI) and build the 2-class dataset
python -m ppe.train --config configs/train_v3.yaml           # train (resumes from last.pt)
python -m ppe.evaluate --weights <best.pt> --out outputs/eval    # metrics + tuned thresholds
python -m ppe.monitor --source video.mp4 --out outputs/run       # annotated MP4 + violation events
```

## Limitations

- **Hard hats only:** caps count as violations, but improvised head coverings (such as paper bags) can be mistaken for helmets. Vests, glasses and other PPE aren't checked.
- **Frame rate:** live tracking needs about 10 FPS or more. The hosted CPU demo is best used for image and video analysis.
- **No login yet:** keep a deployment private, or add authentication, before sharing it widely.
- **A demonstration, not a certified safety system:** check privacy rules before recording real sites.

## Future additions

- **Pexels video links:** support is already built in and tested (`api/app/services/stock.py`), but needs a Pexels API
  key, and Pexels has paused issuing new keys. Once a key is available, set `PPE_PEXELS_API_KEY` on the API server and
  Pexels page links will work like Pixabay ones.

## Acknowledgements

- CST8508 Machine Vision, Algonquin College, where this project began.
- [Safety Helmet Detection dataset](https://www.kaggle.com/datasets/andrewmvd/hard-hat-detection) (Kaggle, andrewmvd).
- [Ultralytics YOLO](https://github.com/ultralytics/ultralytics) and ByteTrack.
- Demo footage and the clips in `samples/` from [Pexels](https://www.pexels.com) (free licence).
- Pixabay links are resolved with the [Pixabay API](https://pixabay.com/api/docs/); videos remain the work of their creators on Pixabay.
