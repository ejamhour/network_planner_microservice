const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'../../client_sdk_v2/src/cisei_planning_sdk_v2/ui/_vis_network.html'),'utf8');
const selection=html.slice(html.indexOf('function selectEdge('),html.indexOf('function qualityColor('));
const internalScript=html.slice(html.indexOf('function isInternalLink('),html.indexOf('const data=JSON.parse('));
function inspect(record,metrics=[],phase='candidates'){
 const text=[],details={insertBefore(){},querySelector(){return null}},saved={metrics,phase};
 const before=JSON.stringify({record,saved});
 const context={saved,edgeRows:[{id:'e',src:'a',dst:'b',record,metric:record.metric}],selected:null,graph:null,
  key:e=>JSON.stringify([e.src,e.dst].sort()),fmt:String,$:()=>details,
  showDetails:(title,fields)=>text.push(...Object.values(fields)),
  make:(tag,value)=>{if(value!==undefined)text.push(value);return {}},highlight(){},renderTable(){}};
 vm.createContext(context);vm.runInContext(internalScript+'\n'+selection+'\nselectEdge("e");',context);
 assert.equal(JSON.stringify({record,saved}),before);
 return text.join('\n');
}
let text=inspect({kind:'internal',metric:0});
assert.match(text,/Internal device connection/);
assert.match(text,/No RF propagation metrics or Features request is required/);
assert.match(text,/Configured routing cost\n0/);
assert.doesNotMatch(text,/Metrics are not available|Compute the link costs/);
assert.match(inspect({kind:'internal',metric:0.25}),/Configured routing cost\n0.25/);
assert.match(inspect({attrs:{kind:'internal',metric:0}}),/Configured routing cost\n0/);
assert.match(inspect({kind:'internal'}),/Configured routing cost\nNot specified/);
assert.match(inspect({kind:'rf'}),/Metrics are not available/);
text=inspect({kind:'rf'},[{src:'b',dst:'a',metric:0}]);
assert.match(text,/Link cost\n0/);
assert.doesNotMatch(text,/Metrics are not available/);
assert.match(inspect({kind:'rf',metric:3},[],'saved result'),/Link cost\n3/);
console.log('Internal links display configured costs without RF-metric warnings; radio-link behavior and input records are preserved.');

const context={edgeVisible:()=>true};vm.createContext(context);vm.runInContext(internalScript,context);
const network={nodes:['gateway-lte','gateway-wisun','client','tower-a','tower-b','tower-c'].map(node_id=>({node_id})),
 edges:[{src:'gateway-lte',dst:'gateway-wisun',kind:'internal',metric:0},
 {src:'gateway-wisun',dst:'client',kind:'rf'},
 {src:'tower-a',dst:'tower-b',attrs:{kind:'internal',metric:0}},
 {src:'tower-b',dst:'tower-c',kind:'internal',metric:0}]};
const positions={'gateway-lte':{x:-1000,y:-500},'gateway-wisun':{x:1000,y:500},
 client:{x:0,y:0},'tower-a':{x:0,y:0},'tower-b':{x:0,y:0},'tower-c':{x:0,y:0}};
const original=JSON.stringify({network,positions});
const arranged=context.compactInternalInterfaces(network,positions),byId=new Map(arranged.map(n=>[n.id,n]));
assert.equal(arranged.length,network.nodes.length);
assert.equal(byId.get('gateway-lte').x,byId.get('gateway-wisun').x);
assert.equal(Math.abs(byId.get('gateway-lte').y-byId.get('gateway-wisun').y),128);
assert.equal(byId.get('tower-a').x,byId.get('tower-c').x);
assert.equal(Math.abs(byId.get('tower-a').y-byId.get('tower-c').y),256);
assert.equal(JSON.stringify({network,positions}),original);
assert.equal(context.compactInternalInterfaces({nodes:network.nodes,edges:[{src:'client',dst:'tower-a',kind:'rf'}]},positions).length,0);
// Style persists on selection and solution refresh, including nested metadata.
const styles=html.slice(html.indexOf('function qualityColor('),html.indexOf('function highlight('));
vm.runInContext('let solutionEnabled=false;\n'+styles,context);
const internal=context.edgeOptions({id:'e',src:'a',dst:'b',record:{kind:'internal'}});
assert.equal(internal.color.color,'#8b5cf6');assert.ok(internal.dashes);assert.equal(internal.length,55);
assert.equal(context.edgeOptions({id:'e',src:'a',dst:'b',record:{attrs:{kind:'internal'}}},true).color.color,'#8b5cf6');
assert.equal(context.edgeOptions({id:'e',src:'a',dst:'b',record:{kind:'rf'}}).dashes,false);
console.log('Internal interfaces stay compact after topology layout; styles survive selection, and saved coordinates and network data remain unchanged.');
