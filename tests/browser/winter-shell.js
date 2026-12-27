// Static Playwright server has no aiohttp middleware. Render the same public
// fragments and coordinates, without a session or a database.
const {execFileSync}=require('node:child_process');
const path=require('node:path');
const cache=new Map();
module.exports=async function winterShell(page,mobile){
  const name=mobile?'portal-vitrine-v1':'portal-desktop-holiday-v1';
  if(!cache.has(name))cache.set(name,JSON.parse(execFileSync('python3',['-c',`
import json,sys
from pathlib import Path
from routes.portal_winter_art import artwork, decorate, winter_styles
mobile=sys.argv[1]=="portal-vitrine-v1"
root=Path("frontend")
doc=(root/("portal-mobile.html" if mobile else "portal-pilot.html")).read_bytes()
css=(root/(sys.argv[1]+".css")).read_bytes()
if mobile:
    doc=winter_styles(doc,True).replace(b'<!--winter:policy-->', b'<script defer src="/portal-vitrine-v1.js?v=7"></script>')
    css=(root/"portal-mobile.css").read_bytes()+b"\\n"+css
print(json.dumps([decorate(doc,mobile).decode(),(css+artwork(mobile)[1]).decode()]))
`,name],{cwd:path.resolve(__dirname,'../..'),encoding:'utf8'})));
  const [html,css]=cache.get(name);
  await page.route(u=>u.pathname==='/'+name+'.css',r=>r.fulfill({body:css,contentType:'text/css'}));
  return html;
};
