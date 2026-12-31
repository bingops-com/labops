import {createRequire} from 'node:module';
import {spawn} from 'node:child_process';
import {mkdir} from 'node:fs/promises';
import assert from 'node:assert/strict';
import {once} from 'node:events';
const {chromium}=createRequire(import.meta.url)('playwright');
const fixture=spawn('python3',[new URL('fixture_server.py',import.meta.url).pathname],{stdio:['ignore','pipe','inherit']});
const data=await once(fixture.stdout,'data'),{origin}=JSON.parse(String(data[0]));
const browser=await chromium.launch({executablePath:'/usr/bin/chromium',headless:true,args:['--no-sandbox']});
const errors=[];
try{
 await mkdir('.runtime/images/screenshots',{recursive:true});
 const context=await browser.newContext({viewport:{width:1280,height:1000},reducedMotion:'reduce',extraHTTPHeaders:{'X-Authentik-Username':'bingops'},permissions:['clipboard-read','clipboard-write']}),page=await context.newPage();page.on('pageerror',error=>errors.push(error.message));
 await page.goto(origin);await page.getByText('Aucune image.',{exact:true}).waitFor();await page.screenshot({path:'.runtime/images/screenshots/empty-desktop.png',fullPage:true});
 // A deterministic, original PNG made from a 2×2 raster fixture.
 const png=await new Promise((resolve,reject)=>{const process=spawn('python3',['-c',"import sys;sys.path.insert(0,'apps/workloads/images/tests');from test_server import png;sys.stdout.buffer.write(png())"]);let chunks=[];process.stdout.on('data',chunk=>chunks.push(chunk));process.on('exit',code=>code===0?resolve(Buffer.concat(chunks)):reject(new Error('PNG fixture failed')));});
 await page.locator('#files').setInputFiles({name:'<image-test>.png',mimeType:'image/png',buffer:png});await page.locator('#upload').click();await page.getByText('Image envoyée.',{exact:true}).waitFor();
 const link=await page.locator('.link-field input').inputValue();const response=await fetch(link);assert.equal(response.status,200);assert.deepEqual(Buffer.from(await response.arrayBuffer()),png);assert.equal(response.headers.get('content-type'),'image/png');
 await page.getByRole('button',{name:'Copier le lien',exact:true}).click();assert.equal(await page.evaluate(()=>navigator.clipboard.readText()),link);
 assert.equal(await page.locator('.image-row').count(),1);assert.equal(await page.locator('.image-row img').count(),0,'Filename is text, never HTML');
 await page.getByRole('button',{name:'Remplacer le lien pour <image-test>.png',exact:true}).click();await page.getByText('Nouveau lien créé. Le précédent est révoqué.',{exact:true}).waitFor();assert.equal((await fetch(link)).status,404);const renewed=await page.locator('.link-field input').inputValue();assert.equal((await fetch(renewed)).status,200);
 for(const [label,width,height] of [['desktop',1280,1000],['mobile',390,844],['narrow',320,812]]){await page.setViewportSize({width,height});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'No overflow at '+width);await page.screenshot({path:'.runtime/images/screenshots/uploaded-'+label+'.png',fullPage:true});}
 await page.getByRole('button',{name:'Supprimer <image-test>.png',exact:true}).click();await page.getByRole('button',{name:'Annuler',exact:true}).click();assert.equal(await page.getByRole('button',{name:'Supprimer <image-test>.png',exact:true}).evaluate(el=>el===document.activeElement),true);
 await page.getByRole('button',{name:'Supprimer <image-test>.png',exact:true}).click();await page.locator('#confirm-delete').click();await page.getByText('Aucune image.',{exact:true}).waitFor();assert.equal((await fetch(renewed)).status,404);
 await page.locator('#files').setInputFiles({name:'invalid.png',mimeType:'image/png',buffer:Buffer.from('<html>not an image</html>')});await page.locator('#upload').click();await page.locator('#error:not([hidden])').waitFor();assert.equal(await page.locator('#error').evaluate(el=>el===document.activeElement),true);
 assert.deepEqual(errors,[]);await context.close();console.log('Browser passed: upload/original bytes, raw cookie-free link, clipboard, revocation, XSS-safe filename, delete confirmation/focus, errors, 320/390/1280px and reduced motion.');
}finally{await browser.close();fixture.kill('SIGTERM');}
