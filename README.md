# VizSync

**VizSync** is an interactive presentation framework for scientists and data storytellers.  
It allows you to present live, interactive data visualizations (Plotly by default, plus optional custom D3 blocks) to an audience — while audience members can explore the same visualization on their own devices, and even push their unique views (filters, zooms, selections) back to the presenter for group discussion.

- Repository: [https://github.com/VizSync](https://github.com/VizSync)
- Hosted demo: [https://vizsync.matthewklich.com](https://vizsync.matthewklich.com)

Built with **FastAPI**, **WebSockets**, and a simple decorator-based API.

---

## Key Features

- **Presentation Session Hub (Home Screen)**
  - Home now shows **Active Presentations** (joinable audience rooms) and **Present On:** (loaded decks).
  - Start a deck directly from Home; the starter is redirected into Presenter view automatically.
  - Launch password-protected decks, require audience entry codes, and upload temporary ZIPs without leaving the hub.

- **Three synchronized views**
  - Presenter View — control slides, view audience submissions, accept audience perspectives to broadcast.
  - Presentation View — what’s displayed on the main screen.
  - Audience View — each participant’s personal interactive interface.

- **Presenter Identity + Ownership**
  - Presenter name is captured when starting a session and displayed in Active Presentations.
  - The session owner gets a **Rejoin as Presenter** action on Home (owner-only).
  - Presenter can **Terminate Presentation** to end the session and return all clients to Home.
  - Four numbered preset buttons (plus Set/Reset modes) let presenters save curated states that persist in `default_views.json`.

- **Live Interaction**
  - Participants can zoom, filter, or modify visualizations in real time.
  - The presenter can accept a participant’s view to instantly update the presentation display.
  - Plotly legend/key toggles (including `legendonly`) are preserved when audience states are submitted.
  - Attendees can toggle **Follow Presenter** for mirrored playback or branch off, submit, and reset their own view.

- **Slide-based Deck**
  - Define slides using a simple decorator:

```python
@vizslide(vs, title="Iris Dataset", kind="plotly")
```
  - Each slide can use a different visualization library (Plotly is one line of code; D3 works too, but you’ll supply the JS event wiring yourself).

- **Real-time Sync**
  - Built on WebSockets for low-latency two-way updates.

- **Full Presenter Control**
  - Navigate with **Prev**, **Next**, or **Reset Slide** buttons.
  - “Reset Slide” restores the visualization to its original state as defined in the presentation module.
  - Open the audience-facing Presentation tab directly from Presenter via **Open Presentation View**.
  - Toggle Live Mirror vs. Apply workflows, enable on-screen QR codes, control entry-code visibility, and annotate directly on the chart.

- **Slide Analytics**
  - Presenter includes per-slide analytics: interactions, submissions, participants, average/total time.
  - CSV export is available from the presenter analytics panel.
  - Audience “Done” button and periodic heartbeats feed the metrics so you can pace slides confidently.

- **Security & Access**
  - Optional deck passwords prevent unauthorized presenters from launching sensitive shows.
  - Five-letter audience entry codes gate both REST and WebSocket calls.
  - Presentation view can display the current entry code and/or a QR badge that deep-links participants directly into the correct audience session.

- **Consistent Light Theme**
  - Home, presenter, and audience templates now default to the light palette for papers/demos, with optional manual overrides per client.

---

## Project Structure

```
VizSync/
│
├── app.py                   # Root app entrypoint
├── presentations/
│   ├── study/
│   │   ├── presentation.py  # Main study presentation (production flow)
│   │   ├── data/            # Presentation-specific datasets
│   │   │   └── digital_health.csv
│   │   └── slides/          # Markdown notes for this presentation
│   │       ├── behavior_overview.md
│   │       └── ...
│   └── test_visualizations/
│       ├── presentation.py  # Archived/experimental visualizations moved from study
│       ├── data/
│       │   └── digital_health.csv
│       └── slides/
│           └── ...
│
├── vizsync/
│   ├── VizSync.py           # Core framework: routing, state, WebSockets
│   └── templates/           # HTML templates for views
│       ├── audience.html
│       ├── presenter.html
│       ├── presentation.html
│       └── index.html
│
└── README.md
```

---

## Quick Start

### 1. Install Dependencies

You’ll need **Python ≥ 3.10** (Base5 tested on 3.13).

```bash
pip install -r requirements.txt
```

### 2. Run the Demo

```bash
uvicorn app:app --reload --port 8000
```

Or run directly from the modular presentation path:

```bash
uvicorn presentations.study.presentation:app --reload --port 8000
```

Run the extracted chart deck directly:

```bash
uvicorn presentations.test_visualizations.presentation:app --reload --port 8000
```

Then open Home:

| View | URL |
|------|-----|
| Home (local) | [http://localhost:8000/](http://localhost:8000/) |
| Hosted demo | [https://vizsync.matthewklich.com](https://vizsync.matthewklich.com) |

From Home:
1. Start `study` from **Present On:** (enter presenter name).
2. You are redirected into Presenter automatically.
3. Share the Active Presentation audience URL with participants.

Direct routes (still supported):

| View | URL |
|------|-----|
| Presenter Console | [http://localhost:8000/presenter?key=letmein](http://localhost:8000/presenter?key=letmein) |
| Presentation Display | [http://localhost:8000/presentation?key=letmein](http://localhost:8000/presentation?key=letmein) |
| Audience View | [http://localhost:8000/audience](http://localhost:8000/audience) |

> The default key is `letmein`.  
> You can change it with:
> ```bash
> export VIZSYNC_PRESENTER_KEY="your-secret-key"
> ```

---

## How It Works

### 1. Define Interactive Slides

In `presentations/study/presentation.py`, register slides with the decorator:

```python
import json
import plotly.express as px
from vizsync import VizSync, vizslide

vs = VizSync()

@vizslide(
    vs,
    title="Iris · Sepal Explorer",
    kind="plotly",
    subtitle="Compare species interactively",
    context_md="slides/iris_notes.md",
    layout="side-context",
)
def iris_demo():
    fig = px.scatter(px.data.iris(), x="sepal_width", y="sepal_length", color="species")
    return {"figure": json.loads(fig.to_json())}
```

Each decorated function becomes a separate slide in the presentation. Plotly figures are serialized automatically; if you embed D3, you’ll write the companion JavaScript to capture/ replay brushes, but the decorator wiring stays the same.

### Slide metadata & layouts

Every slide can include additional metadata to control how it renders:

| Argument | Description |
|----------|-------------|
| `subtitle` | Optional text shown under the slide title in the presentation view. |
| `layout` | Controls how the slide is arranged. Supported values: `full` (default), `side-context` (context column next to viz), `stacked-context` (context above viz), and `title-only` (title + subtitle only, hides viz panel). |
| `context` / `context_md` | Provide inline markdown or a markdown file path to surface bullet-point guidance on the presentation view. |

Context markdown is rendered as simple lists/paragraphs so you can keep talking points synchronized with the live visualization. See the new `slides/*.md` files in the repo for examples.

### 2. Present Live

1. Start a deck from Home (**Present On:**), enter presenter name, and auto-enter Presenter.
2. Audience joins from Home’s **Active Presentations** list.
3. Presenter controls navigation, previews submissions, and applies selected states to Presentation.
4. Presenter can open Presentation in a new tab and terminate the session when done.

### 3. Reset Anytime

When the presenter clicks **“Reset Slide”**, the presentation instantly reverts to the original presentation-defined state.

---

## Configuration

| Environment Variable | Description | Default |
|----------------------|-------------|----------|
| `VIZSYNC_PRESENTER_KEY` | Key to access presenter/presentation routes | `letmein` |
| `PORT` | Uvicorn server port | `8000` |

---

## Example Visualizations

The included study presentation shows:

1. **Scatter matrix + linked histograms** – shows brushing synced to distributions and mirrored layouts.  
2. **Slider-driven stress explorer** – demonstrates how age/device filters propagate through VizSync state.  
3. **Heatmaps, bubble charts, and radial calendars** – highlight multi-view coordination with markdown context.

Each visualization’s state (zoom, filters, selections, etc.) can be submitted from the audience and accepted by the presenter.

---

## Design Philosophy

- **Minimal API** — define a visualization with one decorator.  
- **Real-time updates** — powered by FastAPI + WebSockets.  
- **Modular templates** — easily replace front-end components or styling.  
- **Scalable** — designed to extend with authentication, persistence, and analytics.

---

## Extending VizSync

Future ideas:
- Persistent session IDs and named participants.
- OAuth / password authentication for presenters.
- Database storage for accepted states.
- Real-time audience chat or polls.
- Export accepted visualizations as images or data snapshots.
- Package publishing to PyPI (`pip install vizsync`).

---

## Development Setup

Install in editable mode:

```bash
pip install -e .
```

Then run locally:

```bash
uvicorn app:app --reload
```

Logs will show active WebSocket connections and slide events.

---

## License

MIT License © 2025 — Created by **Matt Klich**.  
Contributions welcome!

---

## Resources

- [FastAPI Documentation](https://fastapi.tiangolo.com/)
- [Plotly](https://plotly.com/python/)
- [D3.js](https://d3js.org/)
