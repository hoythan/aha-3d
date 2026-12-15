# Floor plan preview

Use a plan to check proportions before spending time on calibrated 3D reconstruction.
The optional `plan` command estimates one storey, builds the geometry on the CPU, and
can reuse AHA-3D's existing RoomKit viewer. The original [pipeline](PIPELINE.md)
remains available. Its camera calibration, object reconstruction and appearance
fitting are separate from this preview.

## Try it offline

From the repository root on macOS or Linux, use Python 3.11 or newer.
The base package has no third-party Python dependencies. Alternatively, run
`PYTHONPATH=src python3 -m aha3d` in place of `aha3d` below.

```bash
python3 -m pip install -e .
aha3d plan --plan configs/plan.example.json --out runs/example-plan
```

Open `runs/example-plan/geometry/scene.glb` in a glTF viewer. Each floor, wall segment,
window frame and pane has its own mesh. Door openings are empty. The model is Y-up,
in metres. Each command needs a fresh output directory so edits never overwrite inputs.

## Draft with Codex

Install an image-capable Codex CLI and sign in. The tested version is 0.175.0.
Each command below makes one Codex invocation. It sends the supplied images or sampled
frames to the configured service, consumes model usage and can take several minutes.
Only process images you have permission to send. `--dry-run` checks the paths and
options without invoking Codex, decoding media or creating an output directory.

```bash
aha3d plan --image data/plan.jpg --out runs/flat
aha3d plan --image data/plan.jpg --image data/living.jpg --out runs/flat-with-photo
aha3d plan --video data/walkthrough.mp4 --out runs/walkthrough
```

Supply up to eight images, optionally with a video. Local FFmpeg and ffprobe sample
up to four frames from the video. `--model` overrides the Codex default. The extraction
uses an ephemeral read-only session in a temporary directory and ignores user CLI
configuration. It requests structured data and never executes model-generated code
as part of the geometry builder.

The room outlines and dimensions are estimates. A measured drawing is preferable to
photos alone. Without explicit dimensions, the model must guess scale. The prompt
suggests a 2.8 m height and 0.15 m wall thickness when those values are missing.
Always check scale, room connectivity, openings, wall thickness and heights against
the source. A valid shape can still describe the wrong room. This preview omits
furniture, calibrated cameras, depth, photographic textures and light fitting.

## Edit and replay

Edit a copy of `runs/flat/plan.json`. Use the included `configs/plan.example.json`
as a reference. All dimensions use metres. The origin is at the top left of the
drawing. Each point has the form `[x, z]` with x increasing rightwards and z downwards.

- `height` is the common wall height.
- Each room has a `name`, a simple `outline` polygon and a `finish` chosen from
  `stone`, `wood`, `tile` and `outdoor`. Use one polygon per space, including halls.
- Each wall has a centre line from `start` to `end`, a `thickness` and an `openings` list.
  Model shared walls once. For each `door` or `window`, set `offset` from the start
  to its nearest edge along the wall, then specify `width`, `sill` and `height`.
  Door sills must be zero. A wall without openings uses an empty list.

The CLI validates shapes, bounds, simple polygons and openings. If a generated plan
fails geometric checks, correct the saved JSON and replay it locally. The replay
never invokes Codex. Room-to-room overlaps and agreement with the original image
still require review.

```bash
aha3d plan --plan runs/flat/plan.json --out runs/reviewed --dry-run
aha3d plan --plan runs/flat/plan.json --out runs/reviewed
```

## Use the original browser viewer

Install the existing [browser dependencies](BROWSER_EXPORT.md) with Node.js 20+.
Only the optional QA command needs Playwright Chromium.

```bash
npm ci --prefix tools/roomkit_browser
aha3d plan --plan configs/plan.example.json --out runs/preview --export-browser
```

Open `runs/preview/browser_demo/demo.html` in a WebGL browser. The adapter converts
`geometry/solids.json` to RoomKit's Z-up scene, reusing the material recipes, scene
graph, structure locks, interactive controls and existing offline packer. This route
skips Blender and baking. Packaging alone sets the status to `built`.
To run the existing desktop and mobile checks separately, use the following commands.

```bash
(cd tools/roomkit_browser && npx playwright install chromium)
node tools/roomkit_browser/qa-generic.mjs runs/preview/browser_demo/demo.html runs/preview/browser_demo
```

## Guide the calibrated pipeline

With a [configured standard run](CONFIG.md), pass the reviewed JSON as an optional
structural reference. Keep the original input, machine profile and model setup.

```bash
aha3d run --config runs/my_room/run.json --floor-plan runs/reviewed/plan.json --out runs/guided --dry-run
aha3d run --config runs/my_room/run.json --floor-plan runs/reviewed/plan.json --out runs/guided
```

The shell-layout prompt receives the plan before the walls are locked. With shell
fitting disabled, the geometry agent receives it with its existing task instructions.
Free-text room labels are excluded. The agent must align the plan to the observations.
The plan is advisory and never overrides the original geometric checks. Provide the
same reference when resuming a bound run and select a new directory after revising it.

This route still uses the full pipeline's Blender and model dependencies. The preview
GLB cannot be passed straight to the Blender appearance stage. Use the reviewed JSON
to guide the original geometry stage instead.

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
