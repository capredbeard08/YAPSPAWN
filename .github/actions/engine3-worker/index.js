// Runs the Engine 3 worker and uploads each finished mp4 as its own artifact
// as soon as it appears in ENGINE3_ARTIFACT_DIR. The batch artifact
// (engine3-videos) is still uploaded by the workflow at run end.
//
// @actions/artifact uses the runner's built-in artifact service token, so no
// new secret is needed. The artifact name uses the same rule as the API:
//   <batch_id>/<slug>.mp4  ->  engine3-video-<batch_id>-<slug>
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { DefaultArtifactClient } = require('@actions/artifact');

const workspace = process.env.GITHUB_WORKSPACE || process.cwd();
const artifactRoot = process.env.ENGINE3_ARTIFACT_DIR || path.join(workspace, 'engine3-artifacts');
const workerCwd = process.env.ENGINE3_WORKER_CWD || path.join(workspace, 'backend');
const command = process.env.INPUT_COMMAND || 'python -m app.worker --engine3';
const client = new DefaultArtifactClient();
const uploaded = new Set();
const sizes = new Map();
const pending = new Set();
let scanning = false;
let stopped = false;

function artifactName(rel) {
  let stem = rel.toLowerCase().endsWith('.mp4') ? rel.slice(0, -4) : rel;
  let safe = stem.replace(/\//g, '-').replace(/[^A-Za-z0-9._-]+/g, '-').replace(/^[-.]+|[-.]+$/g, '');
  if (!safe) safe = 'video';
  return ('engine3-video-' + safe).slice(0, 240);
}

function findMp4(dir) {
  const out = [];
  if (!fs.existsSync(dir)) return out;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...findMp4(full));
    else if (entry.isFile() && entry.name.toLowerCase().endsWith('.mp4')) out.push(full);
  }
  return out;
}

function uploadOne(file) {
  const rel = path.relative(artifactRoot, file).split(path.sep).join('/');
  const name = artifactName(rel);
  if (uploaded.has(name)) return;
  uploaded.add(name);
  const job = client
    .uploadArtifact(name, [file], artifactRoot, { retentionDays: 90 })
    .then((result) => {
      console.log(`Uploaded per-video artifact ${name} (${rel}, ${result.size} bytes)`);
    })
    .catch((err) => {
      uploaded.delete(name);
      console.warn(`Per-video artifact upload failed for ${name}: ${err && err.message ? err.message : err}; the batch artifact stays as fallback`);
    })
    .finally(() => pending.delete(job));
  pending.add(job);
}

async function scan() {
  if (scanning) return;
  scanning = true;
  try {
    for (const file of findMp4(artifactRoot)) {
      let size = 0;
      try {
        size = fs.statSync(file).size;
      } catch {
        continue;
      }
      if (size <= 0) continue;
      const rel = path.relative(artifactRoot, file).split(path.sep).join('/');
      const name = artifactName(rel);
      if (uploaded.has(name)) continue;
      // Upload only after the size is unchanged for one scan (the file is complete).
      if (sizes.get(rel) === size) uploadOne(file);
      else sizes.set(rel, size);
    }
    await Promise.all([...pending]);
  } finally {
    scanning = false;
  }
}

const timer = setInterval(() => {
  if (!stopped) scan().catch(() => {});
}, 1000);

const child = spawn(command, { cwd: workerCwd, env: process.env, shell: true, stdio: 'inherit' });

async function finish() {
  stopped = true;
  clearInterval(timer);
  try {
    await scan(); // maybe the last file appeared in the final second
    await scan();
    await Promise.all([...pending]);
  } catch (err) {
    console.warn('Final per-video artifact scan failed:', err);
  }
}

child.on('error', (err) => {
  console.error('Could not start the Engine 3 worker:', err);
  finish().finally(() => process.exit(1));
});

child.on('exit', (code) => {
  finish().finally(() => {
    console.log(`Engine 3 worker exit code: ${code}`);
    process.exit(code === null ? 1 : code);
  });
});
