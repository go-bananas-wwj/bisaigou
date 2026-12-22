import {readFile,writeFile,mkdir} from "node:fs/promises";
const input=process.argv[2]||"studio";
const template=await readFile(new URL('worker.mjs',import.meta.url),'utf8');
const html=await readFile(input+"/index.html","utf8");
const seed=await readFile(input+"/catalogue.json","utf8");
await mkdir("dist/server",{recursive:true});
await writeFile("dist/server/index.js",template.replace('import html from "./index-string.mjs";',()=> 'const html='+JSON.stringify(html)+';').replace('import seed from "./seed-string.mjs";',()=> 'const seed='+JSON.stringify(seed)+';'));
