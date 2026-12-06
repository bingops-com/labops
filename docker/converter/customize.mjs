import { readFileSync, writeFileSync } from 'node:fs';

// Fail if the pinned upstream changes: never silently publish an unpatched build.
function replaceOnce(file, before, after) {
  const source = readFileSync(file, 'utf8');
  if (source.split(before).length !== 2) throw new Error(`Unexpected source in ${file}`);
  writeFileSync(file, source.replace(before, after));
}

// Upstream unconditionally probes video servers even with external requests off.
replaceOnce('/app/src/routes/+layout.svelte',
  '\t\tuseVertdSizeLimit();',
  '\t\tif (!DISABLE_ALL_EXTERNAL_REQUESTS) useVertdSizeLimit();');

// Offer the exact modified source with its build inputs under the upstream AGPL.
replaceOnce('/app/src/lib/components/layout/Footer.svelte',
  'href={GITHUB_URL_VERT}', 'href="/source.tar.gz"');
