const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs/promises');
const path = require('node:path');
const assert = require('node:assert/strict');

const origin = (process.env.CONVERTER_URL || 'https://convert.lab.bingo').replace(/\/$/, '');
const out = process.env.CONVERTER_ARTIFACTS || path.join(require('node:os').tmpdir(), 'converter-check-' + Date.now());

function audio() {
  const samples = 1600;
  const b = Buffer.alloc(44 + samples * 2);
  b.write('RIFF'); b.writeUInt32LE(b.length - 8, 4); b.write('WAVEfmt ', 8);
  b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22);
  b.writeUInt32LE(8000, 24); b.writeUInt32LE(16000, 28); b.writeUInt16LE(2, 32);
  b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(samples * 2, 40);
  for (let i=0;i<samples;i++) b.writeInt16LE(Math.round(4000 * Math.sin(i*2*Math.PI*440/8000)),44+i*2);
  return b;
}

(async () => {
  await fs.mkdir(out, { recursive: true });
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH || '/usr/bin/chromium',headless:true,args:['--no-sandbox']});
  const results = [];
  try {
    for (const kind of ['image','document','audio']) {
      const context = await browser.newContext({locale:'en-US',acceptDownloads:true});
      console.log('Checking',kind);
      const page = await context.newPage();
      page.setDefaultTimeout(90000);
      const external = new Set(), errors = [], wasm = [], blocked = [], transfers = [];
      context.on('request', r => {
        if (r.url().startsWith('http') && new URL(r.url()).origin !== origin) external.add(new URL(r.url()).origin);
        if (r.url().startsWith('http') && !['GET','HEAD'].includes(r.method())) transfers.push(r.method());
      });
      page.on('pageerror', e => errors.push(e.message));
      page.on('console', m => {
        if (/Content Security Policy|Refused to connect/.test(m.text())) blocked.push(m.text());
        // Upstream tries an Image thumbnail for Markdown, catches its onerror
        // Event in store/index.svelte.ts, and logs it. It is not a conversion
        // error. Keep every other console error, including engine failures.
        const missingDocumentThumbnail = kind === 'document' && /^%cfiles .* Event$/.test(m.text());
        if (m.type() === 'error' && !missingDocumentThumbnail) errors.push(m.text());
      });
      page.on('response', r => {if (/\.wasm(?:$|\?)/.test(r.url())) wasm.push({status:r.status(),type:r.headers()['content-type']});});
      const response = await page.goto(origin, {waitUntil:'networkidle'});
      console.log('Loaded',kind);
      assert.equal(response.status(),200);
      assert.equal(response.headers()['cross-origin-opener-policy'],'same-origin');
      assert.equal(response.headers()['cross-origin-embedder-policy'],'credentialless');
      assert.equal(await page.evaluate(()=>crossOriginIsolated),true);
      await page.waitForSelector('input[type=file]',{state:'attached'});
      let payload,target;
      if (kind === 'image') {
        const data = await page.evaluate(()=>{const c=document.createElement('canvas');c.width=8;c.height=8;const x=c.getContext('2d');x.fillStyle='#126b66';x.fillRect(0,0,8,8);return c.toDataURL('image/png').split(',')[1]});
        payload={name:'synthetic.png',mimeType:'image/png',buffer:Buffer.from(data,'base64')}; target='.jpg';
      } else if (kind === 'document') {
        payload={name:'synthetic.md',mimeType:'text/markdown',buffer:Buffer.from('# LabOps synthetic conversion\n\nSynthetic document for converter acceptance.\n')};target='.docx';
      } else {
        payload={name:'synthetic.wav',mimeType:'audio/wav',buffer:audio()};target='.flac';
      }
      await page.locator('input[type=file]').first().setInputFiles(payload);
      await page.waitForURL(/\/convert\/?$/);
      console.log('File ready',kind);
      await page.getByRole('button',{name:'N/A',exact:true}).first().click();
      await page.getByPlaceholder('Search format').fill(target);
      await page.locator('button[data-selected]').filter({hasText:new RegExp('^\\'+target+'$')}).first().click();
      const convert=page.getByRole('button',{name:'Convert all',exact:true});
      await convert.click({timeout:90000});
      const download=page.locator('button:has(svg.lucide-download)').last();
      await download.waitFor();
      const event=page.waitForEvent('download',{timeout:90000});
      await download.click({timeout:90000});
      const file=await event;
      const dest=path.join(out,file.suggestedFilename());
      await file.saveAs(dest);
      const bytes=await fs.readFile(dest);
      assert.ok(bytes.length>10);
      if(kind==='image') assert.equal(bytes.subarray(0,3).toString('hex'),'ffd8ff');
      if(kind==='document') assert.equal(bytes.subarray(0,2).toString(),'PK');
      if(kind==='audio') assert.equal(bytes.subarray(0,4).toString(),'fLaC');
      {
        assert.deepEqual([...external],[]);
        assert.deepEqual(blocked,[]);
        assert.match(await page.getByRole('link',{name:'Source code',exact:true}).getAttribute('href'),/^\/source-\d+\.\d+\.\d+\.tar\.gz$/);
      }
      assert.deepEqual(transfers,[]);
      assert.deepEqual(errors,[]);
      assert.ok(wasm.length > 0);
      assert.ok(wasm.every(x=>x.status===200 && x.type.startsWith('application/wasm')));
      results.push({kind,target,bytes:bytes.length,externalOrigins:[...external],pageErrors:errors,blockedRequests:blocked,uploadRequests:transfers,wasm});
      console.log(JSON.stringify(results.at(-1)));
      await context.close();
    }
    await fs.writeFile(path.join(out,'results.json'),JSON.stringify(results,null,2));
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exit(1)});
