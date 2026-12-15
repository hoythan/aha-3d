/** Convert Y-up floor plan solids to the same Z-up scene format as export_scene.py. */
import {execFileSync} from 'node:child_process';
import {mkdir, readFile, stat, writeFile} from 'node:fs/promises';
import {basename, dirname, join, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {Box3, Color, ExtrudeGeometry, Matrix4, Shape, Vector2, Vector3} from 'three';
import {recipe} from './material-generator.js';

const [input, output] = process.argv.slice(2);
if (!input || !output) throw Error('Usage: node plan-export.mjs solids.json NEW_DIRECTORY');
const source = await readFile(input, 'utf8');
const solids = JSON.parse(source);
if (!Array.isArray(solids) || !solids.length) throw Error('Expected an array of floor plan solids');

// Material, architectural role, sRGB colour, roughness, metalness.
const palette = {
  stone:   ['floor',     '#e5dbcb', .68],
  wood:    ['floor',     '#d6b185', .71],
  tile:    ['floor',     '#92aaab', .52],
  outdoor: ['floor',     '#c6c8c5', .86],
  slab:    ['floor',     '#92877c', .90],
  wall:    ['wall',      '#f5f1e9', .88],
  frame:   ['window',    '#414b54', .42, .4],
  glass:   ['window',    '#9fd4e3', .16],
  sill:    ['window',    '#c3bbae', .63],
  rail:    ['structure', '#65727a', .36, .64],
  trim:    ['door',      '#dfbf95', .61],
};
const materials = [], objects = [], meshes = [];
const bounds = new Box3();

function materialIndex(kind) {
  const index = materials.findIndex(m => m.name === kind);
  if (index >= 0) return index;
  const [, hex, roughness, metalness = 0] = palette[kind];
  const record = {name:kind, color:new Color(hex).toArray(), roughness, metalness};
  if (kind === 'glass') record.physical = {transmission:.8, ior:1.5, thickness:.008};
  if (kind === 'wood') record.procedural = recipe({preset:'oak', color:'#edcda1', tileSize:1.8});
  if (kind === 'stone') record.procedural = recipe({preset:'travertine', color:'#f5ebda', tileSize:2.4});
  return materials.push(record) - 1;
}

for (const [i, {name, kind, pts, y0, y1}] of solids.entries()) {
  if (!Object.hasOwn(palette, kind)) throw Error('Unknown material: ' + kind);
  if (!Array.isArray(pts) || pts.length < 3 ||
      pts.some(p => !Array.isArray(p) || p.length !== 2 || !p.every(Number.isFinite)) ||
      !Number.isFinite(y0) || !Number.isFinite(y1) || y1 <= y0)
    throw Error('Invalid floor plan solid at index ' + i);

  // Rotate (x, y, z) to (x, -z, y). This preserves handedness and plan orientation.
  const shape = new Shape(pts.map(([x,z]) => new Vector2(x,-z)));
  const geometry = new ExtrudeGeometry(shape, {depth:y1-y0, bevelEnabled:false});
  geometry.translate(0,0,y0);
  geometry.computeBoundingBox();
  bounds.union(geometry.boundingBox);
  const {position, normal} = geometry.attributes;
  const id = String(i + 1).padStart(3, '0') + ' ' + (name || kind);
  const surface = palette[kind][0];
  objects.push({instance_id:id, semantic_class:surface, asset_id:kind, support_id:null, movable:false});
  meshes.push({
    name:id, owner:id, joint:null, surface, cutaway:false, matrix:new Matrix4().toArray(),
    positions:Array.from(position.array), normals:Array.from(normal.array),
    groups:[{material:materialIndex(kind), indices:Array.from({length:position.count}, (_, j) => j)}],
  });
}

const center = bounds.getCenter(new Vector3());
const size = bounds.getSize(new Vector3());
function view(direction, distance, fov) {
  const position = center.clone().addScaledVector(direction.normalize(), Math.max(2, distance));
  return {position:position.toArray(), target:center.toArray(), fov};
}
const views = {
  orbit:view(new Vector3(.34, -.52, .79), size.length() * 1.65, 41),
  // Leave room for the viewer's overlaid toolbar and gesture hint on portrait screens.
  plan:view(new Vector3(0, -.00001, 1), Math.max(size.x, size.y) * 3.35 + size.z/2, 26),
};
const {size:bytes, mtimeNs} = await stat(input, {bigint:true});
const scene = {
  schema_version:1, title:'Floor plan', source:basename(input),
  source_file:{size:Number(bytes), mtime_ns:Number(mtimeNs)}, units:'metres', world_up:'Z',
  description:'Select a room surface to inspect its dimensions or try a different finish. Architectural elements are fixed.',
  appearance:'Illustrative surface finishes with real-time lighting.',
  static:true, objects, joints:[], meshes, materials, views,
  discovery:{inferred_roots:[], inferred_joints:[], warnings:[], animated_meshes:[], static_unowned:[]},
  validation:{source_unchanged:source === await readFile(input, 'utf8')},
};
const dir = resolve(output);
await mkdir(dirname(dir), {recursive:true});
await mkdir(dir);
const scenePath = join(dir, 'scene.json');
await writeFile(scenePath, JSON.stringify(scene));
await writeFile(join(dir, 'discovery.json'), JSON.stringify(scene.discovery, null, 2));
const builder = fileURLToPath(new URL('./build.mjs', import.meta.url));
execFileSync(process.execPath, [builder, scenePath, join(dir, 'demo.html')], {stdio:'inherit'});
await writeFile(join(dir, 'run.json'), JSON.stringify({
  status:'built', source:scene.source, source_file:scene.source_file, output:basename(dir),
  static:true, objects:objects.length, joints:0, actors:0,
}, null, 2));
