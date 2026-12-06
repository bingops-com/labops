import { readFileSync, writeFileSync } from 'node:fs';

// Fail if the pinned upstream changes: never silently publish an unpatched build.
function replaceOnce(file, before, after) {
  const source = readFileSync(file, 'utf8');
  if (source.split(before).length !== 2) throw new Error(`Unexpected source in ${file}`);
  writeFileSync(file, source.replace(before, after));
}

const version = readFileSync('/app/labops-build/VERSION', 'utf8').trim();
if (!/^\d+\.\d+\.\d+$/.test(version)) throw new Error('Invalid converter version');

// Worker response CSP is cached with the asset, independently of the HTML CSP.
// A release-specific appDir prevents Cloudflare/browser caches reusing old
// worker headers even when upstream JavaScript content hashes stay the same.
replaceOnce('/app/vite.config.ts',
  '\t\tsveltekit({',
  `\t\tsveltekit({\n\t\t\tappDir: "_app-converter-${version}",`);

// Upstream unconditionally probes video servers even with external requests off.
replaceOnce('/app/src/routes/+layout.svelte',
  '\t\tuseVertdSizeLimit();',
  '\t\tif (!DISABLE_ALL_EXTERNAL_REQUESTS) useVertdSizeLimit();');

// Offer the exact modified source with its build inputs under the upstream AGPL.
replaceOnce('/app/src/lib/components/layout/Footer.svelte',
  'href={GITHUB_URL_VERT}', `href="/source-${version}.tar.gz"`);
