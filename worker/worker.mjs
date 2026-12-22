import html from "./index-string.mjs";
import seed from "./seed-string.mjs";
const headers = {"Content-Type":"application/json; charset=utf-8","Access-Control-Allow-Origin":"*","Cache-Control":"no-store"};
const json = (data,status=200) => new Response(JSON.stringify(data),{status,headers});
const sha = async bytes => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),n=>n.toString(16).padStart(2,"0")).join("");
const storageKey = "public-catalogue.json";
export default {
 async fetch(request,env) {
  const path=new URL(request.url).pathname;
  if (request.method==="GET" && path==="/") return new Response(html,{headers:{"Content-Type":"text/html; charset=utf-8","Cache-Control":"no-cache"}});
  if(!["/api/catalogue","/api/catalogue/version"].includes(path))return json({error:"not found"},404);
  if(request.method==="GET"){
   const obj=await env.BUCKET.get(storageKey);
   if(path.endsWith("/version"))return json({sha256:obj?.customMetadata?.digest||await sha(new TextEncoder().encode(seed))});
   return new Response(obj?obj.body:seed,{headers});
  }
  if(request.method!=="PUT" || path!=="/api/catalogue")return json({error:"method"},405);
  const auth=request.headers.get("Authorization")||"";
  if(!env.CATALOG_WRITE_HASH||!auth.startsWith("Bearer ")||await sha(new TextEncoder().encode(auth.slice(7)))!==env.CATALOG_WRITE_HASH)
   return json({error:"forbidden"},403);
  const buf=await request.arrayBuffer();
  if(buf.byteLength>8000000)return json({error:"size"},413);
  let data;try{data=JSON.parse(new TextDecoder().decode(buf))}catch{return json({error:"json"},422)}
  const time=Date.parse(data.updated_at);
  if(!Number.isFinite(time)||!Array.isArray(data.results)||!data.results.every(x=>x&&x.name&&/^https:\/\//.test(x.official)))return json({error:"schema"},422);
  const old=await env.BUCKET.head(storageKey);
  if(time<Date.parse(old?.customMetadata?.updated||JSON.parse(seed).updated_at))return json({error:"older snapshot"},409);
  const digest=await sha(buf);
  const saved=await env.BUCKET.put(storageKey,buf,{customMetadata:{digest,updated:data.updated_at},onlyIf:old?{etagMatches:old.etag}:{etagDoesNotMatch:"*"}});
  if(!saved)return json({error:"retry"},409);
  return json({sha256:digest,count:data.results.length});
 }
};
