const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'../../client_sdk_v2/src/cisei_planning_sdk_v2/ui/_vis_network.html'),'utf8');
const camera=html.slice(html.indexOf('function readableLabels('),html.indexOf('function layout('));
const internal=html.slice(html.indexOf('function isInternalLink('),html.indexOf('const data=JSON.parse('));
const saved={nodes:[{node_id:'tower',connected:true,x:700000,y:7000000},{node_id:'a'},{node_id:'b'},{node_id:'isolated'}],edges:[{src:'tower',dst:'a'},{src:'a',dst:'b'}]};
const positions={tower:{x:-1500,y:-1000},a:{x:1500,y:1000},b:{x:0,y:0},isolated:{x:100,y:100}};
let scale=0.000001,moves=[],updates=[];
const ctx={saved,id:n=>n.node_id,labelSize:13,
 nodes:{get:()=>saved.nodes.map(n=>({id:n.node_id})),update:r=>updates.push(r)},
 graph:{getPositions:()=>positions,getScale:()=>scale,moveTo:r=>{scale=r.scale;moves.push(r)},fit:()=>{throw Error('Label bounds must not drive fit')}},
 $:()=>({clientWidth:1000,clientHeight:700})};
vm.createContext(ctx);vm.runInContext(internal+'\n'+camera,ctx);
ctx.fitNetwork();const initial=scale;
assert.ok(initial>0.1&&initial<1);
for(let i=0;i<10;i++)ctx.fitNetwork();
assert.equal(scale,initial);assert.equal(moves.at(-1).position.x,0);assert.equal(moves.at(-1).position.y,0);
assert.ok(Math.abs(updates.at(-1)[0].font.size*scale-13)<1e-8);
assert.ok(Math.abs(updates.at(-1)[0].size*scale-10)<1e-8);
// Wide geographic coordinates still yield screen-readable labels and markers.
positions.tower={x:-1000000,y:-1000000};positions.a={x:1000000,y:1000000};
ctx.fitNetwork();assert.ok(scale<0.001);assert.ok(Math.abs(updates.at(-1)[0].font.size*scale-13)<1e-8);
const count=moves.length;ctx.readableLabels();assert.equal(moves.length,count);
const before=JSON.stringify(saved),first=JSON.stringify(ctx.topologyPositions());
assert.equal(first,JSON.stringify(ctx.topologyPositions()));assert.equal(JSON.parse(first).length,4);
assert.equal(JSON.stringify(saved),before);
assert.ok(!html.includes('graph.stabilize('));assert.ok(html.includes('id="zoom-in"'));
console.log('Repeated fits remain stable; geographic labels stay readable; topology is deterministic and source coordinates remain unchanged.');
