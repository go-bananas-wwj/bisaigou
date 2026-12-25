"""Execute the shipped site JS with a minimal DOM and advancing clock."""
from pathlib import Path
import shutil
import subprocess
import unittest

NODE = shutil.which("node")
SCRIPT = Path(__file__).resolve().parents[1] / "web" / "funds.js"
HARNESS = r"""
const vm = require('vm'),fs=require('fs'),assert=require('assert')
const source=fs.readFileSync(process.argv[1],'utf8')
class El {
  constructor(tag){this.tag=tag;this.children=[];this.textContent='';this.dataset={};this.value=''}
  append(...els){this.children.push(...els)}
  replaceChildren(...els){this.children=els}
  setAttribute(){}
  add(el){this.children.push(el)}
}
for(const view of ['benefits','news']){
  let ms=Date.parse('2026-12-31T15:58:00Z'),interval,visible
  const id='aaaaaaaaaaaaaaaa',ever='bbbbbbbbbbbbbbbb'
  const base={category:'API',amount:'示例额度',eligibility:'注册',region:'未确认',
    claim:'官网',validity:'规则',risk:'无承诺',checked:'2026-12-31',start:'',
    url:'https://example.net/'}
  const map=new Map(), get=id=>{if(!map.has(id))map.set(id,new El('div'));return map.get(id)}
  get('fund-data').textContent=JSON.stringify({updated:'2026-12-31',rows:[],research:{
    checked_at:'2026-12-31T07:40:00+08:00',papers:[],news:[],archive:[],
    benefits:[{...base,id,title:'限时测试福利',end:'2026-12-31T23:59'},
              {...base,id:ever,title:'常规测试福利',end:''}]
  }})
  const search='?view='+view+'&benefits='+id+'.'+ever
  const context={URL,URLSearchParams,Set,Map,Date:class extends Date {static now(){return ms}},
    location:{href:'https://example.net/'+search,search},
    localStorage:{getItem:()=>null},Option:El,
    document:{getElementById:get,querySelectorAll:()=>[],createElement:tag=>new El(tag),
      addEventListener:(k,f)=>{if(k==='visibilitychange')visible=f}},
    window:{scrollTo(){}},setInterval:f=>{interval=f},setTimeout:()=>0,clearTimeout:()=>{}}
  vm.runInNewContext(source,context)
  const text=()=>{const walk=x=>x.textContent+' '+x.children.map(walk).join(' ');return walk(get('research'))}
  assert(text().includes('限时测试福利'));assert(text().includes('常规测试福利'))
  ms=Date.parse('2026-12-31T15:59:01Z');interval()
  assert(!text().includes('限时测试福利'),view+' did not remove expired')
  assert(text().includes('常规测试福利'))
  ms=Date.parse('2026-12-31T16:00:00Z');visible()
  assert(!text().includes('常规测试福利'),view+' did not remove stale')
}
"""


class BrowserBenefits(unittest.TestCase):
    @unittest.skipUnless(NODE, "Node runtime unavailable; run this harness on the connected Mac")
    def test_open_views_refresh_after_deadline_and_midnight(self):
        result=subprocess.run([NODE,"-e",HARNESS,str(SCRIPT)],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
