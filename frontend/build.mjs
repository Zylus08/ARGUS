import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const root = dirname(fileURLToPath(import.meta.url));
const check = spawnSync(process.execPath, ['--check', join(root, 'app.js')], { stdio: 'inherit' });
if (check.status !== 0) process.exit(check.status ?? 1);
const output = join(root, 'dist');
await mkdir(output, { recursive: true });
for (const file of ['index.html', 'style.css', 'app.js']) {
  const source = await readFile(join(root, file));
  if (source.length === 0) throw new Error(`Empty frontend asset: ${file}`);
  await writeFile(join(output, file), source);
}
console.log('Frontend assets validated and copied to frontend/dist.');
