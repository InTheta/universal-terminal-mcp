// Exercise the bundled JXA dispatcher with simulated native objects, never a live Mac.
const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict')
const source=fs.readFileSync(__dirname+'/mac.js','utf8')
for(const app of ['terminal','iterm']) {
  let req={app,op:'list'}, busy=false, sent=[]
  const session={id:()=>5,tty:()=>'/dev/ttys002', busy:()=>busy, isAtShellPrompt:()=>!busy,
    history:()=>'test$ ',contents:()=>'test$ ',write:v=>sent.push(v.text)}
  const tab=app==='terminal'?session:{sessions:()=>[session]}
  const mock={running:()=>true,windows:()=>[{id:()=>1,tabs:()=>[tab]}],
    doScript:(s,opt)=>{assert.equal(opt.in,tab);sent.push(s)}}
  const $={NSFileHandle:{fileHandleWithStandardInput:{}},NSString:{alloc:{initWithDataEncoding:()=>JSON.stringify(req)}}}
  const run=()=>JSON.parse(vm.runInNewContext(source+'\nrun()',{$,ObjC:{import(){},unwrap:x=>x},Application:()=>mock}))
  const [item]=run()
  req.id=item.id;req.op='read'
  assert.equal(run().body,'test$ ')
  req.op='write';req.command='echo hi';req.expected='test$ '
  busy=true;assert.throws(run)
  busy=false;req.expected='stale';assert.throws(run)
  req.expected='test$ ';run()
  assert.deepEqual(sent,['echo hi'])
  req.id='other';assert.throws(run)
  console.log(app,'simulated dispatcher passed')
}
